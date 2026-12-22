"""Inventory of the existing CHIRPS and C3S data folders.

Run as ``python -m seasonal.data.inventory``. It reads the folders named by
SEASONAL_CHIRPS_DIR and SEASONAL_C3S_DIR and writes docs/data_inventory.md.
It downloads nothing and writes nothing into the data folders: the size and
modification time of every file there are recorded before and after the scan,
and the run stops without writing the report if anything changed.

Only file headers and coordinates are read, never the data arrays. NetCDF and
GeoTIFF files are read; GRIB files are listed but not opened.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import polars as pl
import xarray as xr

from seasonal import config

NETCDF = {".nc", ".nc4"}
GEOTIFF = {".tif", ".tiff"}
GRIB = {".grib", ".grb", ".grib2", ".grb2"}

C3S_VARIABLES = {
    "tp": "rainfall",
    "tprate": "rainfall",
    "total_precipitation": "rainfall",
    "pr": "rainfall",
    "precip": "rainfall",
    "sst": "sst",
    "tos": "sst",
    "sea_surface_temperature": "sst",
}

CENTRES = {
    "ecmf": "ECMWF",
    "ecmwf": "ECMWF",
    "egrr": "UKMO",
    "ukmo": "UKMO",
    "lfpw": "Meteo-France",
    "meteo_france": "Meteo-France",
    "edzw": "DWD",
    "dwd": "DWD",
    "cmcc": "CMCC",
    "kwbc": "NCEP",
    "ncep": "NCEP",
    "rjtd": "JMA",
    "jma": "JMA",
    "cwao": "ECCC",
    "eccc": "ECCC",
}

MONTH_ABBR = [
    "jan",
    "feb",
    "mar",
    "apr",
    "may",
    "jun",
    "jul",
    "aug",
    "sep",
    "oct",
    "nov",
    "dec",
]
MEMBER_DIMS = ("number", "realization", "member", "ensemble")
LAT_NAMES = ("lat", "latitude", "y", "Y")
LON_NAMES = ("lon", "longitude", "x", "X")
CHIRPS_GRID = 0.25  # the analysis grid of docs/methodology.md


# --------------------------------------------------------------------------- read-only check


def snapshot(folders: list[Path]) -> dict[str, tuple[int, int]]:
    """Size and modification time (ns) of every file under the folders."""
    state = {}
    for root in folders:
        for dirpath, _, names in os.walk(root):
            for name in names:
                path = os.path.join(dirpath, name)
                st = os.stat(path)
                state[path] = (st.st_size, st.st_mtime_ns)
    return state


def compare_snapshots(before: dict, after: dict) -> list[str]:
    """Every file added, removed or changed between two snapshots."""
    changes = [f"added: {p}" for p in sorted(after.keys() - before.keys())]
    changes += [f"removed: {p}" for p in sorted(before.keys() - after.keys())]
    changes += [
        f"changed: {p}"
        for p in sorted(before.keys() & after.keys())
        if before[p] != after[p]
    ]
    return changes


# --------------------------------------------------------------------------- helpers


def _files(folders: list[Path]) -> list[tuple[Path, Path]]:
    """(root, file) for every file under the folders, sorted."""
    out = []
    for root in folders:
        for dirpath, _, names in os.walk(root):
            out += [(root, Path(dirpath) / n) for n in names]
    return sorted(out, key=lambda rf: str(rf[1]))


def _rel(root: Path, path: Path) -> str:
    return (Path(root.name) / path.relative_to(root)).as_posix()


def _open(path: Path) -> xr.Dataset:
    return xr.open_dataset(path, engine="h5netcdf")


def _coord(ds: xr.Dataset, names: tuple[str, ...]) -> np.ndarray | None:
    for name in names:
        if name in ds.coords or name in ds.variables:
            return np.asarray(ds[name].values, dtype=float)
    return None


def _month_index(times: np.ndarray) -> np.ndarray:
    """Months since year 0 (year * 12 + month - 1) of datetime64 values."""
    return times.astype("datetime64[M]").astype(int) + 1970 * 12


def _month_label(idx: int) -> str:
    return f"{idx // 12}-{idx % 12 + 1:02d}"


def _ranges(values: list[int], label=str, sep: str = " to ") -> str:
    """Compress sorted integers into runs: '1993 to 1995, 1998'."""
    if not values:
        return "none"
    values = sorted(set(values))
    runs, start, prev = [], values[0], values[0]
    for v in values[1:]:
        if v != prev + 1:
            runs.append((start, prev))
            start = v
        prev = v
    runs.append((start, prev))
    return ", ".join(
        label(a) if a == b else f"{label(a)}{sep}{label(b)}" for a, b in runs
    )


def _years(values: list[int]) -> str:
    return f"{_ranges(values)} ({len(set(values))})" if values else "none"


def _months_text(months: list[int]) -> str:
    return (
        ", ".join(MONTH_ABBR[m - 1].capitalize() for m in sorted(set(months))) or "none"
    )


def _md_table(df: pl.DataFrame) -> str:
    if df.is_empty():
        return "_None._\n"
    lines = ["| " + " | ".join(df.columns) + " |", "|" + " --- |" * len(df.columns)]
    for row in df.iter_rows():
        lines.append("| " + " | ".join(str(v).replace("|", "/") for v in row) + " |")
    return "\n".join(lines) + "\n"


def _name_pattern(names: list[str]) -> str:
    """The file name for one file; for several, their names with digits shown as #."""
    if len(names) == 1:
        return names[0]
    return ", ".join(sorted({re.sub(r"\d", "#", n) for n in names}))


