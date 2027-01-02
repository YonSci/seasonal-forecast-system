"""The reader's threshold: the chance that a target's rainfall falls below or
above an amount (methodology, Decision-support features; decisions of
2027-01-02).

The published forecast is the mean of the kept C3S systems' probabilities, so
the chance for a threshold is the mean over those systems of each system's
normal chance in square-root rainfall. For an issue with an observed part, the
total is the measured part plus the months remaining, as for the terciles
(``eof_baseline.combined_probabilities``).

Pure NumPy: the functions take arrays and return arrays, so the hindcast, the
published forecast and the tests share them. The API repeats the point
arithmetic in plain Python (it imports nothing from here; CLAUDE.md, rule 8).
"""

from __future__ import annotations

import numpy as np

from seasonal.models.eof_baseline import normal_cdf


def percentiles_mm(totals_mm: np.ndarray, percents) -> np.ndarray:
    """(n, cell) the percentiles of the given years' totals (year, cell), by
    the same linear rule as the tercile boundaries."""
    q = np.asarray(percents, dtype=float) / 100.0
    return np.quantile(totals_mm, q, axis=0, method="linear")


def chance_below(
    centre: np.ndarray,
    width: np.ndarray,
    threshold_mm: np.ndarray,
    known_mm: np.ndarray | None = None,
) -> np.ndarray:
    """The chance that the target total is below the threshold, for one normal
    distribution N(centre, width) of the months forecast in square-root
    rainfall. The measured part, where there is one, is added: the total is
    below the threshold exactly when the months remaining are below the
    threshold minus the measured part, never if that is not positive."""
    rest = threshold_mm if known_mm is None else threshold_mm - known_mm
    p = normal_cdf((np.sqrt(np.clip(rest, 0.0, None)) - centre) / width)
    return np.where(rest > 0, p, 0.0)


def mixture_below(
    centres: np.ndarray,
    widths: np.ndarray,
    threshold_mm: np.ndarray,
    known_mm: np.ndarray | None = None,
) -> np.ndarray:
    """(cell,) the mean over the systems (axis 0 of centres and widths, each
    (system, cell)) of each system's chance below the threshold."""
    if centres.shape[0] == 0:
        raise ValueError("no system to read a chance from")
    return np.mean(
        [
            chance_below(c, w, threshold_mm, known_mm)
            for c, w in zip(centres, widths, strict=True)
        ],
        axis=0,
    )


def event_chance(
    event: str,
    centres: np.ndarray,
    widths: np.ndarray,
    threshold_mm: np.ndarray,
    known_mm: np.ndarray | None = None,
) -> np.ndarray:
    below = mixture_below(centres, widths, threshold_mm, known_mm)
    if event == "below":
        return below
    if event == "above":
        return 1.0 - below
    raise ValueError(f"event must be below or above, not {event!r}")


def occurred(
    event: str, observed_mm: np.ndarray, threshold_mm: np.ndarray
) -> np.ndarray:
    """Whether the event happened: strictly below, or at or above, the threshold,
    so that the two events of one threshold split every outcome."""
    if event == "below":
        return observed_mm < threshold_mm
    if event == "above":
        return observed_mm >= threshold_mm
    raise ValueError(f"event must be below or above, not {event!r}")


def climatological_chance(event: str, percentile: float) -> float:
    """The chance of the event in the reference years: the reference forecast."""
    p = percentile / 100.0
    return p if event == "below" else 1.0 - p


def brier_scores(
    prob: np.ndarray, hit: np.ndarray, clim: float
) -> tuple[np.ndarray, np.ndarray]:
    """(cell,) Brier score of the forecasts and of the climatological chance,
    over the years (axis 0)."""
    o = hit.astype(float)
    return np.mean((prob - o) ** 2, axis=0), np.mean((clim - o) ** 2, axis=0)


def brier_skill(prob: np.ndarray, hit: np.ndarray, clim: float) -> np.ndarray:
    """(cell,) Brier skill score against the climatological chance."""
    bs, ref = brier_scores(prob, hit, clim)
    return 1.0 - bs / ref


def area_brier_skill(
    prob: np.ndarray, hit: np.ndarray, clim: float, weights: np.ndarray
) -> float:
    """The Brier skill score of an area: area-weighted scores, then the ratio."""
    bs, ref = brier_scores(prob, hit, clim)
    return float(1.0 - np.sum(weights * bs) / np.sum(weights * ref))


def reliability(
    prob: np.ndarray, hit: np.ndarray, bins: int, weights: np.ndarray | None = None
) -> list[dict]:
    """The reliability table: for each equal-width bin of forecast chance, the
    number of cell-years, the mean chance forecast and how often the event
    happened, area-weighted when weights (cell,) are given."""
    p = np.asarray(prob, dtype=float).ravel()
    o = np.asarray(hit, dtype=float).ravel()
    w = (
        np.ones_like(p)
        if weights is None
        else np.broadcast_to(weights, np.shape(prob)).astype(float).ravel()
    )
    edges = np.linspace(0.0, 1.0, bins + 1)
    index = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    table = []
    for b in range(bins):
        sel = index == b
        n = int(sel.sum())
        row = {"low": float(edges[b]), "high": float(edges[b + 1]), "n": n}
        if n:
            ww = w[sel]
            row["mean_chance"] = float(np.sum(ww * p[sel]) / ww.sum())
            row["observed_frequency"] = float(np.sum(ww * o[sel]) / ww.sum())
        table.append(row)
    return table
