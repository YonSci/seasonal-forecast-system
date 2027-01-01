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
        realtime_draws=100,
        realtime_seed=1,
    )


def test_plan_merges_years_and_start_months_and_notes_what_is_missing(tmp_path):
    domain = config.domain("ethiopia")
    jobs, notes = dl.c3s_plan(domain, SEASON, CATALOGUE, tmp_path, _settings())
    rain = [j for j in jobs if j.key == "ecmwf" and j.variable == "rainfall"]
    assert len(rain) == 1  # one version, the same years at every start month
    assert rain[0].start_months == [1, 2, 3, 4, 5]
    assert rain[0].years == list(range(1993, 2027))  # hindcast and real time
    assert rain[0].leads == [1, 2, 3, 4, 5]  # what any start month needs
    sst = [j for j in jobs if j.variable == "sst"]
    assert [j.start_months for j in sst] == [[1], [2], [3], [4], [5]]
    assert [j.leads for j in sst] == [
        [2, 3, 4, 5],
        [1, 2, 3, 4],
        [1, 2, 3],
        [1, 2],
        [1],
    ]
    ukmo = [j for j in jobs if j.key == "ukmo"]
    assert [j.years for j in ukmo] == [list(range(1994, 2017)) + [2026]]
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
    assert rain[0].request()["month"] == ["01", "02", "03", "04", "05"]
    assert rain[0].dest.name == "ecmwf_s51_rainfall_start01+02+03+04+05_1993-2026.grib"
    assert all(dl.raw_dir(tmp_path) in j.dest.parents for j in jobs)  # only under raw/


def test_start_months_offering_different_years_get_their_own_request(tmp_path):
    catalogue = [
        {**CATALOGUE[0], "month": ["01", "02", "03"]},
        {
            **CATALOGUE[0],
            "month": ["04", "05"],
            "year": [str(y) for y in range(1993, 2026)],
        },
    ]
    jobs, _ = dl.c3s_plan(
        config.domain("ethiopia"), SEASON, catalogue, tmp_path, _settings()
    )
    rain = [j for j in jobs if j.key == "ecmwf" and j.variable == "rainfall"]
    assert [(j.start_months, j.years[-1], j.leads) for j in rain] == [
        ([1, 2, 3], 2026, [1, 2, 3, 4, 5]),
        ([4, 5], 2025, [1, 2]),
    ]


def test_grib_count_check_needs_every_year_start_and_lead():
    counts = {(y, m, v): 25 for y in (2000, 2001) for m in (1, 2) for v in (1, 2)}
    counts.update({(2026, m, v): 51 for m in (1, 2) for v in (1, 2)})
    found = dl.c3s_count_check("f", counts, [2000, 2001, 2026], [1, 2], [1, 2])
    assert found["members_by_year"]["02"] == {"2000": 25, "2001": 25, "2026": 51}
    del counts[(2001, 2, 2)]
    with pytest.raises(OSError, match=r"missing \[\(2001, 2, 2\)\]"):
        dl.c3s_count_check("f", counts, [2000, 2001, 2026], [1, 2], [1, 2])
    counts[(2001, 2, 2)] = 24
    with pytest.raises(OSError, match="2001-02"):
        dl.c3s_count_check("f", counts, [2000, 2001, 2026], [1, 2], [1, 2])


def _cfgrib_like(start_month, years, members=3, leads=(1, 2)) -> xr.Dataset:
    starts = start_month if isinstance(start_month, list | tuple) else [start_month]
    times = np.array(
        [f"{y}-{m:02d}-01" for y in years for m in starts], dtype="datetime64[ns]"
    )
    shape = (members, len(leads), len(times), 3, 4)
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


def test_a_file_without_the_start_month_is_refused():
    with pytest.raises(ValueError, match="no start dates in month 3"):
        c3s.standardise(_cfgrib_like(2, [2000]), "rainfall", 3)


