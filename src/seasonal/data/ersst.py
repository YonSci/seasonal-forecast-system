"""NOAA ERSST v5 monthly SST: ingest the downloaded files to one Zarr store.

Run as ``python -m seasonal.data.ersst``. It reads ``ersst.v5.YYYYMM.nc`` from
``<SEASONAL_DATA_DIR>/raw/ersst_v5/`` (written by ``seasonal.data.download``)
and writes ``<SEASONAL_DATA_DIR>/zarr/ersst_v5_monthly.zarr``.

- SST stays on its own 2 degree grid; only rainfall goes to the analysis grid.
- Longitudes are converted from 0..358 to signed degrees, -180..178, so the
  boxes in ``config/predictors.yaml`` apply directly.
- The files are NetCDF3 (classic), which h5netcdf cannot read, so they are
  opened with the netcdf4 engine.
- Every file's size and SHA-256 must match its download receipt. The months
  must be contiguous; a gap stops the ingest.
- The store is small (about 35 MB) and is rebuilt on every run.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

import numpy as np
import xarray as xr

from seasonal import config
from seasonal.data.download import raw_dir, sha256

FILE_PATTERN = re.compile(r"^ersst\.v5\.(\d{4})(\d{2})\.nc$")
TIME_CHUNK = 120


def store_path(data_dir: Path | None = None) -> Path:
    return (data_dir or config.data_dir()) / "zarr" / "ersst_v5_monthly.zarr"


def open_ersst(data_dir: Path | None = None) -> xr.Dataset:
    """The ERSST store, opened lazily with dask."""
    path = store_path(data_dir)
    if not path.exists():
        raise FileNotFoundError(
            f"No ERSST store at {path}. Run: python -m seasonal.data.ersst"
        )
    return xr.open_zarr(path, chunks={}, consolidated=False)


def find_sources(folder: Path) -> list[tuple[np.datetime64, Path]]:
    """Files by month, checked to be contiguous."""
    found = []
    for path in sorted(folder.iterdir()):
        m = FILE_PATTERN.match(path.name)
        if m:
            found.append((np.datetime64(f"{m[1]}-{m[2]}", "M"), path))
    if not found:
        raise FileNotFoundError(f"No ersst.v5.YYYYMM.nc files in {folder}")
    months = np.array([t for t, _ in found])
    expected = np.arange(months[0], months[-1] + np.timedelta64(1, "M"))
    if len(months) != len(expected):
        missing = sorted(set(expected.tolist()) - set(months.tolist()))
        raise ValueError(
            f"ERSST months missing in {folder}: {[str(t) for t in missing]}"
        )
    return found


def check_receipts(folder: Path, files: list[Path]) -> dict:
    receipts_file = folder / "receipts.json"
    if not receipts_file.is_file():
        raise FileNotFoundError(f"No download receipts at {receipts_file}")
    receipts = json.loads(receipts_file.read_text())
    for path in files:
        rec = receipts.get(path.name)
        if rec is None:
            raise ValueError(f"{path.name} has no download receipt")
        if path.stat().st_size != rec["bytes"] or sha256(path) != rec["sha256"]:
            raise ValueError(f"{path.name} does not match its download receipt")
    return {p.name: receipts[p.name] for p in files}


def _one(path: Path, month: np.datetime64) -> xr.DataArray:
    ds = xr.open_dataset(path, engine="netcdf4", chunks={}, decode_times=False)
    units = ds["time"].attrs.get("units", "")
    # The file's own time must fall in the month named by the file.
    decoded = xr.decode_cf(ds[["time"]])["time"].values[0]
    if np.datetime64(str(decoded)[:7], "M") != month:
        raise ValueError(f"{path.name}: time {decoded} ({units}) is not in {month}")
    sst = ds["sst"].isel(lev=0, drop=True).drop_vars("time").squeeze("time", drop=True)
    return sst.expand_dims(time=[month.astype("datetime64[ns]")])


def to_signed_longitude(da: xr.DataArray) -> xr.DataArray:
    lon = ((da["lon"] + 180.0) % 360.0) - 180.0
    return da.assign_coords(lon=lon).sortby("lon").sortby("lat")


def build(folder: Path) -> xr.Dataset:
    sources = find_sources(folder)
    receipts = check_receipts(folder, [p for _, p in sources])
    sst = xr.concat([_one(p, t) for t, p in sources], dim="time")
    sst = to_signed_longitude(sst).astype("float32")
    sst.attrs = {"long_name": "sea surface temperature", "units": "degC"}
    ds = sst.to_dataset(name="sst").chunk({"time": TIME_CHUNK, "lat": -1, "lon": -1})
    ds.attrs = {
        "source": "NOAA ERSST v5, https://www.ncei.noaa.gov/pub/data/cmb/ersst/v5/netcdf/",
        "reference": "Huang et al. (2017), doi:10.7289/V5T72FNM",
        "longitude_convention": "signed degrees east, -180 to 180",
        "first_month": str(sources[0][0]),
        "last_month": str(sources[-1][0]),
        "source_files": json.dumps(receipts, sort_keys=True),
    }
    return ds


def ingest(data_dir: Path | None = None) -> Path:
    folder = raw_dir(data_dir) / "ersst_v5"
    ds = build(folder)
    path = store_path(data_dir)
    if path.exists():
        shutil.rmtree(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    for name in ds.variables:
        ds[name].encoding = {}
    ds.to_zarr(path, mode="w", consolidated=False, zarr_format=3)
    return path


def append(paths: list[Path], data_dir: Path | None = None) -> list[str]:
    """Add monthly files to the store after its last month (the scheduled run,
    phase 9). A month the store already holds is left as it is: its values are
    the ones the hindcasts used. The new months must follow the store's last
    month without a gap, on the store's grid, and match their receipts.
    Returns the months added."""
    folder = raw_dir(data_dir) / "ersst_v5"
    path = store_path(data_dir)
    held = open_ersst(data_dir)
    last = np.datetime64(held.attrs["last_month"], "M")
    dated = []
    for p in paths:
        m = FILE_PATTERN.match(Path(p).name)
        if not m:
            raise ValueError(f"{Path(p).name} is not an ersst.v5.YYYYMM.nc file")
        dated.append((np.datetime64(f"{m[1]}-{m[2]}", "M"), Path(p)))
    new = sorted((t, p) for t, p in dated if t > last)
    if not new:
        return []
    one = np.timedelta64(1, "M")
    expected = np.arange(last + one, new[-1][0] + one)
    if [t for t, _ in new] != list(expected):
        raise ValueError(
            f"ERSST months to add do not follow {last} without a gap: "
            f"{[str(t) for t, _ in new]}"
        )
    receipts = check_receipts(folder, [p for _, p in new])
    sst = xr.concat([_one(p, t) for t, p in new], dim="time")
    sst = to_signed_longitude(sst).astype("float32").load()
    for dim in ("lat", "lon"):
        if not np.array_equal(sst[dim].values, held[dim].values):
            raise ValueError(f"the new ERSST files are not on the store's {dim} grid")
    sst.attrs = held["sst"].attrs
    ds = sst.to_dataset(name="sst")
    for name in ds.variables:
        ds[name].encoding = {}
    ds.to_zarr(path, mode="a", append_dim="time", consolidated=False)
    import zarr

    sources = json.loads(held.attrs.get("source_files", "{}")) | receipts
    zarr.open_group(path, mode="r+").attrs.update(
        {
            "last_month": str(new[-1][0]),
            "source_files": json.dumps(sources, sort_keys=True),
        }
    )
    return [str(t) for t, _ in new]


def main(argv: list[str] | None = None) -> None:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args(argv)
    config.load_env()
    path = ingest()
    ds = open_ersst()
    print(
        f"wrote {path}: {ds.sizes['time']} months, {ds.attrs['first_month']} to "
        f"{ds.attrs['last_month']}, {ds.sizes['lat']} x {ds.sizes['lon']} cells"
    )


if __name__ == "__main__":
    main()
