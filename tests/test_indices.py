"""Predictor index construction on synthetic fields."""

import numpy as np
import polars as pl
import pytest
import xarray as xr

from seasonal import config
from seasonal.predictors.indices import (
    box_mean,
    compute,
    max_latitude,
    monthly_indices,
    select_box,
)

MONTHS = np.arange(np.datetime64("2000-12", "M"), np.datetime64("2001-03", "M")).astype(
    "datetime64[ns]"
)


def _global(step: float, values=None) -> xr.DataArray:
    lat = np.arange(-88.0, 88.0 + step / 2, step)
    lon = np.arange(-180.0, 180.0, step)
    if values is None:
        values = np.zeros((len(MONTHS), len(lat), len(lon)), dtype="float32")
    return xr.DataArray(
        values,
        coords={"time": MONTHS, "lat": lat, "lon": lon},
        dims=("time", "lat", "lon"),
    )


def test_box_crossing_the_date_line():
    f = _global(2.0)
    box = select_box(f, {"south": -5, "north": 5, "west": 160, "east": -150})  # Nino 4
    assert box.sizes["lat"] == 5
    lons = box["lon"].values
    assert len(lons) == 26 and lons.min() == -180 and lons.max() == 178
    assert not ((lons > -150) & (lons < 160)).any()


def test_edges_are_included_and_an_empty_box_is_an_error():
    f = _global(2.0)
    box = select_box(f, {"south": 0, "north": 10, "west": 130, "east": 150})
    assert box["lat"].values.tolist() == [0, 2, 4, 6, 8, 10]
    assert box["lon"].values[[0, -1]].tolist() == [130, 150]
    with pytest.raises(ValueError, match="No grid cell"):
        select_box(f, {"south": 0.5, "north": 1.5, "west": 130, "east": 150})


def test_box_mean_is_weighted_by_cosine_of_latitude():
    f = _global(2.0)
    f = f + f["lat"]  # the value is the latitude
    box = {"south": 0, "north": 60, "west": 0, "east": 10}
    lat = np.arange(0, 61, 2.0)
    expected = (lat * np.cos(np.deg2rad(lat))).sum() / np.cos(np.deg2rad(lat)).sum()
    np.testing.assert_allclose(box_mean(f, box).values, expected, rtol=1e-6)
    assert expected < 30  # an unweighted mean would be exactly 30


def test_sst_uses_sea_cells_only_and_refuses_cells_that_come_and_go():
    f = _global(2.0) + 20.0
    f = f.where(~((f["lat"] == 0) & (f["lon"] == 0)))  # one land cell, always missing
    f.loc[{"lat": 2, "lon": 0}] = 30.0  # would change the mean if land were counted
    box = {"south": 0, "north": 2, "west": 0, "east": 2}
    out = box_mean(f, box, sea_only=True)
    weights = np.cos(np.deg2rad([0, 2, 2]))
    np.testing.assert_allclose(
        out.values,
        (20 * weights[0] + 30 * weights[1] + 20 * weights[2]) / weights.sum(),
        rtol=1e-6,
    )
    assert out.attrs["cells"] == 3
    f[0, 45, 90] = np.nan  # lat 2, lon 0 missing in one month only
    with pytest.raises(ValueError, match="some months only"):
        box_mean(f, box, sea_only=True)


def test_era5_box_with_missing_values_is_refused():
    f = _global(2.0)
    f[1, 44, 90] = np.nan
    with pytest.raises(ValueError, match="Missing values"):
        box_mean(f, {"south": -2, "north": 2, "west": -2, "east": 2})


def test_jet_latitude_is_the_maximum_of_the_band_mean():
    f = _global(0.25)
    peak = np.array([30.0, 22.5, 40.0])  # one month each
    lat = f["lat"].values
    profile = np.exp(-(((lat[None, :] - peak[:, None]) / 3.0) ** 2))
    f = f + profile[:, :, None]
    # A stronger maximum outside the band must not count.
    f = f.where(~((f["lon"] > 60) & (f["lon"] < 70) & (f["lat"] == 44.0)), 50.0)
    out = max_latitude(f, {"west": 20, "east": 60}, {"south": 15, "north": 45})
    np.testing.assert_allclose(out.values, peak)


def test_every_configured_definition_computes():
    defs = config.predictor_settings()["predictors"]
    rng = np.random.default_rng(1)
    sst = _global(2.0, rng.normal(25, 1, (len(MONTHS), 89, 180)).astype("float32"))
    lat = np.arange(-30, 50.01, 0.25)
    lon = np.arange(-20, 110.01, 0.25)
    u = xr.DataArray(
        rng.normal(0, 5, (len(MONTHS), 2, len(lat), len(lon))).astype("float32"),
        coords={"time": MONTHS, "level": [200, 850], "lat": lat, "lon": lon},
        dims=("time", "level", "lat", "lon"),
    )
    msl = u.isel(level=0, drop=True) + 101000.0
    table = monthly_indices(defs, {"ersst": sst, "era5_u": u, "era5_msl": msl})
    assert table.columns == ["month", *defs]
    assert table["month"].dtype == pl.Date
    assert table.height == len(MONTHS)
    assert table.null_count().row(0) == (0,) * table.width
    wpg = compute(defs["wpg"], sst)
    first = box_mean(sst, defs["wpg"]["first"], True)
    second = box_mean(sst, defs["wpg"]["second"], True)
    np.testing.assert_allclose(wpg.values, (first - second).values)
