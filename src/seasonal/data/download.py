"""Downloads of the approved list (docs/download_list.md) into <SEASONAL_DATA_DIR>/raw/.

Run as ``python -m seasonal.data.download <dataset> --first YYYY-MM --last YYYY-MM``
with dataset ``chirps``, ``chirps_prelim``, ``ersst``, ``era5`` or ``boundaries``,
or ``python -m seasonal.data.download c3s --domain <key> --season <key>``.

``c3s`` fetches the C3S monthly-mean rainfall of every system in models.yaml
``c3s.systems`` and the SST of ``c3s.sst_systems``, all ensemble members, for
the season's start months, in as few requests as the catalogue allows: the
Climate Data Store queues every request for hours, whatever its size.

- Rainfall: one request per system version, holding the hindcast and the
  real-time years and every start month that version is used for. Start
  months whose catalogue offers different years get their own request, so
  that every requested (year, start month) exists. The lead months are those
  any of the request's start months needs; the reader keeps each start
  month's own.
- SST: one request per start month, hindcast and real-time years together;
  all start months in one would be a file of about 3 GB.

The years come from the Climate Data Store catalogue, saved with the
receipts; the download uses the newest catalogue already saved, so that a
restarted download makes the same requests (``--refresh-catalogue`` fetches
today's). ``--plan`` lists the requests without downloading anything.

``chirps_prelim`` is the CHIRPS v3.0 global preliminary monthly GeoTIFF, used
only for observed months of an issue whose final file is not out yet
(methodology, Preliminary CHIRPS, decisions of 2026-12-30).

- Each file is written under a temporary name and renamed only when complete;
  its size is checked against the server's Content-Length.
- A receipt per file (URL or request, bytes, SHA-256, server date, retrieval
  time) is kept in ``receipts.json`` in the dataset's folder. A file that
  matches its receipt is not downloaded again, so a run can be repeated after
  an interruption.
- Nothing is written outside ``<SEASONAL_DATA_DIR>/raw/``.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from seasonal import config

USER_AGENT = "seasonal-forecast-client"
CHIRPS_URL = "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/monthly/africa/tifs/chirps-v3.0.{y}.{m}.tif"
CHIRPS_PRELIM_URL = "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/prelim/monthly/global/tifs/chirps-v3.0.{y}.{m}.tif"
ERSST_URL = "https://www.ncei.noaa.gov/pub/data/cmb/ersst/v5/netcdf/ersst.v5.{y}{m}.nc"
C3S_CATALOGUE_URL = (
    "https://cds.climate.copernicus.eu/api/catalogue/v1/collections/"
    "{dataset}/constraints.json"
)
C3S_VARIABLES = {"rainfall": "total_precipitation", "sst": "sea_surface_temperature"}
C3S_MAX_LEAD = 6
GEOBOUNDARIES_API = "https://www.geoboundaries.org/api/current/gbOpen/{iso3}/{adm}/"
ERA5_DATASETS = {
    "pl": (
        "reanalysis-era5-pressure-levels-monthly-means",
        "u_component_of_wind",
        ["200", "850"],
    ),
    "sl": (
        "reanalysis-era5-single-levels-monthly-means",
        "mean_sea_level_pressure",
        None,
    ),
}


def raw_dir(data_dir: Path | None = None) -> Path:
    return (data_dir or config.data_dir()) / "raw"


def month_range(first: str, last: str) -> list[tuple[str, str]]:
    """(year, month) strings from first to last, both 'YYYY-MM', inclusive."""
    y, m = (int(v) for v in first.split("-"))
    y1, m1 = (int(v) for v in last.split("-"))
    if (y, m) > (y1, m1):
        raise ValueError(f"First month {first} is after last month {last}.")
    out = []
    while (y, m) <= (y1, m1):
        out.append((f"{y:04d}", f"{m:02d}"))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class Receipts:
    """receipts.json of one dataset folder, safe to update from several threads."""

    def __init__(self, folder: Path):
        self.path = folder / "receipts.json"
        self.lock = threading.Lock()
        self.items: dict[str, dict] = (
            json.loads(self.path.read_text()) if self.path.exists() else {}
        )

    def matches(self, dest: Path) -> bool:
        rec = self.items.get(dest.name)
        return (
            bool(rec)
            and dest.exists()
            and dest.stat().st_size == rec["bytes"]
            and sha256(dest) == rec["sha256"]
        )

    def add(self, dest: Path, receipt: dict) -> None:
        with self.lock:
            if self.path.exists():
                self.items = {**json.loads(self.path.read_text()), **self.items}
            self.items[dest.name] = receipt
            tmp = self.path.with_suffix(".json.part")
            tmp.write_text(json.dumps(dict(sorted(self.items.items())), indent=1))
            # On Windows a scanner can hold the file for a moment; retry before failing.
            for attempt in range(10):
                try:
                    tmp.replace(self.path)
                    break
                except PermissionError:
                    if attempt == 9:
                        raise
                    time.sleep(0.5)


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


RATE_LIMIT_TRIES = 6


def _open_politely(request: urllib.request.Request):
    """urlopen that waits and tries again when the server answers 429 Too Many Requests."""
    for attempt in range(RATE_LIMIT_TRIES):
        try:
            return urllib.request.urlopen(request, timeout=120)
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == RATE_LIMIT_TRIES - 1:
                raise
            retry_after = e.headers.get("Retry-After", "")
            wait = int(retry_after) if retry_after.isdigit() else 15 * 2**attempt
            time.sleep(min(wait, 300))
    raise AssertionError("unreachable")


def fetch(url: str, dest: Path, receipts: Receipts) -> str:
    """Download url to dest unless dest matches its receipt; returns what happened."""
    if receipts.matches(dest):
        return "kept"
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with (
        _open_politely(request) as response,
        part.open("wb") as out,
    ):
        expected = response.headers.get("Content-Length")
        last_modified = response.headers.get("Last-Modified")
        while block := response.read(1 << 20):
            out.write(block)
    size = part.stat().st_size
    if expected is not None and size != int(expected):
        part.unlink()
        raise OSError(f"{url}: got {size} bytes, server said {expected}")
    part.replace(dest)
    receipts.add(
        dest,
        {
            "url": url,
            "bytes": size,
            "sha256": sha256(dest),
            "http_last_modified": last_modified,
            "retrieved_utc": _now(),
        },
    )
    return "downloaded"


def _run(
    jobs: list[tuple[str, Path]], receipts: Receipts, workers: int
) -> dict[str, int]:
    counts = {"downloaded": 0, "kept": 0, "failed": 0}
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        futures = {
            pool.submit(fetch, url, dest, receipts): (url, dest) for url, dest in jobs
        }
        for future in concurrent.futures.as_completed(futures):
            url, _ = futures[future]
            try:
                counts[future.result()] += 1
            except (OSError, urllib.error.URLError) as e:
                counts["failed"] += 1
                print(f"FAILED {url}: {e}")
    return counts


def download_chirps(
    first: str, last: str, data_dir: Path | None = None, workers: int = 4
) -> dict[str, int]:
    folder = raw_dir(data_dir) / "chirps_v3" / "africa_monthly"
    jobs = [
        (CHIRPS_URL.format(y=y, m=m), folder / f"chirps-v3.0.{y}.{m}.tif")
        for y, m in month_range(first, last)
    ]
    return _run(jobs, Receipts(folder), workers)


def chirps_prelim_dir(data_dir: Path | None = None) -> Path:
    return raw_dir(data_dir) / "chirps_v3" / "prelim_global_monthly"


def download_chirps_prelim(
    first: str, last: str, data_dir: Path | None = None, workers: int = 2
) -> dict[str, int]:
    folder = chirps_prelim_dir(data_dir)
    jobs = [
        (CHIRPS_PRELIM_URL.format(y=y, m=m), folder / f"chirps-v3.0.{y}.{m}.tif")
        for y, m in month_range(first, last)
    ]
    return _run(jobs, Receipts(folder), workers)


def download_ersst(
    first: str, last: str, data_dir: Path | None = None, workers: int = 4
) -> dict[str, int]:
    folder = raw_dir(data_dir) / "ersst_v5"
    jobs = [
        (ERSST_URL.format(y=y, m=m), folder / f"ersst.v5.{y}{m}.nc")
        for y, m in month_range(first, last)
    ]
    return _run(jobs, Receipts(folder), workers)


def download_boundaries(
    iso3: str, adm: str = "ADM0", data_dir: Path | None = None
) -> dict[str, int]:
    folder = raw_dir(data_dir) / "boundaries"
    folder.mkdir(parents=True, exist_ok=True)
    api = GEOBOUNDARIES_API.format(iso3=iso3, adm=adm)
    request = urllib.request.Request(api, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        meta = json.loads(response.read())
    (folder / f"geoBoundaries-{iso3}-{adm}.metadata.json").write_text(
        json.dumps(meta, indent=1)
    )
    receipts = Receipts(folder)
    return _run(
        [(meta["gjDownloadURL"], folder / f"geoBoundaries-{iso3}-{adm}.geojson")],
        receipts,
        1,
    )


def era5_request(
    kind: str, years: list[str], months: list[str], area: dict
) -> tuple[str, dict]:
    """The Climate Data Store dataset name and request for the given months of each year."""
    dataset, variable, levels = ERA5_DATASETS[kind]
    request = {
        "product_type": ["monthly_averaged_reanalysis"],
        "variable": [variable],
        "year": years,
        "month": months,
        "time": ["00:00"],
        "area": [area["north"], area["west"], area["south"], area["east"]],
        "data_format": "grib",
        "download_format": "unarchived",
    }
    if levels:
        request["pressure_level"] = levels
    return dataset, request


def grib_messages(path: Path) -> int:
    import eccodes

    n = 0
    with path.open("rb") as f:
        while (gid := eccodes.codes_grib_new_from_file(f)) is not None:
            eccodes.codes_release(gid)
            n += 1
    return n


def _era5_one(
    kind: str,
    years: list[str],
    months: list[str],
    area: dict,
    dest: Path,
    receipts: Receipts,
) -> str:
    if receipts.matches(dest):
        return "kept"
    import cdsapi

    dataset, request = era5_request(kind, years, months, area)
    part = dest.with_name(dest.name + ".part")
    cdsapi.Client(quiet=True, progress=False).retrieve(dataset, request, str(part))
    levels = ERA5_DATASETS[kind][2]
    expected = len(years) * len(months) * (len(levels) if levels else 1)
    found = grib_messages(part)
    if found != expected:
        part.unlink()
        raise OSError(f"{dest.name}: {found} GRIB messages, expected {expected}")
    part.replace(dest)
    receipts.add(
        dest,
        {
            "dataset": dataset,
            "request": request,
            "bytes": dest.stat().st_size,
            "sha256": sha256(dest),
            "grib_messages": found,
            "retrieved_utc": _now(),
        },
    )
    return "downloaded"


def era5_groups(first: str, last: str) -> list[tuple[list[str], list[str]]]:
    """Requests as (years, months): runs of whole years together, a partial year alone.

    Few large requests, because the Climate Data Store queues every request and
    allows only one queued request per dataset at a time.
    """
    by_year: dict[str, list[str]] = {}
    for y, m in month_range(first, last):
        by_year.setdefault(y, []).append(m)
    whole = [f"{m:02d}" for m in range(1, 13)]
    groups: list[tuple[list[str], list[str]]] = []
    for year, months in by_year.items():
        if months == whole and groups and groups[-1][1] == whole:
            groups[-1][0].append(year)
        else:
            groups.append(([year], months))
    return groups


def era5_file_name(kind: str, years: list[str]) -> str:
    span = years[0] if len(years) == 1 else f"{years[0]}-{years[-1]}"
    return f"era5_{kind}_{span}.grib"


def download_era5(
    first: str,
    last: str,
    area: dict,
    data_dir: Path | None = None,
    kinds: tuple[str, ...] = tuple(ERA5_DATASETS),
) -> dict[str, int]:
    """One request at a time per dataset: the Climate Data Store refuses more."""
    folder = raw_dir(data_dir) / "era5"
    folder.mkdir(parents=True, exist_ok=True)
    receipts = Receipts(folder)
    counts = {"downloaded": 0, "kept": 0, "failed": 0}
    for kind in kinds:
        for years, months in era5_groups(first, last):
            dest = folder / era5_file_name(kind, years)
            try:
                result = _era5_one(kind, years, months, area, dest, receipts)
                counts[result] += 1
                print(f"{result} {dest.name}", flush=True)
            except Exception as e:  # noqa: BLE001 - one failed request must not stop the others
                counts["failed"] += 1
                print(f"FAILED {dest.name}: {type(e).__name__}: {e}", flush=True)
    return counts


ERA5_MONTHS_DIR = "era5_monthly"


def era5_month_file(kind: str, months: list[tuple[str, str]]) -> str:
    """era5_<kind>_YYYYMM[-YYYYMM].grib: the scheduled run's months, named by
    month so that a later month of the same year is a file of its own."""
    first, last = "".join(months[0]), "".join(months[-1])
    return (
        f"era5_{kind}_{first}.grib"
        if first == last
        else f"era5_{kind}_{first}-{last}.grib"
    )


def download_era5_months(
    first: str,
    last: str,
    area: dict,
    data_dir: Path | None = None,
    kinds: tuple[str, ...] = tuple(ERA5_DATASETS),
) -> dict:
    """ERA5 monthly means of a few months for the index table (download list,
    section 9): one request per kind and year, into raw/era5_monthly/. Returns
    the counts and the files by kind; a failed request (a month not yet
    offered) is counted, never raised."""
    folder = raw_dir(data_dir) / ERA5_MONTHS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    receipts = Receipts(folder)
    out: dict = {"downloaded": 0, "kept": 0, "failed": 0, "files": {}}
    by_year: dict[str, list[tuple[str, str]]] = {}
    for y, m in month_range(first, last):
        by_year.setdefault(y, []).append((y, m))
    for kind in kinds:
        out["files"][kind] = []
        for year, months in by_year.items():
            dest = folder / era5_month_file(kind, months)
            try:
                result = _era5_one(
                    kind, [year], [m for _, m in months], area, dest, receipts
                )
                out[result] += 1
                out["files"][kind].append(dest)
                print(f"{result} {dest.name}", flush=True)
            except Exception as e:  # noqa: BLE001 - recorded; the caller decides
                out["failed"] += 1
                print(f"FAILED {dest.name}: {type(e).__name__}: {e}", flush=True)
    return out


# ---------------------------------------------------------------- C3S


def c3s_dir(data_dir: Path | None = None) -> Path:
    return raw_dir(data_dir) / "c3s"


def c3s_leads(season_months: list[int], start_month: int) -> list[int]:
    """Lead months (1 = the start month) of the season months still to come.

    A start month before the season covers the whole season; a start month
    inside it covers that month and the rest.
    """
    months = list(season_months)
    if start_month in months:
        months = months[months.index(start_month) :]
    leads = [(m - start_month) % 12 + 1 for m in months]
    if max(leads) > C3S_MAX_LEAD:
        raise ValueError(
            f"Start month {start_month} would need lead {max(leads)}; C3S goes to {C3S_MAX_LEAD}."
        )
    return leads


def c3s_area(bounds: dict, margin: float = 0.0) -> list[float]:
    """Climate Data Store area [north, west, south, east]; east is taken past 180 when the box crosses it."""
    west, east = bounds["west"] - margin, bounds["east"] + margin
    if east < west:
        east += 360
    return [bounds["north"] + margin, west, bounds["south"] - margin, east]


def fetch_c3s_catalogue(dataset: str, folder: Path) -> Path:
    """Save today's catalogue of the dataset, as the record of which years were on offer."""
    dest = folder / f"catalogue_{dt.date.today().isoformat()}.json"
    if not dest.exists():
        fetch(C3S_CATALOGUE_URL.format(dataset=dataset), dest, Receipts(folder))
    return dest


