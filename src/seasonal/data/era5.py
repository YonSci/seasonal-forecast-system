"""ERA5 monthly means: read each downloaded GRIB file once with cfgrib, write Zarr.

Run as ``python -m seasonal.data.era5``. It reads ``era5_pl_YYYY[-YYYY].grib`` (zonal
wind ``u`` at 200 and 850 hPa) and ``era5_sl_YYYY.grib`` (mean sea level
pressure ``msl``, ``era5_sl_YYYY[-YYYY].grib``) from ``<SEASONAL_DATA_DIR>/raw/era5/`` and writes
``<SEASONAL_DATA_DIR>/zarr/era5_u_monthly.zarr`` and ``era5_msl_monthly.zarr``.

- The fields stay on their own 0.25 degree ERA5 grid; only rainfall goes to the
  analysis grid. Latitude is made ascending and longitude signed, -180 to 180.
- Units are kept as ERA5 gives them: m s-1 for ``u``, Pa for ``msl``.
- Every file's size and SHA-256 must match its download receipt, and the
  months must be contiguous across files.
- Both stores are rebuilt on every run; each GRIB file is read once per run.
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

KINDS = {"pl": ("u", "era5_u_monthly.zarr"), "sl": ("msl", "era5_msl_monthly.zarr")}
FILE_PATTERN = re.compile(r"^era5_(pl|sl)_(\d{4})(?:-(\d{4}))?\.grib$")
TIME_CHUNK = 12


def store_path(kind: str, data_dir: Path | None = None) -> Path:
    return (data_dir or config.data_dir()) / "zarr" / KINDS[kind][1]


def open_era5(kind: str, data_dir: Path | None = None) -> xr.Dataset:
    """An ERA5 store ('pl' for u, 'sl' for msl), opened lazily with dask."""
    path = store_path(kind, data_dir)
    if not path.exists():
        raise FileNotFoundError(
            f"No ERA5 store at {path}. Run: python -m seasonal.data.era5"
        )
    return xr.open_zarr(path, chunks={}, consolidated=False)


def find_sources(folder: Path, kind: str) -> list[Path]:
    files = sorted(
        (int(m[2]), p)
        for p in folder.iterdir()
        if (m := FILE_PATTERN.match(p.name)) and m[1] == kind
    )
    if not files:
        raise FileNotFoundError(f"No era5_{kind}_YYYY.grib files in {folder}")
    return [p for _, p in files]


def standardise(ds: xr.Dataset, variable: str) -> xr.DataArray:
    """cfgrib output to (time[, level], lat, lon), month-start time, signed lon."""
    da = ds[variable]
    if "time" not in da.dims:
        da = da.expand_dims("time")
    months = da["time"].values.astype("datetime64[M]").astype("datetime64[ns]")
    da = da.assign_coords(time=months)
    rename = {"latitude": "lat", "longitude": "lon"}
    if "isobaricInhPa" in da.dims:
        rename["isobaricInhPa"] = "level"
    elif "isobaricInhPa" in da.coords:
        da = da.drop_vars("isobaricInhPa")
    da = da.rename(rename)
    keep = set(da.dims)
    da = da.drop_vars([c for c in da.coords if c not in keep])
    lon = ((da["lon"] + 180.0) % 360.0) - 180.0
    da = da.assign_coords(lon=lon).sortby("lon").sortby("lat")
    if "level" in da.dims:
        da = da.sortby("level")
    return da.astype("float32")


def _read(path: Path, variable: str) -> xr.DataArray:
    ds = xr.open_dataset(
        path, engine="cfgrib", backend_kwargs={"indexpath": ""}, decode_timedelta=False
    )
    try:
        return standardise(ds, variable).load()
    finally:
        ds.close()


def read_months(paths: list[Path], kind: str) -> xr.DataArray:
    """A few months of one kind, read as the stores are: the scheduled run's
    files (raw/era5_monthly/), which never go into the stores (phase 9)."""
    variable = KINDS[kind][0]
    da = xr.concat([_read(p, variable) for p in paths], dim="time")
    check_months(da["time"].values)
    return da


def check_months(times: np.ndarray) -> None:
    months = times.astype("datetime64[M]")
    expected = np.arange(months[0], months[-1] + np.timedelta64(1, "M"))
    if len(months) != len(expected) or (months != expected).any():
        missing = sorted(set(expected.tolist()) - set(months.tolist()))
        raise ValueError(
            f"ERA5 months are not contiguous; missing {[str(m) for m in missing]}"
        )


def ingest(kind: str, data_dir: Path | None = None) -> Path:
    variable = KINDS[kind][0]
    folder = raw_dir(data_dir) / "era5"
    files = find_sources(folder, kind)
    receipts = json.loads((folder / "receipts.json").read_text())
    for path in files:
        rec = receipts.get(path.name)
        if (
            rec is None
            or path.stat().st_size != rec["bytes"]
            or sha256(path) != rec["sha256"]
        ):
            raise ValueError(f"{path.name} is missing a receipt or does not match it")
    store = store_path(kind, data_dir)
    if store.exists():
        shutil.rmtree(store)
    store.parent.mkdir(parents=True, exist_ok=True)
    times = []
    for i, path in enumerate(files):
        da = _read(path, variable)
        times.extend(da["time"].values)
        ds = da.to_dataset(name=variable)
        if i == 0:
            ds.attrs = {
                "source": receipts[path.name]["dataset"],
                "longitude_convention": "signed degrees east, -180 to 180",
            }
            chunks = tuple(TIME_CHUNK if d == "time" else ds.sizes[d] for d in da.dims)
            ds.to_zarr(
                store,
                mode="w",
                consolidated=False,
                encoding={variable: {"chunks": chunks}},
            )
        else:
            ds.to_zarr(store, mode="a", append_dim="time", consolidated=False)
    check_months(np.array(times))
    import zarr

    zarr.open_group(store, mode="r+").attrs.update(
        {
            "first_month": str(np.datetime64(times[0], "M")),
            "last_month": str(np.datetime64(times[-1], "M")),
            "source_files": json.dumps(
                {p.name: receipts[p.name] for p in files}, sort_keys=True
            ),
        }
    )
    return store


def main(argv: list[str] | None = None) -> None:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args(argv)
    config.load_env()
    for kind in KINDS:
        path = ingest(kind)
        ds = open_era5(kind)
        print(
            f"wrote {path}: {ds.sizes['time']} months, {ds.attrs['first_month']} to "
            f"{ds.attrs['last_month']}, dims {dict(ds.sizes)}"
        )


if __name__ == "__main__":
    main()
