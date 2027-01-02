"""Cross-validated skill of the threshold presets (methodology, Threshold chosen
by the reader; decisions of 2027-01-02).

Run as::

    python -m seasonal.validation.run_thresholds --domain <key> --season <key> \\
        --target <key> --start-month M

It reads the stored hindcasts of the published model, the multi-system mean of
the calibrated C3S systems: for each held-out year the systems kept for that
year (``kept_per_year`` of the multi-system hindcast) and each one's centre of
the months forecast and width. For every preset of ``models.yaml thresholds``:

1. the threshold is the preset's percentile of the target's CHIRPS totals over
   the training years, the held-out year excluded, as the tercile boundaries
   of the same folds;
2. the chance of the event is the mean over the kept systems of each system's
   normal chance; with no system kept, the climatological chance (the
   multi-system mean then forecasts climatology);
3. the chances are scored against what happened with the Brier skill score,
   against the climatological chance, per cell and for each area, and with a
   reliability table pooled over the cells and years.

As a check of step 2, the same arithmetic at the tercile boundaries of the
folds must give the multi-system hindcast's own tercile probabilities; the
largest difference is recorded and a difference above CHECK_TOLERANCE (1e-5,
the rounding of the float32 stores) stops the run.

Written beside the multi-system hindcast: ``thresholds.json`` and
``skill_thresholds.zarr`` (the Brier skill score of each preset per cell),
which masks the published preset maps.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time

import numpy as np
import xarray as xr

from seasonal import config
from seasonal.models import thresholds as th
from seasonal.models.run_heldout import _git_commit, area_cells
from seasonal.validation import hindcast
from seasonal.validation.run_c3s import model_name
from seasonal.validation.run_combined import _areas, _open
from seasonal.validation.run_skill import output_dir

# the stores hold float32: a centre of about 10 is kept to about 1e-6, which
# moves a sharp chance (one month remaining) by about 1e-6; a wrong rule moves
# it by 1e-2 (the boundaries of another system's folds gave 3e-2)
CHECK_TOLERANCE = 1e-5


def multi_model() -> str:
    return f"c3s_multi_{config.multi_system_settings().method}"


def system_parts(found: dict[str, xr.Dataset], years: np.ndarray, cells) -> dict:
    """(year, cell) centre of the months forecast, width and the system's own
    tercile boundaries of every system, NaN in a year the system lacks."""
    out = {}
    for key, ds in found.items():
        if "centre_remaining_sqrt" not in ds:
            raise SystemExit(
                f"the {key} hindcast has no centre of the months forecast: rerun "
                "python -m seasonal.validation.run_c3s for it"
            )
        f = hindcast.flat(ds.reindex(year=years), cells)
        out[key] = (
            f["centre_remaining_sqrt"].values,
            f["width_sqrt"].values,
            f["tercile_lower_mm"].values,
            f["tercile_upper_mm"].values,
        )
    return out


def chances(
    event: str,
    kept: list[str],
    parts: dict,
    i: int,
    threshold: np.ndarray,
    known: np.ndarray | None,
    clim: float,
) -> np.ndarray:
    """(cell,) the multi-system chance of the event in year i."""
    if not kept:
        return np.full(threshold.shape, clim)
    centres = np.stack([parts[k][0][i] for k in kept])
    widths = np.stack([parts[k][1][i] for k in kept])
    return th.event_chance(event, centres, widths, threshold, known)


def evaluate_presets(
    years: np.ndarray,
    observed_mm: np.ndarray,
    known_mm: np.ndarray | None,
    kept_per_year: dict[int, list[str]],
    parts: dict,
    settings: config.ThresholdSettings,
) -> dict[str, dict]:
    """For each preset: the (year, cell) thresholds, chances and outcomes of the
    leave-one-year-out hindcast."""
    out = {}
    for preset in settings.presets:
        clim = th.climatological_chance(preset.event, preset.percentile)
        thr, prob = [], []
        for i, y in enumerate(years):
            train = years != y
            t = th.percentiles_mm(observed_mm[train], [preset.percentile])[0]
            known = None if known_mm is None else known_mm[i]
            thr.append(t)
            prob.append(
                chances(preset.event, kept_per_year[int(y)], parts, i, t, known, clim)
            )
        thr, prob = np.stack(thr), np.stack(prob)
        out[preset.key] = {
            "preset": preset,
            "clim": clim,
            "threshold_mm": thr,
            "chance": prob,
            "hit": th.occurred(preset.event, observed_mm, thr),
        }
    return out


def tercile_check(
    prob_below: np.ndarray,
    prob_above: np.ndarray,
    years: np.ndarray,
    kept_per_year: dict[int, list[str]],
    parts: dict,
    known_mm: np.ndarray | None,
) -> float:
    """The largest difference between the systems' mean chance below their
    tercile boundaries and the multi-system hindcast's own probabilities.

    Each system's probabilities use its own fold boundaries, from its own
    training years: a system lacking a hindcast year has other folds than the
    system the multi-system boundaries come from, so the check uses each
    system's own boundaries. prob_below and prob_above (year, cell): the
    multi-system hindcast's."""
    worst = 0.0
    for i, y in enumerate(years):
        kept = kept_per_year[int(y)]
        if not kept:
            continue
        known = None if known_mm is None else known_mm[i]
        lower, upper = [], []
        for k in kept:
            c, w, lo, hi = (a[i] for a in parts[k])
            lower.append(th.chance_below(c, w, lo, known))
            upper.append(th.chance_below(c, w, hi, known))
        lower, upper = np.mean(lower, axis=0), np.mean(upper, axis=0)
        worst = max(
            worst,
            float(np.nanmax(np.abs(lower - prob_below[i]))),
            float(np.nanmax(np.abs(1.0 - upper - prob_above[i]))),
        )
    return worst