def c3s_years(
    catalogue: list[dict], centre: str, system: str, variable: str, start_month: int
) -> list[int]:
    """Years the catalogue offers monthly means for, for this system and start month."""
    years: set[int] = set()
    for entry in catalogue:
        if (
            centre in entry.get("originating_centre", [])
            and system in entry.get("system", [])
            and variable in entry.get("variable", [])
            and "monthly_mean" in entry.get("product_type", [])
            and f"{start_month:02d}" in entry.get("month", [])
        ):
            years |= {int(y) for y in entry.get("year", [])}
    return sorted(years)


@dataclass(frozen=True)
class C3sJob:
    key: str
    centre: str
    system: str
    variable: str  # rainfall or sst
    start_months: list[int]
    years: list[int]
    leads: list[int]
    area: list[float]
    dest: Path

    def request(self) -> dict:
        return {
            "originating_centre": self.centre,
            "system": self.system,
            "variable": [C3S_VARIABLES[self.variable]],
            "product_type": ["monthly_mean"],
            "year": [str(y) for y in self.years],
            "month": [f"{m:02d}" for m in self.start_months],
            "leadtime_month": [str(v) for v in self.leads],
            "data_format": "grib",
            "area": self.area,
        }


def c3s_file_name(
    key: str, system: str, variable: str, starts: list[int], years: list[int]
) -> str:
    months = "+".join(f"{m:02d}" for m in starts)
    span = f"{years[0]}-{years[-1]}" if len(years) > 1 else f"{years[0]}"
    return f"{key}_s{system}_{variable}_start{months}_{span}.grib"


