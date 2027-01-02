"""Leave-one-year-out hindcast: one model forecast per held-out year.

``run`` calls a model's per-year function for every year, in parallel worker
processes, and keeps each finished year in a cache folder, so that a stopped
run resumes. The cache is tied to a fingerprint of the inputs and settings;
a different fingerprint clears it. The per-year function receives the held-out
year and returns arrays over the cells of the forecast area:

``centre`` and ``width`` (square-root rainfall), ``bounds_mm`` (2, cell),
``probabilities`` (3, cell), and ``info``, a JSON-ready dict of what the model
chose for that year.

Each per-year call fits on the other years only; the runner adds nothing that
looks at the data.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import xarray as xr

from seasonal.models.eof_baseline import Cells, category

ARRAYS = ("centre", "width", "bounds_mm", "probabilities")
# Read by the BLAS libraries when NumPy is imported: a worker process started
# with these set holds one thread, and the workers together stay within memory.
THREAD_VARIABLES = (
    "OPENBLAS_NUM_THREADS",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)


def fingerprint(*parts) -> str:
    h = hashlib.sha256()
    for part in parts:
        if isinstance(part, np.ndarray):
            h.update(str(part.dtype).encode() + str(part.shape).encode())
            h.update(np.ascontiguousarray(part).tobytes())
        else:
            h.update(repr(part).encode())
    return h.hexdigest()


def _limit_threads() -> None:
    """One BLAS thread per worker process, also for a library already loaded."""
    try:  # threadpoolctl comes with scikit-learn; without it the workers still run
        from threadpoolctl import threadpool_limits
    except ImportError:
        return
    threadpool_limits(1)


def _call(fn: Callable[[int], dict], year: int) -> tuple[int, dict]:
    return year, fn(year)


def _save(folder: Path, year: int, result: dict) -> None:
    np.savez(folder / f"{year}.npz", **{k: result[k] for k in ARRAYS})
    (folder / f"{year}.json").write_text(json.dumps(result["info"]))


def _load(folder: Path, year: int) -> dict | None:
    npz, info = folder / f"{year}.npz", folder / f"{year}.json"
    if not (npz.exists() and info.exists()):
        return None
    with np.load(npz) as data:
        out = {k: data[k] for k in ARRAYS}
    out["info"] = json.loads(info.read_text())
    return out


def run(
    fn: Callable[[int], dict],
    years: np.ndarray,
    cache: Path,
    key: str,
    workers: int = 1,
    progress: Callable[[str], None] = print,
) -> dict[int, dict]:
    """Every year's forecast, from the cache where it is already there."""
    cache.mkdir(parents=True, exist_ok=True)
    stamp = cache / "fingerprint.txt"
    if stamp.exists() and stamp.read_text() != key:
        shutil.rmtree(cache)
        cache.mkdir(parents=True)
    stamp.write_text(key)

    results: dict[int, dict] = {}
    todo = []
    for year in (int(y) for y in years):
        cached = _load(cache, year)
        if cached is None:
            todo.append(year)
        else:
            results[year] = cached
    if results:
        progress(f"{len(results)} years from the cache, {len(todo)} to run")
    if workers <= 1:
        for year in todo:
            results[year] = fn(year)
            _save(cache, year, results[year])
            progress(f"year {year} done ({len(results)} of {len(years)})")
    elif todo:
        saved = {v: os.environ.get(v) for v in THREAD_VARIABLES}
        os.environ.update({v: "1" for v in THREAD_VARIABLES})
        try:
            with ProcessPoolExecutor(
                max_workers=workers, initializer=_limit_threads
            ) as pool:
                futures = [pool.submit(_call, fn, year) for year in todo]
                for future in as_completed(futures):
                    year, result = future.result()
                    results[year] = result
                    _save(cache, year, result)
                    progress(f"year {year} done ({len(results)} of {len(years)})")
        finally:
            for v, value in saved.items():
                if value is None:
                    os.environ.pop(v, None)
                else:
                    os.environ[v] = value
    return {y: results[int(y)] for y in years}


def to_dataset(
    results: dict[int, dict],
    cells: Cells,
    totals_mm: np.ndarray,
    known_mm: np.ndarray | None = None,
) -> xr.Dataset:
    """(year, lat, lon) hindcast with the observed totals and categories beside it.

    known_mm (year, cell), for an issue with an observed part: the rainfall of
    the months already measured, included in totals_mm.
    """
    years = np.array(sorted(results), dtype=int)
    stack = {k: np.stack([results[y][k] for y in years]) for k in ARRAYS}
    lead = {"year": years}
    observed = totals_mm
    obs_cat = np.stack(
        [category(observed[i], stack["bounds_mm"][i]) for i in range(len(years))]
    )

    def grid(v: np.ndarray) -> xr.DataArray:
        return cells.grid(v, lead)

    ds = xr.Dataset(
        {
            "centre_sqrt": grid(stack["centre"]),
            "width_sqrt": grid(stack["width"]),
            "prob_below": grid(stack["probabilities"][:, 0]),
            "prob_near": grid(stack["probabilities"][:, 1]),
            "prob_above": grid(stack["probabilities"][:, 2]),
            "tercile_lower_mm": grid(stack["bounds_mm"][:, 0]),
            "tercile_upper_mm": grid(stack["bounds_mm"][:, 1]),
            "observed_mm": grid(observed),
            "observed_category": grid(obs_cat.astype(float)),
        }
    )
    ds["observed_category"].attrs["flag_meanings"] = "0 below, 1 near, 2 above normal"
    if all("centre_remaining" in results[int(y)] for y in years):
        # the centre of the months forecast, before the observed part is added:
        # what a chance for any threshold is read from (phase 9)
        ds["centre_remaining_sqrt"] = grid(
            np.stack([results[int(y)]["centre_remaining"] for y in years])
        )
    if known_mm is not None:
        ds["known_mm"] = grid(known_mm)
    return ds.astype("float32")


def flat(ds: xr.Dataset, cells: Cells) -> xr.Dataset:
    """The hindcast on the flat cell axis the skill functions use."""
    points = ds.sel(
        lat=xr.DataArray(cells.lat, dims="cell"),
        lon=xr.DataArray(cells.lon, dims="cell"),
    )
    return points.astype("float64")
