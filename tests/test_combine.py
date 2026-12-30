"""Multi-system mean and hybrid (phase 7, decisions of 2026-12-30)."""

import numpy as np
import xarray as xr

from seasonal.models import calibration as cal
from seasonal.models import combine
from seasonal.validation import skill
from tests.test_calibration import _cells


def _forecasts(n_years=24, n_cells=42, seed=0):
    """Observed categories, a skilful forecast and a forecast of pure noise."""
    rng = np.random.default_rng(seed)
    signal = rng.normal(size=(n_years, n_cells))
    cat = np.digitize(signal + 0.6 * rng.normal(size=signal.shape), [-0.43, 0.43])

    def probs(s):
        z = np.stack([-s, np.zeros_like(s), s], axis=-1) * 1.5
        e = np.exp(z)
        return e / e.sum(-1, keepdims=True)

    good = probs(signal)
    noise = probs(rng.normal(size=signal.shape))
    return cat, good, noise


def test_rps_matches_the_skill_module():
    cat, good, _ = _forecasts()
    da_p = xr.DataArray(good, dims=("year", "cell", "category"))
    da_c = xr.DataArray(cat, dims=("year", "cell"))
    np.testing.assert_allclose(combine.rps(good, cat), skill.rps(da_p, da_c).values)


def test_each_years_score_leaves_that_year_out():
    cat, good, _ = _forecasts()
    w = np.ones(cat.shape[1])
    before = combine.loo_area_rpss(good, cat, None, w)
    changed = cat.copy()
    changed[4] = 2 - changed[4]
    after = combine.loo_area_rpss(good, changed, None, w)
    assert before[4] == after[4]
    assert not np.allclose(np.delete(before, 4), np.delete(after, 4))


def test_multi_system_keeps_the_skilful_system_and_drops_the_noise():
    cat, good, noise = _forecasts()
    w = np.ones(cat.shape[1])
    probs, kept = combine.multi_system(
        {"good": good, "noise": noise}, cat, None, w, 0.0
    )
    assert all(k == ["good"] for k in kept.values())
    np.testing.assert_allclose(probs, good)


def test_without_a_skilful_system_the_forecast_is_the_reference():
    cat, _, noise = _forecasts()
    probs, kept = combine.multi_system(
        {"noise": noise}, cat, None, np.ones(cat.shape[1]), 0.0
    )
    assert not any(kept.values())
    np.testing.assert_allclose(probs, 1 / 3)


def test_a_system_missing_a_year_is_left_out_of_that_year():
    cat, good, _ = _forecasts()
    other = good.copy()
    other[0] = np.nan  # e.g. the UK Met Office January hindcast starts in 1994
    probs, kept = combine.multi_system(
        {"a": good, "b": other}, cat, None, np.ones(cat.shape[1]), 0.0
    )
    assert kept[0] == ["a"] and kept[1] == ["a", "b"]
    assert np.isfinite(probs).all()


def test_the_held_out_years_outcome_never_decides_how_it_is_combined():
    cat, good, noise = _forecasts()
    cells = _cells()
    nb = cal.window_neighbours(cells, 2, 0.25)
    w = np.ones(cat.shape[1])
    ref_multi, _ = combine.multi_system(
        {"good": good, "noise": noise}, cat, None, w, 0.0
    )
    ref_hyb, _ = combine.hybrid(good, noise, cat, None, nb, 0.05)
    changed = cat.copy()
    changed[9] = 2 - changed[9]
    multi, _ = combine.multi_system(
        {"good": good, "noise": noise}, changed, None, w, 0.0
    )
    hyb, _ = combine.hybrid(good, noise, changed, None, nb, 0.05)
    np.testing.assert_array_equal(multi[9], ref_multi[9])
    np.testing.assert_array_equal(hyb[9], ref_hyb[9])


def test_hybrid_weights():
    r_stat = np.array([0.30, 0.10, 0.12, -0.1, 0.2, np.nan])
    r_dyn = np.array([0.10, 0.30, 0.10, -0.2, -0.1, 0.3])
    w = combine.hybrid_weight(r_stat, r_dyn, 0.05)
    np.testing.assert_allclose(w, [0.75, 0.25, 0.5, 0.5, 1.0, 0.0])


def test_hybrid_leans_on_the_better_part():
    cat, good, noise = _forecasts()
    nb = cal.window_neighbours(_cells(), 2, 0.25)
    probs, w = combine.hybrid(good, noise, cat, None, nb, 0.05)
    assert np.median(w) > 0.9
    np.testing.assert_allclose(probs.sum(-1), 1.0)


def test_statistical_probabilities_are_recovered_from_centre_and_width():
    from seasonal.models import eof_baseline as eof
    from seasonal.validation.run_combined import statistical_probabilities

    rng = np.random.default_rng(2)
    n_y, n_c = 5, 30
    centre = rng.uniform(5, 12, (n_y, n_c))  # months forecast, square-root rainfall
    width = rng.uniform(1, 2, (n_y, n_c))
    bounds = np.sort(rng.uniform(40, 140, (n_y, 2, n_c)), axis=1)
    want = np.stack(
        [
            eof.tercile_probabilities(centre[i], width[i], np.sqrt(bounds[i])).T
            for i in range(n_y)
        ]
    )
    stat = xr.Dataset(
        {
            "centre_sqrt": (("year", "cell"), centre),
            "width_sqrt": (("year", "cell"), width),
        }
    )
    got, clipped = statistical_probabilities(stat, bounds, None)
    np.testing.assert_allclose(got, want)
    # with an observed part the stored centre is sqrt(known + centre**2)
    known = rng.uniform(0, 30, (n_y, n_c))
    stored = xr.Dataset(
        {
            "centre_sqrt": (("year", "cell"), np.sqrt(known + centre**2)),
            "width_sqrt": (("year", "cell"), width),
        }
    )
    want = np.stack(
        [
            eof.combined_probabilities(centre[i], width[i], known[i], bounds[i] + 30).T
            for i in range(n_y)
        ]
    )
    got, clipped = statistical_probabilities(stored, bounds + 30, known)
    np.testing.assert_allclose(got, want, atol=1e-10)
    assert clipped == 0
