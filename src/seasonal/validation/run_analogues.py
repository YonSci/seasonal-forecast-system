"""Cross-validated check of the analogue years (methodology, Analogue years;
decisions of 2027-01-02).

Run as::

    python -m seasonal.validation.run_analogues --domain <key> --season <key> \\
        --target <key> --start-month M

For each year of the record (1981 to 2026 for Belg), left out in turn:

1. the fold's EOF baseline fit gives the weights and the standardised
   predictors: the fit on the training years (the held-out year excluded) is
   made again here, and the number of components kept is read from the EOF
   baseline hindcast of the same target and issue, whose inner loop chose it
   without the held-out year. The hindcast stores which predictors each
   fold's lasso kept, and the fit made here must keep the same ones;
2. the candidates are the other years whose Nino 3.4 changed in the same
   direction, and the five closest are the analogues;
3. the analogue forecast at each cell is (n + 1) / 8 from the categories the
   five analogues' totals of the whole target fell in, against the tercile
   boundaries of the training years (the held-out year excluded);
4. it is scored against the held-out year's category with the ranked
   probability skill score against climatology (a third each).

The analogues are labelled illustration only for a target and issue where
the country score is not above zero. Written to
``<SEASONAL_DATA_DIR>/outputs/hindcast/analogues/<domain>/<season>/<target>/
start<MM>/skill.json``.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import polars as pl
import xarray as xr

from seasonal import config
from seasonal.data import mask
from seasonal.data.chirps import open_chirps
from seasonal.data.targets import target_months
from seasonal.models import analogues as an
from seasonal.models import eof_baseline as eof
from seasonal.models.run_heldout import (
    _git_commit,
    assemble,
    check_has_forecast_part,
    issue_totals,
    known_cells,
)
from seasonal.predictors import indices
from seasonal.validation import hindcast
from seasonal.validation.run_combined import _areas
from seasonal.validation.run_skill import output_dir

MODEL = "analogues"
SOURCE_MODEL = "eof_baseline"
SKILL_ABOVE = 0.0  # illustration only at or below this country score


def rps(probs: np.ndarray, category: np.ndarray) -> np.ndarray:
    """(year, cell) ranked probability score of probs (year, 3, cell) for the
    observed category (year, cell)."""
    cum_p = np.cumsum(probs, axis=1)[:, :2]
    obs = np.stack([category == c for c in range(3)], axis=1).astype(float)
    cum_o = np.cumsum(obs, axis=1)[:, :2]
    return np.sum((cum_p - cum_o) ** 2, axis=1)


def rpss(
    probs: np.ndarray, category: np.ndarray, w: np.ndarray
) -> tuple[np.ndarray, float]:
    """Per cell (cell,) and for the area of weights w (cell,), against a third each."""
    score = rps(probs, category)
    ref = rps(np.full_like(probs, 1.0 / 3.0), category)
    per_cell = 1.0 - score.sum(0) / ref.sum(0)
    area = 1.0 - float(np.sum(w * score.sum(0)) / np.sum(w * ref.sum(0)))
    return per_cell, area


def _fold(
    held_out: int,
    years: np.ndarray,
    mm: np.ndarray,
    x: np.ndarray,
    detrend: np.ndarray,
    cells: eof.Cells,
    settings: config.EofSettings,
    info: dict,
) -> an.FoldFit:
    train = years != held_out
    f = eof.fit(years[train], np.sqrt(mm[train]), x[train], detrend, cells, settings)
    if f.selected.tolist() != info["selected"]:
        raise ValueError(
            f"the fit of fold {held_out} keeps other predictors than the EOF baseline "
            "hindcast's: rerun python -m seasonal.validation.run_skill for it"
        )
    return an.FoldFit.of(f, int(info["components_kept"]))


def fold_fits(
    folder,
    years: np.ndarray,
    mm: np.ndarray,
    x: np.ndarray,
    detrend: np.ndarray,
    cells: eof.Cells,
    settings: config.EofSettings,
    workers: int = 1,
) -> dict[int, an.FoldFit]:
    """Every fold's fit, with the components kept from the EOF hindcast cache."""
    infos = {}
    for y in years:
        path = folder / "cache" / f"{int(y)}.json"
        if not path.is_file():
            raise SystemExit(
                f"the EOF baseline hindcast has no fold {int(y)} at {folder}: run it first"
            )
        infos[int(y)] = json.loads(path.read_text())
    args = (years, mm, x, detrend, cells, settings)
    if workers <= 1:
        return {y: _fold(y, *args, infos[y]) for y in infos}
    with ProcessPoolExecutor(
        max_workers=workers, initializer=hindcast._limit_threads
    ) as pool:
        futures = {y: pool.submit(_fold, y, *args, infos[y]) for y in infos}
        return {y: f.result() for y, f in futures.items()}