def c3s_plan(
    domain: config.Domain,
    season: config.Season,
    catalogue: list[dict],
    data_dir: Path | None = None,
    settings: config.C3sSettings | None = None,
) -> tuple[list[C3sJob], list[str]]:
    """The requests for the season's start months, and notes on what the catalogue lacks."""
    settings = settings or config.c3s_settings()
    folder = c3s_dir(data_dir)
    h0, h1 = season.hindcast_period
    bounds = {k: getattr(domain, k) for k in ("south", "north", "west", "east")}
    rain_area = c3s_area(bounds, settings.rainfall_margin)
    sst_area = c3s_area(settings.sst_area)
    jobs: list[C3sJob] = []
    notes: list[str] = []
    for sys_ in settings.systems.values():
        variables = ["rainfall"] + (["sst"] if sys_.key in settings.sst_systems else [])
        for variable in variables:
            # (system, years[, start]) -> start months, in season order
            groups: dict[tuple, list[int]] = {}
            for start in season.start_months:
                if start not in sys_.systems:
                    if variable == "rainfall":
                        notes.append(
                            f"{sys_.key}: no system for start month {start} in models.yaml"
                        )
                    continue
                system = sys_.systems[start]
                offered = c3s_years(
                    catalogue, sys_.centre, system, C3S_VARIABLES[variable], start
                )
                years = tuple(y for y in offered if y >= h0)
                missing = sorted(set(range(h0, h1 + 1)) - set(years))
                if missing:
                    notes.append(
                        f"{sys_.key} system {system} {variable} start {start:02d}: hindcast lacks {missing}"
                    )
                if not years:
                    continue
                group = (system, years) + ((start,) if variable == "sst" else ())
                groups.setdefault(group, []).append(start)
            for (system, years, *_), starts in groups.items():
                leads = sorted(
                    {v for s in starts for v in c3s_leads(list(season.months), s)}
                )
                name = c3s_file_name(sys_.key, system, variable, starts, list(years))
                jobs.append(
                    C3sJob(
                        key=sys_.key,
                        centre=sys_.centre,
                        system=system,
                        variable=variable,
                        start_months=starts,
                        years=list(years),
                        leads=leads,
                        area=sst_area if variable == "sst" else rain_area,
                        dest=folder / sys_.key / variable / name,
                    )
                )
    return jobs, notes


