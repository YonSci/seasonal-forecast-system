"""C3S seasonal forecasts: read each downloaded GRIB file once with cfgrib, write Zarr.

Run as ``python -m seasonal.data.c3s --domain <key> --season <key> [--system KEY]``.
For every system of models.yaml ``c3s.systems`` and every start month of the
season it reads the files ``download c3s`` wrote under
``<SEASONAL_DATA_DIR>/raw/c3s/<key>/<variable>/`` (the hindcast years and the
real-time years) and writes one store per system, variable and start month:

- rainfall: ``zarr/c3s_<key>_rainfall_start<MM>_<domain>.zarr``, the monthly
  total in mm (the monthly mean rate times the length of the month),
  interpolated linearly from the system's 1 degree grid down to the domain's
  analysis grid (xarray only, as CLAUDE.md says);
- SST: ``zarr/c3s_<key>_sst_start<MM>.zarr``, in kelvin on the system's own
  grid, longitude 0 to 360 east so that the Pacific is contiguous.

Each store is (year, member, lead, lat, lon); lead 1 is the start month and
``valid_month`` gives each lead's calendar month. Years with fewer members
(hindcasts usually have fewer than real-time forecasts) are padded with NaN.
The attributes record the centre, the system version, the catalogue the
download used and each file's receipt, as every calibration must (CLAUDE.md,
rule 10). Every file's size and SHA-256 must match its receipt.
"""

from __future__ import annotations

import argparse
import calendar
import json
import re
import shutil
from pathlib import Path

import numpy as np
import xarray as xr

from seasonal import config
from seasonal.data import grid
from seasonal.data.download import c3s_dir, sha256

VARIABLES = {"rainfall": "tprate", "sst": "sst"}
FILE = re.compile(
    r"^(?P<key>.+)_s(?P<system>[^_]+)_(?P<variable>rainfall|sst)_start(?P<start>\d\d)_"
    r"(?P<first>\d{4})(?:-(?P<last>\d{4}))?\.grib$"
)


def store_path(
    key: str,
    variable: str,
    start_month: int,
    domain: config.Domain | None = None,
    data_dir: Path | None = None,
) -> Path:
    suffix = f"_{domain.key}" if variable == "rainfall" else ""
    name = f"c3s_{key}_{variable}_start{start_month:02d}{suffix}.zarr"
    return (data_dir or config.data_dir()) / "zarr" / name


def open_c3s(
    key: str,
    variable: str,
    start_month: int,
    domain: config.Domain | None = None,
    data_dir: Path | None = None,
) -> xr.Dataset:
    path = store_path(key, variable, start_month, domain, data_dir)
    if not path.exists():
        raise FileNotFoundError(
            f"No C3S store at {path}. Run: python -m seasonal.data.c3s "
            f"--domain <key> --season <key> --system {key}"
        )
    return xr.open_zarr(path, chunks={}, consolidated=False)


def find_files(
    folder: Path, key: str, system: str, variable: str, start: int
) -> list[Path]:
    out = []
    for p in sorted(folder.glob("*.grib")) if folder.exists() else []:
        m = FILE.match(p.name)
        if m and (m["key"], m["system"], m["variable"], int(m["start"])) == (
            key,
            system,
            variable,
            start,
        ):
            out.append(p)
    return out


def valid_months(start_month: int, leads: np.ndarray) -> np.ndarray:
    return (start_month + leads - 2) % 12 + 1


def month_seconds(years: np.ndarray, start_month: int, leads: np.ndarray) -> np.ndarray:
    """(year, lead) length in seconds of each lead's calendar month."""
    out = np.empty((len(years), len(leads)))
    for i, y in enumerate(years):
        for j, lead in enumerate(leads):
            offset = start_month - 1 + int(lead) - 1
            yy, mm = int(y) + offset // 12, offset % 12 + 1
            out[i, j] = calendar.monthrange(yy, mm)[1] * 86400.0
    return out


def standardise(ds: xr.Dataset, variable: str, start_month: int) -> xr.DataArray:
    """cfgrib output (number, forecastMonth, time, latitude, longitude) to
    (year, member, lead, lat, lon), latitude ascending."""
    da = ds[VARIABLES[variable]]
    for dim in ("number", "time", "forecastMonth"):
        if dim not in da.dims:
            da = da.expand_dims(dim)
    da = da.rename(
        {
            "number": "member",
            "forecastMonth": "lead",
            "latitude": "lat",
            "longitude": "lon",
        }
    )
    starts = da["time"].values.astype("datetime64[M]")
    months = (starts.astype(int) % 12) + 1
    if (months != start_month).any():
        raise ValueError(
            f"start dates {sorted(set(months))} are not month {start_month}"
        )
    years = starts.astype("datetime64[Y]").astype(int) + 1970
    da = da.assign_coords(time=years).rename({"time": "year"})
    keep = set(da.dims)
    da = da.drop_vars([c for c in da.coords if c not in keep])
    da = da.transpose("year", "member", "lead", "lat", "lon").sortby("lat")
    return da.astype("float64")


def _read(path: Path, variable: str, start_month: int) -> xr.DataArray:
    ds = xr.open_dataset(
        path,
        engine="cfgrib",
        backend_kwargs={"indexpath": "", "time_dims": ("forecastMonth", "time")},
        decode_timedelta=False,
    )
    try:
        return standardise(ds, variable, start_month).load()
    finally:
        ds.close()