def run(domain: config.Domain, season: config.Season, target: str, start: int) -> dict:
    t0 = time.monotonic()
    settings = config.threshold_settings()
    c3s = config.c3s_settings()
    method = config.multi_system_settings().method
    model = multi_model()
    out = output_dir(model, domain.key, season.key, target, start)
    record_path = out / "skill.json"
    if not record_path.exists():
        raise SystemExit(
            f"run the multi-system hindcast of {target} start {start} first"
        )
    record = json.loads(record_path.read_text())
    multi = _open(model, domain, season, target, start)
    years = multi["year"].values.astype(int)
    kept_per_year = {int(y): list(v) for y, v in record["kept_per_year"].items()}
    found = {}
    for key in record["systems_found"]:
        ds = _open(model_name(key, method), domain, season, target, start)
        if ds is None:
            raise SystemExit(f"the {key} hindcast of {target} start {start} is missing")
        found[key] = ds
    cells = area_cells(multi["observed_mm"].isel(year=0).notnull())
    flat = hindcast.flat(multi, cells)
    observed = flat["observed_mm"].values
    known = flat["known_mm"].values if "known_mm" in flat else None
    parts = system_parts(found, years, cells)

    worst = tercile_check(
        flat["prob_below"].values,
        flat["prob_above"].values,
        years,
        kept_per_year,
        parts,
        known,
    )
    if worst > CHECK_TOLERANCE:
        raise ValueError(
            f"the systems' chances differ from the multi-system probabilities by {worst:.2e}"
        )

    weights = cells.area_weights()
    areas = _areas(domain, cells)
    results = evaluate_presets(years, observed, known, kept_per_year, parts, settings)
    grids, summary = {}, {}
    for key, r in results.items():
        bss = th.brier_skill(r["chance"], r["hit"], r["clim"])
        grids[f"bss_{key}"] = cells.grid(bss, {})
        summary[key] = {
            "percentile": r["preset"].percentile,
            "event": r["preset"].event,
            "climatological_chance": r["clim"],
            "event_frequency": float(r["hit"].mean()),
            "areas": {
                name: {
                    "bss": th.area_brier_skill(
                        r["chance"][:, sel], r["hit"][:, sel], r["clim"], weights[sel]
                    ),
                    "share_of_cells_with_bss_above_mask": float(
                        np.mean(bss[sel] > settings.mask_bss_above)
                    ),
                }
                for name, sel in areas.items()
            },
            "reliability": th.reliability(
                r["chance"], r["hit"], settings.reliability_bins, weights
            ),
        }
    ds = xr.Dataset(grids)
    ds.attrs = {"model": model, "target": target, "start_month": start}
    ds.to_zarr(out / "skill_thresholds.zarr", mode="w", consolidated=False)
    info = {
        "model": model,
        "created_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "code_commit": _git_commit(),
        "domain": domain.key,
        "season": season.key,
        "target": target,
        "start_month": start,
        "years": [int(years[0]), int(years[-1])],
        "n_years": len(years),
        "percentiles_from": "the target's CHIRPS totals of the training years (the held-out year excluded)",
        "mask_bss_above": settings.mask_bss_above,
        "tercile_check_max_difference": worst,
        "c3s_systems": {k: c3s.systems[k].systems[start] for k in found},
        "presets": summary,
        "run_seconds": round(time.monotonic() - t0, 1),
    }
    (out / "thresholds.json").write_text(json.dumps(info, indent=1))
    parts_text = ", ".join(
        f"{k} BSS {v['areas']['country']['bss']:.3f}" for k, v in summary.items()
    )
    print(
        f"{model} thresholds {target} start {start:02d}: {parts_text} (check {worst:.1e})"
    )
    return info


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--start-month", type=int, required=True)
    args = parser.parse_args(argv)
    config.load_env()
    run(
        config.domain(args.domain),
        config.seasons()[args.season],
        args.target,
        args.start_month,
    )


if __name__ == "__main__":
    main()