def c3s_count_check(
    name: str,
    counts: dict[tuple[int, int, int], int],
    years: list[int],
    start_months: list[int],
    leads: list[int],
) -> dict:
    """counts: GRIB messages per (year, start month, lead). Every requested one
    must be there, with the same number of members at every lead of a start."""
    want = {(y, m, v) for y in years for m in start_months for v in leads}
    if set(counts) != want:
        missing = sorted(want - set(counts))[:6]
        extra = sorted(set(counts) - want)[:6]
        raise OSError(
            f"{name}: (year, start month, lead) missing {missing}, unexpected {extra}"
        )
    members: dict[str, dict[str, int]] = {}
    uneven = {}
    for m in start_months:
        for y in years:
            n = {counts[(y, m, v)] for v in leads}
            if len(n) > 1:
                uneven[f"{y}-{m:02d}"] = sorted(n)
            else:
                members.setdefault(f"{m:02d}", {})[str(y)] = n.pop()
    if uneven:
        raise OSError(f"{name}: member counts differ between leads in {uneven}")
    return {"grib_messages": sum(counts.values()), "members_by_year": members}


def c3s_grib_check(
    path: Path, years: list[int], start_months: list[int], leads: list[int]
) -> dict:
    """Read the start date and lead of every GRIB message and check them."""
    import collections

    import eccodes

    counts: collections.Counter = collections.Counter()
    with path.open("rb") as f:
        while (gid := eccodes.codes_grib_new_from_file(f)) is not None:
            try:
                date = eccodes.codes_get(gid, "indexingDate")
            except eccodes.KeyValueNotFoundError:
                date = eccodes.codes_get(gid, "dataDate")
            lead = eccodes.codes_get(gid, "forecastMonth")
            d = str(date)
            counts[(int(d[:4]), int(d[4:6]), int(lead))] += 1
            eccodes.codes_release(gid)
    return c3s_count_check(path.name, counts, years, start_months, leads)


