"""C3S seasonal forecasts: read each downloaded GRIB file once with cfgrib, write Zarr.

Run as ``python -m seasonal.data.c3s --domain <key> --season <key> [--system KEY]``.
For every system of models.yaml ``c3s.systems`` and every start month of the
season it reads the files ``download c3s`` wrote under
``<SEASONAL_DATA_DIR>/raw/c3s/<key>/<variable>/``, found through their
receipts (a file may hold several start months and both the hindcast and the
real-time years), and writes one store per system, variable and start month,
with that start month's own lead months:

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
import datetime as dt
import functools
import json
import shutil
from pathlib import Path

import numpy as np
import xarray as xr

from seasonal import config
from seasonal.data import grid
from seasonal.data.download import c3s_dir, c3s_leads, sha256

VARIABLES = {"rainfall": "tprate", "sst": "sst"}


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
    """The files whose receipt requested this system, variable and start month."""
    path = folder / "receipts.json"
    receipts = json.loads(path.read_text()) if path.exists() else {}
    from seasonal.data.download import C3S_VARIABLES

    out = []
    for name, rec in sorted(receipts.items()):
        req = rec.get("request", {})
        if (
            name.startswith(f"{key}_s")
            and req.get("system") == system
            and C3S_VARIABLES[variable] in req.get("variable", [])
            and f"{start:02d}" in req.get("month", [])
            and (folder / name).exists()
        ):
            out.append(folder / name)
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


def standardise(
    ds: xr.Dataset, variable: str, start_month: int, leads: list[int] | None = None
) -> xr.DataArray:
    """cfgrib output (number, forecastMonth, time or indexing_time, latitude,
    longitude) to (year, member, lead, lat, lon) of one start month, latitude
    ascending.

    The start of a forecast is its nominal start, ``indexing_time``, when the
    file has one: a lagged ensemble (UK Met Office, JMA, NCEP, BoM) starts its
    members on several days, up to a month before the nominal start, and every
    one of them belongs to the forecast of the nominal start month.

    A file can hold several start months: only this one's start dates are
    kept, and only ``leads`` when given. Members that are empty for every
    kept start date (a file's real-time years have more members than its
    hindcast) are dropped. Lazy: nothing is read until the result is used.
    """
    da = ds[VARIABLES[variable]]
    if "indexing_time" in da.dims:
        da = da.drop_vars("time", errors="ignore").rename({"indexing_time": "time"})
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
    if not (months == start_month).any():
        raise ValueError(
            f"no start dates in month {start_month}; the file has {sorted(set(months.tolist()))}"
        )
    da = da.isel(time=np.flatnonzero(months == start_month))
    years = da["time"].values.astype("datetime64[Y]").astype(int) + 1970
    da = da.assign_coords(time=years).rename({"time": "year"})
    if leads is not None:
        lacking = sorted(set(leads) - set(da["lead"].values.tolist()))
        if lacking:
            raise ValueError(
                f"start month {start_month}: the file lacks leads {lacking}"
            )
        da = da.sel(lead=list(leads))
    keep = set(da.dims)
    da = da.drop_vars([c for c in da.coords if c not in keep])
    da = da.transpose("year", "member", "lead", "lat", "lon").sortby("lat")
    return da.astype("float64")


def _has_nominal_start(path: Path) -> bool:
    """Whether the file's messages carry ``indexingDate``, the nominal start."""
    import eccodes

    with path.open("rb") as f:
        gid = eccodes.codes_grib_new_from_file(f)
        if gid is None:
            raise ValueError(f"{path.name} holds no GRIB message")
        try:
            return bool(eccodes.codes_is_defined(gid, "indexingDate"))
        finally:
            eccodes.codes_release(gid)


def _open(path: Path) -> xr.Dataset:
    """Open a GRIB file once, lazily, indexed by the nominal start when the file
    has one: each start month's selection reads only its own messages."""
    start = "indexing_time" if _has_nominal_start(path) else "time"
    return xr.open_dataset(
        path,
        engine="cfgrib",
        backend_kwargs={"indexpath": "", "time_dims": ("forecastMonth", start)},
        decode_timedelta=False,
        chunks={start: 1},
    )


