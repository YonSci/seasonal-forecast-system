"""Leave-one-year-out hindcast and skill of one model for one target and issue.

Run as::

    python -m seasonal.validation.run_skill --domain <key> --season <key> \\
        --target <season|sub-season key> --model eof_baseline|cca|eof_forecast_sst \\
        [--start-month M] [--workers N]

Every season of the record, from the season's ``record_start_year`` to the last
complete one, is held out in turn and forecast from all the others.

``eof_forecast_sst`` is the EOF baseline with the pool's ``forecast_sst``
predictor set: the SST indices of a C3S system's forecast for the target's
months still to come (``seasonal.predictors.forecast_sst``). Its record is the
system's hindcast years inside the season's ``hindcast_period`` only, as it is
trained on the hindcast (decisions of 2027-01-01). Writes,
under ``<SEASONAL_DATA_DIR>/outputs/hindcast/<model>/<domain>/<season>/<target>/start<MM>/``:

- ``hindcast.zarr``: (year, lat, lon) forecasts beside the observed totals;
- ``skill_<period>.zarr``: the cell scores, for the whole record and for the
  season's ``hindcast_period`` (scored on those years of the same hindcast);
- ``skill.json``: area scores for the country and each regime, pooled
  reliability, counts of cells without skill, and what the model chose per year;
- ``cache/``: the finished years, so that a stopped run resumes.
"""

from __future__ import annotations

import argparse
import datetime as dt
import functools
import json
import time
from pathlib import Path

import numpy as np
import polars as pl
import xarray as xr

from seasonal import config
from seasonal.data import mask
from seasonal.data.c3s import open_c3s
from seasonal.data.chirps import open_chirps
from seasonal.data.ersst import open_ersst
from seasonal.data.targets import target_months
from seasonal.models import cca
from seasonal.models import eof_baseline as eof
from seasonal.models.run_heldout import (
    IssueTotals,
    _git_commit,
    area_cells,
    assemble,
    check_has_forecast_part,
    issue_totals,
    known_cells,
    predictor_month,
)
from seasonal.predictors import forecast_sst, indices
from seasonal.validation import hindcast, skill

MODELS = ("eof_baseline", "cca", "eof_forecast_sst")
EOF_MODELS = ("eof_baseline", "eof_forecast_sst")
ACC_ALPHA = 0.05  # one-sided significance level for the count of cells


def output_dir(
    model: str, domain: str, season: str, target: str, start_month: int
) -> Path:
    return (
        config.data_dir()
        / "outputs"
        / "hindcast"
        / model
        / domain
        / season
        / target
        / f"start{start_month:02d}"
    )


def forecast_sst_inputs(
    pool: dict,
    season: config.Season,
    parts: IssueTotals,
    area: xr.DataArray,
    start_month: int,
) -> tuple:
    """Inputs of ``eof_forecast_sst``: the issue totals cut to the forecast's
    hindcast years in the season's hindcast period, the predictor names, years,
    cells, totals (year, cell) in mm, the forecast SST indices (year, predictor)
    and the record of the source (CLAUDE.md, rule 10)."""
    fsst = pool.get("forecast_sst")
    if not fsst:
        raise SystemExit("the predictor pool has no forecast_sst set")
    names = list(fsst["predictors"])
    store = open_c3s(fsst["system"], "sst", start_month)
    lo, hi = season.hindcast_period
    offered = {int(y) for y in store["year"].values}
    years = np.array(
        [
            int(y)
            for y in parts.forecast["year"].values
            if lo <= y <= hi and y in offered
        ]
    )
    if len(years) < 10:
        raise SystemExit(f"only {len(years)} forecast SST years in {lo} to {hi}")
    cut = {"year": years}
    parts = IssueTotals(
        parts.target.sel(cut),
        parts.forecast.sel(cut),
        None if parts.known is None else parts.known.sel(cut),
        parts.observed_months,
        parts.remaining_months,
    )
    cells = area_cells(area)
    mm = cells.take(parts.forecast.transpose("year", "lat", "lon").compute())
    if not np.isfinite(mm).all():
        raise ValueError("missing totals at cells of the forecast area")
    definitions = config.predictor_settings()["predictors"]
    x = forecast_sst.forecast_indices(
        store["sst"], definitions, names, parts.remaining_months, years
    )
    members = json.loads(store.attrs.get("members_by_year", "{}"))
    source = {
        "system_key": fsst["system"],
        "originating_centre": store.attrs.get("originating_centre"),
        "system": store.attrs.get("system"),
        "hindcast_years": [int(years[0]), int(years[-1])],
        "months": list(parts.remaining_months),
        "members_by_year": {str(y): members.get(str(y)) for y in years},
        "catalogue": store.attrs.get("catalogue"),
    }
    return parts, names, years, cells, mm, x, source