def to_rainfall_mm(rate: xr.DataArray, start_month: int) -> xr.DataArray:
    """Monthly mean rate (m s-1) to the month's total in mm."""
    seconds = month_seconds(rate["year"].values, start_month, rate["lead"].values)
    s = xr.DataArray(
        seconds,
        dims=("year", "lead"),
        coords={"year": rate["year"], "lead": rate["lead"]},
    )
    return (rate * s * 1000.0).clip(min=0.0)


def to_analysis_grid(da: xr.DataArray, domain: config.Domain) -> xr.DataArray:
    """Linear interpolation down to the domain's cell centres; fails if the
    source grid does not cover the domain."""
    lat, lon = grid.analysis_grid(domain)
    if da["lat"].min() > lat.min() or da["lat"].max() < lat.max():
        raise ValueError("the C3S grid does not cover the domain's latitudes")
    if da["lon"].min() > lon.min() or da["lon"].max() < lon.max():
        raise ValueError("the C3S grid does not cover the domain's longitudes")
    out = da.interp(lat=lat, lon=lon, method="linear")
    if out.isel(year=0, member=0).isnull().any():
        raise ValueError("interpolation left empty cells inside the domain")
    return out


def combine(parts: list[xr.DataArray]) -> xr.DataArray:
    """Hindcast and real-time files along year; members padded with NaN."""
    years = np.concatenate([p["year"].values for p in parts])
    if len(set(years.tolist())) != len(years):
        raise ValueError("a year is in more than one file")
    return xr.concat(parts, dim="year", join="outer").sortby("year")


def ingest_one(
    sys_: config.C3sSystem,
    variable: str,
    start_month: int,
    domain: config.Domain,
    catalogue: str,
    data_dir: Path | None = None,
) -> Path | None:
    system = sys_.systems[start_month]
    folder = c3s_dir(data_dir) / sys_.key / variable
    files = find_files(folder, sys_.key, system, variable, start_month)
    if not files:
        return None
    receipts = json.loads((folder / "receipts.json").read_text())
    for path in files:
        rec = receipts.get(path.name)
        if (
            rec is None
            or path.stat().st_size != rec["bytes"]
            or sha256(path) != rec["sha256"]
        ):
            raise ValueError(f"{path.name} is missing a receipt or does not match it")
    parts = [_read(p, variable, start_month) for p in files]
    if variable == "rainfall":
        parts = [
            to_analysis_grid(to_rainfall_mm(p, start_month), domain) for p in parts
        ]
    else:
        parts = [p.assign_coords(lon=p["lon"] % 360).sortby("lon") for p in parts]
    da = combine(parts).astype("float32")
    da = da.assign_coords(
        valid_month=("lead", valid_months(start_month, da["lead"].values))
    )
    members = np.isfinite(da.isel(lead=0, lat=0, lon=0)).sum("member").values
    ds = da.to_dataset(name=variable)
    ds[variable].attrs = {
        "units": "mm per month" if variable == "rainfall" else "K",
    }
    ds.attrs = {
        "dataset": "seasonal-monthly-single-levels",
        "originating_centre": sys_.centre,
        "key": sys_.key,
        "system": system,
        "start_month": start_month,
        "catalogue": catalogue,
        "grid": (
            f"interpolated linearly to the {domain.resolution} degree analysis grid of {domain.key}"
            if variable == "rainfall"
            else "the system's own grid, longitude 0 to 360 east"
        ),
        "members_by_year": json.dumps(
            {
                str(int(y)): int(n)
                for y, n in zip(da["year"].values, members, strict=True)
            }
        ),
        "source_files": json.dumps(
            {p.name: receipts[p.name] for p in files}, sort_keys=True
        ),
    }
    store = store_path(sys_.key, variable, start_month, domain, data_dir)
    if store.exists():
        shutil.rmtree(store)
    store.parent.mkdir(parents=True, exist_ok=True)
    chunks = {"year": 1, "member": -1, "lead": -1, "lat": -1, "lon": -1}
    ds.chunk(chunks).to_zarr(store, mode="w", consolidated=False)
    return store


def ingest(
    domain: config.Domain,
    season: config.Season,
    only: tuple[str, ...] = (),
    data_dir: Path | None = None,
) -> dict[str, int]:
    settings = config.c3s_settings()
    catalogues = sorted(c3s_dir(data_dir).glob("catalogue_*.json"))
    catalogue = catalogues[-1].name if catalogues else "none"
    counts = {"written": 0, "no files": 0}
    for sys_ in settings.systems.values():
        if only and sys_.key not in only:
            continue
        variables = ["rainfall"] + (["sst"] if sys_.key in settings.sst_systems else [])
        for start in season.start_months:
            if start not in sys_.systems:
                continue
            for variable in variables:
                store = ingest_one(sys_, variable, start, domain, catalogue, data_dir)
                if store is None:
                    counts["no files"] += 1
                    print(f"no files: {sys_.key} {variable} start {start:02d}")
                else:
                    counts["written"] += 1
                    print(f"wrote {store.name}", flush=True)
    return counts


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument(
        "--system", action="append", help="limit to these keys of c3s.systems"
    )
    args = parser.parse_args(argv)
    config.load_env()
    counts = ingest(
        config.domain(args.domain),
        config.seasons()[args.season],
        tuple(args.system or ()),
    )
    print(f"c3s: {counts}")


if __name__ == "__main__":
    main()