LAG = "start_lag_days"  # each member's true start, in days before the nominal start


def member_starts(path: Path) -> list[tuple[int, int, int, int]]:
    st = path.stat()
    return _member_starts(str(path), st.st_size, st.st_mtime_ns)


@functools.lru_cache(maxsize=8)
def _member_starts(name: str, size: int, mtime: int) -> list[tuple[int, int, int, int]]:
    """(nominal start, true start, member, lead) of every message, the dates as
    YYYYMMDD. cfgrib keeps only the nominal start of a lagged ensemble, so the
    true start dates are read with ecCodes; a file without ``indexingDate`` has
    every member started on its nominal date."""
    import eccodes

    out = []
    with open(name, "rb") as f:
        while (gid := eccodes.codes_grib_new_from_file(f)) is not None:
            try:
                start = int(eccodes.codes_get(gid, "dataDate"))
                nominal = (
                    int(eccodes.codes_get(gid, "indexingDate"))
                    if eccodes.codes_is_defined(gid, "indexingDate")
                    else start
                )
                out.append(
                    (
                        nominal,
                        start,
                        int(eccodes.codes_get(gid, "number")),
                        int(eccodes.codes_get(gid, "forecastMonth")),
                    )
                )
            finally:
                eccodes.codes_release(gid)
    return out


