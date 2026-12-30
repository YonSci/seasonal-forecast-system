"""C3S download plan and reading (phase 7). No test touches the Climate Data Store."""

import numpy as np
import pytest
import xarray as xr

from seasonal import config
from seasonal.data import c3s
from seasonal.data import download as dl

SEASON = config.Season(
    key="test",
    name="Test",
    months=(2, 3, 4, 5),
    sub_seasons={"FM": (2, 3), "AM": (4, 5)},
    start_months=(1, 2, 3, 4, 5),
    record_start_year=1993,
    hindcast_period=(1993, 2016),
    tercile_reference_period=(1994, 2002),
    c3s_variables=("rainfall",),
)


def test_leads_cover_the_season_months_still_to_come():
    assert dl.c3s_leads([2, 3, 4, 5], 1) == [2, 3, 4, 5]
    assert dl.c3s_leads([2, 3, 4, 5], 2) == [1, 2, 3, 4]
    assert dl.c3s_leads([2, 3, 4, 5], 5) == [1]
    assert dl.c3s_leads([10, 11, 12], 9) == [2, 3, 4]
    assert dl.c3s_leads([12, 1, 2], 1) == [1, 2]  # a season across the new year
    with pytest.raises(ValueError):
        dl.c3s_leads([6, 7, 8, 9], 1)  # September is lead 9: beyond C3S


def test_area_crossing_the_date_line_runs_east_past_180():
    assert dl.c3s_area({"south": -30, "north": 45, "west": 0, "east": -80}) == [
        45,
        0,
        -30,
        280,
    ]
    assert dl.c3s_area({"south": 3, "north": 15, "west": 33, "east": 48}, 2.0) == [
        17,
        31,
        1,
        50,
    ]


CATALOGUE = [
    {
        "originating_centre": ["ecmwf"],
        "system": ["51"],
        "variable": ["total_precipitation", "sea_surface_temperature"],
        "product_type": ["monthly_mean"],
        "month": ["01", "02", "03", "04", "05"],
        "year": [str(y) for y in range(1993, 2027)],
    },
    {
        "originating_centre": ["ukmo"],
        "system": ["604"],
        "variable": ["total_precipitation"],
        "product_type": ["monthly_mean"],
        "month": ["01"],
        "year": [str(y) for y in range(1994, 2017)] + ["2026"],
    },
]


def _settings() -> config.C3sSettings:
    return config.C3sSettings(
        dataset="seasonal-monthly-single-levels",
        rainfall_margin=2.0,
        sst_area={"south": -30, "north": 45, "west": 0, "east": -80},
        sst_systems=("ecmwf",),
        systems={
            "ecmwf": config.C3sSystem("ecmwf", "ecmwf", {m: "51" for m in range(1, 6)}),
            "ukmo": config.C3sSystem("ukmo", "ukmo", {1: "604"}),
        },
        pool_half_width=2,
    )


def test_plan_splits_hindcast_and_real_time_and_notes_what_is_missing(tmp_path):
    domain = config.domain("ethiopia")
    jobs, notes = dl.c3s_plan(domain, SEASON, CATALOGUE, tmp_path, _settings())
    ecmwf = [j for j in jobs if j.key == "ecmwf"]
    assert len(ecmwf) == 5 * 2 * 2  # starts x (rainfall, sst) x (hindcast, real time)
    ukmo = [j for j in jobs if j.key == "ukmo"]
    assert [j.years for j in ukmo] == [list(range(1994, 2017)), [2026]]
    assert sorted(notes) == sorted(
        [
            "ukmo: no system for start month 2 in models.yaml",
            "ukmo: no system for start month 3 in models.yaml",
            "ukmo: no system for start month 4 in models.yaml",
            "ukmo: no system for start month 5 in models.yaml",
            "ukmo system 604 rainfall start 01: hindcast lacks [1993]",
        ]
    )
    req = ukmo[0].request()
    assert req["month"] == ["01"] and req["leadtime_month"] == ["2", "3", "4", "5"]
    assert req["originating_centre"] == "ukmo" and req["system"] == "604"
    assert all(dl.raw_dir(tmp_path) in j.dest.parents for j in jobs)  # only under raw/


def _cfgrib_like(start_month: int, years, members=3, leads=(1, 2)) -> xr.Dataset:
    times = np.array(
        [f"{y}-{start_month:02d}-01" for y in years], dtype="datetime64[ns]"
    )
    shape = (members, len(leads), len(years), 3, 4)
    rate = np.full(shape, 1e-8)  # m s-1
    return xr.Dataset(
        {
            "tprate": (
                ("number", "forecastMonth", "time", "latitude", "longitude"),
                rate,
            )
        },
        coords={
            "number": np.arange(members),
            "forecastMonth": np.array(leads),
            "time": times,
            "latitude": [12.0, 11.0, 10.0],  # descending, as GRIB gives it
            "longitude": [36.0, 37.0, 38.0, 39.0],
            "surface": 0.0,
        },
    )


def test_rate_becomes_the_months_total_in_mm():
    da = c3s.standardise(_cfgrib_like(2, [2000, 2001]), "rainfall", 2)
    assert da.dims == ("year", "member", "lead", "lat", "lon")
    assert list(da["lat"].values) == [10.0, 11.0, 12.0]
    mm = c3s.to_rainfall_mm(da, 2)
    # 1e-8 m/s over February: 29 days in 2000, 28 in 2001; March is lead 2, 31 days
    np.testing.assert_allclose(
        mm.sel(year=2000, lead=1).values, 1e-8 * 29 * 86400 * 1000
    )
    np.testing.assert_allclose(
        mm.sel(year=2001, lead=1).values, 1e-8 * 28 * 86400 * 1000
    )
    np.testing.assert_allclose(
        mm.sel(year=2001, lead=2).values, 1e-8 * 31 * 86400 * 1000
    )
    assert list(c3s.valid_months(12, np.array([1, 2, 3]))) == [12, 1, 2]


def test_a_start_date_of_another_month_is_refused():
    with pytest.raises(ValueError, match="not month 3"):
        c3s.standardise(_cfgrib_like(2, [2000]), "rainfall", 3)


def test_hindcast_and_real_time_are_joined_with_members_padded():
    hind = c3s.standardise(_cfgrib_like(1, [1993, 1994], members=2), "rainfall", 1)
    real = c3s.standardise(_cfgrib_like(1, [2026], members=4), "rainfall", 1)
    both = c3s.combine([real, hind])
    assert list(both["year"].values) == [1993, 1994, 2026]
    assert both.sizes["member"] == 4
    assert np.isnan(both.sel(year=1993, member=3)).all()
    with pytest.raises(ValueError, match="more than one file"):
        c3s.combine([hind, hind])
