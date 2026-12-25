"""Hindcast runner (cache, resume, workers) and the scoring of a sample hindcast."""

import functools
import os

import numpy as np
import polars as pl
import xarray as xr

from seasonal import config
from seasonal.data import mask
from seasonal.data.sample import INDEX_SAMPLE_PATH, MASK_SAMPLE_PATH, SAMPLE_PATH
from seasonal.data.targets import season_totals
from seasonal.models import eof_baseline as eof
from seasonal.models import run_heldout as run
from seasonal.validation import hindcast
from seasonal.validation.run_skill import evaluate

YEARS = np.arange(2000, 2006)
CELLS = 4


def fake_year(held_out: int, values: np.ndarray, calls: list | None = None) -> dict:
    """A stand-in model: the mean of the other years, with fixed probabilities."""
    if calls is not None:
        calls.append(held_out)
    others = values[YEARS != held_out]
    centre = np.sqrt(others).mean(axis=0)
    return {
        "centre": centre,
        "width": np.ones(CELLS),
        "bounds_mm": np.quantile(others, [1 / 3, 2 / 3], axis=0),
        "probabilities": np.full((3, CELLS), 1 / 3),
        "info": {"held_out": int(held_out)},
    }


def _values():
    return np.arange(len(YEARS) * CELLS, dtype=float).reshape(len(YEARS), CELLS) + 1


def test_finished_years_come_from_the_cache(tmp_path):
    values, calls = _values(), []
    fn = functools.partial(fake_year, values=values, calls=calls)
    first = hindcast.run(fn, YEARS, tmp_path, "key", progress=lambda m: None)
    assert sorted(calls) == YEARS.tolist()
    (tmp_path / "2003.npz").unlink()  # as if the run had stopped before 2003
    calls.clear()
    again = hindcast.run(fn, YEARS, tmp_path, "key", progress=lambda m: None)
    assert calls == [2003]
    for y in YEARS:
        for k in hindcast.ARRAYS:
            np.testing.assert_array_equal(first[y][k], again[y][k])
        assert again[y]["info"] == {"held_out": int(y)}


def test_a_new_fingerprint_clears_the_cache(tmp_path):
    values, calls = _values(), []
    fn = functools.partial(fake_year, values=values, calls=calls)
    hindcast.run(fn, YEARS, tmp_path, "one", progress=lambda m: None)
    calls.clear()
    hindcast.run(fn, YEARS, tmp_path, "two", progress=lambda m: None)
    assert sorted(calls) == YEARS.tolist()
    assert (tmp_path / "fingerprint.txt").read_text() == "two"
    a = hindcast.fingerprint("m", values, {"x": 1})
    assert a == hindcast.fingerprint("m", values.copy(), {"x": 1})
    changed = values.copy()
    changed[0, 0] += 1e-9
    assert a != hindcast.fingerprint("m", changed, {"x": 1})


def test_worker_processes_give_the_same_years(tmp_path, monkeypatch):
    monkeypatch.setenv("OMP_NUM_THREADS", "3")
    monkeypatch.delenv("OPENBLAS_NUM_THREADS", raising=False)
    values = _values()
    fn = functools.partial(fake_year, values=values)
    serial = hindcast.run(fn, YEARS, tmp_path / "a", "k", progress=lambda m: None)
    parallel = hindcast.run(
        fn, YEARS, tmp_path / "b", "k", workers=2, progress=lambda m: None
    )
    assert list(parallel) == YEARS.tolist()
    for y in YEARS:
        np.testing.assert_array_equal(serial[y]["centre"], parallel[y]["centre"])
    # the workers ran with one thread; the parent's settings are restored
    assert os.environ["OMP_NUM_THREADS"] == "3"
    assert "OPENBLAS_NUM_THREADS" not in os.environ


