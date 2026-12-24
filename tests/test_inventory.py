"""Inventory of CHIRPS and C3S folders, on small made-up files.

The files are written into pytest's temporary folder; no real data folder is read.
"""

from pathlib import Path

import numpy as np
import pytest
import xarray as xr

from seasonal import config
from seasonal.data import inventory

SEASON = config.Season(
    key="test",
    name="Test season",
    months=(2, 3, 4, 5),
    sub_seasons={"FM": (2, 3), "AM": (4, 5)},
    start_months=(1, 2),
    record_start_year=1993,
    hindcast_period=(1993, 1994),
    tercile_reference_period=(1993, 1994),
    c3s_variables=("rainfall", "sst"),
)

LAT = np.arange(3.125, 4.0, 0.25)
LON = np.arange(33.125, 34.0, 0.25)


def _field(n: int) -> np.ndarray:
    return np.ones((n, LAT.size, LON.size), dtype="float32")


def _monthly_chirps(path: Path, months: list[str]) -> None:
    time = np.array([np.datetime64(f"{m}-01") for m in months], dtype="datetime64[ns]")
    ds = xr.Dataset(
        {"monthly_total": (("time", "lat", "lon"), _field(time.size))},
        coords={"time": time, "lat": LAT, "lon": LON},
        attrs={"title": "CHIRPS v3.0 monthly"},
    )
    ds.to_netcdf(path, engine="h5netcdf")


def _daily_chirps(path: Path, start: str, end: str, drop: str) -> None:
    days = np.arange(np.datetime64(start), np.datetime64(end) + np.timedelta64(1, "D"))
    days = days[days != np.datetime64(drop)].astype("datetime64[ns]")
    ds = xr.Dataset(
        {"precip": (("time", "lat", "lon"), _field(days.size))},
        coords={"time": days, "lat": LAT, "lon": LON},
        attrs={"title": "CHIRPS Version 2.0"},
    )
    ds.to_netcdf(path, engine="h5netcdf")


def _geotiff_series(folder: Path, months: list[str]) -> None:
    import rasterio
    from rasterio.transform import from_origin

    folder.mkdir(parents=True)
    for m in months:
        with rasterio.open(
            folder / f"chirps-v3.0.{m.replace('-', '.')}.tif",
            "w",
            driver="GTiff",
            width=5,
            height=5,
            count=1,
            dtype="float32",
            crs="EPSG:4326",
            transform=from_origin(33.0, 4.0, 0.05, 0.05),
        ) as dst:
            dst.write(np.ones((1, 5, 5), dtype="float32"))


