"""Calibration of a C3S system's rainfall against CHIRPS (methodology, Bias
correction and probability calibration).

Everything is in square-root rainfall and fitted on the training years of one
leave-one-year-out fold only; the held-out year is never read except for its
own ensemble and, for an issue with an observed part, its months already
measured.

- **Ensemble regression, the default.** The CHIRPS total of the months
  forecast is regressed on the ensemble mean. Each cell keeps its own means;
  the slope is pooled over the neighbouring cells of a square window
  (decision of 2026-12-30), so 24 years become several hundred points. The
  forecast is a normal distribution in square-root rainfall: its centre is the
  fitted value, its width the residual error of the pooled fit.
- **Extended logistic regression.** The probability that the standardised
  square-root total lies at or below a threshold q is logistic in
  a + b * (standardised ensemble mean) + c * q, pooled over the same window.
  The threshold is a predictor, so one fit gives every boundary and the
  probabilities stay ordered; no normal distribution is assumed. Which cells
  use it is decided after both are compared (decision of 2026-12-30).

The ensemble mean is the mean of the members' square-root totals. Fits are
solved for all cells at once in NumPy: no fit is looped over grid cells.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from seasonal.models import eof_baseline as eof

ELR_QUANTILES = (0.1, 0.2, 1 / 3, 0.5, 2 / 3, 0.8, 0.9)  # training thresholds
ELR_RIDGE = 1e-3  # keeps the fit finite where a window separates perfectly
ELR_ITERATIONS = 25
ELR_CHUNK = 200  # cells fitted together; bounds the memory of one fit
METHODS = ("regression", "elr")


def window_neighbours(cells: eof.Cells, half_width: int, step: float) -> np.ndarray:
    """(cell, window) indices of the area's cells within half_width grid steps
    in latitude and longitude of each cell; -1 pads the windows cut by the
    area's edge. Each cell is in its own window."""
    iy = np.rint(cells.lat / step).astype(int)
    ix = np.rint(cells.lon / step).astype(int)
    where = {(a, b): i for i, (a, b) in enumerate(zip(iy, ix, strict=True))}
    offsets = [
        (dy, dx)
        for dy in range(-half_width, half_width + 1)
        for dx in range(-half_width, half_width + 1)
    ]
    out = np.full((cells.size, len(offsets)), -1, dtype=int)
    for k, (dy, dx) in enumerate(offsets):
        for i in range(cells.size):
            out[i, k] = where.get((iy[i] + dy, ix[i] + dx), -1)
    return out


def _window_sum(values: np.ndarray, nb: np.ndarray) -> np.ndarray:
    """(..., cell) summed over each cell's window."""
    padded = np.concatenate([values, np.zeros((*values.shape[:-1], 1))], axis=-1)
    return padded[..., nb].sum(-1)


def ensemble_mean_sqrt(members_mm: np.ndarray) -> np.ndarray:
    """(year, cell) mean over members of the square-root totals; members (year, member, cell)."""
    return np.nanmean(np.sqrt(np.clip(members_mm, 0.0, None)), axis=1)


@dataclass(frozen=True)
class Calibrated:
    year: int
    method: str
    centre: np.ndarray  # (cell,) square-root rainfall; regression: fitted value
    width: np.ndarray  # (cell,) regression: residual error; elr: nan
    slope: np.ndarray  # (cell,) regression slope, or elr coefficient b
    median_mm: np.ndarray  # (cell,) of the whole target
    bounds_mm: np.ndarray  # (2, cell) training-year terciles of the whole target
    probabilities: np.ndarray  # (3, cell)
    known_mm: np.ndarray | None


