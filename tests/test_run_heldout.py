"""The held-out run on the committed sample data: assembly, forecast and output."""

import datetime as dt

import numpy as np
import polars as pl
import pytest
import xarray as xr

from seasonal import config
from seasonal.data import mask
from seasonal.data.sample import INDEX_SAMPLE_PATH, MASK_SAMPLE_PATH, SAMPLE_PATH
from seasonal.data.targets import season_totals
from seasonal.models import eof_baseline as eof
from seasonal.models import run_heldout as run

SEASON = config.Season(
    key="test",
    name="Test",
    months=(2, 3, 4, 5),
    sub_seasons={"FM": (2, 3), "AM": (4, 5)},
    start_months=(1, 2, 3, 4, 5),
    record_start_year=1993,
    hindcast_period=(1993, 2004),
    tercile_reference_period=(1993, 2004),
    c3s_variables=("rainfall",),
)
FAST = config.EofSettings(
    min_components=2, max_components=3, n_alphas=10, alpha_ratio=0.01, max_iter=100000
)
NAMES = list(config.predictor_settings()["predictors"])


def test_predictor_month_is_the_month_before_the_issue():
    assert run.predictor_month(2017, 1, 1) == dt.date(2016, 12, 1)
    assert run.predictor_month(2017, 3, 2) == dt.date(2017, 1, 1)


def test_only_a_complete_target_is_refused_a_forecast():
    run.check_has_forecast_part("season", (2, 3, 4, 5), 5)  # May still to come
    with pytest.raises(ValueError, match="published as observed"):
        run.check_has_forecast_part("FM", (2, 3), 4)


def test_sample_run_from_assembly_to_output():
    chirps = xr.open_zarr(SAMPLE_PATH, consolidated=False)
    totals = season_totals(chirps, SEASON)
    flags = mask.dry_mask_components(totals, config.DryMask(50, 25, True, (1993, 2004)))
    country = xr.open_zarr(MASK_SAMPLE_PATH, consolidated=False)
    area = mask.forecast_area(country, flags, "season")
    table = pl.read_parquet(INDEX_SAMPLE_PATH)
    defs = config.predictor_settings()["predictors"]
    detrend = np.array([defs[n].get("detrend") == "linear" for n in NAMES])

    years, cells, mm, x = run.assemble(totals["season"], area, table, NAMES, 1, 1)
    assert years.tolist() == list(range(1993, 2005))
    assert cells.size == int(area.sum())
    # the December before each season: 1992-12 for 1993
    first = (
        table.filter(pl.col("month") == dt.date(1992, 12, 1)).select(NAMES).to_numpy()
    )
    np.testing.assert_array_equal(x[0], first[0])

    result = eof.forecast_held_out(years, mm, x, detrend, cells, 2004, FAST)
    ds = run.to_dataset(result, cells, mm[years == 2004][0])
    probs = ds[["prob_below", "prob_near", "prob_above"]].to_dataarray().sum("variable")
    inside = area.values
    np.testing.assert_allclose(probs.values[inside], 1.0, atol=1e-5)
    assert np.isnan(ds["median_mm"].values[~inside]).all()
    assert np.isfinite(ds["median_mm"].values[inside]).all()
    assert (ds["width_sqrt"].values[inside] > 0).all()
    assert ds.sizes["mode"] == 3 and result.k in (2, 3)
    assert result.fit.years.tolist() == list(range(1993, 2004))
