"""Skill of a leave-one-year-out hindcast (methodology, Validation).

Inputs are xarray objects with dims ``year`` and ``cell`` (a flat axis over the
forecast area, with ``lat`` as a coordinate on ``cell``):

- ``centre`` and ``observed_sqrt``: forecast centre and observed total, in
  square-root rainfall;
- ``climatology``: the training-year mean of the observed square-root totals,
  the reference of the RMSE skill score;
- ``probs``: tercile probabilities with a ``category`` dim (below, near, above);
- ``category``: the observed category, 0, 1 or 2, against the training-year
  terciles of each held-out year.

Cell scores are over the years. Area scores (decision of 2026-12-24): the
ranked probability and RMSE skill scores sum the errors of all cells and years,
weighted by the cosine of latitude, before the score is formed; the anomaly
correlation is the weighted mean of the cell values; ROC areas and reliability
pool all cells and years.

ROC area: the area under the empirical ROC curve with every forecast value as a
threshold, as xskillscore's ``roc(bin_edges="continuous")`` draws it. That area
is the Mann-Whitney statistic: the share of (event, non-event) pairs in which
the event had the higher forecast probability, ties counting one half. It is
computed from ranks here, because xskillscore builds one contingency table per
distinct forecast value, which takes hours on a full hindcast; a test checks
that the two agree.
"""

from __future__ import annotations

import numpy as np
import xarray as xr
import xskillscore as xs

CATEGORIES = ("below", "near", "above")
RELIABILITY_BINS = np.round(np.arange(0.0, 1.01, 0.1), 2)


def one_hot(category: xr.DataArray) -> xr.DataArray:
    """(…, category) 0/1 observed probabilities from category numbers 0, 1, 2."""
    return xr.concat(
        [(category == i).astype(float) for i in range(3)], dim="category"
    ).transpose(..., "category")


def climatology_probs(like: xr.DataArray) -> xr.DataArray:
    return xr.full_like(like, 1.0 / 3.0, dtype=float)


def rps(probs: xr.DataArray, category: xr.DataArray) -> xr.DataArray:
    """Ranked probability score per year and cell (xskillscore, summed over categories)."""
    return xs.rps(
        one_hot(category), probs, category_edges=None, dim=[], input_distributions="p"
    )


def roc_area_1d(hit: np.ndarray, prob: np.ndarray) -> float:
    """Area under the empirical ROC curve of one set of cases (NaN without
    both events and non-events)."""
    hit = np.asarray(hit, dtype=bool).ravel()
    prob = np.asarray(prob, dtype=float).ravel()
    n1 = int(hit.sum())
    n0 = hit.size - n1
    if n1 == 0 or n0 == 0:
        return float("nan")
    _, inverse, counts = np.unique(prob, return_inverse=True, return_counts=True)
    upper = np.cumsum(counts)  # average rank of each distinct value, from 1
    ranks = (upper - (counts - 1) / 2.0)[inverse]
    return float((ranks[hit].sum() - n1 * (n1 + 1) / 2.0) / (n1 * n0))


def roc_area(hit: xr.DataArray, prob: xr.DataArray, dim: str = "year") -> xr.DataArray:
    """ROC area at each point of the other dims, over dim."""
    h = hit.transpose(..., dim)
    p = prob.transpose(..., dim)
    flat_h = h.values.reshape(-1, h.sizes[dim])
    flat_p = p.values.reshape(-1, p.sizes[dim])
    out = np.array([roc_area_1d(a, b) for a, b in zip(flat_h, flat_p)])
    rest = [d for d in h.dims if d != dim]
    return xr.DataArray(
        out.reshape([h.sizes[d] for d in rest]),
        dims=rest,
        coords={k: v for k, v in h.coords.items() if dim not in v.dims},
    )


def area_weights(cell_lat: xr.DataArray) -> xr.DataArray:
    return np.cos(np.deg2rad(cell_lat))


def _ratio_score(num: xr.DataArray, den: xr.DataArray, dims) -> xr.DataArray:
    return 1.0 - num.sum(dims) / den.sum(dims)


def cell_scores(
    centre: xr.DataArray,
    observed_sqrt: xr.DataArray,
    climatology: xr.DataArray,
    probs: xr.DataArray,
    category: xr.DataArray,
    reference: xr.DataArray | None = None,
) -> xr.Dataset:
    """Scores at each cell, over the years.

    With a reference (an issue with an observed part), ``rpss_added`` is the
    RPSS against it: what the forecast adds to the months already measured.
    It is missing where the reference is right with certainty in every year.
    """
    err_model = (centre - observed_sqrt) ** 2
    err_clim = (climatology - observed_sqrt) ** 2
    rps_model = rps(probs, category)
    rps_clim = rps(climatology_probs(probs), category)
    obs = one_hot(category)
    out = xr.Dataset(
        {
            "acc": xs.pearson_r(centre, observed_sqrt, dim="year"),
            "acc_p_value": xs.pearson_r_p_value(centre, observed_sqrt, dim="year"),
            "rmsess": _ratio_score(err_model, err_clim, "year"),
            "rpss": _ratio_score(rps_model, rps_clim, "year"),
        }
    )
    for i, name in ((0, "below"), (2, "above")):
        out[f"roc_{name}"] = roc_area(
            obs.isel(category=i), probs.isel(category=i), "year"
        )
    if reference is not None:
        den = rps(reference.transpose(*probs.dims), category).sum("year")
        num = rps_model.sum("year")
        out["rpss_added"] = (1.0 - num / den).where(den > 0)
    return out


