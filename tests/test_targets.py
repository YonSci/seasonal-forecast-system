"""Season and sub-season totals."""

import numpy as np
import pytest
import xarray as xr

from seasonal import config
from seasonal.data.sample import SAMPLE_PATH
from seasonal.data.targets import season_totals, total

SEASON = config.Season(
    key="test",
    name="Test",
    months=(2, 3, 4, 5),
    sub_seasons={"FM": (2, 3), "AM": (4, 5)},
    start_months=(1,),
    record_start_year=2001,
    hindcast_period=(2001, 2002),
    tercile_reference_period=(2001, 2002),
    c3s_variables=("rainfall",),
)


def _store(first: str, last: str) -> xr.Dataset:
    time = np.arange(
        np.datetime64(first, "M"), np.datetime64(last, "M") + np.timedelta64(1, "M")
    )
    n = len(time)
    values = (
        np.ones((n, 2, 2), dtype="float32") * time.astype(int)[:, None, None] % 12 + 1
    )
    return xr.Dataset(
        {"precip": (("time", "lat", "lon"), values)},
        coords={
            "time": time.astype("datetime64[ns]"),
            "lat": [3.1, 3.4],
            "lon": [33.1, 33.4],
        },
    )


def test_totals_sum_the_months_of_each_target():
    store = _store("2001-01", "2002-12")  # month m holds the value m
    out = season_totals(store, SEASON)
    assert out["year"].values.tolist() == [2001, 2002]
    assert set(out.data_vars) == {"season", "FM", "AM"}
    np.testing.assert_allclose(out["season"].values, 2 + 3 + 4 + 5)
    np.testing.assert_allclose(out["FM"].values, 2 + 3)
    np.testing.assert_allclose(out["AM"].values, 4 + 5)


def test_a_missing_month_makes_that_cell_missing():
    store = _store("2001-01", "2001-12")
    store["precip"][3, 0, 0] = np.nan  # April 2001, one cell
    out = season_totals(store, SEASON)
    assert np.isnan(out["season"].values[0, 0, 0])
    assert np.isnan(out["AM"].values[0, 0, 0])
    assert out["FM"].values[0, 0, 0] == 5  # its months are complete
    assert out["season"].values[0, 1, 1] == 14


def test_a_year_without_all_its_months_is_left_out():
    store = _store("2001-01", "2002-03")  # FM 2002 complete, AM 2002 not
    out = season_totals(store, SEASON)
    assert out["year"].values.tolist() == [2001]  # targets share the whole-season years
    fm = total(store["precip"], (2, 3))
    assert fm["year"].values.tolist() == [2001, 2002]


def test_requested_years_must_all_be_in_the_record():
    store = _store("2001-01", "2002-12")
    with pytest.raises(ValueError, match="2003"):
        season_totals(store, SEASON, (2001, 2003))


def test_a_season_crossing_the_year_is_refused():
    crossing = config.Season(
        **{**SEASON.__dict__, "months": (10, 11, 12, 1), "sub_seasons": {}}
    )
    with pytest.raises(NotImplementedError, match="not decided"):
        season_totals(_store("2001-01", "2002-12"), crossing)


def test_totals_on_the_committed_sample():
    ds = xr.open_zarr(SAMPLE_PATH, consolidated=False)
    out = season_totals(ds, SEASON)
    assert out["year"].values.tolist() == list(range(1993, 2005))
    whole = out["season"].values
    parts = out["FM"].values + out["AM"].values
    np.testing.assert_allclose(
        whole, parts, rtol=1e-5
    )  # sub-seasons tile the season here
    assert np.nanmin(whole) >= 0