def _version(*texts: str) -> str:
    for text in texts:
        m = re.search(
            r"v(?:ersion)?\s*([0-9])\.([0-9])", text or "", flags=re.IGNORECASE
        )
        if m:
            return f"{m.group(1)}.{m.group(2)}"
    return "not recorded"


def _grid(
    lon: np.ndarray, lat: np.ndarray
) -> tuple[float, float, tuple[float, float, float, float]]:
    dx = float(np.median(np.abs(np.diff(lon)))) if lon.size > 1 else float("nan")
    dy = float(np.median(np.abs(np.diff(lat)))) if lat.size > 1 else float("nan")
    extent = (
        lon.min() - dx / 2,
        lon.max() + dx / 2,
        lat.min() - dy / 2,
        lat.max() + dy / 2,
    )
    return dx, dy, tuple(round(float(e), 4) for e in extent)


def _aligned(dx: float, dy: float, extent: tuple[float, float, float, float]) -> bool:
    """True when the cells nest exactly inside the 0.25 degree CHIRPS grid."""

    def on_lines(v: float, step: float) -> bool:
        return abs(v / step - round(v / step)) < 1e-3

    nests = all(on_lines(CHIRPS_GRID, d) for d in (dx, dy))
    return nests and all(on_lines(e, CHIRPS_GRID) for e in extent)


def _extent_text(extent: tuple[float, float, float, float]) -> str:
    w, e, s, n = extent

    def lon(v: float) -> str:
        return f"{abs(v):g}{'W' if v < 0 else 'E'}"

    def lat(v: float) -> str:
        return f"{abs(v):g}{'S' if v < 0 else 'N'}"

    return f"{lon(w)} to {lon(e)}, {lat(s)} to {lat(n)}"


# --------------------------------------------------------------------------- CHIRPS


@dataclass
class Product:
    label: str
    fmt: str
    files: int
    version: str
    variable: str
    frequency: str
    resolution: tuple[float, float]
    extent: tuple[float, float, float, float]
    aligned: bool
    complete: set[int] = field(default_factory=set)  # month indices with full data
    partial: set[int] = field(default_factory=set)  # months with some days only

    def missing(self, start_year: int) -> list[int]:
        """Months without full data from January of start_year to the last full month.

        A partial month after the last full month is the record still running,
        not a gap; it is shown separately as a partial month.
        """
        if not self.complete:
            return []
        first = start_year * 12
        return [
            m for m in range(first, max(self.complete) + 1) if m not in self.complete
        ]


def _months_from_times(times: np.ndarray) -> tuple[str, set[int], set[int]]:
    days = np.unique(times.astype("datetime64[D]"))
    if days.size > 1 and np.median(np.diff(days).astype(int)) <= 1:
        months = days.astype("datetime64[M]")
        counts = Counter(months.tolist())
        complete, partial = set(), set()
        for month, n in counts.items():
            m = np.datetime64(month, "M")
            length = int(
                (
                    (m + np.timedelta64(1, "M")).astype("datetime64[D]")
                    - m.astype("datetime64[D]")
                ).astype(int)
            )
            idx = int(_month_index(np.array([m]))[0])
            (complete if n >= length else partial).add(idx)
        return "daily", complete, partial
    return "monthly", set(_month_index(days).tolist()), set()


