"""Monthly forecast run: every target of one issue, from configuration.

Run as::

    python -m seasonal.pipeline.run_monthly --domain <key> --season <key> \\
        --status demonstration [--year Y --start-month M | --all-issues --year Y] \\
        [--workers N]

Without ``--year`` and ``--start-month`` the issue is the current month of the
current year, if it is one of the season's start months; otherwise there is
no issue to run. The targets are the whole season and its sub-seasons of
``config/seasons.yaml``. A target already complete at the issue is published
as observed; every other target is forecast, with the model of
``published.model`` in ``config/models.yaml``. A forecast needs the
cross-validated skill of its model, target and issue for the skill mask, so
its hindcast is run first, every time, so that a hindcast is never stale and
records the code of the run (methodology, Monthly forecast updates; phase 6
open questions 4 and 5, answered 2026-12-30):

- the EOF baseline: run_skill, which reuses the folds whose inputs and
  settings are unchanged (its cache fingerprint) and refits the rest;
- the multi-system mean: the regression hindcast of every C3S system with a
  system for the start month (seconds each), then the multi-system hindcast
  and the skill of the threshold presets (run_thresholds), which masks the
  published preset maps;
- the analogue years, with any model, where the predictor values are there:
  the EOF baseline's hindcast, whose folds give the check its weights, then
  the check (run_analogues), which labels the analogues.

The scheduled run without the laptop is ``seasonal.pipeline.scheduled``, which
calls run_issue. Forecasts are demonstrations until issued forecasts are
enabled in ``config/models.yaml`` (decision of 2027-01-02).
"""

from __future__ import annotations

import argparse
import datetime as dt
import time

from seasonal import config
from seasonal.data.targets import issue_parts, target_months
from seasonal.outputs import publish
from seasonal.predictors import indices
from seasonal.validation import (
    run_analogues,
    run_c3s,
    run_combined,
    run_skill,
    run_thresholds,
)


def plan(season: config.Season, start_month: int) -> dict[str, str]:
    """For each target, whole season first: 'forecast' or 'observed'."""
    if start_month not in season.start_months:
        raise ValueError(
            f"start month {start_month} is not one of {list(season.start_months)}"
        )
    return {
        key: "forecast" if issue_parts(months, start_month)[1] else "observed"
        for key, months in target_months(season).items()
    }


def issue_of(today: dt.date, season: config.Season) -> tuple[int, int] | None:
    """(season year, start month) issued in the month of today, or None."""
    if today.month in season.start_months:
        return today.year, today.month
    return None


def run_hindcast(
    model: str,
    domain: str,
    season_key: str,
    target: str,
    start_month: int,
    workers: int = 1,
) -> None:
    """Rerun the hindcast whose skill masks the published forecast of one target."""
    common = [
        "--domain",
        domain,
        "--season",
        season_key,
        "--target",
        target,
        "--start-month",
        str(start_month),
    ]
    if model == publish.MULTI_MODEL:
        for key, sys_ in config.c3s_settings().systems.items():
            if start_month in sys_.systems:
                run_c3s.main([*common, "--system", key, "--method", "regression"])
        run_combined.main([*common, "--kind", "multi"])
        run_thresholds.main(common)
    else:
        run_skill.main([*common, "--model", model, "--workers", str(workers)])
    # the analogue years take their weights from the EOF baseline, and need the
    # predictor values (not yet in the scheduled run's state: phase 9 report)
    if indices.output_paths()[0].is_file():
        if model != publish.EOF_MODEL:
            run_skill.main(
                [*common, "--model", publish.EOF_MODEL, "--workers", str(workers)]
            )
        run_analogues.main([*common, "--workers", str(workers)])


def run_issue(
    domain: str,
    season_key: str,
    season_year: int,
    start_month: int,
    status: str,
    workers: int = 1,
) -> list[dict]:
    """Publish every target of one issue; returns their metadata, in plan order."""
    season = config.seasons()[season_key]
    model = config.published_model()
    metas = []
    for target, kind in plan(season, start_month).items():
        if kind == "forecast":
            print(f"hindcast of {target}, start month {start_month} ({model})")
            run_hindcast(model, domain, season_key, target, start_month, workers)
        started = time.monotonic()
        meta = publish.publish(
            domain, season_key, target, season_year, start_month, status
        )
        for line in publish.summary_lines(meta):
            print(line)
        print(f"  {round(time.monotonic() - started, 1)} s")
        metas.append(meta)
    return metas


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument("--status", required=True, choices=publish.STATUSES)
    parser.add_argument("--year", type=int, help="season year")
    parser.add_argument("--start-month", type=int)
    parser.add_argument(
        "--all-issues", action="store_true", help="every start month of --year"
    )
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args(argv)
    config.load_env()
    started = time.monotonic()
    season = config.seasons()[args.season]

    if args.all_issues:
        if args.year is None or args.start_month is not None:
            raise SystemExit("--all-issues needs --year and no --start-month")
        issues = [(args.year, m) for m in season.start_months]
    elif args.year is not None or args.start_month is not None:
        if args.year is None or args.start_month is None:
            raise SystemExit("give both --year and --start-month, or neither")
        issues = [(args.year, args.start_month)]
    else:
        today = issue_of(dt.date.today(), season)
        if today is None:
            print(
                f"no {season.key} issue this month: start months are "
                f"{list(season.start_months)}"
            )
            return
        issues = [today]

    count = 0
    for year, month in issues:
        print(f"=== issue {publish.issue_label(year, month)}")
        try:
            count += len(
                run_issue(
                    args.domain, season.key, year, month, args.status, args.workers
                )
            )
        except ValueError as e:
            raise SystemExit(str(e)) from e
    print(f"published {count} target(s) in {round(time.monotonic() - started, 1)} s")


if __name__ == "__main__":
    main()
