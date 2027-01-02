"""The scheduled monthly run, without the laptop (phase 8; decisions of 2027-01-02).

Run as::

    python -m seasonal.pipeline.scheduled --status demonstration \\
        [--domain <key> --season <key>] [--year Y --start-month M] [--plan] [--no-push]
        [--publish-incomplete] [--force] [--workers N]
    python -m seasonal.pipeline.scheduled --scorecard --status demonstration [--force]

With no domain and season, every season and country that has a predictor pool
in ``config/predictors.yaml`` is run; with no year and start month, the issue
is today's month when it is a start month of the season, otherwise there is
nothing to do. For each issue:

0. **Skip** an issue already published with every configured system (unless
   ``--force``): the runs on the 13th and 15th retry only what is incomplete.
1. **Pull** from R2 the state the published forecast needs (``remote.state_paths``:
   the C3S rainfall stores of the start month, the CHIRPS stores, the masks,
   the boundary and the receipts) and the published tree.
2. **Download** (the list of ``docs/download_list.md``, section 8): the final
   CHIRPS months from the store's last month to the month before the issue,
   where published; the preliminary file of each month of the season already
   past that has no final file yet; and the C3S rainfall of the season year and
   start month from each configured system the Climate Data Store catalogue
   offers it for. A system the catalogue does not offer is not requested, so
   that no invalid request is sent.
2b. **Predictor values** (section 9): the months the index table lacks up to
   the issue's predictor month, from ERSST and ERA5, are added to it, so that
   the forecast has its analogue years. A month not yet published leaves the
   table as it is, and the forecast is published without them.
3. **Ingest**: the new CHIRPS months are appended, the preliminary store is
   rebuilt from the preliminary files, and each new C3S file is added to its store.
4. **Forecast**: ``run_monthly.run_issue``, which reruns the hindcast of the
   published model and publishes every target. Before the day
   ``published.wait_for_systems_until_day`` of ``config/models.yaml`` an issue
   with a configured system still lacking the year waits instead: nothing is
   published, the previous forecast stays, and the state is still pushed. On
   that day, or with ``--publish-incomplete``, it is published with the
   systems present, and each missing one is recorded (proposed by Claude and
   implemented at the user's request of 2027-01-02; awaiting review).
4b. **Score**: ``seasonal.outputs.scorecard`` scores every published forecast
   whose target months the final CHIRPS now holds; with the downloads of
   section 8, a season is scored at the next season's first issue, when the
   final CHIRPS reaches its last month (phase 9).
5. **Push** to R2 the stores and downloads changed, the issue's published
   folders, the catalogue and the outline, and the season's scorecard. A forecast R2 holds with a status
   other than demonstration is never replaced.
6. **Rebuild the site**: a POST to ``VERCEL_DEPLOY_HOOK_URL`` when it is set.
7. **Report**: on GitHub Actions, a warning for each point a person should
   look at (a centre offering another system version, a system not offered,
   an issue waiting or published without a system) and a summary table on
   the run's page.

``--plan`` lists the downloads and does nothing else; ``--no-push`` keeps
everything local (pull still needs R2 unless the state is already there).

``--scorecard`` is the run after the season (decision of 2027-01-02): in the
second month after a season's last month (July for February to May), or in
any month with ``--force``, it fetches the final CHIRPS months still missing
(download list, section 10), adds them to the store, scores and pushes the
scorecard. It makes no other request and publishes no forecast.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import time
import traceback
import urllib.request
from pathlib import Path

import numpy as np
import polars as pl

from seasonal import config
from seasonal.data import c3s, chirps, download, era5, ersst
from seasonal.data.targets import WHOLE_SEASON, issue_parts, target_months
from seasonal.models.run_heldout import predictor_month
from seasonal.outputs import publish, scorecard
from seasonal.pipeline import run_monthly
from seasonal.pipeline.remote import (
    CACHE_CHANGING,
    PUBLISHED,
    Buckets,
    eof_hindcast_dir,
    forecast_targets,
    published_rel,
    push_issue_folder,
    push_scorecard,
    r2_buckets,
    rel_state,
    state_paths,
)
from seasonal.predictors import indices

HOOK_VAR = "VERCEL_DEPLOY_HOOK_URL"


def forecast_pairs() -> list[tuple[str, str]]:
    """(season, domain) of every predictor pool: the forecasts the system runs."""
    pools = config.predictor_settings()["pools"]
    return [(s, d) for s, by_domain in pools.items() for d in by_domain]


def month_list(first: np.datetime64, last: np.datetime64) -> list[tuple[str, str]]:
    """('YYYY', 'MM') from first to last, inclusive; empty when first > last."""
    out = []
    m = first
    while m <= last:
        y, mo = str(m)[:4], str(m)[5:7]
        out.append((y, mo))
        m = m + np.timedelta64(1, "M")
    return out


def observed_months(season: config.Season, start_month: int) -> tuple[int, ...]:
    """Months of the whole season already past at the issue."""
    return issue_parts(target_months(season)[WHOLE_SEASON], start_month)[0]


def chirps_plan(
    last_final: np.datetime64, season: config.Season, year: int, start_month: int
) -> tuple[list[tuple[str, str]], list[int]]:
    """Final months to try (store's last month + 1 to the month before the
    issue), and the observed months of the season that need a file."""
    issue = np.datetime64(f"{year:04d}-{start_month:02d}")
    finals = month_list(
        last_final + np.timedelta64(1, "M"), issue - np.timedelta64(1, "M")
    )
    return finals, list(observed_months(season, start_month))


def offered_jobs(
    jobs: list[download.C3sJob], catalogue: list[dict]
) -> tuple[list[download.C3sJob], list[str]]:
    """The requests the catalogue offers, and a note for each it does not."""
    keep, notes = [], []
    for job in jobs:
        years = download.c3s_years(
            catalogue,
            job.centre,
            job.system,
            download.C3S_VARIABLES[job.variable],
            job.start_months[0],
        )
        if job.years[0] in years:
            keep.append(job)
        else:
            notes.append(
                f"{job.key} system {job.system}: the catalogue offers no "
                f"{job.years[0]} start {job.start_months[0]:02d}; not requested"
            )
    return keep, notes


def newer_systems(catalogue: list[dict], jobs: list[download.C3sJob]) -> list[str]:
    """Systems the catalogue offers for a centre, the year and the start month,
    other than the configured one: a sign that a centre has changed system,
    which needs its own hindcast (methodology, Stage 2). Give every configured
    request, offered or not: a centre that has changed system no longer offers
    the old one. Two configured systems of one centre (ECCC) are not news."""
    configured = {(j.centre, j.system) for j in jobs}
    notes = []
    for job in jobs:
        start = f"{job.start_months[0]:02d}"
        others = set()
        for e in catalogue:
            if (
                job.centre in e.get("originating_centre", [])
                and "monthly_mean" in e.get("product_type", [])
                and download.C3S_VARIABLES["rainfall"] in e.get("variable", [])
                and start in e.get("month", [])
                and str(job.years[0]) in e.get("year", [])
            ):
                others |= {
                    sys_
                    for sys_ in e.get("system", [])
                    if (job.centre, sys_) not in configured
                }
        if others:
            notes.append(
                f"{job.key}: the catalogue also offers system(s) {sorted(others)} "
                f"for {job.years[0]} start {start}; the configured one is {job.system}"
            )
    return notes


def holds_year(
    key: str, start_month: int, domain: config.Domain, year: int, base: Path
) -> bool:
    """Whether a system's rainfall store already holds the season year, so that
    a run repeated after a failure requests nothing twice."""
    held = c3s.open_c3s(key, "rainfall", start_month, domain, base)
    return year in held["year"].values.astype(int)


def published_complete(
    base: Path, issue: str, domain: config.Domain, season: config.Season
) -> bool:
    """Whether the issue is published already with every configured system:
    no forecast target records a system without a forecast of the year. A
    target with no systems (a sub-season already observed) says nothing."""
    folder = base / "outputs" / "published" / domain.key / season.key / issue
    seen = False
    for fit in sorted(folder.glob("*/archive/fit.json")):
        systems = json.loads(fit.read_text()).get("systems")
        if not systems:
            continue
        seen = True
        for rec in systems.values():
            if not rec.get("used") and str(rec.get("why", "")).startswith(
                "no forecast for"
            ):
                return False
    return seen


def predictor_plan(
    table_last: np.datetime64,
    domain: config.Domain,
    season: config.Season,
    year: int,
    start_month: int,
) -> list[tuple[str, str]]:
    """The months the index table lacks, from its last month to the issue's
    predictor month: normally one, none when the table holds it already."""
    pool = config.predictor_settings()["pools"][season.key][domain.key]
    month = predictor_month(year, start_month, int(pool["lag_months"]))
    return month_list(
        table_last + np.timedelta64(1, "M"), np.datetime64(month.isoformat()[:7], "M")
    )


def extend_predictors(
    domain: config.Domain,
    season: config.Season,
    year: int,
    start_month: int,
    base: Path,
    plan_only: bool = False,
) -> dict:
    """Step 2b: add to the index table the months it lacks up to the issue's
    predictor month (download list, section 9). The table's rows already there
    are never changed. A month not yet published (at NOAA or in ERA5) leaves
    the table as it is: the forecast is then published without analogue years."""
    parquet, sidecar = indices.output_paths(base)
    if not parquet.is_file():
        return {"skipped": "no index table in the state"}
    table = pl.read_parquet(parquet)
    last = np.datetime64(table["month"][-1], "M")
    months = predictor_plan(last, domain, season, year, start_month)
    out: dict = {"months": ["-".join(m) for m in months], "added": []}
    if not months or plan_only:
        return out
    first, final = out["months"][0], out["months"][-1]
    got = download.download_ersst(first, final, base, workers=1)
    if got["failed"]:
        return out | {"not_yet": f"ERSST {first} to {final}"}
    area = config.predictor_settings()["fields"]["era5_area"]
    e5 = download.download_era5_months(first, final, area, base)
    if e5["failed"]:
        return out | {"not_yet": f"ERA5 {first} to {final}"}
    folder = download.raw_dir(base) / "ersst_v5"
    ersst_files = [folder / f"ersst.v5.{y}{m}.nc" for y, m in months]
    ersst.append(ersst_files, base)
    fields = {
        "ersst": ersst.open_ersst(base)["sst"],
        "era5_u": era5.read_months(e5["files"]["pl"], "pl"),
        "era5_msl": era5.read_months(e5["files"]["sl"], "sl"),
    }
    rows = indices.new_rows(
        config.predictor_settings()["predictors"], fields, out["months"]
    )
    indices.extend(table, rows).write_parquet(parquet)
    info = json.loads(sidecar.read_text()) if sidecar.is_file() else {}
    era5_files = [p for kind in ("pl", "sl") for p in e5["files"][kind]]
    info.setdefault("extended", []).append(
        {
            "months": out["months"],
            "utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "files": [p.name for p in ersst_files + era5_files],
        }
    )
    sidecar.write_text(json.dumps(info, indent=1))
    return out | {"added": out["months"], "files": ersst_files + era5_files}


def pull_state(
    buckets: Buckets,
    domain: config.Domain,
    season: config.Season,
    start_month: int,
    base: Path,
) -> int:
    n = 0
    for p in state_paths(domain, season, (start_month,), base):
        n += buckets.state.pull(rel_state(p, base), p)
    n += buckets.published.pull(PUBLISHED, base / "outputs" / "published")
    return n


def run_one(
    domain: config.Domain,
    season: config.Season,
    year: int,
    start_month: int,
    status: str,
    remote: Buckets | None,
    plan_only: bool = False,
    allow_missing: bool = True,
    force: bool = False,
    workers: int = 1,
) -> dict:
    """One issue, steps 1 to 5 of the module text; returns its record.

    allow_missing: publish even when a configured system has no forecast of
    the year yet; otherwise the issue waits (the state is still pushed).
    force: rerun an issue already published with every configured system."""
    base = config.data_dir()
    record: dict = {
        "domain": domain.key,
        "season": season.key,
        "issue": publish.issue_label(year, start_month),
        "started_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
    }
    if remote is not None:
        record["pulled_files"] = pull_state(remote, domain, season, start_month, base)
        print(f"pulled {record['pulled_files']} files from R2", flush=True)
    if (
        not force
        and not plan_only
        and published_complete(base, record["issue"], domain, season)
    ):
        print("already published with every configured system; nothing to do")
        return record | {"skipped": "already published with every configured system"}

    # 2. downloads
    store = chirps.open_chirps(domain, base)
    last_final = store["time"].values[-1].astype("datetime64[M]")
    finals, observed = chirps_plan(last_final, season, year, start_month)
    settings = config.c3s_settings()
    folder = download.c3s_dir(base)
    folder.mkdir(parents=True, exist_ok=True)
    catalogue_path = download.fetch_c3s_catalogue(settings.dataset, folder)
    catalogue = json.loads(catalogue_path.read_text(encoding="utf-8"))
    jobs = download.c3s_realtime_jobs(domain, season, year, start_month, base, settings)
    configured = [j.key for j in jobs]
    notes = newer_systems(catalogue, jobs)
    jobs, missing = offered_jobs(jobs, catalogue)
    notes = missing + notes
    held = [j.key for j in jobs if holds_year(j.key, start_month, domain, year, base)]
    if held:
        notes.append(f"already in the stores, not requested again: {held}")
    jobs = [j for j in jobs if j.key not in held]
    for note in notes:
        print(f"note: {note}")
    record |= {"catalogue": catalogue_path.name, "notes": notes}
    if plan_only:
        print(f"plan: final CHIRPS {['-'.join(m) for m in finals]}")
        print(f"plan: observed months needing a file {observed}")
        plan = extend_predictors(domain, season, year, start_month, base, True)
        print(f"plan: predictor months {plan.get('months', plan.get('skipped'))}")
        download.download_c3s_realtime(jobs, plan_only=True)
        return record | {"plan_only": True}

    # 2b. the predictor values of the analogue years
    predictors = extend_predictors(domain, season, year, start_month, base)
    record["predictors"] = {k: v for k, v in predictors.items() if k != "files"}
    if predictors.get("not_yet"):
        print(f"not yet published: {predictors['not_yet']}", flush=True)

    got = download.chirps_try_final(finals, base)
    final_months = {int(m[5:7]) for m in got if int(m[:4]) == year}
    have = set(store["time"].values.astype("datetime64[M]"))
    need_prelim = [
        m
        for m in observed
        if np.datetime64(f"{year:04d}-{m:02d}") not in have and m not in final_months
    ]
    if need_prelim:
        first, last = (
            f"{year:04d}-{min(need_prelim):02d}",
            f"{year:04d}-{max(need_prelim):02d}",
        )
        counts = download.download_chirps_prelim(first, last, base)
        if counts["failed"]:
            raise RuntimeError(f"preliminary CHIRPS {first} to {last}: {counts}")
    c3s_done = download.download_c3s_realtime(jobs)
    record |= {"chirps_final": got, "chirps_preliminary": need_prelim, "c3s": c3s_done}

    # 3. ingest
    written = chirps.ingest(
        chirps.source_folders(base, read_only=False),
        domain,
        chirps.store_path(domain, base),
        absent_ok=True,
    )
    if need_prelim:
        chirps.ingest_preliminary(
            chirps.prelim_folder(base), domain, chirps.prelim_store_path(domain, base)
        )
    added = []
    for job in jobs:
        if job.key in c3s_done["ok"]:
            sys_ = settings.systems[job.key]
            store_of = c3s.store_path(job.key, "rainfall", start_month, domain, base)
            c3s.append_realtime(sys_, start_month, domain, job.dest, base)
            added.append(store_of)
    record |= {
        "chirps_months_written": written,
        "c3s_stores_extended": [p.name for p in added],
    }

    # 4. forecast, once every configured system is in or the waiting is over
    lacking = [
        k for k in configured if not holds_year(k, start_month, domain, year, base)
    ]
    record["systems_without_the_year"] = lacking
    if lacking and not allow_missing:
        print(f"waiting for {lacking}: nothing published", flush=True)
        record["waiting"] = lacking
        metas = []
    else:
        if lacking:
            print(f"published without {lacking}", flush=True)
        metas = run_monthly.run_issue(
            domain.key, season.key, year, start_month, status, workers
        )
    record["published"] = [m["target"] for m in metas]

    # 4b. the scorecard: every forecast the final CHIRPS can now score
    cards = scorecard.update(domain, season)
    record["scorecard"] = {
        status: {
            "scored": len(r["entries"]),
            "waiting_for_final_chirps": len(r["waiting_for_final_chirps"]),
        }
        for status, r in cards.items()
    }

    # 5. push
    if remote is not None:
        n = 0
        changed = [chirps.store_path(domain, base), *added]
        if need_prelim:
            changed.append(chirps.prelim_store_path(domain, base))
        for p in changed:
            n += remote.state.push(p, rel_state(p, base), replace=True)
        new_files = [j.dest for j in jobs if j.key in c3s_done["ok"]]
        new_files += [
            j.dest.parent / "receipts.json" for j in jobs if j.key in c3s_done["ok"]
        ]
        raw = download.raw_dir(base) / "chirps_v3"
        for sub in ("africa_monthly", "prelim_global_monthly"):
            if (raw / sub).is_dir():
                new_files += sorted((raw / sub).iterdir())
        if predictors.get("added"):
            n += remote.state.push(
                ersst.store_path(base), rel_state(ersst.store_path(base), base), True
            )
            for f in indices.output_paths(base):
                n += remote.state.push(f, rel_state(f, base))
            new_files += predictors["files"]
            new_files += [p.parent / "receipts.json" for p in predictors["files"]]
        for f in sorted(set(new_files)):
            if f.is_file() and not f.name.endswith(".part"):
                n += remote.state.push(f, rel_state(f, base))
        # the EOF hindcasts of the analogue years, with their caches
        for target in forecast_targets(season, start_month) if metas else []:
            folder = eof_hindcast_dir(domain, season, target, start_month, base)
            if folder.is_dir():
                n += remote.state.push(folder, rel_state(folder, base), replace=True)
        root = base / "outputs" / "published"
        issue_dir = root / domain.key / season.key / record["issue"]
        if metas:
            for target in sorted(p for p in issue_dir.iterdir() if p.is_dir()):
                n += push_issue_folder(
                    remote.published, target, published_rel(target, root)
                )
            for f in (root / "catalog.json", root / domain.key / "outline.geojson"):
                n += remote.published.push(f, published_rel(f, root), CACHE_CHANGING)
        n += push_scorecard(remote.published, root / domain.key / season.key, root)
        record["pushed_files"] = n
        print(f"pushed {n} files to R2", flush=True)
    return record


def scorecard_month(season: config.Season) -> int:
    """The month of the scorecard run after a season: the second month after
    its last month (decision of 2027-01-02), July for February to May. The
    final CHIRPS of a month comes out about the middle of the next one."""
    last = target_months(season)[WHOLE_SEASON][-1]
    return (last + 1) % 12 + 1


def run_scorecard(
    domain: config.Domain,
    season: config.Season,
    today: dt.date,
    remote: Buckets | None,
    plan_only: bool = False,
) -> dict:
    """The scorecard run after the season: the final CHIRPS months still
    missing, then the scorecard (download list, section 10). No other request
    is made and no forecast is published."""
    base = config.data_dir()
    record: dict = {
        "domain": domain.key,
        "season": season.key,
        "issue": f"scorecard {today:%Y-%m}",
        "started_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
    }
    receipts = download.raw_dir(base) / "chirps_v3" / "africa_monthly" / "receipts.json"
    if remote is not None:
        n = 0
        for p in (chirps.store_path(domain, base), receipts):
            n += remote.state.pull(rel_state(p, base), p)
        n += remote.published.pull(PUBLISHED, base / "outputs" / "published")
        record["pulled_files"] = n
    store = chirps.open_chirps(domain, base)
    last_final = store["time"].values[-1].astype("datetime64[M]")
    this_month = np.datetime64(today.isoformat()[:7], "M")
    finals = month_list(
        last_final + np.timedelta64(1, "M"), this_month - np.timedelta64(1, "M")
    )
    record["chirps_final_tried"] = ["-".join(m) for m in finals]
    if plan_only:
        print(f"plan: final CHIRPS {record['chirps_final_tried']}")
        return record | {"plan_only": True}
    got = download.chirps_try_final(finals, base)
    written = 0
    if got:
        written = chirps.ingest(
            chirps.source_folders(base, read_only=False),
            domain,
            chirps.store_path(domain, base),
            absent_ok=True,
        )
    cards = scorecard.update(domain, season)
    scored = {
        status: {
            "scored": len(r["entries"]),
            "waiting_for_final_chirps": len(r["waiting_for_final_chirps"]),
        }
        for status, r in cards.items()
    }
    record |= {
        "chirps_final": got,
        "chirps_months_written": written,
        "scorecard": scored,
        "summary": "scorecard: "
        + ", ".join(f"{s} {v['scored']} scored" for s, v in scored.items()),
        "rebuild": True,
    }
    if remote is not None:
        n = 0
        if got:
            store_path = chirps.store_path(domain, base)
            n += remote.state.push(store_path, rel_state(store_path, base), True)
            raw = receipts.parent
            for y_m in got:
                f = raw / f"chirps-v3.0.{y_m.replace('-', '.')}.tif"
                n += remote.state.push(f, rel_state(f, base))
            n += remote.state.push(receipts, rel_state(receipts, base))
        root = base / "outputs" / "published"
        n += push_scorecard(remote.published, root / domain.key / season.key, root)
        record["pushed_files"] = n
    return record


def today() -> dt.date:
    """Today's date: a function, so that the tests can set it."""
    return dt.date.today()


