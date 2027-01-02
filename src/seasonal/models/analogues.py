"""Analogue years (methodology, Analogue years; decisions of 2027-01-02).

The past years whose predictors looked most like this year's, by the EOF
baseline's view of what drives the target:

1. the predictors are those of the EOF baseline for the same target and issue,
   trend-removed and standardised as its fit does (the SST trend removed on the
   training years only), so that recent years are not picked for their warmth;
2. a predictor's weight is the size of its effect on the forecast map: the root
   of the sum of its squared lasso coefficients over the principal components
   kept, zero for a predictor the lasso dropped. The components are
   orthonormal, so this is the length of the predictor's effect on the
   standardised rainfall map;
3. the distance between two years is the length of the weighted difference of
   their standardised predictors, sqrt(sum_j (w_j dz_j)^2): the size of the
   difference their predictors make to the forecast map;
4. only years whose Nino 3.4 changed in the same direction over the three
   months before the predictor month are candidates, even where the lasso
   dropped Nino 3.4; the closest of them are the analogues.

The analogue forecast of the check counts, at each cell, the analogues whose
total fell in each tercile category, plus one: (n + 1) / (N + 3), which is
(n + 1) / 8 for five analogues, so that no category has no chance.

Pure NumPy: the check (``seasonal.validation.run_analogues``) and the
published forecast share these functions.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np
import polars as pl

from seasonal.models import eof_baseline as eof
from seasonal.models.run_heldout import predictor_month

ENSO = "nino34"
TENDENCY_MONTHS = 3
N_COMPUTED = 5
N_SHOWN = 3
STRENGTHENING, WEAKENING, STEADY = "strengthening", "weakening", "steady"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class FoldFit:
    """What the analogues take from one EOF baseline fit."""

    coef: np.ndarray  # (mode, predictor), lasso on standardised predictors
    k: int  # components kept
    trend_slope: np.ndarray  # (predictor,)
    trend_intercept: np.ndarray
    x_mean: np.ndarray
    x_std: np.ndarray

    @classmethod
    def of(cls, fit: eof.Fit, k: int) -> FoldFit:
        return cls(
            coef=fit.coef,
            k=int(k),
            trend_slope=fit.trend_slope,
            trend_intercept=fit.trend_intercept,
            x_mean=fit.x_mean,
            x_std=fit.x_std,
        )


def weights(f: FoldFit) -> np.ndarray:
    """(predictor,) each predictor's weight: sqrt(sum over kept modes of coef^2)."""
    return np.sqrt(np.sum(f.coef[: f.k] ** 2, axis=0))


def standardised(f: FoldFit, x: np.ndarray, years: np.ndarray) -> np.ndarray:
    """(year, predictor) values trend-removed and standardised as the fit does."""
    return (
        eof.remove_trend(x, years, f.trend_slope, f.trend_intercept) - f.x_mean
    ) / f.x_std


def distances(z_target: np.ndarray, z: np.ndarray, w: np.ndarray) -> np.ndarray:
    """(year,) the length of the weighted difference from the target year."""
    return np.sqrt(np.sum((w * (z - z_target)) ** 2, axis=1))


def enso_change(
    table: pl.DataFrame, years: np.ndarray, start_month: int, lag_months: int
) -> np.ndarray:
    """(year,) the change in Nino 3.4 over the three months before the predictor
    month of each season year: the value of the predictor month minus the value
    three months earlier. NaN for a year the record does not reach back far
    enough for (ERSST here starts in December 1980, so 1981 has none for the
    January to March issues); such a year has no direction, so it is neither a
    candidate nor checked (phase 9 report)."""

    def month_back(m: dt.date, n: int) -> dt.date:
        i = m.year * 12 + m.month - 1 - n
        return dt.date(i // 12, i % 12 + 1, 1)

    months = [predictor_month(int(y), start_month, lag_months) for y in years]
    earlier = [month_back(m, TENDENCY_MONTHS) for m in months]
    values = dict(zip(table["month"].to_list(), table[ENSO].to_list(), strict=True))

    def value(m: dt.date) -> float:
        v = values.get(m)
        return np.nan if v is None else float(v)

    return np.array([value(m) - value(e) for m, e in zip(months, earlier, strict=True)])


def direction(change: np.ndarray) -> np.ndarray:
    """(year,) strengthening, weakening or steady (no change at all); unknown
    where the change could not be computed."""
    return np.where(
        np.isnan(change),
        UNKNOWN,
        np.where(change > 0, STRENGTHENING, np.where(change < 0, WEAKENING, STEADY)),
    )


@dataclass(frozen=True)
class Choice:
    years: np.ndarray  # the analogue years, closest first
    distance: np.ndarray  # their distances
    candidates: int  # years of the same ENSO direction
    direction: str  # the target year's ENSO direction
    weights: np.ndarray  # (predictor,)


def choose(
    target_year: int,
    years: np.ndarray,
    x: np.ndarray,
    change: np.ndarray,
    f: FoldFit,
    candidates: np.ndarray,
    n: int = N_COMPUTED,
) -> Choice:
    """The n closest candidate years to target_year whose ENSO changed in the
    same direction. years, x (year, predictor) and change (year,) must hold
    the target year and the candidates; candidates is a boolean (year,) mask of
    the years allowed, which must exclude the target year."""
    i = int(np.flatnonzero(years == target_year)[0])
    if candidates[i]:
        raise ValueError("the target year cannot be its own analogue")
    z = standardised(f, x, years)
    w = weights(f)
    dirs = direction(change)
    if dirs[i] == UNKNOWN:
        raise ValueError(f"the change in Nino 3.4 before {target_year} is not known")
    same = candidates & (dirs == dirs[i])
    d = distances(z[i], z, w)
    pool = np.flatnonzero(same)
    # ties (every weight zero, or equal distances) go to the earlier year
    order = pool[np.lexsort((years[pool], d[pool]))][:n]
    return Choice(
        years=years[order].astype(int),
        distance=d[order],
        candidates=int(same.sum()),
        direction=str(dirs[i]),
        weights=w,
    )


def analogue_probabilities(categories: np.ndarray) -> np.ndarray:
    """(3, cell) from the analogues' categories (analogue, cell): each category's
    count plus one, over the number of analogues plus three."""
    n = categories.shape[0]
    counts = np.stack([(categories == c).sum(axis=0) for c in range(3)])
    return (counts + 1.0) / (n + 3.0)


def area_category(
    totals_mm: np.ndarray, reference_mm: np.ndarray, w: np.ndarray
) -> np.ndarray:
    """The category (0 below, 1 near, 2 above) of each year's area-weighted mean
    total (year, cell) against the terciles of the reference years' area means."""
    mean = totals_mm @ w / w.sum()
    ref = reference_mm @ w / w.sum()
    bounds = np.quantile(ref, eof.TERCILES, method="linear")
    return eof.category(mean, bounds).astype(int)