def _scan_chirps_netcdf(
    group: list[tuple[Path, Path]], errors: list[str]
) -> Product | None:
    complete, partial, freq, meta = set(), set(), None, None
    for root, path in group:
        try:
            with _open(path) as ds:
                lon, lat = _coord(ds, LON_NAMES), _coord(ds, LAT_NAMES)
                var = next(v for v in ds.data_vars if ds[v].ndim >= 2)
                if meta is None:
                    attrs = " ".join(
                        str(ds.attrs.get(k, "")) for k in ("title", "version", "source")
                    )
                    meta = (
                        var,
                        _version(attrs, ds[var].attrs.get("long_name", ""), path.name),
                        lon,
                        lat,
                    )
                f, c, p = _months_from_times(np.asarray(ds["time"].values))
                freq = freq or f
                complete |= c
                partial |= p
        except Exception as e:  # noqa: BLE001 - every unreadable file is reported
            errors.append(f"{_rel(root, path)}: {type(e).__name__}: {e}")
    if meta is None:
        return None
    var, version, lon, lat = meta
    partial -= complete  # a month split across files counts once it is complete in one
    dx, dy, extent = _grid(lon, lat)
    root, first = group[0]
    return Product(
        label=f"{_rel(root, first.parent)}/{_name_pattern([p.name for _, p in group])}",
        fmt="NetCDF",
        files=len(group),
        version=version,
        variable=var,
        frequency=freq,
        resolution=(dx, dy),
        extent=extent,
        aligned=_aligned(dx, dy, extent),
        complete=complete,
        partial=partial,
    )


def _scan_geotiff_series(
    group: list[tuple[Path, Path]], errors: list[str]
) -> Product | None:
    import rasterio

    months, headers = set(), Counter()
    with rasterio.Env(GDAL_PAM_ENABLED="NO"):  # never write .aux.xml side files
        for root, path in group:
            m = re.search(r"(\d{4})[._-](\d{2})(?!\d)", path.name)
            if not m:
                errors.append(f"{_rel(root, path)}: no year and month in the file name")
                continue
            try:
                with rasterio.open(path) as r:
                    b = r.bounds
                    headers[
                        (
                            str(r.crs),
                            round(r.res[0], 6),
                            round(r.res[1], 6),
                            b.left,
                            b.right,
                            b.bottom,
                            b.top,
                        )
                    ] += 1
            except Exception as e:  # noqa: BLE001
                errors.append(f"{_rel(root, path)}: {type(e).__name__}: {e}")
                continue
            months.add(int(m.group(1)) * 12 + int(m.group(2)) - 1)
    if not headers:
        return None
    (crs, dx, dy, w, e, s, n), _ = headers.most_common(1)[0]
    if len(headers) > 1:
        errors.append(
            f"{_rel(*group[0])} series: {len(headers)} different grids among its files"
        )
    extent = tuple(round(float(v), 4) for v in (w, e, s, n))
    root, first = group[0]
    return Product(
        label=f"{_rel(root, first.parent)}/{_name_pattern([p.name for _, p in group])}",
        fmt=f"GeoTIFF ({crs})",
        files=len(group),
        version=_version(first.name),
        variable="band 1",
        frequency="monthly",
        resolution=(dx, dy),
        extent=extent,
        aligned=_aligned(dx, dy, extent),
        complete=months,
    )


def scan_chirps(
    folders: list[Path], errors: list[str]
) -> tuple[list[Product], Counter]:
    netcdf, tiffs, other = defaultdict(list), defaultdict(list), Counter()
    for root, path in _files(folders):
        ext = path.suffix.lower()
        if ext in NETCDF:
            try:
                with _open(path) as ds:
                    var = next(v for v in ds.data_vars if ds[v].ndim >= 2)
                    key = (path.parent, var, ds[var].shape[-2:])
            except Exception as e:  # noqa: BLE001
                errors.append(f"{_rel(root, path)}: {type(e).__name__}: {e}")
                continue
            netcdf[key].append((root, path))
        elif ext in GEOTIFF:
            tiffs[path.parent].append((root, path))
        else:
            other["GRIB (not read)" if ext in GRIB else (ext or "no extension")] += 1
    products = [_scan_chirps_netcdf(g, errors) for g in netcdf.values()]
    products += [_scan_geotiff_series(g, errors) for g in tiffs.values()]
    return sorted((p for p in products if p), key=lambda p: p.label), other


