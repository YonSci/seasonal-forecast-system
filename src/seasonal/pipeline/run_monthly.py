"""Monthly forecast run: every target of one issue, from configuration.

Run as::

    python -m seasonal.pipeline.run_monthly --domain <key> --season <key> \\
        --status demonstration [--year Y --start-month M | --all-issues --year Y] \\
        [--workers N]

Without ``--year`` and ``--start-month`` the issue is the current month of the
current year, if it is one of the season's start months; otherwise there is
no issue to run. The targets are the whole season and its sub-seasons of
``config/seasons.yaml``. A target already complete at the issue is published
as observed; every other target is forecast. A forecast needs the
cross-validated skill of its model, target and issue for the skill mask: when
that hindcast is missing it is run first (methodology, Monthly forecast
updates, and decisions of 2026-12-30).

Issued forecasts, their archive and the schedule come with phase 8; only
demonstrations are written now.
"""

from __future__ import annotations

import argparse
import datetime as dt
import time

from seasonal import config
from seasonal.data.targets import issue_parts, target_months
from seasonal.outputs import publish
from seasonal.validation import run_skill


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


def skill_missing(
    domain: str, season: str, target: str, start_month: int, maps: config.MapSettings
) -> bool:
    folder = run_skill.output_dir(publish.MODEL, domain, season, target, start_month)
    return not (
        (folder / f"skill_{maps.skill_period}.zarr").exists()
        and (folder / "skill.json").is_file()
    )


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
    maps = config.map_settings()
    metas = []
    for target, kind in plan(season, start_month).items():
        if kind == "forecast" and skill_missing(
            domain, season_key, target, start_month, maps
        ):
            print(
                f"hindcast of {target}, start month {start_month}: not found, running"
            )
            run_skill.main(
                [
                    "--domain",
                    domain,
                    "--season",
                    season_key,
                    "--target",
                    target,
                    "--model",
                    publish.MODEL,
                    "--start-month",
                    str(start_month),
                    "--workers",
                    str(workers),
                ]
            )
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
