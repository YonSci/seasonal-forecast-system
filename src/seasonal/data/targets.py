"""Season and sub-season rainfall totals from the CHIRPS store: the model targets.

Each season has three targets, fitted separately: the whole season (key
``season``) and its two sub-seasons (their keys in ``config/seasons.yaml``,
for example ``FM`` and ``AM``). A total is the sum of the monthly CHIRPS
totals; it is missing in a cell when any of its months is missing there, and a
year is left out when the record does not hold all its months. Everything
stays lazy.
"""

from __future__ import annotations

import numpy as np
import xarray as xr

from seasonal import config

WHOLE_SEASON = "season"


def target_months(season: config.Season) -> dict[str, tuple[int, ...]]:
    """Months of each target, whole season first."""
    return {WHOLE_SEASON: season.months, **season.sub_seasons}


def issue_parts(
    months: tuple[int, ...], start_month: int
) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """The months of a target already observed at an issue, and those remaining.

    A month before the start month is observed: the March issue of February to
    May has February observed and March to May remaining (methodology, Monthly
    forecast updates). Seasons within one calendar year only.
    """
    observed = tuple(m for m in months if m < start_month)
    remaining = tuple(m for m in months if m >= start_month)
    return observed, remaining


def _check_within_year(season: config.Season) -> None:
    if list(season.months) != sorted(season.months):
        raise NotImplementedError(
            f"Season '{season.key}' crosses the calendar year; which year labels such a "
            "season is not decided in docs/methodology.md."
        )


def total(precip: xr.DataArray, months: tuple[int, ...]) -> xr.DataArray:
    """Total over ``months`` for every year whose months are all in the record."""
    sel = precip.sel(time=precip["time"].dt.month.isin(months))
    year = sel["time"].dt.year
    present = sel["time"].groupby(year).count()
    complete = present["year"].values[present.values == len(months)]
    grouped = sel.groupby(year)
    summed = grouped.sum("time", min_count=len(months))
    out = summed.sel(year=complete)
    out.attrs = {"units": "mm", "months": list(months)}
    return out


def season_totals(
    chirps: xr.Dataset,
    season: config.Season,
    years: tuple[int, int] | None = None,
) -> xr.Dataset:
    """The three targets as variables of one Dataset with dims (year, lat, lon)."""
    _check_within_year(season)
    precip = chirps["precip"]
    # Only years whose whole season is in the record, so the three targets share years.
    parts = xr.align(
        *(
            total(precip, months).rename(key)
            for key, months in target_months(season).items()
        ),
        join="inner",
    )
    out = xr.merge(parts, combine_attrs="drop_conflicts").astype("float32")
    if years is not None:
        first, last = years
        held = out["year"].values
        missing = sorted(set(range(first, last + 1)) - set(held.tolist()))
        if missing:
            raise ValueError(f"Seasons missing from the CHIRPS record: {missing}")
        out = out.sel(year=slice(first, last))
    out.attrs = {
        "season": season.key,
        "targets": list(target_months(season)),
        "source": "CHIRPS v3.0 store, sum of monthly totals",
    }
    out["year"] = out["year"].astype(np.int32)
    return out
