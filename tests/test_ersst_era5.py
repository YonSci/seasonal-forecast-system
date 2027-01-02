"""ERSST ingest on made-up NetCDF3 files, and the ERA5 cleanup of cfgrib output."""

import json

import numpy as np
import pytest
import xarray as xr

from seasonal.data import era5, ersst
from seasonal.data.download import sha256


def _write_month(folder, year, month, value):
    lat = np.arange(-88.0, 89.0, 2.0)
    lon = np.arange(0.0, 360.0, 2.0)
    sst = np.full((1, 1, len(lat), len(lon)), value, dtype="float32")
    sst[..., lon >= 180] += 1.0  # western hemisphere one degree warmer
    ds = xr.Dataset(
        {"sst": (("time", "lev", "lat", "lon"), sst)},
        coords={
            "time": ("time", [0.0], {"units": f"days since {year}-{month:02d}-01"}),
            "lev": [0.0],
            "lat": lat,
            "lon": lon,
        },
    )
    path = folder / f"ersst.v5.{year}{month:02d}.nc"
    ds.to_netcdf(path, format="NETCDF3_CLASSIC", engine="netcdf4")
    return path


def _receipts(folder, paths):
    rec = {p.name: {"bytes": p.stat().st_size, "sha256": sha256(p)} for p in paths}
    (folder / "receipts.json").write_text(json.dumps(rec))


def test_ersst_build_signed_longitude_and_months(tmp_path):
    paths = [
        _write_month(tmp_path, 2000, 12, 10.0),
        _write_month(tmp_path, 2001, 1, 20.0),
    ]
    _receipts(tmp_path, paths)
    ds = ersst.build(tmp_path)
    assert ds["time"].values.astype("datetime64[M]").astype(str).tolist() == [
        "2000-12",
        "2001-01",
    ]
    lon = ds["lon"].values
    assert lon[0] == -180 and lon[-1] == 178 and (np.diff(lon) > 0).all()
    assert float(ds["sst"].sel(time="2001-01", lat=0, lon=-10).squeeze()) == 21.0
    assert float(ds["sst"].sel(time="2001-01", lat=0, lon=10).squeeze()) == 20.0
    assert "lev" not in ds.dims


def test_ersst_refuses_a_gap_or_a_changed_file(tmp_path):
    paths = [
        _write_month(tmp_path, 2000, 12, 10.0),
        _write_month(tmp_path, 2001, 2, 20.0),
    ]
    _receipts(tmp_path, paths)
    with pytest.raises(ValueError, match="2001-01"):
        ersst.build(tmp_path)
    paths.append(_write_month(tmp_path, 2001, 1, 15.0))
    _receipts(tmp_path, paths)
    paths[0].write_bytes(paths[0].read_bytes() + b"\0")
    with pytest.raises(ValueError, match="receipt"):
        ersst.build(tmp_path)


def test_era5_standardise_like_cfgrib_output():
    time = np.array(["2001-01-01", "2001-02-01"], dtype="datetime64[ns]")
    lat = np.array([50.0, 49.75])  # cfgrib gives latitude north to south
    lon = np.array([340.0, 0.0, 109.75])
    u = np.arange(2 * 2 * 2 * 3, dtype="float64").reshape(2, 2, 2, 3)
    ds = xr.Dataset(
        {"u": (("time", "isobaricInhPa", "latitude", "longitude"), u)},
        coords={
            "time": time,
            "isobaricInhPa": [850.0, 200.0],
            "latitude": lat,
            "longitude": lon,
            "step": np.timedelta64(0, "ns"),
            "number": 0,
            "valid_time": ("time", time),
        },
    )
    out = era5.standardise(ds, "u")
    assert out.dims == ("time", "level", "lat", "lon")
    assert out["lat"].values.tolist() == [49.75, 50.0]
    assert out["lon"].values.tolist() == [-20.0, 0.0, 109.75]
    assert out["level"].values.tolist() == [200.0, 850.0]
    assert set(out.coords) == {"time", "level", "lat", "lon"}
    assert out.dtype == np.float32
    # u at 850 hPa, first month, latitude 50, longitude 340 (-20) is u[0, 0, 0, 0].
    assert float(out.sel(level=850, lat=50, lon=-20).isel(time=0)) == u[0, 0, 0, 0]


def test_era5_single_month_file_and_gap_check():
    ds = xr.Dataset(
        {"msl": (("latitude", "longitude"), np.ones((2, 2)))},
        coords={
            "time": np.datetime64("1980-12-01", "ns"),
            "latitude": [1.0, 0.0],
            "longitude": [0.0, 1.0],
            "surface": 0.0,
        },
    )
    out = era5.standardise(ds, "msl")
    assert out.dims == ("time", "lat", "lon") and out.sizes["time"] == 1
    era5.check_months(np.array(["1980-12", "1981-01"], dtype="datetime64[M]"))
    with pytest.raises(ValueError, match="1981-01"):
        era5.check_months(np.array(["1980-12", "1981-02"], dtype="datetime64[M]"))


def test_ersst_append_gives_the_store_a_rebuild_would(tmp_path):
    folder = tmp_path / "raw" / "ersst_v5"
    folder.mkdir(parents=True)
    paths = [
        _write_month(folder, 2000, 11, 5.0),
        _write_month(folder, 2000, 12, 10.0),
    ]
    _receipts(folder, paths)
    ersst.ingest(tmp_path)
    # a month after the last one, and one the store already holds (kept as it is)
    paths.append(_write_month(folder, 2001, 1, 20.0))
    _receipts(folder, paths)
    assert ersst.append(paths[1:], tmp_path) == ["2001-01"]
    assert ersst.append(paths[2:], tmp_path) == []  # a retry adds nothing twice
    got = ersst.open_ersst(tmp_path)
    want = ersst.build(folder)
    assert got["time"].values.tolist() == want["time"].values.tolist()
    np.testing.assert_array_equal(got["sst"].values, want["sst"].values)
    assert got.attrs["last_month"] == "2001-01"
    assert set(json.loads(got.attrs["source_files"])) == {p.name for p in paths}


def test_ersst_append_refuses_a_gap_or_a_changed_file(tmp_path):
    folder = tmp_path / "raw" / "ersst_v5"
    folder.mkdir(parents=True)
    first = _write_month(folder, 2000, 12, 10.0)
    _receipts(folder, [first])
    ersst.ingest(tmp_path)
    later = _write_month(folder, 2001, 2, 20.0)
    _receipts(folder, [first, later])
    with pytest.raises(ValueError, match="without a gap"):
        ersst.append([later], tmp_path)
    nxt = _write_month(folder, 2001, 1, 15.0)
    _receipts(folder, [first, later, nxt])
    nxt.write_bytes(nxt.read_bytes() + b"\0")
    with pytest.raises(ValueError, match="receipt"):
        ersst.append([nxt], tmp_path)
    assert ersst.open_ersst(tmp_path).attrs["last_month"] == "2000-12"
