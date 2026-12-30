"""Forecast map for one held-out year with the EOF baseline.

Run as::

    python -m seasonal.models.run_heldout --domain <key> --season <key> \\
        --target <season|sub-season key> --year <held-out year> [--start-month M]

Every other season of the record, from the season's ``record_start_year`` to
the last complete one, is a training year. Writes, under
``<SEASONAL_DATA_DIR>/outputs/eof_baseline/<domain>/<season>/<target>/start<MM>/``,
``heldout_<year>.zarr`` (the maps and the EOF patterns) and
``heldout_<year>.json`` (everything fitted, and the inputs used).

The observed total of the held-out year is read only to be stored beside the
forecast for comparison, after the forecast is made.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import polars as pl
import xarray as xr

from seasonal import config
from seasonal.data import mask
from seasonal.data.chirps import open_chirps
from seasonal.data.targets import issue_parts, season_totals, target_months, total
from seasonal.models import eof_baseline as eof
from seasonal.predictors import indices


def predictor_month(season_year: int, start_month: int, lag_months: int) -> dt.date:
    """The month whose predictor values serve an issue in start_month of season_year."""
    m = season_year * 12 + (start_month - 1) - lag_months
    return dt.date(m // 12, m % 12 + 1, 1)


def check_has_forecast_part(
    target_key: str, target: tuple[int, ...], start_month: int
) -> None:
    """Refuse an issue at which the whole target is already observed."""
    if not issue_parts(target, start_month)[1]:
        raise ValueError(
            f"target '{target_key}' is complete at start month {start_month}: "
            "it is published as observed, not forecast"
        )


@dataclass(frozen=True)
class IssueTotals:
    """The rainfall of one target at one issue, over the years of the record.

    ``forecast`` is the total of the months the model forecasts; ``known`` the
    total of the months already observed, or None when there are none; and
    ``target`` their sum, the whole target. All three share the years of
    ``season_totals`` (decision of 2026-12-30).
    """

    target: xr.DataArray
    forecast: xr.DataArray
    known: xr.DataArray | None
    observed_months: tuple[int, ...]
    remaining_months: tuple[int, ...]


def issue_totals(
    chirps: xr.Dataset, season: config.Season, target_key: str, start_month: int
) -> IssueTotals:
    months = target_months(season)[target_key]
    observed, remaining = issue_parts(months, start_month)
    full = season_totals(chirps, season)[target_key]
    full = full.sel(year=full["year"] >= season.record_start_year)
    if not observed:
        return IssueTotals(full, full, None, observed, remaining)
    years = full["year"]
    precip = chirps["precip"]
    rest = total(precip, remaining).sel(year=years).astype("float32")
    known = total(precip, observed).sel(year=years).astype("float32")
    return IssueTotals(full, rest, known, observed, remaining)


@dataclass(frozen=True)
class ObservedPart:
    total: xr.DataArray  # (lat, lon), mm
    preliminary_months: tuple[int, ...]  # the months taken from preliminary CHIRPS


def observed_part(
    chirps: xr.Dataset,
    months: tuple[int, ...],
    season_year: int,
    preliminary: xr.Dataset | None = None,
) -> ObservedPart:
    """The observed total of the given months of season_year, as (lat, lon).

    Each month comes from final CHIRPS when it is ingested, otherwise from the
    preliminary store (methodology, Preliminary CHIRPS, decisions of
    2026-12-30). With every month final, the total is computed as before.
    """
    final = set(chirps["time"].values.astype("datetime64[M]"))
    prelim = (
        set()
        if preliminary is None
        else set(preliminary["time"].values.astype("datetime64[M]"))
    )
    wanted = {m: np.datetime64(f"{season_year:04d}-{m:02d}", "M") for m in months}
    from_prelim = tuple(m for m, t in wanted.items() if t not in final and t in prelim)
    missing = [m for m, t in wanted.items() if t not in final and t not in prelim]
    if missing:
        raise ValueError(
            f"CHIRPS has neither a final nor a preliminary file for months {missing} "
            f"of {season_year}. Download the preliminary months with: python -m "
            "seasonal.data.download chirps_prelim --first YYYY-MM --last YYYY-MM, "
            "then: python -m seasonal.data.chirps --domain <key> --preliminary"
        )
    if not from_prelim:
        part = total(chirps["precip"], months)
        return ObservedPart(part.sel(year=season_year).astype("float32"), ())
    fields = [
        (preliminary if m in from_prelim else chirps)["precip"]
        .sel(time=t.astype("datetime64[ns]"))
        .drop_vars("time")
        for m, t in wanted.items()
    ]
    summed = xr.concat(fields, dim="month").sum("month", min_count=len(fields))
    return ObservedPart(summed.astype("float32"), from_prelim)


def area_cells(area: xr.DataArray) -> eof.Cells:
    """The cells of a forecast area (lat, lon) of booleans, on its grid."""
    area = area.transpose("lat", "lon").compute()
    lat2, lon2 = xr.broadcast(area["lat"], area["lon"])
    inside = area.values.astype(bool)
    return eof.Cells(
        lat=lat2.values[inside],
        lon=lon2.values[inside],
        grid_lat=area["lat"].values,
        grid_lon=area["lon"].values,
    )


def assemble(
    totals: xr.DataArray,
    area: xr.DataArray,
    table: pl.DataFrame,
    names: list[str],
    start_month: int,
    lag_months: int,
) -> tuple[np.ndarray, eof.Cells, np.ndarray, np.ndarray]:
    """Years, cells, totals (year, cell) in mm and predictors (year, predictor)."""
    cells = area_cells(area)
    years = totals["year"].values.astype(int)
    mm = cells.take(totals.transpose("year", "lat", "lon").compute())
    if not np.isfinite(mm).all():
        raise ValueError("missing totals at cells of the forecast area")

    x = predictor_rows(table, names, years, start_month, lag_months)
    return years, cells, mm, x


def known_cells(parts: IssueTotals, cells: eof.Cells) -> np.ndarray | None:
    """(year, cell) observed part in mm at the cells, or None."""
    if parts.known is None:
        return None
    known = cells.take(parts.known.transpose("year", "lat", "lon").compute())
    if not np.isfinite(known).all():
        raise ValueError("missing observed totals at cells of the forecast area")
    return known.astype(float)


def predictor_rows(
    table: pl.DataFrame,
    names: list[str],
    years: np.ndarray,
    start_month: int,
    lag_months: int,
) -> np.ndarray:
    """(year, predictor) values of the predictor month of each season year."""
    months = [predictor_month(int(y), start_month, lag_months) for y in years]
    rows = pl.DataFrame({"month": months}).join(table, on="month", how="left")
    x = rows.select(names).to_numpy().astype(float)
    if not np.isfinite(x).all():
        missing = [
            str(m) for m, ok in zip(months, np.isfinite(x).all(axis=1)) if not ok
        ]
        raise ValueError(f"predictor values missing for months {missing}")
    return x


def to_dataset(
    result: eof.HeldOut, cells: eof.Cells, observed_mm: np.ndarray
) -> xr.Dataset:
    lead: dict[str, np.ndarray] = {}

    def grid(v: np.ndarray) -> xr.DataArray:
        return cells.grid(v, lead)

    probs = result.probabilities
    observed_cat = eof.category(observed_mm, result.bounds_mm)
    likely = probs.argmax(axis=0)
    ds = xr.Dataset(
        {
            "centre_sqrt": grid(result.centre),
            "width_sqrt": grid(result.width),
            "median_mm": grid(result.median_mm),
            "training_median_mm": grid(result.training_median_mm),
            "share_of_normal": grid(result.median_mm / result.training_median_mm),
            "prob_below": grid(probs[0]),
            "prob_near": grid(probs[1]),
            "prob_above": grid(probs[2]),
            "most_likely_category": grid(likely.astype(float)),
            "tercile_lower_mm": grid(result.bounds_mm[0]),
            "tercile_upper_mm": grid(result.bounds_mm[1]),
            "observed_mm": grid(observed_mm),
            "observed_category": grid(observed_cat.astype(float)),
            "components": cells.grid(
                result.fit.components,
                {"mode": np.arange(1, result.fit.components.shape[0] + 1)},
            ),
            "explained_variance_ratio": xr.DataArray(
                result.fit.explained_variance_ratio,
                dims="mode",
                coords={"mode": np.arange(1, result.fit.components.shape[0] + 1)},
            ),
        }
    )
    ds["most_likely_category"].attrs["flag_meanings"] = (
        "0 below, 1 near, 2 above normal"
    )
    ds["observed_category"].attrs["flag_meanings"] = "0 below, 1 near, 2 above normal"
    ds["components"].attrs["note"] = (
        "EOF patterns in xeofs' sqrt(cos(lat))-weighted space"
    )
    return ds.astype("float32")


def _git_commit() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=config.REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        dirty = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=config.REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        return out.stdout.strip() + (" (uncommitted changes)" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def record(
    result: eof.HeldOut,
    names: list[str],
    detrend: np.ndarray,
    settings: config.EofSettings,
    context: dict,
) -> dict:
    f = result.fit
    ks = list(range(settings.min_components, settings.max_components + 1))
    modes = []
    for i in range(f.components.shape[0]):
        modes.append(
            {
                "mode": i + 1,
                "explained_variance_ratio": float(f.explained_variance_ratio[i]),
                "used": i < result.k,
                "lasso_alpha": float(f.alpha[i]),
                "intercept": float(f.intercept[i]),
                "coef": {n: float(c) for n, c in zip(names, f.coef[i])},
                "selected": [n for n, s in zip(names, f.selected[i]) if s],
                "inner_selected_of_fits": {
                    n: int(c) for n, c in zip(names, result.inner_selected[i])
                },
            }
        )
    return {
        **context,
        "held_out_year": result.year,
        "training_years": [int(y) for y in f.years],
        "n_inner_fits": len(f.years),
        "components_kept": result.k,
        "component_errors": {
            str(k): float(e) for k, e in zip(ks, result.component_errors)
        },
        "component_error_definition": (
            "area-weighted mean squared leave-one-year-out error of the standardised "
            "field over the training years"
        ),
        "width_definition": "root mean square leave-one-year-out error, square-root mm",
        "modes": modes,
        "predictors": {
            n: {
                "detrended": bool(d),
                "trend_slope_per_year": float(s),
                "trend_intercept": float(c),
                "mean_after_detrend": float(m),
                "std_after_detrend": float(sd),
            }
            for n, d, s, c, m, sd in zip(
                names, detrend, f.trend_slope, f.trend_intercept, f.x_mean, f.x_std
            )
        },
        "settings": {
            "min_components": settings.min_components,
            "max_components": settings.max_components,
            "lasso_n_alphas": settings.n_alphas,
            "lasso_alpha_ratio": settings.alpha_ratio,
            "lasso_max_iter": settings.max_iter,
        },
        "cells_with_negative_centre": int((result.centre < 0).sum()),
    }


def output_dir(domain: str, season: str, target: str, start_month: int) -> Path:
    return (
        config.data_dir()
        / "outputs"
        / "eof_baseline"
        / domain
        / season
        / target
        / f"start{start_month:02d}"
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument(
        "--target", required=True, help="the season key's 'season' or a sub-season"
    )
    parser.add_argument("--year", type=int, required=True, help="held-out season year")
    parser.add_argument(
        "--start-month", type=int, help="issue month; default the first start month"
    )
    args = parser.parse_args(argv)
    config.load_env()
    started = time.monotonic()

    domain, season = config.domain(args.domain), config.seasons()[args.season]
    targets = target_months(season)
    if args.target not in targets:
        raise SystemExit(f"target must be one of {list(targets)}")
    start_month = args.start_month or season.start_months[0]
    if start_month not in season.start_months:
        raise SystemExit(f"start month must be one of {season.start_months}")
    check_has_forecast_part(args.target, targets[args.target], start_month)

    pool = config.predictor_pool(season.key, domain.key)
    definitions = config.predictor_settings()["predictors"]
    names = list(pool["predictors"])
    detrend = np.array([definitions[n].get("detrend") == "linear" for n in names])
    settings = config.eof_settings()

    chirps = open_chirps(domain)
    parts = issue_totals(chirps, season, args.target, start_month)
    country = xr.open_zarr(mask.country_store(domain), consolidated=False)
    flags = xr.open_zarr(mask.dry_store(season, domain), consolidated=False)
    area = mask.forecast_area(country, flags, args.target)
    parquet, sidecar = indices.output_paths()
    table = pl.read_parquet(parquet)

    years, cells, mm, x = assemble(
        parts.forecast, area, table, names, start_month, int(pool["lag_months"])
    )
    known = known_cells(parts, cells)
    result = eof.forecast_held_out(
        years, mm, x, detrend, cells, args.year, settings, known
    )
    # read only now, for comparison: the whole target of the held-out year
    target_mm = mm if known is None else known + mm
    observed = target_mm[years == args.year][0]

    out = output_dir(domain.key, season.key, args.target, start_month)
    out.mkdir(parents=True, exist_ok=True)
    zarr_path, json_path = (
        out / f"heldout_{args.year}.zarr",
        out / f"heldout_{args.year}.json",
    )
    ds = to_dataset(result, cells, observed)
    ds.attrs = {
        "title": f"EOF baseline forecast for held-out season {args.year}",
        "domain": domain.key,
        "season": season.key,
        "target": args.target,
        "start_month": start_month,
    }
    ds.to_zarr(zarr_path, mode="w", consolidated=False)
    side = json.loads(sidecar.read_text())
    context = {
        "model": "eof_baseline",
        "created_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "code_commit": _git_commit(),
        "domain": domain.key,
        "season": season.key,
        "target": args.target,
        "target_months": list(targets[args.target]),
        "observed_months": list(parts.observed_months),
        "forecast_months": list(parts.remaining_months),
        "start_month": start_month,
        "predictor_month_of_held_out_year": str(
            predictor_month(args.year, start_month, int(pool["lag_months"]))
        ),
        "cells": cells.size,
        "inputs": {
            "chirps_last_month": chirps.attrs.get("last_month"),
            "dry_mask_period": flags.attrs.get("period"),
            "indices_created_utc": side.get("created_utc"),
            "indices_sources": side.get("sources"),
        },
    }
    rec = record(result, names, detrend, settings, context)
    rec["run_seconds"] = round(time.monotonic() - started, 1)
    json_path.write_text(json.dumps(rec, indent=1))

    probs = result.probabilities
    print(f"wrote {zarr_path}")
    print(f"wrote {json_path}")
    print(
        f"held-out {args.year}: {cells.size} cells, {len(years) - 1} training years, "
        f"{result.k} components kept (errors {np.round(result.component_errors, 4).tolist()})"
    )
    print(
        "most likely category, share of cells (below/near/above): "
        f"{np.round(np.bincount(probs.argmax(0), minlength=3) / cells.size, 3).tolist()}"
    )
    print(f"run time {rec['run_seconds']} s")


if __name__ == "__main__":
    main()