def check(
    years: np.ndarray,
    target_mm: np.ndarray,
    x: np.ndarray,
    change: np.ndarray,
    fits: dict[int, an.FoldFit],
    n: int = an.N_COMPUTED,
) -> dict:
    """The leave-one-year-out analogue forecasts: probabilities (year, 3, cell),
    observed categories (year, cell) and the analogues of each year checked.
    A year whose change in Nino 3.4 is not known is not checked."""
    probs, cats, chosen = [], [], {}
    unknown = an.direction(change) == an.UNKNOWN
    checked = years[~unknown]
    for i, y in enumerate(years):
        if unknown[i]:
            continue
        train = years != y
        bounds = eof.tercile_bounds_mm(target_mm[train])
        c = an.choose(int(y), years, x, change, fits[int(y)], train, n)
        rows = np.searchsorted(years, c.years)
        probs.append(an.analogue_probabilities(eof.category(target_mm[rows], bounds)))
        cats.append(eof.category(target_mm[i], bounds))
        chosen[int(y)] = {
            "analogues": c.years.tolist(),
            "distance": [round(float(d), 4) for d in c.distance],
            "candidates": c.candidates,
            "enso_direction": c.direction,
        }
    return {
        "probs": np.stack(probs),
        "category": np.stack(cats),
        "chosen": chosen,
        "years_checked": checked,
        "years_without_enso_direction": years[unknown].astype(int).tolist(),
    }


def run(
    domain: config.Domain,
    season: config.Season,
    target: str,
    start: int,
    workers: int = 1,
) -> dict:
    t0 = time.monotonic()
    targets = target_months(season)
    check_has_forecast_part(target, targets[target], start)
    pool = config.predictor_pool(season.key, domain.key)
    lag = int(pool["lag_months"])
    names = list(pool["predictors"])
    chirps = open_chirps(domain)
    parts = issue_totals(chirps, season, target, start)
    country = xr.open_zarr(mask.country_store(domain), consolidated=False)
    flags = xr.open_zarr(mask.dry_store(season, domain), consolidated=False)
    area = mask.forecast_area(country, flags, target)
    parquet, _ = indices.output_paths()
    table = pl.read_parquet(parquet)
    years, cells, mm, x = assemble(parts.forecast, area, table, names, start, lag)
    known = known_cells(parts, cells)
    target_mm = mm if known is None else known + mm  # how the season ended

    source = output_dir(SOURCE_MODEL, domain.key, season.key, target, start)
    definitions = config.predictor_settings()["predictors"]
    detrend = np.array([definitions[n].get("detrend") == "linear" for n in names])
    fits = fold_fits(
        source, years, mm, x, detrend, cells, config.eof_settings(), workers
    )
    change = an.enso_change(table, years, start, lag)
    result = check(years, target_mm, x, change, fits)

    w = cells.area_weights()
    areas = _areas(domain, cells)
    per_cell, country_rpss = rpss(result["probs"], result["category"], w)
    scores = {
        name: rpss(result["probs"][:, :, sel], result["category"][:, sel], w[sel])[1]
        for name, sel in areas.items()
    }
    recent = [
        y
        for v in result["chosen"].values()
        for y in v["analogues"]
        if y >= years[-1] - 9
    ]
    record = {
        "model": MODEL,
        "created_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "code_commit": _git_commit(),
        "domain": domain.key,
        "season": season.key,
        "target": target,
        "start_month": start,
        "years": [int(years[0]), int(years[-1])],
        "n_years": len(years),
        "years_checked": len(result["years_checked"]),
        "years_without_enso_direction": result["years_without_enso_direction"],
        "design": "leave-one-year-out; the analogues of each year chosen among the other years",
        "weights_from": SOURCE_MODEL,
        "source_fingerprint": (source / "cache" / "fingerprint.txt").read_text(),
        "predictors": names,
        "n_analogues": an.N_COMPUTED,
        "rpss": scores,
        "share_of_cells_with_rpss_above_zero": float(np.mean(per_cell > 0)),
        "skill_above": SKILL_ABOVE,
        "label": "shown" if country_rpss > SKILL_ABOVE else "illustration_only",
        # a check of the trend removal: analogues from the last ten years of the
        # record, against their share of the candidates (10 of 45 years)
        "share_of_analogues_from_the_last_ten_years": len(recent)
        / sum(len(v["analogues"]) for v in result["chosen"].values()),
        "chosen": result["chosen"],
        "run_seconds": round(time.monotonic() - t0, 1),
    }
    out = output_dir(MODEL, domain.key, season.key, target, start)
    out.mkdir(parents=True, exist_ok=True)
    (out / "skill.json").write_text(json.dumps(record, indent=1))
    ds = xr.Dataset({"rpss": cells.grid(per_cell, {})})
    ds.attrs = {"model": MODEL, "target": target, "start_month": start}
    ds.to_zarr(out / "skill_all.zarr", mode="w", consolidated=False)
    print(
        f"analogues {target} start {start:02d}: country RPSS {country_rpss:.3f} "
        f"({record['label']})"
    )
    return record


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--start-month", type=int, required=True)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args(argv)
    config.load_env()
    run(
        config.domain(args.domain),
        config.seasons()[args.season],
        args.target,
        args.start_month,
        args.workers,
    )


if __name__ == "__main__":
    main()