def test_a_merged_file_is_split_into_its_start_months_and_leads():
    ds = _cfgrib_like([1, 2, 3], [1993, 1994, 2026], members=4, leads=(1, 2, 3, 4, 5))
    # each start month's rate is its month number, so a mix-up shows
    month = ds["time"].dt.month
    ds["tprate"] = ds["tprate"] * month
    # the hindcast years have two members, the real-time year four
    ds["tprate"] = ds["tprate"].where((ds["number"] < 2) | (ds["time"].dt.year == 2026))
    feb = c3s.standardise(ds, "rainfall", 2, leads=[1, 2, 3, 4])
    assert list(feb["year"].values) == [1993, 1994, 2026]
    assert list(feb["lead"].values) == [1, 2, 3, 4]
    np.testing.assert_allclose(feb.sel(member=0).values, 2e-8)
    hind = c3s.standardise(
        ds.sel(time=ds["time"].dt.year < 2000), "rainfall", 3, leads=[1]
    )
    assert c3s._drop_empty_members(hind).sizes["member"] == 2
    with pytest.raises(ValueError, match="lacks leads \\[6\\]"):
        c3s.standardise(ds, "rainfall", 1, leads=[5, 6])


def test_files_are_found_through_their_receipts(tmp_path):
    folder = tmp_path / "ecmwf" / "rainfall"
    folder.mkdir(parents=True)
    receipts = {}
    for name, months, system in [
        ("ecmwf_s51_rainfall_start01+02_1993-2026.grib", ["01", "02"], "51"),
        ("ecmwf_s51_rainfall_start03_1993-2026.grib", ["03"], "51"),
        ("ecmwf_s50_rainfall_start02_1993-2016.grib", ["02"], "50"),
    ]:
        (folder / name).write_bytes(b"x")
        receipts[name] = {
            "request": {
                "system": system,
                "month": months,
                "variable": ["total_precipitation"],
            }
        }
    # a receipt whose file is not on disk
    receipts["ecmwf_s51_rainfall_start02_1993-2016.grib"] = {
        "request": {
            "system": "51",
            "month": ["02"],
            "variable": ["total_precipitation"],
        }
    }
    (folder / "receipts.json").write_text(__import__("json").dumps(receipts))
    found = c3s.find_files(folder, "ecmwf", "51", "rainfall", 2)
    assert [p.name for p in found] == ["ecmwf_s51_rainfall_start01+02_1993-2026.grib"]
    assert c3s.find_files(folder, "ecmwf", "51", "sst", 2) == []


def test_hindcast_and_real_time_are_joined_with_members_padded():
    hind = c3s.standardise(_cfgrib_like(1, [1993, 1994], members=2), "rainfall", 1)
    real = c3s.standardise(_cfgrib_like(1, [2026], members=4), "rainfall", 1)
    both = c3s.combine([real, hind])
    assert list(both["year"].values) == [1993, 1994, 2026]
    assert both.sizes["member"] == 4
    assert np.isnan(both.sel(year=1993, member=3)).all()
    with pytest.raises(ValueError, match="more than one file"):
        c3s.combine([hind, hind])


def test_a_lagged_ensemble_is_read_by_its_nominal_start():
    # members started in the month before belong to the nominal start month
    ds = _cfgrib_like(4, [2000, 2001], members=4, leads=(1, 2))
    ds = ds.rename({"time": "indexing_time"})
    ds = ds.assign_coords(
        time=("indexing_time", ds["indexing_time"].values - np.timedelta64(7, "D"))
    )
    apr = c3s.standardise(ds, "rainfall", 4)
    assert list(apr["year"].values) == [2000, 2001]
    assert apr.sizes["member"] == 4
    with pytest.raises(ValueError, match="no start dates in month 3"):
        c3s.standardise(ds, "rainfall", 3)


def test_stored_members_must_be_those_the_download_counted():
    receipts = [
        {"members_by_year": {"04": {"2000": 28, "2001": 28}, "05": {"2000": 28}}},
        {"members_by_year": {"04": {"2026": 60}}},
    ]
    c3s.check_members({2000: 28, 2001: 28, 2026: 60}, receipts, 4)
    with pytest.raises(ValueError, match=r"2000: \(7, 28\)"):
        c3s.check_members({2000: 7, 2001: 28, 2026: 60}, receipts, 4)
    with pytest.raises(ValueError, match="2026"):
        c3s.check_members({2000: 28, 2001: 28}, receipts, 4)