def one_sided_p(acc: xr.DataArray, p_two_sided: xr.DataArray) -> xr.DataArray:
    """p-value of a positive correlation, from the two-sided p-value."""
    return xr.where(acc > 0, p_two_sided / 2.0, 1.0 - p_two_sided / 2.0)


def score_period(
    flat: xr.Dataset,
    climatology: xr.DataArray,
    cells_ds: xr.Dataset,
    areas: dict[str, xr.DataArray],
    years: np.ndarray,
    reference: xr.DataArray | None = None,
) -> tuple[xr.Dataset, dict]:
    sub = flat.sel(year=years)
    clim = climatology.sel(year=years)
    ref = None if reference is None else reference.sel(year=years)
    probs = xr.concat(
        [sub["prob_below"], sub["prob_near"], sub["prob_above"]], dim="category"
    ).transpose("year", "cell", "category")
    observed = np.sqrt(sub["observed_mm"])
    cat = sub["observed_category"]
    scores = skill.cell_scores(sub["centre_sqrt"], observed, clim, probs, cat, ref)
    p_one = one_sided_p(scores["acc"], scores["acc_p_value"])
    summary = {
        "years": [int(years[0]), int(years[-1])],
        "n_years": len(years),
        "cells": int(flat.sizes["cell"]),
        "cells_rpss_negative": int((scores["rpss"] < 0).sum()),
        "cells_rmsess_negative": int((scores["rmsess"] < 0).sum()),
        "cells_acc_significant_5pct_one_sided": int((p_one < ACC_ALPHA).sum()),
        **(
            {}
            if ref is None
            else {
                "cells_rpss_added_negative": int((scores["rpss_added"] < 0).sum()),
                "cells_rpss_added_undefined": int(scores["rpss_added"].isnull().sum()),
            }
        ),
        "areas": {},
        "reliability": {},
    }
    for name, member in areas.items():
        summary["areas"][name] = skill.area_scores(
            sub["centre_sqrt"], observed, clim, probs, cat, cells_ds, member, ref
        )
        summary["reliability"][name] = skill.reliability(probs, cat, member)
    scores["acc_p_value_one_sided"] = p_one
    return scores, summary