def climatology_year(held_out: int, years: np.ndarray, totals_mm: np.ndarray) -> dict:
    """A climatology forecast: the other years' mean and spread, in square root."""
    train = years != held_out
    t_mm = totals_mm[train]
    centre = np.sqrt(t_mm).mean(axis=0)
    width = np.sqrt(t_mm).std(axis=0, ddof=1)
    bounds = eof.tercile_bounds_mm(t_mm)
    return {
        "centre": centre,
        "width": width,
        "bounds_mm": bounds,
        "probabilities": eof.tercile_probabilities(centre, width, np.sqrt(bounds)),
        "info": {},
    }


def test_sample_hindcast_is_scored_end_to_end(tmp_path):
    season = config.Season(
        key="test",
        name="Test",
        months=(2, 3, 4, 5),
        sub_seasons={"FM": (2, 3), "AM": (4, 5)},
        start_months=(1,),
        record_start_year=1993,
        hindcast_period=(1995, 2000),
        tercile_reference_period=(1993, 2004),
        c3s_variables=("rainfall",),
    )
    chirps = xr.open_zarr(SAMPLE_PATH, consolidated=False)
    totals = season_totals(chirps, season)
    flags = mask.dry_mask_components(totals, config.DryMask(50, 25, True, (1993, 2004)))
    area = mask.forecast_area(
        xr.open_zarr(MASK_SAMPLE_PATH, consolidated=False), flags, "season"
    )
    names = list(config.predictor_settings()["predictors"])
    years, cells, mm, _ = run.assemble(
        totals["season"], area, pl.read_parquet(INDEX_SAMPLE_PATH), names, 1, 1
    )
    fn = functools.partial(climatology_year, years=years, totals_mm=mm)
    results = hindcast.run(fn, years, tmp_path, "k", progress=lambda m: None)
    ds = hindcast.to_dataset(results, cells, mm)
    assert ds.sizes["year"] == len(years) == 12
    inside = area.values
    np.testing.assert_allclose(ds["observed_mm"].values[:, inside], mm, rtol=1e-6)

    south = cells.lat < 8
    areas = {"country": np.ones(cells.size, dtype=bool), "south": south}
    periods = {"all": years, "sub": years[(years >= 1995) & (years <= 2000)]}
    out = evaluate(ds, cells, areas, periods)
    grid, summary = out["all"]
    for v in ("acc", "rmsess", "rpss", "roc_below", "roc_above"):
        assert np.isfinite(grid[v].values[inside]).all(), v
        assert np.isnan(grid[v].values[~inside]).all(), v
    # the centre is the training-year mean, which is the reference: no RMSE skill
    np.testing.assert_allclose(grid["rmsess"].values[inside], 0.0, atol=1e-5)
    assert abs(summary["areas"]["country"]["rmsess"]) < 1e-6
    assert summary["n_years"] == 12 and summary["cells"] == cells.size
    assert summary["areas"]["south"]["cells"] == int(south.sum())
    counts = [b["count"] for b in summary["reliability"]["country"]["below"]]
    assert sum(counts) == len(years) * cells.size

    # the subset is the same hindcast scored on fewer years, not a new fit
    sub_grid, sub = out["sub"]
    assert sub["years"] == [1995, 2000] and sub["n_years"] == 6
    keep = (years >= 1995) & (years <= 2000)
    obs = np.sqrt(mm)
    prob = np.stack([results[int(y)]["probabilities"] for y in years])[keep]
    cat = ds["observed_category"].values[:, inside].astype(int)[keep]
    cum_f = np.cumsum(np.moveaxis(prob, 1, -1), axis=-1)
    cum_o = np.cumsum(np.eye(3)[cat], axis=-1)
    cum_c = np.cumsum(np.full(cum_o.shape, 1 / 3), axis=-1)
    expect = 1 - ((cum_f - cum_o) ** 2).sum((0, 2)) / ((cum_c - cum_o) ** 2).sum((0, 2))
    np.testing.assert_allclose(sub_grid["rpss"].values[inside], expect, rtol=1e-4)
    assert np.isfinite(obs).all()