def _regression(
    x: np.ndarray, y: np.ndarray, x_new: np.ndarray, nb: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Pooled-slope regression of y on x, both (year, cell): centre, width, slope at x_new."""
    xa, ya = x - x.mean(0), y - y.mean(0)
    sxx, sxy, syy = (xa * xa).sum(0), (xa * ya).sum(0), (ya * ya).sum(0)
    wxx, wxy, wyy = (_window_sum(v, nb) for v in (sxx, sxy, syy))
    slope = np.where(wxx > 0, wxy / np.where(wxx > 0, wxx, 1.0), 0.0)
    resid = wyy - 2 * slope * wxy + slope**2 * wxx  # sum of squares over the window
    n_cells = (nb >= 0).sum(1)
    dof = x.shape[0] * n_cells - n_cells - 1  # one mean per cell, one slope
    width = np.sqrt(np.clip(resid, 0.0, None) / dof)
    centre = y.mean(0) + slope * (x_new - x.mean(0))
    return centre, width, slope


def _elr_fit(
    xs: np.ndarray, ys: np.ndarray, qs: np.ndarray, nb: np.ndarray
) -> np.ndarray:
    """(cell, 3) coefficients a, b, c of logit P(y <= q) = a + b x + c q, pooled
    over each window; xs, ys (year, cell) standardised, qs (threshold, cell).

    Newton's method for all cells of a chunk at once. The 3 by 3 matrices are
    built from weighted sums, so memory grows with the samples of a chunk,
    not with samples times parameters squared.
    """
    n_c = xs.shape[1]
    beta = np.zeros((n_c, 3))
    for lo in range(0, n_c, ELR_CHUNK):
        sl = slice(lo, min(lo + ELR_CHUNK, n_c))
        beta[sl] = _elr_chunk(xs, ys, qs, nb[sl])
    return beta


def _elr_chunk(
    xs: np.ndarray, ys: np.ndarray, qs: np.ndarray, nb: np.ndarray
) -> np.ndarray:
    n_t, n_q = xs.shape[0], qs.shape[0]
    valid = nb >= 0
    idx = np.where(valid, nb, 0)
    n = nb.shape[0]
    # samples of each window, flattened: (cell, window * year * threshold)
    shape = (n, nb.shape[1], n_t, n_q)
    x = np.broadcast_to(xs[:, idx].transpose(1, 2, 0)[..., None], shape).reshape(n, -1)
    q = np.broadcast_to(qs[:, idx].transpose(1, 2, 0)[:, :, None, :], shape).reshape(
        n, -1
    )
    y = np.broadcast_to(ys[:, idx].transpose(1, 2, 0)[..., None], shape).reshape(n, -1)
    label = (y <= q).astype(float)
    weight = (
        np.broadcast_to(valid[:, :, None, None], shape).reshape(n, -1).astype(float)
    )
    del y
    beta = np.zeros((n, 3))
    ridge = ELR_RIDGE * np.eye(3)
    for _ in range(ELR_ITERATIONS):
        eta = beta[:, :1] + beta[:, 1:2] * x + beta[:, 2:3] * q
        p = 1.0 / (1.0 + np.exp(-eta))
        r = weight * (label - p)
        w = weight * p * (1 - p)
        grad = np.stack([r.sum(1), (r * x).sum(1), (r * q).sum(1)], axis=1)
        grad -= beta * ELR_RIDGE
        s0, sx, sq = w.sum(1), (w * x).sum(1), (w * q).sum(1)
        sxx, sxq, sqq = (w * x * x).sum(1), (w * x * q).sum(1), (w * q * q).sum(1)
        hess = (
            np.stack(
                [
                    np.stack([s0, sx, sq], 1),
                    np.stack([sx, sxx, sxq], 1),
                    np.stack([sq, sxq, sqq], 1),
                ],
                axis=1,
            )
            + ridge
        )
        step = np.linalg.solve(hess, grad[..., None])[..., 0]
        beta = beta + step
        if np.abs(step).max() < 1e-8:
            break
    return beta


def _elr_below(beta: np.ndarray, x_new: np.ndarray, q: np.ndarray) -> np.ndarray:
    eta = beta[:, 0] + beta[:, 1] * x_new + beta[:, 2] * q
    return 1.0 / (1.0 + np.exp(-eta))


def calibrate_held_out(
    years: np.ndarray,
    members_mm: np.ndarray,
    totals_mm: np.ndarray,
    held_out: int,
    nb: np.ndarray,
    method: str = "regression",
    known_mm: np.ndarray | None = None,
) -> Calibrated:
    """Calibrated forecast of one held-out year from the other years.

    members_mm (year, member, cell): the system's totals of the months forecast;
    totals_mm (year, cell): CHIRPS over the same months. The held-out year's row
    of totals_mm is never read. known_mm (year, cell), for an issue with an
    observed part: the measured months, added to the months forecast as for the
    EOF baseline; the held-out year's row is read, because it is measured at
    the issue.
    """
    if method not in METHODS:
        raise ValueError(f"method must be one of {METHODS}")
    years = np.asarray(years)
    eof._check_known(known_mm, totals_mm)
    train = years != held_out
    if train.all():
        raise ValueError(f"year {held_out} is not in the hindcast")
    ens = ensemble_mean_sqrt(members_mm)
    x, x_new = ens[train], ens[~train][0]
    y = np.sqrt(totals_mm[train])
    t_target = (
        totals_mm[train] if known_mm is None else known_mm[train] + totals_mm[train]
    )
    known_new = None if known_mm is None else known_mm[~train][0]
    bounds = eof.tercile_bounds_mm(t_target)

    if method == "regression":
        centre, width, slope = _regression(x, y, x_new, nb)
        median, probs = eof._target_outputs(centre, width, bounds, known_new)
        return Calibrated(
            int(held_out),
            method,
            centre,
            width,
            slope,
            median,
            bounds,
            probs,
            known_new,
        )

    mx, sx = x.mean(0), x.std(0)
    my, sy = y.mean(0), y.std(0)
    sx, sy = np.where(sx > 0, sx, 1.0), np.where(sy > 0, sy, 1.0)
    xs, ys = (x - mx) / sx, (y - my) / sy
    qs = np.quantile(ys, ELR_QUANTILES, axis=0)
    beta = _elr_fit(xs, ys, qs, nb)
    xn = (x_new - mx) / sx

    def below(bound_mm: np.ndarray) -> np.ndarray:
        rest = bound_mm if known_new is None else bound_mm - known_new
        q = (np.sqrt(np.clip(rest, 0.0, None)) - my) / sy
        return np.where(rest > 0, _elr_below(beta, xn, q), 0.0)

    lower, upper = below(bounds[0]), below(bounds[1])
    probs = np.stack([lower, upper - lower, 1.0 - upper])
    # median: the threshold where P = 0.5, in standardised units: -(a + b x) / c
    q50 = -(beta[:, 0] + beta[:, 1] * xn) / np.where(beta[:, 2] > 0, beta[:, 2], np.nan)
    centre = my + sy * q50
    remaining = np.clip(centre, 0.0, None) ** 2
    median = remaining if known_new is None else known_new + remaining
    return Calibrated(
        int(held_out),
        method,
        centre,
        np.full_like(centre, np.nan),
        beta[:, 1],
        median,
        bounds,
        probs,
        known_new,
    )


def member_draws(
    n_present: int, n_members: int, draws: int, rng: np.random.Generator
) -> np.ndarray:
    """(draw, member) indices of random subsets of n_members of n_present members,
    each drawn without replacement. With no more members than n_members, one
    draw of every member: nothing is left out and nothing repeated."""
    if n_present < 1 or n_members < 1 or draws < 1:
        raise ValueError("need at least one member, one member per draw and one draw")
    if n_present <= n_members:
        return np.arange(n_present)[None, :]
    return np.stack(
        [rng.choice(n_present, n_members, replace=False) for _ in range(draws)]
    )


@dataclass(frozen=True)
class Realtime:
    """The calibrated forecast of one real-time ensemble."""

    centre: (
        np.ndarray
    )  # (cell,) square-root rainfall of the months forecast, mean over the draws
    width: np.ndarray  # (cell,) residual error of the hindcast fit
    slope: np.ndarray  # (cell,)
    median_mm: np.ndarray  # (cell,) of the whole target, from the mean centre
    probabilities: np.ndarray  # (3, cell), mean over the draws
    n_hindcast_members: int  # members of the smallest hindcast year
    n_realtime_members: int  # members present in the real-time ensemble
    n_draws: int
    n_members_per_draw: int


def calibrate_realtime(
    members_mm: np.ndarray,
    totals_mm: np.ndarray,
    members_new: np.ndarray,
    nb: np.ndarray,
    bounds_mm: np.ndarray,
    draws: int,
    rng: np.random.Generator,
    known_new: np.ndarray | None = None,
) -> Realtime:
    """Ensemble regression fitted on every hindcast year, applied to a real-time ensemble.

    members_mm (year, member, cell) and totals_mm (year, cell): the hindcast
    and CHIRPS over the months forecast, as for calibrate_held_out. members_new
    (member, cell): the real-time totals; members absent from the ensemble are
    NaN at every cell. bounds_mm (2, cell): the tercile boundaries of the whole
    target, from the fixed reference period. known_new (cell,): the observed
    part of the issue year, or None.

    A real-time ensemble larger than the hindcast one has a less noisy mean
    than the means the slope and width were fitted on. Each draw therefore
    takes as many members as the smallest hindcast year has, at random without
    replacement; every draw is calibrated with the same fit, and the
    probabilities are the mean over the draws (proposed by Claude and
    implemented at the user's request of 2027-01-01; awaiting review).
    """
    present = np.isfinite(members_new).all(1)
    partial = np.isfinite(members_new).any(1) & ~present
    if partial.any():
        raise ValueError("a real-time member is missing at some cells of the area")
    new = members_new[present]
    counts = np.isfinite(members_mm).all(2).sum(1)
    n_h = int(counts.min())
    index = member_draws(new.shape[0], n_h, draws, rng)
    x = ensemble_mean_sqrt(members_mm)
    y = np.sqrt(totals_mm)
    root = np.sqrt(np.clip(new, 0.0, None))
    x_draws = root[index].mean(1)  # (draw, cell)
    probs, centres = [], []
    for x_new in x_draws:
        centre, width, slope = _regression(x, y, x_new, nb)
        probs.append(eof._target_outputs(centre, width, bounds_mm, known_new)[1])
        centres.append(centre)
    centre = np.mean(centres, 0)
    median, _ = eof._target_outputs(centre, width, bounds_mm, known_new)
    return Realtime(
        centre=centre,
        width=width,
        slope=slope,
        median_mm=median,
        probabilities=np.mean(probs, 0),
        n_hindcast_members=n_h,
        n_realtime_members=int(new.shape[0]),
        n_draws=int(index.shape[0]),
        n_members_per_draw=int(index.shape[1]),
    )


def raw_probabilities(
    years: np.ndarray, members_mm: np.ndarray, held_out: int
) -> np.ndarray:
    """(3, cell) uncalibrated tercile probabilities of the held-out year: the share
    of its members below, between and above the terciles of the system's own
    members in the training years. The screening score before calibration."""
    train = np.asarray(years) != held_out
    pooled = members_mm[train].reshape(-1, members_mm.shape[-1])
    bounds = np.nanquantile(pooled, eof.TERCILES, axis=0)
    new = members_mm[~train][0]
    n = np.isfinite(new).sum(0)
    below = (new < bounds[0]).sum(0) / n
    above = (new > bounds[1]).sum(0) / n
    return np.stack([below, 1.0 - below - above, above])