def evaluate(
    ds: xr.Dataset,
    cells: eof.Cells,
    areas: dict[str, np.ndarray],
    periods: dict[str, np.ndarray],
) -> dict[str, tuple[xr.Dataset, dict]]:
    """Cell skill maps (lat, lon) and the summary of each period of the hindcast.

    The climatology of each year is the mean of all the other years of the
    hindcast, whichever period is scored: it is the training-year mean of the
    fold that forecast that year.
    """
    flat = hindcast.flat(ds, cells)
    climatology = skill.loo_climatology(np.sqrt(flat["observed_mm"]))
    reference = (
        None
        if "known_mm" not in flat
        else skill.observed_part_reference(
            flat["known_mm"],
            flat["observed_mm"],
            flat["tercile_lower_mm"],
            flat["tercile_upper_mm"],
        )
    )
    cells_ds = xr.Dataset(coords={"lat": ("cell", cells.lat)})
    members = {k: xr.DataArray(v, dims="cell") for k, v in areas.items()}
    out = {}
    for name, yrs in periods.items():
        scores, summary = score_period(
            flat, climatology, cells_ds, members, yrs, reference
        )
        grid = xr.Dataset(
            {v: cells.grid(scores[v].values, {}) for v in scores.data_vars}
        ).astype("float32")
        grid.attrs = {"period": f"{yrs[0]}-{yrs[-1]}"}
        out[name] = (grid, summary)
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--model", required=True, choices=MODELS)
    parser.add_argument("--start-month", type=int)
    parser.add_argument("--workers", type=int, default=1)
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
    lag = int(pool["lag_months"])

    chirps = open_chirps(domain)
    parts = issue_totals(chirps, season, args.target, start_month)
    country = xr.open_zarr(mask.country_store(domain), consolidated=False)
    flags = xr.open_zarr(mask.dry_store(season, domain), consolidated=False)
    area = mask.forecast_area(country, flags, args.target)
    source = None
    if args.model == "eof_forecast_sst":
        parts, names, years, cells, mm, x, source = forecast_sst_inputs(
            pool, season, parts, area, start_month
        )
    else:
        parquet, _ = indices.output_paths()
        names = list(pool["predictors"])
        years, cells, mm, x = assemble(
            parts.forecast, area, pl.read_parquet(parquet), names, start_month, lag
        )
    known = known_cells(parts, cells)
    target_mm = mm if known is None else known + mm  # what the hindcast is scored on

    if args.model in EOF_MODELS:
        definitions = config.predictor_settings()["predictors"]
        detrend = np.array([definitions[n].get("detrend") == "linear" for n in names])
        settings = config.eof_settings()
        fn = functools.partial(
            eof.hindcast_year,
            years=years,
            totals_mm=mm,
            x=x,
            detrend=detrend,
            cells=cells,
            settings=settings,
            known_mm=known,
        )
        parts_key = () if known is None else (known,)  # unchanged without one
        key = hindcast.fingerprint(
            args.model,
            years,
            mm,
            x,
            detrend,
            cells.lat,
            cells.lon,
            settings,
            *parts_key,
        )
    else:
        settings = config.cca_settings()
        months = [predictor_month(int(y), start_month, lag) for y in years]
        ersst = open_ersst()
        sst, sst_cells = cca.sst_field(ersst["sst"], settings.sst_box, months)
        fn = functools.partial(
            cca.hindcast_year,
            years=years,
            totals_mm=mm,
            sst=sst,
            cells=cells,
            sst_cells=sst_cells,
            settings=settings,
            known_mm=known,
        )
        parts_key = () if known is None else (known,)  # unchanged without one
        key = hindcast.fingerprint(
            args.model,
            years,
            mm,
            sst,
            cells.lat,
            cells.lon,
            sst_cells.lat,
            sst_cells.lon,
            settings,
            *parts_key,
        )

    out = output_dir(args.model, domain.key, season.key, args.target, start_month)
    results = hindcast.run(fn, years, out / "cache", key, workers=args.workers)
    ds = hindcast.to_dataset(results, cells, target_mm, known)
    ds.attrs = {
        "model": args.model,
        "domain": domain.key,
        "season": season.key,
        "target": args.target,
        "start_month": start_month,
        "observed_months": list(parts.observed_months),
        "forecast_months": list(parts.remaining_months),
        "design": "leave-one-year-out; each year forecast from all the other years",
    }
    ds.to_zarr(out / "hindcast.zarr", mode="w", consolidated=False)

    areas = {"country": np.ones(cells.size, dtype=bool)}
    if domain.regimes is not None:
        regimes = xr.open_zarr(mask.regime_store(domain), consolidated=False).load()
        for k in domain.regimes.units:
            areas[k] = cells.take(regimes[f"in_{k}"]).astype(bool)

    periods = {
        "all": years,
        "hindcast_period": years[
            (years >= season.hindcast_period[0]) & (years <= season.hindcast_period[1])
        ],
    }
    record = {
        "model": args.model,
        "created_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "code_commit": _git_commit(),
        "domain": domain.key,
        "season": season.key,
        "target": args.target,
        "start_month": start_month,
        "observed_months": list(parts.observed_months),
        "forecast_months": list(parts.remaining_months),
        "predictors": names if args.model in EOF_MODELS else "ERSST field",
        **({} if source is None else {"forecast_sst": source}),
        "settings": repr(settings),
        "periods": {},
        "per_year": {str(y): results[int(y)]["info"] for y in years},
    }
    for name, (grid, summary) in evaluate(ds, cells, areas, periods).items():
        grid.attrs["model"] = args.model
        grid.to_zarr(out / f"skill_{name}.zarr", mode="w", consolidated=False)
        record["periods"][name] = summary

    if args.model in EOF_MODELS:
        sel = np.array(
            [results[int(y)]["info"]["selected"] for y in years]
        )  # (year, mode, predictor)
        kept = np.array([results[int(y)]["info"]["components_kept"] for y in years])
        record["selection_across_folds"] = {
            f"mode_{m + 1}": {n: int(sel[:, m, j].sum()) for j, n in enumerate(names)}
            for m in range(sel.shape[1])
        }
        record["components_kept_counts"] = {
            str(k): int((kept == k).sum()) for k in sorted(set(kept.tolist()))
        }
    else:
        combos = [
            tuple(
                results[int(y)]["info"][k]
                for k in ("sst_modes", "rain_modes", "cca_modes")
            )
            for y in years
        ]
        record["choices_counts"] = {
            str(c): combos.count(c) for c in sorted(set(combos))
        }
    record["run_seconds"] = round(time.monotonic() - started, 1)
    (out / "skill.json").write_text(json.dumps(record, indent=1))

    print(f"wrote {out}")
    for name, summary in record["periods"].items():
        a = summary["areas"]
        line = ", ".join(
            f"{k}: RPSS {v['rpss']:.3f} ACC {v['acc_mean']:.3f} RMSESS {v['rmsess']:.3f}"
            for k, v in a.items()
        )
        print(f"{name} {summary['years'][0]}-{summary['years'][1]}: {line}")
    print(f"run time {record['run_seconds']} s")


if __name__ == "__main__":
    main()