# --------------------------------------------------------------------------- C3S


@dataclass
class ForecastFile:
    label: str  # folder, relative to its root
    system: str
    system_source: str
    version: str
    variable: str
    fmt: str
    year: int
    month: int
    start_source: str
    members: int | None
    leads: tuple[int, ...]
    units: str = "not recorded"


def _system(attrs: dict, rel_path: Path) -> tuple[str, str]:
    """Forecast centre from the file attributes, else from the folder names below the root."""
    for key in ("GRIB_centre", "centre", "originating_centre"):
        value = str(attrs.get(key, "")).lower()
        if value in CENTRES:
            return CENTRES[value], "file"
    for part in reversed(rel_path.parent.parts):
        for token in re.split(r"[^a-z]+", part.lower()):
            if token in CENTRES:
                return CENTRES[token], "folder name"
    return "unknown", "not recorded"


def _system_version(attrs: dict, folder: Path) -> str:
    for key in ("GRIB_system", "system", "system_version"):
        if key in attrs:
            return f"{attrs[key]} (file)"
    for note in sorted(folder.glob("*.md")):
        m = re.search(
            r"\bsystem\W{0,4}(\d+)",
            note.read_text(encoding="utf-8", errors="replace"),
            re.IGNORECASE,
        )
        if m:
            return f"{m.group(1)} ({note.name})"
    return "not recorded"


def _start_from_name(path: Path) -> tuple[int | None, int | None]:
    year = month = None
    m = re.search(r"(?<!\d)(\d{4})(\d{2})(?!\d)", path.name)
    if m and 1 <= int(m.group(2)) <= 12:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"(?<!\d)(\d{4})(?!\d)", path.name)
    if m:
        year = int(m.group(1))
    folder = path.parent.name.lower()
    m = re.search(r"init_?(\d{1,2})(?!\d)", folder)
    if m and 1 <= int(m.group(1)) <= 12:
        month = int(m.group(1))
    else:
        for i, abbr in enumerate(MONTH_ABBR):
            if re.search(rf"(^|[^a-z]){abbr}([^a-z]|$)", folder):
                month = i + 1
    return year, month


def _leads(ds: xr.Dataset, init: np.datetime64 | None) -> tuple[int, ...]:
    for name in ("forecastMonth", "lead_month", "leadtime_month"):
        if name in ds.coords or name in ds.variables:
            return tuple(int(v) for v in np.atleast_1d(ds[name].values))
    if init is None or "forecast_period" not in ds.coords:
        return ()
    last = init + np.max(np.asarray(ds["forecast_period"].values))
    first_month, leads = init.astype("datetime64[M]"), []
    while (first_month + np.timedelta64(len(leads) + 1, "M")).astype(
        "datetime64[ns]"
    ) <= last:
        leads.append(len(leads) + 1)
    return tuple(leads)


def _scan_forecast_file(root: Path, path: Path) -> list[ForecastFile]:
    with _open(path) as ds:
        attrs = dict(ds.attrs)
        system, system_source = _system(attrs, Path(_rel(root, path)))
        version = _system_version(attrs, path.parent)
        init = None
        for name in ("forecast_reference_time", "time"):
            if (
                name in ds.coords
                and ds[name].size == 1
                and np.issubdtype(ds[name].dtype, np.datetime64)
            ):
                init = np.asarray(ds[name].values).ravel()[0]
                break
        if init is not None:
            year, month, source = int(str(init)[:4]), int(str(init)[5:7]), "file"
        else:
            year, month = _start_from_name(path)
            source = "file name and folder name"
        members = next((ds.sizes[d] for d in MEMBER_DIMS if d in ds.sizes), None)
        leads = _leads(ds, init)
        rows = []
        for var in ds.data_vars:
            if ds[var].ndim < 2:
                continue
            rows.append(
                ForecastFile(
                    label=_rel(root, path.parent),
                    system=system
                    if system_source == "file"
                    else f"{system} ({system_source})",
                    system_source=system_source,
                    version=version,
                    variable=C3S_VARIABLES.get(var, var),
                    units=str(ds[var].attrs.get("units", "not recorded")),
                    fmt="NetCDF",
                    year=year,
                    month=month,
                    start_source=source,
                    members=members,
                    leads=leads,
                )
            )
        return rows