def rebuild_site() -> str:
    """Ask Vercel to rebuild the static pages, when a deploy hook is set."""
    hook = os.environ.get(HOOK_VAR, "").strip()
    if not hook:
        return "no deploy hook set"
    request = urllib.request.Request(hook, method="POST", data=b"")
    with urllib.request.urlopen(request, timeout=60) as response:
        return f"deploy hook answered {response.status}"


ATTENTION = ("the catalogue also offers", "the catalogue offers no")


def attention(record: dict) -> list[str]:
    """What a person should look at: a centre offering another system version
    (a change of version needs its own hindcast and is a decision), a system
    not offered, an issue waiting or published without a system, an error."""
    out = [n for n in record.get("notes", []) if any(a in n for a in ATTENTION)]
    if record.get("waiting"):
        out.append(f"waiting for {record['waiting']}: nothing published yet")
    elif record.get("systems_without_the_year") and record.get("published"):
        out.append(f"published without {record['systems_without_the_year']}")
    late = (record.get("predictors") or {}).get("not_yet")
    if late and record.get("published"):
        out.append(f"published without analogue years: {late} not yet published")
    if record.get("error"):
        out.append(f"failed: {record['error']}")
    return out


def report_to_github(records: list[dict]) -> None:
    """On GitHub Actions: a warning annotation for each point of attention, a
    summary table on the run's page, and the output ``published``."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    lines = ["| Issue | Published | Attention |", "| --- | --- | --- |"]
    for r in records:
        label = f"{r['domain']} {r['season']} {r['issue']}"
        points = attention(r)
        for point in points:
            print(f"::warning title={label}::{point}")
        published = (
            ", ".join(r.get("published") or [])
            or r.get("skipped")
            or r.get("summary", "nothing")
        )
        lines.append(f"| {label} | {published} | {'; '.join(points) or 'none'} |")
    if not records:
        lines.append("| no issue this month | | |")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        done = any(r.get("published") for r in records)
        with open(output, "a", encoding="utf-8") as f:
            f.write(f"published={'true' if done else 'false'}\n")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--status", required=True, choices=publish.STATUSES)
    parser.add_argument("--domain")
    parser.add_argument("--season")
    parser.add_argument("--year", type=int)
    parser.add_argument("--start-month", type=int)
    parser.add_argument("--plan", action="store_true", help="list the downloads only")
    parser.add_argument("--no-push", action="store_true", help="do not use R2")
    parser.add_argument(
        "--force", action="store_true", help="rerun an issue already complete"
    )
    parser.add_argument(
        "--publish-incomplete",
        action="store_true",
        help="publish now without the systems that are late",
    )
    parser.add_argument(
        "--scorecard",
        action="store_true",
        help="the scorecard run after the season (download list, section 10)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=os.cpu_count() or 1,
        help="processes for the hindcasts (default: the machine's processors)",
    )
    args = parser.parse_args(argv)
    config.load_env()
    started = time.monotonic()
    if (args.domain is None) != (args.season is None):
        parser.error("give both --domain and --season, or neither")
    if (args.year is None) != (args.start_month is None):
        parser.error("give both --year and --start-month, or neither")
    pairs = [(args.season, args.domain)] if args.domain else forecast_pairs()
    remote = None if args.no_push else r2_buckets()
    now = today()
    allow_missing = args.publish_incomplete or now.day >= config.wait_until_day()

    records, failed = [], []
    for season_key, domain_key in pairs:
        season, domain = config.seasons()[season_key], config.domain(domain_key)
        if args.scorecard:
            if not args.force and now.month != scorecard_month(season):
                print(f"no {season.key} scorecard run this month for {domain.key}")
                continue
            print(f"=== {domain.key} {season.key} scorecard", flush=True)
            try:
                records.append(run_scorecard(domain, season, now, remote, args.plan))
            except Exception as exc:  # noqa: BLE001 -- recorded; the others still run
                failed.append(f"{domain.key} {season.key} scorecard: {exc!r}")
                records.append(
                    {
                        "domain": domain.key,
                        "season": season.key,
                        "issue": f"scorecard {now:%Y-%m}",
                        "error": repr(exc),
                    }
                )
                traceback.print_exc()
            continue
        if args.year is not None:
            issue = (args.year, args.start_month)
        else:
            issue = run_monthly.issue_of(now, season)
        if issue is None:
            print(f"no {season.key} issue this month for {domain.key}")
            continue
        print(
            f"=== {domain.key} {season.key} {publish.issue_label(*issue)}", flush=True
        )
        try:
            records.append(
                run_one(
                    domain,
                    season,
                    issue[0],
                    issue[1],
                    args.status,
                    remote,
                    args.plan,
                    allow_missing,
                    args.force,
                    args.workers,
                )
            )
        except Exception as exc:  # noqa: BLE001 -- recorded; the other issues still run
            failed.append(f"{domain.key} {season.key}: {exc!r}")
            records.append(
                {
                    "domain": domain.key,
                    "season": season.key,
                    "issue": publish.issue_label(*issue),
                    "error": repr(exc),
                }
            )
            traceback.print_exc()
    if not args.plan and any(r.get("published") or r.get("rebuild") for r in records):
        print(rebuild_site())
    log = config.data_dir() / "outputs" / "logs" / "scheduled_runs.json"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(json.dumps(records, indent=1))
    print(f"run time {round(time.monotonic() - started, 1)} s")
    report_to_github(records)
    if failed:
        raise SystemExit("failed: " + "; ".join(failed))


if __name__ == "__main__":
    main()