def area_scores(
    centre: xr.DataArray,
    observed_sqrt: xr.DataArray,
    climatology: xr.DataArray,
    probs: xr.DataArray,
    category: xr.DataArray,
    cells: xr.Dataset,
    member: xr.DataArray,
    reference: xr.DataArray | None = None,
) -> dict:
    """Scores over the cells where member is True (and all years)."""
    sel = {"cell": member.values}
    c, o, cl = centre.isel(sel), observed_sqrt.isel(sel), climatology.isel(sel)
    p, k, w = probs.isel(sel), category.isel(sel), area_weights(cells["lat"]).isel(sel)
    err_model = ((c - o) ** 2 * w).sum()
    err_clim = ((cl - o) ** 2 * w).sum()
    rps_model = (rps(p, k) * w).sum()
    rps_clim = (rps(climatology_probs(p), k) * w).sum()
    acc = xs.pearson_r(c, o, dim="year")
    obs = one_hot(k)
    out = {
        "cells": int(member.sum()),
        "years": int(centre.sizes["year"]),
        "acc_mean": float((acc * w).sum() / w.sum()),
        "rmsess": float(1.0 - err_model / err_clim),
        "rpss": float(1.0 - rps_model / rps_clim),
    }
    for i, name in ((0, "below"), (2, "above")):
        out[f"roc_{name}"] = roc_area_1d(
            obs.isel(category=i).values, p.isel(category=i).values
        )
    if reference is not None:
        r = reference.transpose(*probs.dims).isel(sel)
        out["rpss_added"] = float(1.0 - rps_model / (rps(r, k) * w).sum())
    return out


def reliability(
    probs: xr.DataArray, category: xr.DataArray, member: xr.DataArray
) -> dict:
    """Pooled reliability for below and above normal: per probability bin, the
    mean forecast probability, the observed frequency and the number of cases."""
    sel = {"cell": member.values}
    p, obs = probs.isel(sel), one_hot(category.isel(sel))
    out = {}
    for i, name in ((0, "below"), (2, "above")):
        f = p.isel(category=i).values.ravel()
        hit = obs.isel(category=i).values.ravel()
        idx = np.clip(
            np.digitize(f, RELIABILITY_BINS[1:-1]), 0, len(RELIABILITY_BINS) - 2
        )
        rows = []
        for b in range(len(RELIABILITY_BINS) - 1):
            inb = idx == b
            n = int(inb.sum())
            rows.append(
                {
                    "bin": [float(RELIABILITY_BINS[b]), float(RELIABILITY_BINS[b + 1])],
                    "count": n,
                    "mean_probability": float(f[inb].mean()) if n else None,
                    "observed_frequency": float(hit[inb].mean()) if n else None,
                }
            )
        out[name] = rows
    return out


def observed_part_reference(
    known_mm: xr.DataArray,
    observed_mm: xr.DataArray,
    lower_mm: xr.DataArray,
    upper_mm: xr.DataArray,
) -> xr.DataArray:
    """Reference tercile probabilities for an issue with an observed part.

    For each year: the months already measured that year, plus the months
    remaining of each other year of the hindcast (its training years), judged
    against that year's tercile boundaries. The share of training years in each
    category is the reference probability. It knows what the model knows of the
    months past and nothing of the months to come (phase 6, open question 1).
    Arrays are (year, cell); the result is (year, cell, category).
    """
    known = known_mm.transpose("year", "cell").values.astype(float)
    remaining = observed_mm.transpose("year", "cell").values.astype(float) - known
    lower = lower_mm.transpose("year", "cell").values[:, None, :]
    upper = upper_mm.transpose("year", "cell").values[:, None, :]
    n = known.shape[0]
    totals = known[:, None, :] + remaining[None, :, :]  # (year, other year, cell)
    other = ~np.eye(n, dtype=bool)[:, :, None]
    below = ((totals < lower) & other).sum(1)
    above = ((totals > upper) & other).sum(1)
    near = (n - 1) - below - above
    probs = np.stack([below, near, above], axis=-1) / (n - 1)
    return xr.DataArray(
        probs,
        dims=("year", "cell", "category"),
        coords={"year": known_mm["year"].values},
    )


def loo_climatology(observed_sqrt: xr.DataArray) -> xr.DataArray:
    """For each year, the mean of the other years: the training-year mean of a
    leave-one-year-out hindcast whose training years are all the other years."""
    n = observed_sqrt.sizes["year"]
    out = (observed_sqrt.sum("year") - observed_sqrt) / (n - 1)
    return out.transpose(*observed_sqrt.dims)