def scan_c3s(
    folders: list[Path], errors: list[str]
) -> tuple[list[ForecastFile], Counter]:
    files, other = [], Counter()
    for root, path in _files(folders):
        ext = path.suffix.lower()
        if ext not in NETCDF:
            other["GRIB (not read)" if ext in GRIB else (ext or "no extension")] += 1
            continue
        try:
            found = _scan_forecast_file(root, path)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{_rel(root, path)}: {type(e).__name__}: {e}")
            continue
        for f in found:
            if f.year is None or f.month is None:
                errors.append(
                    f"{_rel(root, path)}: start year or month could not be found"
                )
            else:
                files.append(f)
    return files, other


# --------------------------------------------------------------------------- requirement check


def _base_system(name: str) -> str:
    return name.split(" (")[0]


def missing_items(
    products: list[Product], forecasts: list[ForecastFile], season: config.Season
) -> list[str]:
    """What is missing for one season, against seasons.yaml."""
    items = []
    start = season.record_start_year
    complete = [p for p in products if p.complete and not p.missing(start)]
    if not products:
        items.append("CHIRPS: no readable CHIRPS files.")
    elif not complete:
        items.append(f"CHIRPS: no product is complete from {start}-01.")
    for p in products:
        gaps = p.missing(start)
        if gaps:
            items.append(
                f"CHIRPS {p.label}: {len(gaps)} months missing since {start}-01: {_ranges(gaps, _month_label)}."
            )

    h0, h1 = season.hindcast_period
    hindcast = set(range(h0, h1 + 1))
    by_system = defaultdict(list)
    for f in forecasts:
        by_system[_base_system(f.system)].append(f)
    if not by_system:
        items.append("C3S: no readable forecast files.")
    for system, files in sorted(by_system.items()):
        for variable in season.c3s_variables:
            vfiles = [f for f in files if f.variable == variable]
            if not vfiles:
                items.append(f"C3S {system}: no {variable} files.")
                continue
            for month in season.start_months:
                years = {f.year for f in vfiles if f.month == month}
                if not years & hindcast:
                    items.append(
                        f"C3S {system} {variable}: start month {_months_text([month])} missing."
                    )
                elif hindcast - years:
                    gaps = sorted(hindcast - years)
                    items.append(
                        f"C3S {system} {variable}, start {_months_text([month])}: "
                        f"hindcast years missing: {_ranges(gaps)}."
                    )
            for month in season.start_months:
                leads = {max(f.leads) for f in vfiles if f.month == month and f.leads}
                needed = _needed_lead(month, season)
                if leads and min(leads) < needed:
                    items.append(
                        f"C3S {system} {variable}, start {_months_text([month])}: lead months reach "
                        f"{min(leads)}, but {needed} are needed to reach {_months_text([season.months[-1]])}."
                    )
            if not any(f.leads for f in vfiles):
                items.append(
                    f"C3S {system} {variable}: lead months not recorded in the files."
                )
            no_members = sorted({f.month for f in vfiles if f.members is None})
            if no_members:
                items.append(
                    f"C3S {system} {variable}: no ensemble members in the files for start "
                    f"{_months_text(no_members)}; all members are required."
                )
            unversioned = sorted(
                {f.month for f in vfiles if f.version == "not recorded"}
            )
            if unversioned:
                items.append(
                    f"C3S {system} {variable}: system version not recorded for start "
                    f"{_months_text(unversioned)}; it must be recorded with every calibration."
                )
    return items


def _needed_lead(start_month: int, season: config.Season) -> int:
    """Lead month (1 = start month) of the last season month after a start."""
    last = season.months[-1]
    return (last - start_month) % 12 + 1


# --------------------------------------------------------------------------- report


def _hindcast_end(seasons: dict[str, config.Season]) -> int:
    ends = {s.hindcast_period[1] for s in seasons.values()}
    if len(ends) != 1:
        raise config.ConfigError(
            f"Seasons in seasons.yaml disagree on the hindcast end year: {sorted(ends)}"
        )
    return ends.pop()


