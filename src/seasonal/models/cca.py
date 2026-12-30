"""CCA benchmark (methodology, Stage 1, last paragraph; decision of 2026-12-24).

Predictor field: December SST at the sea cells of a box (``config/models.yaml``),
a straight-line trend removed at each cell, fitted on the training years. The
rainfall field is the standardised square-root field of the EOF baseline.
Both are reduced to their leading EOFs (xeofs, sqrt(cos(lat)) weights). The
principal components are scaled to unit variance over the training years,
so their cross-correlation matrix C = Xn'Yn / (n - 1) is the regression of the
rainfall components on the SST components, and its singular value
decomposition C = U S V' gives the canonical pairs. With nx SST modes, ny
rainfall modes and nc canonical modes the rainfall components are predicted as
yn = xn U_nc S_nc V_nc'.

The three numbers are chosen together by the lowest leave-one-year-out error
within the training years (area-weighted, standardised field), the fewest
modes in total on a tie, and the width is the RMS of those errors, as for the
EOF baseline. Nothing here reads or writes files.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

import numpy as np
import xarray as xr

from seasonal.config import CcaSettings
from seasonal.models import eof_baseline as eof
from seasonal.predictors.indices import select_box
from seasonal.validation.folds import leave_one_year_out, training_mask


@dataclass(frozen=True)
class CcaFit:
    years: np.ndarray
    sst_slope: np.ndarray  # (sst cell,)
    sst_intercept: np.ndarray
    sst_mean: np.ndarray  # mean xeofs removed after detrending (zero up to rounding)
    sst_weights: np.ndarray  # sqrt(cos(lat))
    sst_components: np.ndarray  # (mode, sst cell)
    sst_scores_std: np.ndarray  # (mode,)
    sst_scores: np.ndarray  # (year, mode)
    y_mean: np.ndarray  # (cell,), square-root rainfall
    y_std: np.ndarray
    y_eof_mean: np.ndarray
    y_weights: np.ndarray
    y_components: np.ndarray  # (mode, cell)
    y_scores_std: np.ndarray
    y_scores: np.ndarray  # (year, mode)


def _trend(sst: np.ndarray, years: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    t = years.astype(float)
    slope, intercept = np.polyfit(t, sst, 1)
    return slope, intercept


def fit_fields(
    years: np.ndarray,
    sqrt_y: np.ndarray,
    sst: np.ndarray,
    cells: eof.Cells,
    sst_cells: eof.Cells,
    settings: CcaSettings,
) -> CcaFit:
    """Detrended SST EOFs and standardised rainfall EOFs of the given years."""
    years = np.asarray(years)
    slope, intercept = _trend(sst, years)
    anomaly = sst - (years.astype(float)[:, None] * slope + intercept)
    sst_model = eof._eof(anomaly, years, sst_cells, settings.sst_modes[1])
    sst_comps = sst_cells.take(sst_model.components())
    sst_scores = sst_model.scores().transpose("year", "mode").values

    y_mean, y_std = sqrt_y.mean(axis=0), sqrt_y.std(axis=0, ddof=1)
    if (y_std == 0).any():
        raise ValueError("rainfall is constant at a cell over the training years")
    z = (sqrt_y - y_mean) / y_std
    y_model = eof._eof(z, years, cells, settings.rain_modes[1])
    y_scores = y_model.scores().transpose("year", "mode").values
    return CcaFit(
        years=years.copy(),
        sst_slope=slope,
        sst_intercept=intercept,
        sst_mean=anomaly.mean(axis=0),
        sst_weights=np.sqrt(np.cos(np.deg2rad(sst_cells.lat))),
        sst_components=sst_comps,
        sst_scores_std=sst_scores.std(axis=0, ddof=1),
        sst_scores=sst_scores,
        y_mean=y_mean,
        y_std=y_std,
        y_eof_mean=z.mean(axis=0),
        y_weights=np.sqrt(np.cos(np.deg2rad(cells.lat))),
        y_components=cells.take(y_model.components()),
        y_scores_std=y_scores.std(axis=0, ddof=1),
        y_scores=y_scores,
    )


def project_sst(f: CcaFit, sst: np.ndarray, years: np.ndarray) -> np.ndarray:
    """(year, mode) SST principal components of new years, with the training trend."""
    anomaly = sst - (
        np.asarray(years, dtype=float)[:, None] * f.sst_slope + f.sst_intercept
    )
    return ((anomaly - f.sst_mean) * f.sst_weights) @ f.sst_components.T


def canonical(f: CcaFit, nx: int, ny: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    xn = f.sst_scores[:, :nx] / f.sst_scores_std[:nx]
    yn = f.y_scores[:, :ny] / f.y_scores_std[:ny]
    c = xn.T @ yn / (len(f.years) - 1)
    u, s, vt = np.linalg.svd(c, full_matrices=False)
    return u, s, vt


def predict_sqrt(
    f: CcaFit, sst: np.ndarray, years: np.ndarray, nx: int, ny: int, nc: int
) -> np.ndarray:
    """(year, cell) forecast in square-root rainfall."""
    u, s, vt = canonical(f, nx, ny)
    xn = project_sst(f, sst, years)[:, :nx] / f.sst_scores_std[:nx]
    yn = (xn @ u[:, :nc] * s[:nc]) @ vt[:nc]
    y_scores = yn * f.y_scores_std[:ny]
    z = f.y_eof_mean + (y_scores @ f.y_components[:ny]) / f.y_weights
    return f.y_mean + f.y_std * z


def combinations(settings: CcaSettings) -> list[tuple[int, int, int]]:
    """(nx, ny, nc), ordered by total modes, then nc, ny, nx: first is fewest."""
    out = [
        (nx, ny, nc)
        for nx, ny, nc in product(
            range(settings.sst_modes[0], settings.sst_modes[1] + 1),
            range(settings.rain_modes[0], settings.rain_modes[1] + 1),
            range(settings.cca_modes[0], settings.cca_modes[1] + 1),
        )
        if nc <= min(nx, ny)
    ]
    return sorted(out, key=lambda c: (sum(c), c[2], c[1], c[0]))


@dataclass(frozen=True)
class CcaHeldOut:
    year: int
    fit: CcaFit
    choice: tuple[int, int, int]
    errors: np.ndarray  # (combination,) in the order of combinations()
    canonical_correlations: np.ndarray
    width: np.ndarray
    centre: np.ndarray
    median_mm: np.ndarray
    bounds_mm: np.ndarray
    probabilities: np.ndarray
    known_mm: np.ndarray | None = None  # the held-out year's observed part, if any


def forecast_held_out(
    years: np.ndarray,
    totals_mm: np.ndarray,
    sst: np.ndarray,
    cells: eof.Cells,
    sst_cells: eof.Cells,
    held_out: int,
    settings: CcaSettings,
    known_mm: np.ndarray | None = None,
) -> CcaHeldOut:
    """Forecast one held-out year; its rainfall row is never read.

    known_mm, when given, is (year, cell): the observed total of the months of
    the target already past at the issue, as for the EOF baseline (decisions
    of 2026-12-30). The model is fitted on totals_mm, the months remaining;
    the target is known_mm plus totals_mm, with its tercile boundaries from
    the training years, and the held-out year's row of known_mm is read,
    because those months are observed when the forecast is issued.
    """
    years = np.asarray(years)
    eof._check_known(known_mm, totals_mm)
    train = training_mask(years, held_out)
    t_years, t_mm, t_sst = years[train], totals_mm[train], sst[train]
    if (t_mm < 0).any() or not np.isfinite(t_mm).all():
        raise ValueError("training totals must be finite and non-negative")
    t_sqrt = np.sqrt(t_mm)
    combos = combinations(settings)

    inner = np.empty((len(t_years), len(combos), cells.size))
    for i, (year, sub) in enumerate(leave_one_year_out(t_years)):
        f = fit_fields(
            t_years[sub], t_sqrt[sub], t_sst[sub], cells, sst_cells, settings
        )
        for j, (nx, ny, nc) in enumerate(combos):
            inner[i, j] = predict_sqrt(
                f, t_sst[i : i + 1], np.array([year]), nx, ny, nc
            )[0]

    outer = fit_fields(t_years, t_sqrt, t_sst, cells, sst_cells, settings)
    errors = eof.component_errors(t_sqrt, inner, outer.y_std, cells)
    best = int(np.argmin(errors))  # combinations are ordered: the fewest modes on a tie
    nx, ny, nc = combos[best]
    width = np.sqrt(((t_sqrt - inner[:, best]) ** 2).mean(axis=0))
    centre = predict_sqrt(outer, sst[~train], years[~train], nx, ny, nc)[0]
    t_target = t_mm if known_mm is None else known_mm[train] + t_mm
    known_new = None if known_mm is None else known_mm[~train][0]
    bounds = eof.tercile_bounds_mm(t_target)
    median, probabilities = eof._target_outputs(centre, width, bounds, known_new)
    return CcaHeldOut(
        year=int(held_out),
        fit=outer,
        choice=(nx, ny, nc),
        errors=errors,
        canonical_correlations=canonical(outer, nx, ny)[1][:nc],
        width=width,
        centre=centre,
        median_mm=median,
        bounds_mm=bounds,
        probabilities=probabilities,
        known_mm=known_new,
    )


def hindcast_year(
    held_out: int,
    years: np.ndarray,
    totals_mm: np.ndarray,
    sst: np.ndarray,
    cells: eof.Cells,
    sst_cells: eof.Cells,
    settings: CcaSettings,
    known_mm: np.ndarray | None = None,
) -> dict:
    """One hindcast year; with an observed part, the centre is that of the
    whole target, the square root of its median, as for the EOF baseline."""
    r = forecast_held_out(
        years, totals_mm, sst, cells, sst_cells, held_out, settings, known_mm
    )
    return {
        "centre": r.centre if r.known_mm is None else np.sqrt(r.median_mm),
        "width": r.width,
        "bounds_mm": r.bounds_mm,
        "probabilities": r.probabilities,
        "info": {
            "sst_modes": r.choice[0],
            "rain_modes": r.choice[1],
            "cca_modes": r.choice[2],
            "canonical_correlations": r.canonical_correlations.tolist(),
            "best_error": float(r.errors.min()),
        },
    }


def sst_field(
    sst: xr.DataArray, box: dict, months: list
) -> tuple[np.ndarray, eof.Cells]:
    """(month, sst cell) values of the given months at the sea cells of the box.

    Sea cells are the cells that hold SST in every month of the store, as for the
    SST indices; the months must all be in the store.
    """
    region = select_box(sst, box).load()
    sea = region.notnull().all("time")
    lat2, lon2 = xr.broadcast(region["lat"], region["lon"])
    keep = sea.transpose("lat", "lon").values
    cells = eof.Cells(
        lat=lat2.transpose("lat", "lon").values[keep],
        lon=lon2.transpose("lat", "lon").values[keep],
    )
    wanted = np.array([np.datetime64(m, "ns") for m in months])
    picked = region.sel(time=wanted)
    if picked.sizes["time"] != len(months):
        raise ValueError("SST months missing from the store")
    return cells.take(picked.transpose("time", "lat", "lon")), cells