def _forecast(path: Path, init: str, members: int, days: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lead = np.arange(1, days + 1).astype("timedelta64[D]").astype("timedelta64[ns]")
    ds = xr.Dataset(
        {
            "tp": (
                (
                    "number",
                    "forecast_reference_time",
                    "forecast_period",
                    "latitude",
                    "longitude",
                ),
                np.zeros((members, 1, days, 2, 2), dtype="float32"),
                {"units": "m"},
            )
        },
        coords={
            "number": np.arange(members),
            "forecast_reference_time": np.array(
                [np.datetime64(init)], dtype="datetime64[ns]"
            ),
            "forecast_period": lead,
            "latitude": [4.5, 3.5],
            "longitude": [33.5, 34.5],
        },
        attrs={"GRIB_centre": "ecmf"},
    )
    ds.to_netcdf(path, engine="h5netcdf")


def _sst(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ds = xr.Dataset(
        {
            "sst": (
                ("lead_month", "lat", "lon"),
                np.full((6, 2, 2), 300.0, dtype="float32"),
            )
        },
        coords={"lead_month": np.arange(1, 7), "lat": [0.5, -0.5], "lon": [40.5, 41.5]},
    )
    ds.to_netcdf(path, engine="h5netcdf")


@pytest.fixture
def folders(tmp_path):
    chirps = tmp_path / "chirps"
    (chirps / "et").mkdir(parents=True)
    months = [f"{y}-{m:02d}" for y in (1993, 1994) for m in range(1, 13)]
    _monthly_chirps(chirps / "et" / "monthly.nc", [m for m in months if m != "1993-06"])
    _daily_chirps(
        chirps / "et" / "daily.nc", "1993-01-01", "1993-03-31", drop="1993-02-10"
    )
    _geotiff_series(chirps / "africa", ["1993-01", "1993-02", "1993-04"])
    (chirps / "africa" / "notes.json").write_text("{}", encoding="utf-8")

    c3s = tmp_path / "c3s"
    rain = c3s / "ecmwf"
    for year, n in ((1993, 3), (1994, 3), (2017, 5)):
        _forecast(
            rain / "et_jan_init" / f"ecmwf_{year}01_d01.nc", f"{year}-01-01", n, 152
        )
    _forecast(rain / "et_feb_init" / "ecmwf_199302_d01.nc", "1993-02-01", 3, 121)
    (rain / "et_jan_init" / "PROVENANCE.md").write_text(
        "Dataset: originating centre ecmwf, **system 51**.\n"
    )
    for year in (1993, 1994):
        _sst(c3s / "ecmwf_sst" / "init01" / f"sst_{year}.nc")
    return chirps, c3s


def _scan(chirps, c3s):
    errors = []
    products, chirps_other = inventory.scan_chirps([chirps], errors)
    forecasts, c3s_other = inventory.scan_c3s([c3s], errors)
    return products, chirps_other, forecasts, c3s_other, errors


def test_chirps_missing_months(folders):
    products, other, _, _, errors = _scan(*folders)
    assert errors == []
    by_name = {p.label.split("/")[-1]: p for p in products}

    monthly = by_name["monthly.nc"]
    assert monthly.version == "3.0"
    assert monthly.frequency == "monthly"
    assert monthly.resolution == (0.25, 0.25)
    assert monthly.extent == (33.0, 34.0, 3.0, 4.0)
    assert monthly.aligned
    assert [inventory._month_label(m) for m in monthly.missing(1993)] == ["1993-06"]

    daily = by_name["daily.nc"]
    assert daily.frequency == "daily"
    assert [inventory._month_label(m) for m in daily.missing(1993)] == ["1993-02"]
    assert [inventory._month_label(m) for m in daily.partial] == ["1993-02"]

    tiffs = by_name["chirps-v#.#.####.##.tif"]
    assert tiffs.files == 3
    assert tiffs.version == "3.0"
    assert tiffs.resolution == (0.05, 0.05)
    assert tiffs.aligned
    assert [inventory._month_label(m) for m in tiffs.missing(1993)] == ["1993-03"]
    assert other == {".json": 1}


def test_c3s_systems_members_and_leads(folders):
    _, _, forecasts, other, errors = _scan(*folders)
    assert errors == []
    assert other == {".md": 1}
    jan = [f for f in forecasts if f.variable == "rainfall" and f.month == 1]
    assert sorted((f.year, f.members) for f in jan) == [(1993, 3), (1994, 3), (2017, 5)]
    assert {f.leads for f in jan} == {
        (1, 2, 3, 4, 5)
    }  # 1 Jan + 152 days reaches the end of May
    assert {f.version for f in jan} == {"51 (PROVENANCE.md)"}
    assert {f.system for f in jan} == {"ECMWF"}
    feb = [f for f in forecasts if f.variable == "rainfall" and f.month == 2]
    assert {f.leads for f in feb} == {
        (1, 2, 3, 4)
    }  # 1 Feb + 121 days reaches the end of May

    sst = [f for f in forecasts if f.variable == "sst"]
    assert sorted(f.year for f in sst) == [1993, 1994]
    assert {f.month for f in sst} == {1}
    assert {f.start_source for f in sst} == {"file name and folder name"}
    assert {f.system for f in sst} == {"ECMWF (folder name)"}
    assert {f.members for f in sst} == {None}
    assert {f.leads for f in sst} == {(1, 2, 3, 4, 5, 6)}


def test_missing_items(folders):
    products, _, forecasts, _, _ = _scan(*folders)
    items = inventory.missing_items(products, forecasts, SEASON)
    text = "\n".join(items)
    assert "CHIRPS: no product is complete from 1993-01." in items
    assert "monthly.nc: 1 months missing since 1993-01: 1993-06." in text
    assert "C3S ECMWF rainfall, start Feb: hindcast years missing: 1994." in items
    assert "C3S ECMWF sst: start month Feb missing." in items
    assert (
        "C3S ECMWF sst: no ensemble members in the files for start Jan; all members are required."
        in items
    )
    assert any(
        i.startswith("C3S ECMWF rainfall: system version not recorded for start Feb")
        for i in items
    )
    assert not any("rainfall: start month Jan missing" in i for i in items)
    assert not any("lead months reach" in i for i in items)


def test_run_leaves_data_folders_unchanged(folders, tmp_path):
    chirps, c3s = folders
    before = inventory.snapshot([chirps, c3s])
    output = tmp_path / "docs" / "data_inventory.md"
    text = inventory.run([chirps], [c3s], {"test": SEASON}, output)
    assert inventory.compare_snapshots(before, inventory.snapshot([chirps, c3s])) == []
    assert not list(chirps.rglob("*.aux.xml")) and not list(c3s.rglob("*.idx"))
    assert output.read_text(encoding="utf-8") == text
    assert "## Missing against the requirement" in text
    assert f"all {len(before)} files" in text


def test_report_inside_data_folder_is_refused(folders):
    chirps, c3s = folders
    with pytest.raises(config.ConfigError, match="read-only data folder"):
        inventory.run([chirps], [c3s], {"test": SEASON}, c3s / "report.md")


def test_compare_snapshots_reports_changes(tmp_path):
    f = tmp_path / "a.nc"
    f.write_bytes(b"1")
    before = inventory.snapshot([tmp_path])
    f.write_bytes(b"22")
    (tmp_path / "b.idx").write_bytes(b"")
    changes = inventory.compare_snapshots(before, inventory.snapshot([tmp_path]))
    assert any(c.startswith("changed:") and c.endswith("a.nc") for c in changes)
    assert any(c.startswith("added:") and c.endswith("b.idx") for c in changes)
