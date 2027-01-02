"""Screening and calibration of one C3S system for one target and issue.

Run as::

    python -m seasonal.validation.run_c3s --domain <key> --season <key> \\
        --target <season|sub-season key> --start-month M --system <key> \\
        [--method raw|regression|elr ...]

Every hindcast year of the system in the season's ``hindcast_period`` is held
out in turn and forecast from the other hindcast years (methodology, Stage 2
and Bias correction and probability calibration):

- ``raw``: the uncalibrated ensemble, the screening score. Its probabilities are
  the share of members below, between and above the terciles of the system's
  own members in the training years, and its centre is the ensemble mean. It
  is scored on the months forecast only, with no observed part added: it
  judges the system, not the months already measured.
- ``regression`` and ``elr``: calibrated against CHIRPS (see
  ``seasonal.models.calibration``), with an observed part added as for the
  EOF baseline (decision of 2026-12-30).

Writes the same files as ``run_skill`` under
``<SEASONAL_DATA_DIR>/outputs/hindcast/c3s_<system key>_<method>/...``, with the
system version, the hindcast years and the source receipts in ``skill.json``,
next to the fitted results (CLAUDE.md, rule 10). There is no cache: a run
takes seconds to minutes.
"""

from __future__ import annotations

import argparse
import datetime as dt
import functools
import json
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import xarray as xr

from seasonal import config
from seasonal.data import mask
from seasonal.data.c3s import open_c3s
from seasonal.data.chirps import open_chirps
from seasonal.data.targets import target_months
from seasonal.models import calibration as cal
from seasonal.models.run_heldout import (
    _git_commit,
    area_cells,
    check_has_forecast_part,
    issue_totals,
    known_cells,
)
from seasonal.validation import hindcast
from seasonal.validation.run_skill import evaluate, output_dir

METHODS = ("raw", *cal.METHODS)


def model_name(key: str, method: str) -> str:
    return f"c3s_{key}_{method}"


def forecast_members(
    store: xr.Dataset, months: tuple[int, ...], cells, years: np.ndarray
) -> np.ndarray:
    """(year, member, cell) the system's total of the given calendar months."""
    leads = [
        int(v)
        for v, m in zip(store["lead"].values, store["valid_month"].values, strict=True)
        if int(m) in months
    ]
    if sorted(int(m) for m in store["valid_month"].sel(lead=leads).values) != sorted(
        months
    ):
        raise ValueError(f"the store lacks leads for months {months}")
    total = (
        store["rainfall"].sel(lead=leads, year=years).sum("lead", min_count=len(leads))
    )
    return cells.take(total.transpose("year", "member", "lat", "lon").compute()).astype(
        float
    )


def _one_year(
    y: int,
    method: str,
    years: np.ndarray,
    members: np.ndarray,
    mm: np.ndarray,
    nb: np.ndarray,
    known: np.ndarray | None,
) -> dict:
    if method == "raw":
        probs = cal.raw_probabilities(years, members, y)
        centre = cal.ensemble_mean_sqrt(members)[years == y][0]
        bounds = np.quantile(mm[years != y], [1 / 3, 2 / 3], axis=0)
        return {
            "centre": centre,
            "width": np.full_like(centre, np.nan),
            "bounds_mm": bounds,
            "probabilities": probs,
            "info": {},
        }
    c = cal.calibrate_held_out(years, members, mm, y, nb, method, known)
    return {
        "centre": c.centre if known is None else np.sqrt(c.median_mm),
        "centre_remaining": c.centre,  # of the months forecast, for thresholds
        "width": c.width,
        "bounds_mm": c.bounds_mm,
        "probabilities": c.probabilities,
        "info": {"median_slope": float(np.nanmedian(c.slope))},
    }


def held_out_results(
    method: str,
    years: np.ndarray,
    members: np.ndarray,
    mm: np.ndarray,
    nb: np.ndarray,
    known: np.ndarray | None,
    workers: int = 1,
) -> dict[int, dict]:
    """Each hindcast year forecast from the others; years in parallel processes
    when workers > 1 (each fold is independent)."""
    fn = functools.partial(
        _one_year,
        method=method,
        years=years,
        members=members,
        mm=mm,
        nb=nb,
        known=known,
    )
    if workers <= 1 or method != "elr":
        return {int(y): fn(int(y)) for y in years}
    with ProcessPoolExecutor(workers) as pool:
        return dict(
            zip(
                (int(y) for y in years),
                pool.map(fn, (int(y) for y in years)),
                strict=True,
            )
        )