def _date(yyyymmdd: int) -> dt.date:
    return dt.date(yyyymmdd // 10000, yyyymmdd // 100 % 100, yyyymmdd % 100)


def lag_table(
    messages: list[tuple[int, int, int, int]], start_month: int
) -> dict[tuple[int, int], int]:
    """(year, member) to the member's start lag in days, for one start month.
    A member must have one true start over all its leads."""
    table: dict[tuple[int, int], int] = {}
    for nominal, start, number, _lead in messages:
        if nominal // 100 % 100 != start_month:
            continue
        key = (nominal // 10000, number)
        lag = (_date(nominal) - _date(start)).days
        if table.setdefault(key, lag) != lag:
            raise ValueError(f"year {key[0]} member {number} has several start dates")
    return table


def lag_array(table: dict[tuple[int, int], int], da: xr.DataArray) -> xr.DataArray:
    """The lags as (year, member), NaN where the store has no member; every
    member with rainfall must have a lag, and no empty member may have one."""
    years = da["year"].values.astype(int)
    members = da["member"].values.astype(int)
    out = np.full((len(years), len(members)), np.nan, dtype="float32")
    for i, y in enumerate(years):
        for j, m in enumerate(members):
            if (int(y), int(m)) in table:
                out[i, j] = table[(int(y), int(m))]
    filled = np.isfinite(da.isel(lead=0)).any(("lat", "lon")).values
    if not np.array_equal(filled, np.isfinite(out)):
        bad = [
            (int(years[i]), int(members[j]))
            for i, j in zip(*np.nonzero(filled != np.isfinite(out)), strict=True)
        ]
        raise ValueError(f"members with rainfall and start dates differ: {bad[:5]}")
    lags = xr.DataArray(
        out,
        dims=("year", "member"),
        coords={"year": da["year"], "member": da["member"]},
    )
    lags.attrs = {"units": "days before the nominal start"}
    return lags


def check_members(
    found: dict[int, int], receipts: list[dict], start_month: int
) -> None:
    """The members stored for each year must be those the download counted."""
    want: dict[int, int] = {}
    for rec in receipts:
        counted = rec.get("members_by_year", {}).get(f"{start_month:02d}", {})
        want.update({int(y): int(n) for y, n in counted.items()})
    if found != want:
        diff = {
            y: (found.get(y), want.get(y))
            for y in sorted(set(found) | set(want))
            if found.get(y) != want.get(y)
        }
        raise ValueError(
            f"start month {start_month}: members (stored, downloaded) differ in {diff}"
        )


def _drop_empty_members(da: xr.DataArray) -> xr.DataArray:
    filled = np.isfinite(da.isel(lead=0)).any(("year", "lat", "lon")).values
    return da.isel(member=np.flatnonzero(filled))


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
    leads: list[int],
    domain: config.Domain,
    catalogue: str,
    opened: dict[Path, xr.Dataset],
    data_dir: Path | None = None,
) -> Path | None:
    """One store; ``opened`` holds the GRIB files already open, so that a file
    holding several start months is opened once."""
    system = sys_.systems[start_month]
    folder = c3s_dir(data_dir) / sys_.key / variable
    files = find_files(folder, sys_.key, system, variable, start_month)
    if not files:
        return None
    receipts = json.loads((folder / "receipts.json").read_text())
    for path in files:
        if path not in opened:
            rec = receipts[path.name]
            if path.stat().st_size != rec["bytes"] or sha256(path) != rec["sha256"]:
                raise ValueError(f"{path.name} does not match its receipt")
            opened[path] = _open(path)
    parts = [
        _drop_empty_members(standardise(opened[p], variable, start_month, leads))
        for p in files
    ]
    if variable == "rainfall":
        parts = [
            to_analysis_grid(to_rainfall_mm(p.load(), start_month), domain)
            for p in parts
        ]
    else:
        parts = [p.assign_coords(lon=p["lon"] % 360).sortby("lon") for p in parts]
    da = combine(parts).astype("float32")
    da = da.assign_coords(
        valid_month=("lead", valid_months(start_month, da["lead"].values))
    )
    members = np.isfinite(da.isel(lead=0)).any(("lat", "lon")).sum("member").values
    check_members(
        {int(y): int(n) for y, n in zip(da["year"].values, members, strict=True)},
        [receipts[p.name] for p in files],
        start_month,
    )
    ds = da.to_dataset(name=variable)
    ds[variable].attrs = {
        "units": "mm per month" if variable == "rainfall" else "K",
    }
    if variable == "rainfall":
        table: dict[tuple[int, int], int] = {}
        for path in files:
            table.update(lag_table(member_starts(path), start_month))
        ds[LAG] = lag_array(table, da)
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


def add_year(
    existing: xr.Dataset,
    part: xr.DataArray,
    name: str,
    receipt: dict,
    lags: dict[tuple[int, int], int],
) -> xr.Dataset:
    """The store with the years of one new rainfall file added (part: year,
    member, lead, lat, lon in mm on the analysis grid). The hindcast files the
    store was built from are not needed: the store is the record of them, and
    its list of source files is kept and extended (decision of 2027-01-02)."""
    if LAG not in existing:
        raise ValueError(
            "the store has no member start dates; rebuild it with "
            "python -m seasonal.data.c3s"
        )
    sources = json.loads(existing.attrs["source_files"])
    if name in sources:
        raise ValueError(f"{name} is already in the store")
    new_years = set(part["year"].values.astype(int).tolist())
    overlap = sorted(new_years & set(existing["year"].values.astype(int).tolist()))
    if overlap:
        raise ValueError(f"{name}: the store already holds the years {overlap}")
    if list(part["lead"].values) != list(existing["lead"].values):
        raise ValueError(
            f"{name}: leads {list(part['lead'].values)} differ from the store's"
        )
    start_month = int(existing.attrs["start_month"])
    members = np.isfinite(part.isel(lead=0)).any(("lat", "lon")).sum("member").values
    found = {int(y): int(n) for y, n in zip(part["year"].values, members, strict=True)}
    check_members(found, [receipt], start_month)
    old = existing["rainfall"].drop_vars("valid_month")
    da = combine([old, part.astype("float32")]).astype("float32")
    da = da.assign_coords(
        valid_month=("lead", valid_months(start_month, da["lead"].values))
    )
    ds = da.to_dataset(name="rainfall")
    ds["rainfall"].attrs = dict(existing["rainfall"].attrs)
    ds[LAG] = lag_array(
        {
            **{
                (int(y), int(m)): int(v)
                for (y, m), v in existing[LAG].to_series().dropna().items()
            },
            **lags,
        },
        da,
    )
    by_year = json.loads(existing.attrs["members_by_year"])
    by_year.update({str(y): n for y, n in found.items()})
    ds.attrs = {
        **existing.attrs,
        "members_by_year": json.dumps(dict(sorted(by_year.items()))),
        "source_files": json.dumps({**sources, name: receipt}, sort_keys=True),
    }
    return ds


def append_realtime(
    sys_: config.C3sSystem,
    start_month: int,
    domain: config.Domain,
    path: Path,
    data_dir: Path | None = None,
) -> Path:
    """Add one downloaded real-time rainfall file to its existing store, checked
    against its receipt; the store is rewritten whole (it is small)."""
    store = store_path(sys_.key, "rainfall", start_month, domain, data_dir)
    existing = open_c3s(sys_.key, "rainfall", start_month, domain, data_dir).load()
    if existing.attrs["system"] != sys_.systems[start_month]:
        raise ValueError(
            f"{store.name} is system {existing.attrs['system']}, the configuration "
            f"names {sys_.systems[start_month]}: a new system needs its own hindcast"
        )
    receipt = json.loads((path.parent / "receipts.json").read_text())[path.name]
    if path.stat().st_size != receipt["bytes"] or sha256(path) != receipt["sha256"]:
        raise ValueError(f"{path.name} does not match its receipt")
    opened = _open(path)
    try:
        part = standardise(
            opened, "rainfall", start_month, list(existing["lead"].values)
        )
        part = _drop_empty_members(part)
        part = to_analysis_grid(to_rainfall_mm(part.load(), start_month), domain)
    finally:
        opened.close()
    ds = add_year(
        existing, part, path.name, receipt, lag_table(member_starts(path), start_month)
    )
    tmp = store.with_name(store.name + ".new")
    if tmp.exists():
        shutil.rmtree(tmp)
    chunks = {"year": 1, "member": -1, "lead": -1, "lat": -1, "lon": -1}
    ds.chunk(chunks).to_zarr(tmp, mode="w", consolidated=False)
    shutil.rmtree(store)
    tmp.rename(store)
    return store


def ingest(
    domain: config.Domain,
    season: config.Season,
    only: tuple[str, ...] = (),
    data_dir: Path | None = None,
    variables_only: tuple[str, ...] = (),
) -> dict[str, int]:
    settings = config.c3s_settings()
    catalogues = sorted(c3s_dir(data_dir).glob("catalogue_*.json"))
    catalogue = catalogues[-1].name if catalogues else "none"
    counts = {"written": 0, "no files": 0}
    for sys_ in settings.systems.values():
        if only and sys_.key not in only:
            continue
        variables = ["rainfall"] + (["sst"] if sys_.key in settings.sst_systems else [])
        variables = [v for v in variables if not variables_only or v in variables_only]
        for variable in variables:
            opened: dict[Path, xr.Dataset] = {}
            try:
                for start in season.start_months:
                    if start not in sys_.systems:
                        continue
                    leads = c3s_leads(list(season.months), start)
                    store = ingest_one(
                        sys_,
                        variable,
                        start,
                        leads,
                        domain,
                        catalogue,
                        opened,
                        data_dir,
                    )
                    if store is None:
                        counts["no files"] += 1
                        print(f"no files: {sys_.key} {variable} start {start:02d}")
                    else:
                        counts["written"] += 1
                        print(f"wrote {store.name}", flush=True)
            finally:
                for ds in opened.values():
                    ds.close()
    return counts


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument(
        "--system", action="append", help="limit to these keys of c3s.systems"
    )
    parser.add_argument(
        "--variable", action="append", choices=list(VARIABLES), help="limit to these"
    )
    args = parser.parse_args(argv)
    config.load_env()
    counts = ingest(
        config.domain(args.domain),
        config.seasons()[args.season],
        tuple(args.system or ()),
        variables_only=tuple(args.variable or ()),
    )
    print(f"c3s: {counts}")


if __name__ == "__main__":
    main()
