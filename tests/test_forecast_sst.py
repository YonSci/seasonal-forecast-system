"""Forecast SST indices and the forecast SST model: months, members, boxes and leakage."""

import numpy as np
import pytest
import xarray as xr
import yaml
from test_eof_baseline import FAST

from seasonal import config
from seasonal.models import eof_baseline as eof
from seasonal.predictors import forecast_sst

BOX = {"south": -5, "north": 5, "west": -170, "east": -120}  # Nino 3.4
DEFINITIONS = {
    "east": {"kind": "box_mean", "field": "ersst", "box": BOX},
    "gradient": {
        "kind": "box_difference",
        "field": "ersst",
        "first": BOX,
        "second": {"south": -5, "north": 5, "west": 140, "east": 160},
    },
    "wind": {"kind": "box_mean", "field": "era5_u", "box": BOX},
}


def store(values, years, members=3, start_month=1, leads=(1, 2, 3, 4, 5)):
    """A C3S-like (year, member, lead, lat, lon) SST field on 0-360 longitudes.

    ``values(year, member, lead)`` gives the SST of the sea cells; the cells at
    lat 20 are land (NaN) throughout.
    """
    lat = np.array([-4.0, 0.0, 4.0, 20.0])
    lon = np.array(
        [150.0, 190.0, 200.0, 230.0, 250.0]
    )  # 150 E, 170 W, 160 W, 130 W, 110 W
    data = np.empty((len(years), members, len(leads), lat.size, lon.size))
    for i, y in enumerate(years):
        for m in range(members):
            for k, lead in enumerate(leads):
                data[i, m, k] = values(y, m, lead)
    data[:, :, :, 3, :] = np.nan
    valid = [(start_month + lead - 2) % 12 + 1 for lead in leads]
    return xr.DataArray(
        data,
        dims=("year", "member", "lead", "lat", "lon"),
        coords={
            "year": years,
            "member": np.arange(members),
            "lead": list(leads),
            "valid_month": ("lead", valid),
            "lat": lat,
            "lon": lon,
        },
    )


def test_the_mean_is_over_the_months_to_come_and_the_members_present():
    years = np.array([2000, 2001])
    sst = store(lambda y, m, lead: 300.0 + lead + 10.0 * m, years)
    sst[1, 2] = np.nan  # a member padded as empty in 2001's smaller ensemble
    out = forecast_sst.months_mean(sst, (3, 4, 5))  # leads 3, 4, 5 of a January start
    assert float(out.sel(year=2000).isel(lat=0, lon=0)) == pytest.approx(304.0 + 10.0)
    assert float(out.sel(year=2001).isel(lat=0, lon=0)) == pytest.approx(304.0 + 5.0)
    assert out["lon"].values.tolist() == [-170.0, -160.0, -130.0, -110.0, 150.0]


def test_months_the_forecast_lacks_are_refused():
    sst = store(lambda y, m, lead: 300.0, np.array([2000]), leads=(1, 2))
    with pytest.raises(ValueError, match=r"lacks the months \[3, 4, 5\]"):
        forecast_sst.months_mean(sst, (3, 4, 5))


def test_indices_use_the_boxes_and_sea_cells_of_the_observed_pool():
    years = np.array([2000, 2001, 2002])
    # SST rises with longitude east of the date line and is 280 K at 150 E
    sst = store(lambda y, m, lead: 0.0, years)
    lon_signed = ((sst["lon"] + 180) % 360) - 180
    sst = sst + xr.where(lon_signed < 0, 300.0 + 0.01 * (lon_signed + 180), 280.0)
    sst = sst + xr.DataArray(years - 2000.0, dims="year", coords={"year": years})
    x = forecast_sst.forecast_indices(
        sst, DEFINITIONS, ["east", "gradient"], (2, 3, 4, 5), years
    )
    east = 300.0 + 0.01 * np.array([10.0, 20.0, 50.0]).mean()  # 170 W, 160 W, 130 W
    np.testing.assert_allclose(x[:, 0], east + (years - 2000), atol=1e-9)
    np.testing.assert_allclose(x[:, 1], east - 280.0, atol=1e-9)
    with pytest.raises(ValueError, match="not an SST predictor"):
        forecast_sst.forecast_indices(sst, DEFINITIONS, ["wind"], (2,), years)
    with pytest.raises(ValueError, match=r"lacks the years \[2003\]"):
        forecast_sst.forecast_indices(
            sst, DEFINITIONS, ["east"], (2,), np.array([2002, 2003])
        )


def test_no_information_from_the_held_out_year_reaches_the_forecast_sst_model():
    rng = np.random.default_rng(3)
    years = np.arange(1993, 2003)
    signal = dict(zip(years.tolist(), rng.standard_normal(years.size), strict=True))
    sst = store(lambda y, m, lead: 300.0 + signal[int(y)] + 0.1 * m, years)
    names = ["east", "gradient"]
    x = forecast_sst.forecast_indices(sst, DEFINITIONS, names, (2, 3, 4, 5), years)
    lat = np.repeat(np.arange(4.0, 8.0), 5)
    lon = np.tile(np.arange(35.0, 40.0), 4)
    cells = eof.Cells(lat=lat, lon=lon)
    anomaly = np.outer(x[:, 0] - x[:, 0].mean(), np.where(lon < 37, 1.0, -0.5))
    totals = (12.0 + 2.0 * anomaly + 0.3 * rng.standard_normal(anomaly.shape)) ** 2
    detrend = np.array([True, True])
    held = 7
    base = eof.forecast_held_out(
        years, totals, x, detrend, cells, int(years[held]), FAST
    )

    # the held-out year's forecast SST changes that year's indices only ...
    wild = sst.copy()
    wild.loc[{"year": years[held]}] = 330.0
    x_wild = forecast_sst.forecast_indices(
        wild, DEFINITIONS, names, (2, 3, 4, 5), years
    )
    others = np.arange(years.size) != held
    np.testing.assert_array_equal(x_wild[others], x[others])
    # ... and never reaches the fit, only the forecast
    moved = eof.forecast_held_out(
        years, totals, x_wild, detrend, cells, int(years[held]), FAST
    )
    assert base.k == moved.k
    np.testing.assert_array_equal(base.width, moved.width)
    np.testing.assert_array_equal(base.bounds_mm, moved.bounds_mm)
    assert not np.allclose(base.centre, moved.centre)

    wild_rain = totals.copy()
    wild_rain[held] = 1.0e6  # the held-out year's rainfall
    other = eof.forecast_held_out(
        years, wild_rain, x, detrend, cells, int(years[held]), FAST
    )
    np.testing.assert_array_equal(base.centre, other.centre)
    np.testing.assert_array_equal(base.probabilities, other.probabilities)


def test_the_forecast_sst_set_must_name_sst_predictors(tmp_path):
    content = yaml.safe_load((config.CONFIG_DIR / "predictors.yaml").read_text())
    pool = content["pools"]["belg"]["ethiopia"]
    assert pool["forecast_sst"]["predictors"] == [
        "nino34",
        "wpg",
        "wio",
        "iod",
        "cio",
        "mediterranean",
    ]
    pool["forecast_sst"]["predictors"] = ["nino34", "u850_indian"]
    (tmp_path / "predictors.yaml").write_text(yaml.safe_dump(content))
    with pytest.raises(config.ConfigError, match="not SST predictors"):
        config.predictor_settings(tmp_path)