def run(
    domain: config.Domain,
    season: config.Season,
    target: str,
    start_month: int,
    key: str,
    methods: tuple[str, ...] = METHODS,
    workers: int = 1,
) -> dict[str, dict]:
    started = time.monotonic()
    settings = config.c3s_settings()
    sys_ = settings.systems[key]
    if start_month not in sys_.systems:
        raise SystemExit(
            f"{key} has no system for start month {start_month} in models.yaml"
        )
    check_has_forecast_part(target, target_months(season)[target], start_month)
    chirps = open_chirps(domain)
    parts = issue_totals(chirps, season, target, start_month)
    country = xr.open_zarr(mask.country_store(domain), consolidated=False)
    flags = xr.open_zarr(mask.dry_store(season, domain), consolidated=False)
    cells = area_cells(mask.forecast_area(country, flags, target))
    store = open_c3s(key, "rainfall", start_month, domain)
    h0, h1 = season.hindcast_period
    years = np.array(
        [
            int(y)
            for y in store["year"].values
            if h0 <= int(y) <= h1 and int(y) in parts.forecast["year"].values
        ]
    )
    members = forecast_members(store, parts.remaining_months, cells, years)
    mm = cells.take(
        parts.forecast.sel(year=years).transpose("year", "lat", "lon").compute()
    ).astype(float)
    known_all = known_cells(parts, cells)
    known = (
        None
        if known_all is None
        else known_all[np.isin(parts.forecast["year"].values, years)]
    )
    nb = cal.window_neighbours(cells, settings.pool_half_width, domain.resolution)

    areas = {"country": np.ones(cells.size, dtype=bool)}
    if domain.regimes is not None:
        regimes = xr.open_zarr(mask.regime_store(domain), consolidated=False).load()
        for k in domain.regimes.units:
            areas[k] = cells.take(regimes[f"in_{k}"]).astype(bool)
    periods = {"hindcast_period": years}

    summaries = {}
    for method in methods:
        t0 = time.monotonic()
        k = None if method == "raw" else known
        results = held_out_results(method, years, members, mm, nb, k, workers)
        target_mm = mm if k is None else k + mm
        ds = hindcast.to_dataset(results, cells, target_mm, k)
        model = model_name(key, method)
        ds.attrs = {
            "model": model,
            "domain": domain.key,
            "season": season.key,
            "target": target,
            "start_month": start_month,
            "observed_months": list(parts.observed_months) if k is not None else [],
            "forecast_months": list(parts.remaining_months),
            "design": "leave-one-year-out over the system's hindcast years",
        }
        out = output_dir(model, domain.key, season.key, target, start_month)
        out.mkdir(parents=True, exist_ok=True)
        ds.to_zarr(out / "hindcast.zarr", mode="w", consolidated=False)
        record = {
            "model": model,
            "method": method,
            "created_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "code_commit": _git_commit(),
            "domain": domain.key,
            "season": season.key,
            "target": target,
            "start_month": start_month,
            "observed_months": ds.attrs["observed_months"],
            "forecast_months": list(parts.remaining_months),
            "c3s": {
                "key": key,
                "originating_centre": store.attrs["originating_centre"],
                "system": store.attrs["system"],
                "hindcast_years": [int(years[0]), int(years[-1])],
                "n_years": len(years),
                "members_by_year": json.loads(store.attrs["members_by_year"]),
                "catalogue": store.attrs["catalogue"],
                "source_files": json.loads(store.attrs["source_files"]),
            },
            "pool_half_width": settings.pool_half_width,
            "periods": {},
            "per_year": {str(y): results[int(y)]["info"] for y in years},
        }
        for name, (grid, summary) in evaluate(ds, cells, areas, periods).items():
            grid.attrs["model"] = model
            grid.to_zarr(out / f"skill_{name}.zarr", mode="w", consolidated=False)
            record["periods"][name] = summary
        record["run_seconds"] = round(time.monotonic() - t0, 1)
        (out / "skill.json").write_text(json.dumps(record, indent=1))
        summaries[method] = record
        a = record["periods"]["hindcast_period"]["areas"]
        line = ", ".join(
            f"{n}: RPSS {v['rpss']:.3f}"
            + (f" added {v['rpss_added']:.3f}" if "rpss_added" in v else "")
            + f" ACC {v['acc_mean']:.3f}"
            for n, v in a.items()
        )
        print(
            f"{model} {target} start {start_month:02d} {years[0]}-{years[-1]}: {line} ({record['run_seconds']} s)",
            flush=True,
        )
    print(f"run time {round(time.monotonic() - started, 1)} s")
    return summaries


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--start-month", type=int, required=True)
    parser.add_argument(
        "--system", required=True, help="a key of models.yaml c3s.systems"
    )
    parser.add_argument("--method", action="append", choices=METHODS)
    parser.add_argument(
        "--workers", type=int, default=1, help="processes for the elr folds"
    )
    args = parser.parse_args(argv)
    config.load_env()
    run(
        config.domain(args.domain),
        config.seasons()[args.season],
        args.target,
        args.start_month,
        args.system,
        tuple(args.method or METHODS),
        args.workers,
    )


if __name__ == "__main__":
    main()
