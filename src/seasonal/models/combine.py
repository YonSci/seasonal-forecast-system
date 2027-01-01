"""Combining forecasts: the multi-system mean of calibrated C3S systems and the
hybrid of a statistical and a dynamical forecast (methodology, Stage 2 step 6
and Stage 3; decisions of 2026-12-30).

Every choice is made for each held-out year from the other years only: which
systems are kept, and the hybrid weights. A held-out year's own outcome never
decides how it is forecast.

Arrays: probabilities (year, cell, category), observed categories (year, cell)
as 0, 1, 2, reference probabilities (year, cell, category) or None for
climatology (one third each). The reference of an issue with an observed part
is the observed part plus the climatology of the months remaining
(``skill.observed_part_reference``), as for the skill mask.
"""

from __future__ import annotations

import numpy as np

from seasonal.models.calibration import _window_sum


def rps(probs: np.ndarray, category: np.ndarray) -> np.ndarray:
    """(year, cell) ranked probability score, summed over the categories."""
    obs = np.stack([category == k for k in range(probs.shape[-1])], axis=-1).astype(
        float
    )
    return ((np.cumsum(probs, -1) - np.cumsum(obs, -1)) ** 2).sum(-1)


def _others(n_years: int) -> np.ndarray:
    """(year, year) ones off the diagonal: row y sums the other years. A year's own
    value is multiplied by zero, so it never enters its own sum, not even by rounding."""
    return 1.0 - np.eye(n_years)


def _reference(probs: np.ndarray, reference: np.ndarray | None) -> np.ndarray:
    return (
        np.full_like(probs, 1.0 / probs.shape[-1]) if reference is None else reference
    )


def loo_area_rpss(
    probs: np.ndarray,
    category: np.ndarray,
    reference: np.ndarray | None,
    weights: np.ndarray,
) -> np.ndarray:
    """(year,) the area RPSS of each year's other years; years a forecast lacks
    (NaN probabilities) are left out."""
    r_m = rps(probs, category) * weights
    r_r = rps(_reference(probs, reference), category) * weights
    ok = np.isfinite(r_m).all(1)
    r_m, r_r = np.where(ok[:, None], r_m, 0.0), np.where(ok[:, None], r_r, 0.0)
    others = _others(r_m.shape[0])
    return 1.0 - (others @ r_m.sum(1)) / (others @ r_r.sum(1))


def multi_system(
    probs: dict[str, np.ndarray],
    category: np.ndarray,
    reference: np.ndarray | None,
    weights: np.ndarray,
    keep_above: float,
) -> tuple[np.ndarray, dict[int, list[str]]]:
    """Equal-weight mean of the systems kept for each held-out year.

    A system is kept for year y when its area RPSS over the other years is
    above keep_above, and it has a forecast for y. When no system is kept, the
    forecast is the reference: it knows no more than climatology (and the
    observed part).
    """
    n_years = category.shape[0]
    skill = {
        k: loo_area_rpss(p, category, reference, weights) for k, p in probs.items()
    }
    ref = _reference(next(iter(probs.values())), reference)
    out = np.empty_like(ref)
    kept: dict[int, list[str]] = {}
    for i in range(n_years):
        keys = [
            k
            for k, p in probs.items()
            if skill[k][i] > keep_above and np.isfinite(p[i]).all()
        ]
        kept[i] = keys
        out[i] = np.mean([probs[k][i] for k in keys], axis=0) if keys else ref[i]
    return out, kept


def loo_window_rpss(
    probs: np.ndarray,
    category: np.ndarray,
    reference: np.ndarray | None,
    nb: np.ndarray,
) -> np.ndarray:
    """(year, cell) RPSS over each cell's window and each year's other years."""
    r_m = rps(probs, category)
    r_r = rps(_reference(probs, reference), category)
    others = _others(r_m.shape[0])
    wm = _window_sum(others @ r_m, nb)
    wr = _window_sum(others @ r_r, nb)
    return 1.0 - wm / np.where(wr > 0, wr, np.nan)


def hybrid_weight(
    r_stat: np.ndarray, r_dyn: np.ndarray, equal_within: float
) -> np.ndarray:
    """Weight of the statistical part: proportional to the positive RPSS, one half
    where the two differ by less than equal_within or neither is positive."""
    a, b = np.clip(r_stat, 0.0, None), np.clip(r_dyn, 0.0, None)
    a, b = np.nan_to_num(a), np.nan_to_num(b)
    equal = (np.abs(np.nan_to_num(r_stat) - np.nan_to_num(r_dyn)) < equal_within) | (
        (a <= 0) & (b <= 0)
    )
    w = np.where(a + b > 0, a / np.where(a + b > 0, a + b, 1.0), 0.5)
    return np.where(equal, 0.5, w)


def hybrid(
    p_stat: np.ndarray,
    p_dyn: np.ndarray,
    category: np.ndarray,
    reference: np.ndarray | None,
    nb: np.ndarray,
    equal_within: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Hybrid probabilities (year, cell, category) and the statistical weight (year, cell)."""
    w = hybrid_weight(
        loo_window_rpss(p_stat, category, reference, nb),
        loo_window_rpss(p_dyn, category, reference, nb),
        equal_within,
    )
    return w[..., None] * p_stat + (1 - w[..., None]) * p_dyn, w


def realtime_multi_system(
    probs: dict[str, np.ndarray],
    centres: dict[str, np.ndarray],
    scores: dict[str, float],
    keep_above: float,
) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """The published multi-system forecast of one issue: the equal-weight mean of
    the probabilities (3, cell) and of the centres (cell,) of the systems kept.

    A system is kept when its hindcast score, over every hindcast year, is
    above keep_above: the same rule as in the hindcast, where each held-out
    year is judged from the other years. Systems without a real-time forecast
    are simply absent from probs. Raises ValueError when none is kept.
    """
    kept = [k for k in probs if scores[k] > keep_above]
    if not kept:
        raise ValueError(
            f"no system with a real-time forecast has a hindcast score above {keep_above}"
        )
    return (
        np.mean([probs[k] for k in kept], 0),
        np.mean([centres[k] for k in kept], 0),
        kept,
    )
