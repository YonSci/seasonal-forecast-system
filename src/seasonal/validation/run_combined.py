"""Multi-system mean and hybrid hindcasts, from stored hindcasts.

Run as::

    python -m seasonal.validation.run_combined --domain <key> --season <key> \\
        --target <key> --start-month M --kind multi
    python -m seasonal.validation.run_combined ... --kind hybrid --statistical eof_baseline|cca

- ``multi``: the equal-weight mean of the calibrated C3S systems kept for each
  held-out year (models.yaml ``multi_system``; decision of 2026-12-30). It reads
  every ``c3s_<key>_<method>`` hindcast of the target and issue. Written as
  model ``c3s_multi_<method>``.
- ``hybrid``: the statistical model's hindcast (EOF baseline or CCA) combined
  with the multi-system one, cell by cell, with weights from the other years'
  RPSS (models.yaml ``hybrid``; decision of 2026-12-30). Written as model
  ``hybrid_<statistical>``.

Both are scored over the years of the C3S hindcast, in 1993 to 2016, with the
same files as ``run_skill``. The statistical model was fitted on all its
training years since the record start, with its own tercile boundaries; its
probabilities are recomputed here against the boundaries of the C3S folds
(1993 to 2016 training years) from its stored centre and width, so that both
parts forecast the same three categories. With an observed part the stored
centre is the square root of the target's median, so the centre of the months
remaining is recovered as the square root of median minus observed part; where
that centre was negative it was stored clipped at zero, and the count of those
cells is recorded.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time

import numpy as np
import xarray as xr

from seasonal import config
from seasonal.data import mask
from seasonal.models import calibration as cal
from seasonal.models import combine
from seasonal.models import eof_baseline as eof
from seasonal.models.run_heldout import _git_commit, area_cells
from seasonal.validation import hindcast, skill
from seasonal.validation.run_c3s import model_name
from seasonal.validation.run_skill import evaluate, output_dir


def _flat_probs(flat: xr.Dataset) -> np.ndarray:
    return np.stack(
        [
            flat["prob_below"].values,
            flat["prob_near"].values,
            flat["prob_above"].values,
        ],
        -1,
    )


def _open(model: str, domain, season, target, start) -> xr.Dataset | None:
    path = output_dir(model, domain.key, season.key, target, start) / "hindcast.zarr"
    return xr.open_zarr(path, consolidated=False).load() if path.exists() else None


def _areas(domain: config.Domain, cells: eof.Cells) -> dict[str, np.ndarray]:
    areas = {"country": np.ones(cells.size, dtype=bool)}
    if domain.regimes is not None:
        regimes = xr.open_zarr(mask.regime_store(domain), consolidated=False).load()
        for k in domain.regimes.units:
            areas[k] = cells.take(regimes[f"in_{k}"]).astype(bool)
    return areas


def _reference(flat: xr.Dataset) -> np.ndarray | None:
    if "known_mm" not in flat:
        return None
    ref = skill.observed_part_reference(
        flat["known_mm"],
        flat["observed_mm"],
        flat["tercile_lower_mm"],
        flat["tercile_upper_mm"],
    )
    return ref.transpose("year", "cell", "category").values


def _write(model, ds, cells, domain, season, target, start, extra, t0) -> dict:
    out = output_dir(model, domain.key, season.key, target, start)
    out.mkdir(parents=True, exist_ok=True)
    ds.to_zarr(out / "hindcast.zarr", mode="w", consolidated=False)
    years = ds["year"].values
    record = {
        "model": model,
        "created_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "code_commit": _git_commit(),
        "domain": domain.key,
        "season": season.key,
        "target": target,
        "start_month": start,
        **extra,
        "periods": {},
    }
    for name, (grid, summary) in evaluate(
        ds, cells, _areas(domain, cells), {"hindcast_period": years}
    ).items():
        grid.attrs["model"] = model
        grid.to_zarr(out / f"skill_{name}.zarr", mode="w", consolidated=False)
        record["periods"][name] = summary
    record["run_seconds"] = round(time.monotonic() - t0, 1)
    (out / "skill.json").write_text(json.dumps(record, indent=1))
    a = record["periods"]["hindcast_period"]["areas"]["country"]
    added = f" added {a['rpss_added']:.3f}" if "rpss_added" in a else ""
    print(
        f"{model} {target} start {start:02d}: country RPSS {a['rpss']:.3f}{added} ACC {a['acc_mean']:.3f}"
    )
    return record


def _dataset(years, cells, centre, probs, bounds, observed_mm, known) -> xr.Dataset:
    results = {
        int(y): {
            "centre": centre[i],
            "width": np.full(cells.size, np.nan),
            "bounds_mm": bounds[i],
            "probabilities": np.moveaxis(probs[i], -1, 0),
            "info": {},
        }
        for i, y in enumerate(years)
    }
    return hindcast.to_dataset(results, cells, observed_mm, known)


def run_multi(domain, season, target, start) -> dict:
    t0 = time.monotonic()
    settings = config.c3s_settings()
    multi = config.multi_system_settings()
    found = {}
    for key in settings.systems:
        ds = _open(model_name(key, multi.method), domain, season, target, start)
        if ds is not None:
            found[key] = ds
    if not found:
        raise SystemExit(
            f"no {multi.method} hindcast of any system for {target} start {start}"
        )
    h0, h1 = season.hindcast_period
    years = np.array(
        sorted(
            {
                int(y)
                for d in found.values()
                for y in d["year"].values
                if h0 <= int(y) <= h1
            }
        )
    )
    # boundaries and categories from a system with every year: the 1993 to 2016 folds
    full = [
        k for k, d in found.items() if set(years) <= set(d["year"].values.astype(int))
    ]
    if not full:
        raise SystemExit("no system has every hindcast year")
    base = found[full[0]]
    cells = area_cells(base["observed_mm"].isel(year=0).notnull())
    flat = hindcast.flat(base.sel(year=years), cells)
    category = flat["observed_category"].values.astype(int)
    probs, centres = {}, {}
    for key, d in found.items():
        f = hindcast.flat(d.reindex(year=years), cells)
        probs[key], centres[key] = _flat_probs(f), f["centre_sqrt"].values
    weights = cells.area_weights()
    combined, kept = combine.multi_system(
        probs, category, _reference(flat), weights, multi.keep_rpss_above
    )
    centre = np.stack(
        [
            np.mean([centres[k][i] for k in kept[i]], 0)
            if kept[i]
            else np.full(cells.size, np.nan)
            for i in range(len(years))
        ]
    )
    bounds = np.stack(
        [flat["tercile_lower_mm"].values, flat["tercile_upper_mm"].values], 1
    )
    known = flat["known_mm"].values if "known_mm" in flat else None
    ds = _dataset(
        years, cells, centre, combined, bounds, flat["observed_mm"].values, known
    )
    extra = {
        "method": multi.method,
        "keep_rpss_above": multi.keep_rpss_above,
        "systems_found": sorted(found),
        "boundaries_from": full[0],
        "kept_per_year": {str(int(years[i])): kept[i] for i in range(len(years))},
        "c3s_systems": {
            k: {"system": settings.systems[k].systems[start]} for k in found
        },
    }
    return _write(
        f"c3s_multi_{multi.method}", ds, cells, domain, season, target, start, extra, t0
    )


def statistical_probabilities(
    stat: xr.Dataset, bounds: np.ndarray, known: np.ndarray | None
):
    """(year, cell, 3) the statistical model's probabilities against other
    boundaries (year, 2, cell), and the count of cells whose remaining centre was clipped."""
    centre, width = stat["centre_sqrt"].values, stat["width_sqrt"].values
    out, clipped = [], 0
    for i in range(centre.shape[0]):
        if known is None:
            p = eof.tercile_probabilities(centre[i], width[i], np.sqrt(bounds[i]))
        else:
            rest = centre[i] ** 2 - known[i]
            clipped += int((rest <= 1e-6).sum())
            c = np.sqrt(np.clip(rest, 0.0, None))
            p = eof.combined_probabilities(c, width[i], known[i], bounds[i])
        out.append(p.T)
    return np.stack(out), clipped


def run_hybrid(domain, season, target, start, statistical: str) -> dict:
    t0 = time.monotonic()
    settings = config.hybrid_settings()
    multi = config.multi_system_settings()
    dyn = _open(f"c3s_multi_{multi.method}", domain, season, target, start)
    stat = _open(statistical, domain, season, target, start)
    if dyn is None or stat is None:
        raise SystemExit(
            f"run the multi-system and the {statistical} hindcasts of {target} start {start} first"
        )
    years = dyn["year"].values.astype(int)
    cells = area_cells(dyn["observed_mm"].isel(year=0).notnull())
    fd = hindcast.flat(dyn, cells)
    fs = hindcast.flat(stat.sel(year=years), cells)
    if not np.allclose(fd["observed_mm"].values, fs["observed_mm"].values, rtol=1e-5):
        raise ValueError("the two hindcasts were scored on different observed totals")
    bounds = np.stack([fd["tercile_lower_mm"].values, fd["tercile_upper_mm"].values], 1)
    known = fd["known_mm"].values if "known_mm" in fd else None
    p_stat, clipped = statistical_probabilities(fs, bounds, known)
    p_dyn = _flat_probs(fd)
    category = fd["observed_category"].values.astype(int)
    nb = cal.window_neighbours(
        cells, config.c3s_settings().pool_half_width, domain.resolution
    )
    probs, w = combine.hybrid(
        p_stat, p_dyn, category, _reference(fd), nb, settings.equal_within
    )
    centre = w * fs["centre_sqrt"].values + (1 - w) * np.nan_to_num(
        fd["centre_sqrt"].values, nan=0.0
    )
    centre = np.where(
        np.isfinite(fd["centre_sqrt"].values), centre, fs["centre_sqrt"].values
    )
    ds = _dataset(years, cells, centre, probs, bounds, fd["observed_mm"].values, known)
    ds["weight_statistical"] = cells.grid(w, {"year": years}).astype("float32")
    extra = {
        "statistical": statistical,
        "dynamical": f"c3s_multi_{multi.method}",
        "equal_within": settings.equal_within,
        "weight_statistical_mean": float(np.mean(w)),
        "weight_statistical_share_equal": float(np.mean(np.isclose(w, 0.5))),
        "remaining_centre_clipped_cells": clipped,
    }
    return _write(
        f"hybrid_{statistical}", ds, cells, domain, season, target, start, extra, t0
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--start-month", type=int, required=True)
    parser.add_argument("--kind", choices=["multi", "hybrid"], required=True)
    parser.add_argument("--statistical", choices=["eof_baseline", "cca"])
    args = parser.parse_args(argv)
    config.load_env()
    domain, season = config.domain(args.domain), config.seasons()[args.season]
    if args.kind == "multi":
        run_multi(domain, season, args.target, args.start_month)
    else:
        if not args.statistical:
            parser.error("hybrid needs --statistical")
        run_hybrid(domain, season, args.target, args.start_month, args.statistical)


if __name__ == "__main__":
    main()
