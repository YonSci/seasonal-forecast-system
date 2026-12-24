"""The committed sample dataset, and the function that builds it."""

import datetime as dt

import dask.array
import numpy as np
import polars as pl
import pytest
import xarray as xr

from seasonal import config
from seasonal.data.sample import (
    INDEX_SAMPLE_PATH,
    SAMPLE_PATH,
    build_index_sample,
    build_sample,
)


def test_committed_sample_opens_lazily_with_expected_shape():
    ds = xr.open_zarr(SAMPLE_PATH, consolidated=False)
    p = ds["precip"]
    assert isinstance(p.data, dask.array.Array)
    assert dict(ds.sizes) == {"time": 144, "lat": 12, "lon": 15}
    months = ds["time"].values.astype("datetime64[M]")
    assert str(months[0]) == "1993-01" and str(months[-1]) == "2004-12"
    assert (np.diff(months).astype(int) == 1).all()
    np.testing.assert_allclose(ds["lat"].values, np.arange(3.5, 15, 1.0))
    np.testing.assert_allclose(ds["lon"].values, np.arange(33.5, 48, 1.0))
    values = p.values
    assert np.nanmin(values) >= 0
    assert (
        0 < np.isnan(values[0]).sum() < values[0].size
    )  # sea cells missing, land present
    assert p.attrs["units"] == "mm"
    assert ds.attrs["block_factor"] == 4


def test_build_sample_block_means_and_years():
    time = np.array(["1993-01", "1993-02", "1994-01"], dtype="datetime64[M]").astype(
        "datetime64[ns]"
    )
    lat, lon = np.array([3.125, 3.375]), np.array([33.125, 33.375])
    values = np.arange(12, dtype="float32").reshape(3, 2, 2)
    values[0, 0, :] = np.nan  # 2 of 4 valid: kept with min_valid_fraction 0.5
    values[1, :, :] = np.nan
    values[1, 1, 1] = 7.0  # 1 of 4 valid: missing
    store = xr.Dataset(
        {"precip": (("time", "lat", "lon"), values, {"units": "mm"})},
        coords={"time": time, "lat": lat, "lon": lon},
        attrs={"title": "test", "domain": "test"},
    )
    sample = build_sample(store, (1993, 1993), 2, 0.5)
    assert sample.sizes["time"] == 2  # 1994 left out
    assert sample["lat"].values.tolist() == [3.25] and sample[
        "lon"
    ].values.tolist() == [33.25]
    np.testing.assert_allclose(sample["precip"].values[0, 0, 0], np.mean([2.0, 3.0]))
    assert np.isnan(sample["precip"].values[1, 0, 0])


def test_committed_mask_sample_matches_the_chirps_sample_grid():
    from seasonal.data.sample import MASK_SAMPLE_PATH

    masks = xr.open_zarr(MASK_SAMPLE_PATH, consolidated=False).load()
    chirps = xr.open_zarr(SAMPLE_PATH, consolidated=False)
    np.testing.assert_allclose(masks["lat"].values, chirps["lat"].values)
    np.testing.assert_allclose(masks["lon"].values, chirps["lon"].values)
    f = masks["country_fraction"].values
    assert f.min() >= 0 and f.max() <= 1
    assert (masks["inside_country"].values == (f >= 0.5)).all()
    assert int(masks["inside_country"].sum()) == 93
    assert "ODbL" in masks.attrs["licence"]


def test_committed_index_sample_covers_the_sample_seasons():
    table = pl.read_parquet(INDEX_SAMPLE_PATH)
    names = list(config.predictor_settings()["predictors"])
    assert table.columns == ["month", *names]
    months = table["month"].to_list()
    assert months[0] == dt.date(1992, 12, 1) and months[-1] == dt.date(2004, 12, 1)
    assert len(months) == 145  # contiguous: December 1992 and 12 whole years
    assert table.null_count().sum_horizontal().item() == 0
    jet = table["jet_latitude"]
    assert 15 <= jet.min() and jet.max() <= 45
    dec = table.filter(pl.col("month") == dt.date(1997, 12, 1))
    assert dec["nino34"].item() > 28  # the 1997 El Nino


def test_build_index_sample_keeps_december_before_and_refuses_gaps():
    months = pl.date_range(dt.date(1992, 1, 1), dt.date(1995, 12, 1), "1mo", eager=True)
    table = pl.DataFrame({"month": months, "x": range(len(months))})
    sample = build_index_sample(table, (1993, 1994))
    assert sample["month"][0] == dt.date(1992, 12, 1)
    assert sample["month"][-1] == dt.date(1994, 12, 1)
    assert sample.height == 25
    with pytest.raises(ValueError, match="24 of 25"):
        build_index_sample(
            table.filter(pl.col("month") != dt.date(1993, 6, 1)), (1993, 1994)
        )