def _chirps_table(products: list[Product], start: int) -> pl.DataFrame:
    rows = []
    for p in products:
        months = p.complete | p.partial
        gaps = p.missing(start)
        rows.append(
            {
                "Product": f"`{p.label}`",
                "Version": p.version,
                "Format": p.fmt,
                "Files": p.files,
                "Data": f"{p.frequency}, `{p.variable}`",
                "Resolution": f"{p.resolution[0]:g} x {p.resolution[1]:g} deg",
                "Extent": _extent_text(p.extent),
                "Nests in 0.25 deg grid": "yes" if p.aligned else "no",
                "First month": _month_label(min(months)) if months else "none",
                "Last month": _month_label(max(months)) if months else "none",
                f"Missing since {start}-01": f"{len(gaps)}: {_ranges(gaps, _month_label)}"
                if gaps
                else "0",
                "Partial months": _ranges(sorted(p.partial), _month_label)
                if p.partial
                else "none",
            }
        )
    return pl.DataFrame(rows)


def _c3s_tables(
    forecasts: list[ForecastFile], hindcast_end: int
) -> tuple[pl.DataFrame, pl.DataFrame]:
    groups = defaultdict(list)
    for f in forecasts:
        groups[(_base_system(f.system), f.variable)].append(f)
    summary = []
    for (system, variable), files in sorted(groups.items()):
        hind = [f for f in files if f.year <= hindcast_end]
        real = [f for f in files if f.year > hindcast_end]

        def members(fs: list[ForecastFile]) -> str:
            counts = sorted(
                {f.members for f in fs}, key=lambda m: -1 if m is None else m
            )
            return (
                ", ".join(
                    "no member dimension" if m is None else str(m) for m in counts
                )
                or "-"
            )

        summary.append(
            {
                "System": system,
                "Identified from": ", ".join(sorted({f.system_source for f in files})),
                "Version": "; ".join(sorted({f.version for f in files})),
                "Variable": variable,
                "Units": ", ".join(sorted({f.units for f in files})),
                "Format": ", ".join(sorted({f.fmt for f in files})),
                "Start months": _months_text([f.month for f in files]),
                f"Hindcast years (to {hindcast_end})": _years([f.year for f in hind]),
                f"Real-time years (from {hindcast_end + 1})": _years(
                    [f.year for f in real]
                ),
                "Members, hindcast": members(hind),
                "Members, real-time": members(real),
                "Lead months": (
                    _ranges(sorted({lead for f in files for lead in f.leads}), sep="-")
                    if any(f.leads for f in files)
                    else "not recorded"
                ),
            }
        )
    detail_groups = defaultdict(list)
    for f in forecasts:
        detail_groups[(_base_system(f.system), f.variable, f.month, f.label)].append(f)
    detail = []
    for (system, variable, month, label), files in sorted(detail_groups.items()):
        leads = sorted({lead for f in files for lead in f.leads})
        last_month = [(month + lead - 2) % 12 + 1 for lead in leads]
        detail.append(
            {
                "System": system,
                "Variable": variable,
                "Start month": _months_text([month]),
                "Start taken from": ", ".join(sorted({f.start_source for f in files})),
                "Folder": f"`{label}`",
                "Version": "; ".join(sorted({f.version for f in files})),
                "Files": len(files),
                "Years": _years([f.year for f in files]),
                "Members by year": "; ".join(
                    f"{'none' if m is None else m}: {_ranges(sorted(f.year for f in files if f.members == m))}"
                    for m in sorted(
                        {f.members for f in files}, key=lambda m: -1 if m is None else m
                    )
                ),
                "Lead months": (
                    f"{_ranges(leads, sep='-')} ({_months_text(last_month[:1])} to {_months_text(last_month[-1:])})"
                    if leads
                    else "not recorded"
                ),
            }
        )
    return pl.DataFrame(summary), pl.DataFrame(detail)


def _other_text(other: Counter) -> str:
    return ", ".join(f"{ext}: {n}" for ext, n in sorted(other.items())) or "none"