def _c3s_one(job: C3sJob, dataset: str, receipts: Receipts) -> str:
    if receipts.matches(job.dest):
        return "kept"
    import cdsapi

    job.dest.parent.mkdir(parents=True, exist_ok=True)
    part = job.dest.with_name(job.dest.name + ".part")
    request = job.request()
    cdsapi.Client(quiet=True, progress=False).retrieve(dataset, request, str(part))
    try:
        found = c3s_grib_check(part, job.years, job.start_months, job.leads)
    except Exception:
        part.replace(job.dest.with_name(job.dest.name + ".rejected"))
        raise
    part.replace(job.dest)
    receipts.add(
        job.dest,
        {
            "dataset": dataset,
            "request": request,
            "bytes": job.dest.stat().st_size,
            "sha256": sha256(job.dest),
            **found,
            "retrieved_utc": _now(),
        },
    )
    return "downloaded"


def download_c3s(
    domain: config.Domain,
    season: config.Season,
    data_dir: Path | None = None,
    plan_only: bool = False,
    only: tuple[str, ...] = (),
    refresh_catalogue: bool = False,
) -> dict[str, int]:
    """One request at a time, as the Climate Data Store asks."""
    settings = config.c3s_settings()
    folder = c3s_dir(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    saved = sorted(folder.glob("catalogue_*.json"))
    if saved and not refresh_catalogue:
        catalogue_path = saved[-1]
    else:
        catalogue_path = fetch_c3s_catalogue(settings.dataset, folder)
    print(f"catalogue: {catalogue_path.name}")
    catalogue = json.loads(catalogue_path.read_text(encoding="utf-8"))
    jobs, notes = c3s_plan(domain, season, catalogue, data_dir, settings)
    if only:
        jobs = [j for j in jobs if j.key in only]
    for note in notes:
        print(f"note: {note}")
    counts = {"downloaded": 0, "kept": 0, "failed": 0, "planned": len(jobs)}
    receipts: dict[Path, Receipts] = {}
    for job in jobs:
        rel = job.dest.relative_to(folder)
        if plan_only:
            print(
                f"plan {rel}: {len(job.years)} years, start months "
                f"{job.start_months}, leads {job.leads}, area {job.area}"
            )
            continue
        r = receipts.setdefault(job.dest.parent, Receipts(job.dest.parent))
        try:
            result = _c3s_one(job, settings.dataset, r)
            counts[result] += 1
            print(f"{result} {rel} {_now()}", flush=True)
        except Exception as e:  # noqa: BLE001 - one failed request must not stop the others
            counts["failed"] += 1
            print(f"FAILED {rel}: {type(e).__name__}: {e}", flush=True)
    return counts


def c3s_realtime_jobs(
    domain: config.Domain,
    season: config.Season,
    year: int,
    start_month: int,
    data_dir: Path | None = None,
    settings: config.C3sSettings | None = None,
) -> list[C3sJob]:
    """The monthly real-time rainfall requests (decision of 2027-01-02): for each
    configured system with a system for the start month, the season year and
    that start month only, with the leads the season needs. The system is the
    configured one: a new system at a centre needs its own hindcast first."""
    settings = settings or config.c3s_settings()
    if start_month not in season.start_months:
        raise ValueError(
            f"start month {start_month} is not one of {season.start_months}"
        )
    h0, h1 = season.hindcast_period
    if h0 <= year <= h1:
        raise ValueError(f"{year} is a hindcast year")
    bounds = {k: getattr(domain, k) for k in ("south", "north", "west", "east")}
    area = c3s_area(bounds, settings.rainfall_margin)
    leads = c3s_leads(list(season.months), start_month)
    folder = c3s_dir(data_dir)
    jobs = []
    for sys_ in settings.systems.values():
        if start_month not in sys_.systems:
            continue
        system = sys_.systems[start_month]
        name = c3s_file_name(sys_.key, system, "rainfall", [start_month], [year])
        jobs.append(
            C3sJob(
                key=sys_.key,
                centre=sys_.centre,
                system=system,
                variable="rainfall",
                start_months=[start_month],
                years=[year],
                leads=leads,
                area=area,
                dest=folder / sys_.key / "rainfall" / name,
            )
        )
    return jobs


def download_c3s_realtime(
    jobs: list[C3sJob], plan_only: bool = False
) -> dict[str, list[str]]:
    """Run the real-time requests one at a time; returns the keys downloaded (or
    already present and matching their receipt) and those that failed. A
    failed request does not stop the others: that system is left out of the
    issue, as when it has no forecast for the year."""
    dataset = config.c3s_settings().dataset
    done: dict[str, list[str]] = {"ok": [], "failed": []}
    for job in jobs:
        if plan_only:
            print(f"plan {job.dest.name}: {job.request()}")
            continue
        try:
            result = _c3s_one(job, dataset, Receipts(job.dest.parent))
            done["ok"].append(job.key)
            print(f"{result} {job.dest.name} {_now()}", flush=True)
        except Exception as e:  # noqa: BLE001 - one failed request must not stop the others
            done["failed"].append(job.key)
            print(f"FAILED {job.dest.name}: {type(e).__name__}: {e}", flush=True)
    return done


def chirps_try_final(
    months: list[tuple[str, str]], data_dir: Path | None = None
) -> list[str]:
    """Download the final CHIRPS months that are published, in order, up to the
    first one that is not; returns those got ('YYYY-MM'). A month not yet
    published (HTTP 404) is not an error: its preliminary file is used
    instead, and the final one at a later run. Later months are not tried,
    so that the store never gets a gap."""
    folder = raw_dir(data_dir) / "chirps_v3" / "africa_monthly"
    receipts = Receipts(folder)
    got = []
    for y, m in months:
        dest = folder / f"chirps-v3.0.{y}.{m}.tif"
        try:
            fetch(CHIRPS_URL.format(y=y, m=m), dest, receipts)
            got.append(f"{y}-{m}")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            print(f"not yet published: final CHIRPS {y}-{m}")
            break
    return got


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "dataset",
        choices=["chirps", "chirps_prelim", "ersst", "era5", "boundaries", "c3s"],
    )
    parser.add_argument("--domain", help="c3s only: domain key from domains.yaml")
    parser.add_argument("--season", help="c3s only: season key from seasons.yaml")
    parser.add_argument(
        "--plan",
        action="store_true",
        help="c3s only: list the requests, download nothing",
    )
    parser.add_argument(
        "--system", action="append", help="c3s only: limit to these keys of c3s.systems"
    )
    parser.add_argument(
        "--refresh-catalogue",
        action="store_true",
        help="c3s only: plan from today's catalogue, not the newest one saved",
    )
    parser.add_argument("--first", help="first month, YYYY-MM")
    parser.add_argument("--last", help="last month, YYYY-MM")
    parser.add_argument("--iso3", help="country code for boundaries, e.g. ETH")
    parser.add_argument(
        "--adm", default="ADM0", help="boundaries only: ADM0, ADM1, ADM2"
    )
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument(
        "--kind",
        action="append",
        choices=list(ERA5_DATASETS),
        help="ERA5 only: pl or sl",
    )
    args = parser.parse_args(argv)
    config.load_env()
    if args.dataset == "c3s":
        if not (args.domain and args.season):
            parser.error("c3s needs --domain and --season")
        counts = download_c3s(
            config.domain(args.domain),
            config.seasons()[args.season],
            plan_only=args.plan,
            only=tuple(args.system or ()),
            refresh_catalogue=args.refresh_catalogue,
        )
        print(f"c3s: {counts}")
        if counts["failed"]:
            raise SystemExit(1)
        return
    if args.dataset == "boundaries":
        if not args.iso3:
            parser.error("boundaries needs --iso3")
        counts = download_boundaries(args.iso3, args.adm)
    else:
        if not (args.first and args.last):
            parser.error(f"{args.dataset} needs --first and --last")
        if args.dataset == "chirps":
            counts = download_chirps(args.first, args.last, workers=args.workers)
        elif args.dataset == "chirps_prelim":
            counts = download_chirps_prelim(args.first, args.last, workers=args.workers)
        elif args.dataset == "ersst":
            counts = download_ersst(args.first, args.last, workers=args.workers)
        else:
            area = config.predictor_settings()["fields"]["era5_area"]
            counts = download_era5(
                args.first, args.last, area, kinds=tuple(args.kind or ERA5_DATASETS)
            )
    print(f"{args.dataset}: {counts}")
    if counts["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