def render(
    chirps_dirs: list[Path],
    c3s_dirs: list[Path],
    products: list[Product],
    chirps_other: Counter,
    forecasts: list[ForecastFile],
    c3s_other: Counter,
    seasons: dict[str, config.Season],
    errors: list[str],
    files_checked: int,
    generated: dt.datetime,
) -> str:
    start = min(s.record_start_year for s in seasons.values())
    hindcast_end = _hindcast_end(seasons)
    summary, detail = _c3s_tables(forecasts, hindcast_end)
    out = [
        "# Data inventory",
        "",
        (
            f"Generated by `python -m seasonal.data.inventory` on {generated:%Y-%m-%d %H:%M} UTC. "
            "Do not edit by hand; rerun the command instead."
        ),
        "",
        "Folders read (read-only):",
        "",
        *[f"- CHIRPS: `{d}`" for d in chirps_dirs],
        *[f"- C3S: `{d}`" for d in c3s_dirs],
        "",
        (
            f"Nothing was downloaded or modified: the size and modification time of all {files_checked} files "
            "in these folders were recorded before and after the scan, and none changed and none was added. "
            "Only file headers and coordinates were read."
        ),
        "",
        "## CHIRPS",
        "",
        (
            f"Months are counted from {start}-01 (`record_start_year` in `config/seasons.yaml`). "
            "For daily files a month counts as present only when every day is there. "
            "'Nests in 0.25 deg grid' means the cells fit exactly inside the 0.25 degree CHIRPS analysis grid."
        ),
        "",
        _md_table(_chirps_table(products, start)),
        f"Other files in the CHIRPS folders, not read: {_other_text(chirps_other)}.",
        "",
        "## C3S",
        "",
        (
            f"Years up to {hindcast_end} are counted as hindcast and later years as real-time "
            "(`hindcast_period` in `config/seasons.yaml`). 'Identified from' says whether the system was named "
            "in the file itself or only in its folder name. A version marked with a file name comes from that "
            "provenance note in the folder, not from the data file. Lead month 1 is the start month. "
            "For daily data a lead month is counted only when the forecast covers the whole month; "
            "where the file has a lead-month coordinate, its values are shown as they are."
        ),
        "",
        "### Per system and variable",
        "",
        _md_table(summary),
        "### Per start month",
        "",
        _md_table(detail),
        f"Other files in the C3S folders, not read: {_other_text(c3s_other)}.",
        "",
    ]
    if errors:
        out += ["## Files that could not be read", "", *[f"- {e}" for e in errors], ""]
    out += ["## Missing against the requirement", ""]
    for season in seasons.values():
        h0, h1 = season.hindcast_period
        out += [
            f"### {season.name}",
            "",
            (
                f"Required: CHIRPS complete from {season.record_start_year}-01; from each C3S system "
                f"{' and '.join(season.c3s_variables)}, start months {_months_text(list(season.start_months))}, "
                f"hindcast years {h0} to {h1}, and lead months reaching {_months_text([season.months[-1]])}."
            ),
            "",
        ]
        systems = sorted({_base_system(f.system) for f in forecasts})
        out.append(
            f"- C3S systems found: {len(systems)} ({', '.join(systems) or 'none'})."
        )
        out += [f"- {item}" for item in missing_items(products, forecasts, season)]
        out.append("")
    return "\n".join(out)


def run(
    chirps_dirs: list[Path],
    c3s_dirs: list[Path],
    seasons: dict[str, config.Season],
    output: Path,
) -> str:
    """Scan the folders, check nothing changed, and write the report."""
    folders = [*chirps_dirs, *c3s_dirs]
    out_resolved = output.resolve()
    for folder in folders:
        if out_resolved.is_relative_to(folder.resolve()):
            raise config.ConfigError(
                f"The report would be written inside a read-only data folder: {output}"
            )
    before = snapshot(folders)
    errors: list[str] = []
    products, chirps_other = scan_chirps(chirps_dirs, errors)
    forecasts, c3s_other = scan_c3s(c3s_dirs, errors)
    changes = compare_snapshots(before, snapshot(folders))
    if changes:
        raise RuntimeError(
            "The data folders changed during the scan:\n" + "\n".join(changes)
        )
    text = render(
        chirps_dirs,
        c3s_dirs,
        products,
        chirps_other,
        forecasts,
        c3s_other,
        seasons,
        errors,
        len(before),
        dt.datetime.now(dt.UTC),
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8")
    return text


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--output", type=Path, default=config.REPO_ROOT / "docs" / "data_inventory.md"
    )
    args = parser.parse_args(argv)
    config.load_env()
    run(
        config.data_folders(config.CHIRPS_DIR_VAR),
        config.data_folders(config.C3S_DIR_VAR),
        config.seasons(),
        args.output,
    )
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
