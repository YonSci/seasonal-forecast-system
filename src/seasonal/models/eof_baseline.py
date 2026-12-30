"""EOF statistical baseline (methodology, Modelling approach, Stage 1).

For one target and one issue, with rainfall as square-root season totals at
the cells of the forecast area and one row of predictor values per season:

1. The straight-line trend of the predictors marked for it is fitted on the
   training years and removed; then every predictor is standardised with the
   training mean and standard deviation.
2. The square-root totals are standardised at each cell with the training mean
   and standard deviation.
3. EOF analysis of that field with xeofs, each cell weighted by the square root
   of the cosine of its latitude; the ``max_components`` leading modes kept.
4. One lasso regression per principal component, its strength chosen by
   leave-one-year-out within the training years (scikit-learn ``LassoCV``).
5. The map is rebuilt from the predicted components and the patterns.

``forecast_held_out`` wraps this for one held-out year, and ``forecast_issue``
for a published forecast, trained on every earlier year. Inside the training
years it runs the whole of steps 1 to 5 again for each year left out, which
gives a fair prediction of every training year. Those predictions choose the
number of components (lowest area-weighted error of the rebuilt standardised
field) and give the forecast width at each cell (root mean square error in
square-root rainfall). The held-out year's rainfall is never read.

At an issue with months of the target already observed, the model is fitted
on the total of the months remaining, and ``known_mm``, the observed total of
the months past, is added to its forecast (decisions of 2026-12-30): the
target's tercile boundaries and median come from known plus remaining over
the training years, and its probabilities from ``combined_probabilities``.
The held-out year's observed part is read, as it is known at the issue; its
months remaining are not.

Nothing here reads or writes files.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import xarray as xr
from sklearn.linear_model import LassoCV
from sklearn.model_selection import LeaveOneOut
from xeofs.single import EOF

from seasonal.config import EofSettings
from seasonal.validation.folds import leave_one_year_out, training_mask

TERCILES = (1.0 / 3.0, 2.0 / 3.0)  # numpy linear quantiles, as for the dry mask


@dataclass(frozen=True)
class Cells:
    """The cells of the forecast area, as one flat axis.

    grid_lat and grid_lon are the axes of the domain grid the maps are put back
    on; by default the latitudes and longitudes the cells use.
    """

    lat: np.ndarray
    lon: np.ndarray
    grid_lat: np.ndarray | None = None
    grid_lon: np.ndarray | None = None

    def __post_init__(self):
        if self.lat.shape != self.lon.shape or self.lat.ndim != 1:
            raise ValueError("lat and lon must be flat arrays of the same length")
        for name, cell, axis in (
            ("grid_lat", self.lat, self.grid_lat),
            ("grid_lon", self.lon, self.grid_lon),
        ):
            axis = np.unique(cell) if axis is None else np.asarray(axis, dtype=float)
            if (np.diff(axis) <= 0).any():
                raise ValueError(f"{name} must be strictly increasing")
            if not np.isin(cell, axis).all():
                raise ValueError(f"cells lie off the {name} axis")
            object.__setattr__(self, name, axis)

    @property
    def size(self) -> int:
        return self.lat.size

    def area_weights(self) -> np.ndarray:
        return np.cos(np.deg2rad(self.lat))

    def grid(self, values: np.ndarray, lead: dict[str, np.ndarray]) -> xr.DataArray:
        """values (..., cell) onto a (..., lat, lon) grid; NaN outside the area."""
        lats, lons = self.grid_lat, self.grid_lon
        iy, ix = np.searchsorted(lats, self.lat), np.searchsorted(lons, self.lon)
        shape = values.shape[:-1]
        out = np.full((*shape, lats.size, lons.size), np.nan)
        out[..., iy, ix] = values
        return xr.DataArray(
            out, dims=(*lead, "lat", "lon"), coords={**lead, "lat": lats, "lon": lons}
        )

    def take(self, da: xr.DataArray) -> np.ndarray:
        """The values of a gridded field at the cells, as (..., cell)."""
        points = da.sel(
            lat=xr.DataArray(self.lat, dims="cell"),
            lon=xr.DataArray(self.lon, dims="cell"),
        )
        return points.transpose(..., "cell").values


@dataclass(frozen=True)
class Fit:
    """Everything fitted on the training years of one fold."""

    years: np.ndarray  # training years
    trend_slope: np.ndarray  # (predictor,), zero where not detrended
    trend_intercept: np.ndarray
    x_mean: np.ndarray  # (predictor,), after trend removal
    x_std: np.ndarray
    y_mean: np.ndarray  # (cell,), square-root rainfall
    y_std: np.ndarray
    eof_mean: np.ndarray  # (cell,), mean xeofs removed (zero up to rounding)
    weights: np.ndarray  # (cell,), sqrt(cos(lat))
    components: np.ndarray  # (mode, cell), in the weighted space
    explained_variance_ratio: np.ndarray  # (mode,)
    scores: np.ndarray  # (mode, year), training principal components
    alpha: np.ndarray  # (mode,), lasso strength chosen
    coef: np.ndarray  # (mode, predictor), on standardised predictors
    intercept: np.ndarray  # (mode,)

    @property
    def selected(self) -> np.ndarray:
        """(mode, predictor) True where the lasso kept the predictor."""
        return self.coef != 0


def fit_trend(
    x: np.ndarray, years: np.ndarray, detrend: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Least-squares straight line in time for each column marked in detrend."""
    slope = np.zeros(x.shape[1])
    intercept = np.zeros(x.shape[1])
    t = years.astype(float)
    for j in np.flatnonzero(detrend):
        slope[j], intercept[j] = np.polyfit(t, x[:, j], 1)
    return slope, intercept


def remove_trend(
    x: np.ndarray, years: np.ndarray, slope: np.ndarray, intercept: np.ndarray
) -> np.ndarray:
    return x - (years.astype(float)[:, None] * slope + intercept)


def _eof(z: np.ndarray, years: np.ndarray, cells: Cells, n_modes: int) -> EOF:
    model = EOF(
        n_modes=n_modes,
        center=True,
        standardize=False,
        use_coslat=True,
        check_nans=True,
        sample_name="year",
        solver="full",
        # the thin SVD: the same leading modes without the (cell x cell) square factor
        solver_kwargs={"full_matrices": False},
    )
    model.fit(cells.grid(z, {"year": years}), dim="year")
    return model


def fit(
    years: np.ndarray,
    sqrt_y: np.ndarray,
    x: np.ndarray,
    detrend: np.ndarray,
    cells: Cells,
    settings: EofSettings,
) -> Fit:
    """Steps 1 to 4 on the given (training) years only."""
    years = np.asarray(years)
    if not (len(years) == sqrt_y.shape[0] == x.shape[0]):
        raise ValueError("years, rainfall and predictors differ in length")
    slope, intercept = fit_trend(x, years, detrend)
    xd = remove_trend(x, years, slope, intercept)
    x_mean, x_std = xd.mean(axis=0), xd.std(axis=0, ddof=1)
    if (x_std == 0).any():
        raise ValueError("a predictor is constant over the training years")
    xs = (xd - x_mean) / x_std

    y_mean, y_std = sqrt_y.mean(axis=0), sqrt_y.std(axis=0, ddof=1)
    if (y_std == 0).any():
        raise ValueError("rainfall is constant at a cell over the training years")
    z = (sqrt_y - y_mean) / y_std

    model = _eof(z, years, cells, settings.max_components)
    components = cells.take(model.components())  # (mode, cell)
    scores = model.scores().transpose("mode", "year").values

    alpha, coef, icpt = [], [], []
    for pc in scores:
        lasso = LassoCV(
            alphas=settings.n_alphas,
            eps=settings.alpha_ratio,
            cv=LeaveOneOut(),
            max_iter=settings.max_iter,
        ).fit(xs, pc)
        alpha.append(lasso.alpha_)
        coef.append(lasso.coef_)
        icpt.append(lasso.intercept_)

    return Fit(
        years=years.copy(),
        trend_slope=slope,
        trend_intercept=intercept,
        x_mean=x_mean,
        x_std=x_std,
        y_mean=y_mean,
        y_std=y_std,
        eof_mean=z.mean(axis=0),
        weights=np.sqrt(np.cos(np.deg2rad(cells.lat))),
        components=components,
        explained_variance_ratio=model.explained_variance_ratio().values,
        scores=scores,
        alpha=np.array(alpha),
        coef=np.array(coef),
        intercept=np.array(icpt),
    )


def predict_scores(f: Fit, x: np.ndarray, years: np.ndarray) -> np.ndarray:
    """(year, mode) predicted principal components for new predictor rows."""
    xd = remove_trend(x, np.asarray(years), f.trend_slope, f.trend_intercept)
    xs = (xd - f.x_mean) / f.x_std
    return xs @ f.coef.T + f.intercept


def reconstruct(f: Fit, scores: np.ndarray, k: int) -> np.ndarray:
    """(year, cell) standardised field from the first k components."""
    return f.eof_mean + (scores[:, :k] @ f.components[:k]) / f.weights


def predict_sqrt(f: Fit, x: np.ndarray, years: np.ndarray, k: int) -> np.ndarray:
    """(year, cell) forecast in square-root rainfall."""
    return f.y_mean + f.y_std * reconstruct(f, predict_scores(f, x, years), k)


def inner_predictions(
    years: np.ndarray,
    sqrt_y: np.ndarray,
    x: np.ndarray,
    detrend: np.ndarray,
    cells: Cells,
    settings: EofSettings,
) -> tuple[np.ndarray, list[Fit]]:
    """Leave-one-year-out within the given years.

    Returns (year, k, cell) predictions in square-root rainfall for
    k = min_components .. max_components, and the fit of each fold.
    """
    ks = range(settings.min_components, settings.max_components + 1)
    out = np.empty((len(years), len(ks), cells.size))
    fits = []
    for i, (year, train) in enumerate(leave_one_year_out(years)):
        f = fit(years[train], sqrt_y[train], x[train], detrend, cells, settings)
        scores = predict_scores(f, x[i : i + 1], np.array([year]))
        for j, k in enumerate(ks):
            out[i, j] = f.y_mean + f.y_std * reconstruct(f, scores, k)[0]
        fits.append(f)
    return out, fits


def component_errors(
    sqrt_y: np.ndarray, predictions: np.ndarray, y_std: np.ndarray, cells: Cells
) -> np.ndarray:
    """(k,) area-weighted mean squared error of the standardised field.

    Errors in square-root rainfall are divided by the standard deviation of the
    training years at each cell, so each cell counts as in the standardised
    field the EOF analysis sees.
    """
    err = (sqrt_y[:, None, :] - predictions) / y_std
    mse = (err**2).mean(axis=0)  # (k, cell)
    w = cells.area_weights()
    return (mse * w).sum(axis=1) / w.sum()


def tercile_bounds_mm(totals_mm: np.ndarray) -> np.ndarray:
    """(2, cell) lower and upper tercile boundaries of the given years, in mm."""
    return np.quantile(totals_mm, TERCILES, axis=0, method="linear")


_erf = np.vectorize(math.erf, otypes=[float])


def normal_cdf(v: np.ndarray) -> np.ndarray:
    return 0.5 * (1.0 + _erf(np.asarray(v, dtype=float) / math.sqrt(2.0)))


def tercile_probabilities(
    centre: np.ndarray, width: np.ndarray, bounds_sqrt: np.ndarray
) -> np.ndarray:
    """(3, cell) below, near and above normal from N(centre, width) in sqrt space."""
    below = normal_cdf((bounds_sqrt[0] - centre) / width)
    above = 1.0 - normal_cdf((bounds_sqrt[1] - centre) / width)
    return np.stack([below, 1.0 - below - above, above])


def combined_probabilities(
    centre: np.ndarray,
    width: np.ndarray,
    known_mm: np.ndarray,
    bounds_mm: np.ndarray,
) -> np.ndarray:
    """(3, cell) categories of the observed part plus the forecast of the rest.

    The months remaining have the forecast N(centre, width) in square-root
    rainfall; their total in mm is the square of it, zero where it is negative.
    The target total is known_mm plus that, so it lies below a boundary B
    exactly when the remaining total lies below B - known_mm: never if that is
    not positive, else with probability Phi((sqrt(B - known_mm) - centre) / width)
    (decision of 2026-12-30).
    """

    def below(bound: np.ndarray) -> np.ndarray:
        rest = bound - known_mm
        p = normal_cdf((np.sqrt(np.clip(rest, 0.0, None)) - centre) / width)
        return np.where(rest > 0, p, 0.0)

    lower, upper = below(bounds_mm[0]), below(bounds_mm[1])
    return np.stack([lower, upper - lower, 1.0 - upper])


def category(value: np.ndarray, bounds: np.ndarray) -> np.ndarray:
    """0 below the lower boundary, 2 above the upper, 1 otherwise."""
    return np.where(value < bounds[0], 0, np.where(value > bounds[1], 2, 1))


@dataclass(frozen=True)
class HeldOut:
    year: int
    fit: Fit  # on all training years
    k: int  # components kept
    component_errors: np.ndarray  # (k candidates,) inner-loop error
    inner_selected: np.ndarray  # (mode, predictor) count of inner fits keeping it
    width: np.ndarray  # (cell,) RMS inner error, square-root rainfall
    centre: np.ndarray  # (cell,) forecast, square-root rainfall
    median_mm: np.ndarray  # (cell,) square of the centre, zero where it is negative
    bounds_mm: np.ndarray  # (2, cell) tercile boundaries of the training years
    probabilities: np.ndarray  # (3, cell) below, near, above
    training_median_mm: np.ndarray  # (cell,) median total of the training years
    known_mm: np.ndarray | None = None  # (cell,) observed part of the held-out year


def _fit_and_predict(
    t_years: np.ndarray,
    t_mm: np.ndarray,
    t_x: np.ndarray,
    x_new: np.ndarray,
    year_new: int,
    detrend: np.ndarray,
    cells: Cells,
    settings: EofSettings,
) -> tuple[Fit, int, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """The fit on the training years and the forecast centre for one new year.

    Returns the fit, the number of components kept, the inner-loop errors, the
    count of inner fits keeping each predictor, the width and the centre.
    """
    if (t_mm < 0).any() or not np.isfinite(t_mm).all():
        raise ValueError("training totals must be finite and non-negative")
    t_sqrt = np.sqrt(t_mm)

    inner, inner_fits = inner_predictions(
        t_years, t_sqrt, t_x, detrend, cells, settings
    )
    outer = fit(t_years, t_sqrt, t_x, detrend, cells, settings)
    errors = component_errors(t_sqrt, inner, outer.y_std, cells)
    best = int(np.argmin(errors))  # first minimum: the fewest components on a tie
    k = settings.min_components + best
    width = np.sqrt(((t_sqrt - inner[:, best]) ** 2).mean(axis=0))
    centre = predict_sqrt(outer, x_new[None, :], np.array([year_new]), k)[0]
    selected = np.sum([f.selected for f in inner_fits], axis=0)
    return outer, k, errors, selected, width, centre


def _target_outputs(
    centre: np.ndarray,
    width: np.ndarray,
    bounds_mm: np.ndarray,
    known_new: np.ndarray | None,
) -> tuple[np.ndarray, np.ndarray]:
    """The median in mm and the probabilities of the whole target.

    Without an observed part the target is the months forecast. With one, the
    observed part is added (decision of 2026-12-30).
    """
    remaining_median = np.clip(centre, 0.0, None) ** 2
    if known_new is None:
        return remaining_median, tercile_probabilities(
            centre, width, np.sqrt(bounds_mm)
        )
    return known_new + remaining_median, combined_probabilities(
        centre, width, known_new, bounds_mm
    )


def _check_known(known_mm: np.ndarray | None, totals_mm: np.ndarray) -> None:
    if known_mm is None:
        return
    if known_mm.shape != totals_mm.shape:
        raise ValueError("the observed part and the totals differ in shape")
    if (known_mm < 0).any() or not np.isfinite(known_mm).all():
        raise ValueError("the observed part must be finite and non-negative")


def forecast_held_out(
    years: np.ndarray,
    totals_mm: np.ndarray,
    x: np.ndarray,
    detrend: np.ndarray,
    cells: Cells,
    held_out: int,
    settings: EofSettings,
    known_mm: np.ndarray | None = None,
) -> HeldOut:
    """Forecast one held-out year from all the other years.

    totals_mm is (year, cell): the totals of the months forecast. Its row for
    the held-out year is not read: only the training rows are passed on, and
    only the held-out predictor row is used.

    known_mm, when given, is (year, cell): the observed total of the months of
    the target already past at the issue. The target is known_mm plus
    totals_mm; its tercile boundaries and median come from the training years.
    The held-out year's row of known_mm is read, because those months are
    observed when the forecast is issued.
    """
    years = np.asarray(years)
    _check_known(known_mm, totals_mm)
    train = training_mask(years, held_out)
    t_years, t_mm, t_x = years[train], totals_mm[train], x[train]
    outer, k, errors, selected, width, centre = _fit_and_predict(
        t_years, t_mm, t_x, x[~train][0], int(held_out), detrend, cells, settings
    )
    t_target = t_mm if known_mm is None else known_mm[train] + t_mm
    known_new = None if known_mm is None else known_mm[~train][0]
    bounds = tercile_bounds_mm(t_target)
    median, probabilities = _target_outputs(centre, width, bounds, known_new)
    return HeldOut(
        year=int(held_out),
        fit=outer,
        k=k,
        component_errors=errors,
        inner_selected=selected,
        width=width,
        centre=centre,
        median_mm=median,
        bounds_mm=bounds,
        probabilities=probabilities,
        training_median_mm=np.median(t_target, axis=0),
        known_mm=known_new,
    )


@dataclass(frozen=True)
class Issue:
    """The forecast of one issue, as it is published."""

    year: int  # season year forecast
    fit: Fit  # on all training years
    k: int
    component_errors: np.ndarray
    inner_selected: np.ndarray
    width: np.ndarray
    centre: np.ndarray
    median_mm: np.ndarray
    reference_years: tuple[int, int]  # the fixed tercile reference period
    bounds_mm: np.ndarray  # (2, cell) tercile boundaries of the reference years
    normal_mm: np.ndarray  # (cell,) median total of the reference years
    probabilities: np.ndarray
    known_mm: np.ndarray | None = None  # (cell,) observed part of season_year


def forecast_issue(
    years: np.ndarray,
    totals_mm: np.ndarray,
    x: np.ndarray,
    x_new: np.ndarray,
    season_year: int,
    detrend: np.ndarray,
    cells: Cells,
    reference_years: tuple[int, int],
    settings: EofSettings,
    known_mm: np.ndarray | None = None,
    known_new: np.ndarray | None = None,
) -> Issue:
    """The published forecast of season_year (methodology, Validation and Stage 1).

    Trained on every year before season_year; rows of season_year or later in
    totals_mm, known_mm and x are not read. x_new is the predictor row of the
    issue. The categories come from the fixed reference period, which must lie
    wholly inside the training years (decision of 2026-12-22).

    With an observed part, known_mm is (year, cell) as for forecast_held_out
    and known_new is the observed part of season_year (decision of 2026-12-30).
    """
    years = np.asarray(years)
    if (known_mm is None) != (known_new is None):
        raise ValueError("give both known_mm and known_new, or neither")
    _check_known(known_mm, totals_mm)
    train = years < season_year
    t_years, t_mm, t_x = years[train], totals_mm[train], x[train]
    r0, r1 = reference_years
    ref = (t_years >= r0) & (t_years <= r1)
    if int(ref.sum()) != r1 - r0 + 1:
        raise ValueError(
            f"the tercile reference period {r0}-{r1} must lie wholly inside the "
            f"training years {int(t_years.min())}-{int(t_years.max())}"
        )
    outer, k, errors, selected, width, centre = _fit_and_predict(
        t_years,
        t_mm,
        t_x,
        np.asarray(x_new, float),
        int(season_year),
        detrend,
        cells,
        settings,
    )
    t_target = t_mm if known_mm is None else known_mm[train] + t_mm
    if known_new is not None:
        known_new = np.asarray(known_new, float)
        if known_new.shape != (cells.size,) or (known_new < 0).any():
            raise ValueError("known_new must be one non-negative value per cell")
        if not np.isfinite(known_new).all():
            raise ValueError("the observed part of the issue year is missing at a cell")
    bounds = tercile_bounds_mm(t_target[ref])
    median, probabilities = _target_outputs(centre, width, bounds, known_new)
    return Issue(
        year=int(season_year),
        fit=outer,
        k=k,
        component_errors=errors,
        inner_selected=selected,
        width=width,
        centre=centre,
        median_mm=median,
        reference_years=(int(r0), int(r1)),
        bounds_mm=bounds,
        normal_mm=np.median(t_target[ref], axis=0),
        probabilities=probabilities,
        known_mm=known_new,
    )


def hindcast_year(
    held_out: int,
    years: np.ndarray,
    totals_mm: np.ndarray,
    x: np.ndarray,
    detrend: np.ndarray,
    cells: Cells,
    settings: EofSettings,
    known_mm: np.ndarray | None = None,
) -> dict:
    """One year of a leave-one-year-out hindcast, in the form the hindcast runner stores.

    ``centre`` is the forecast of the whole target in square-root rainfall,
    which the deterministic scores compare with the observed target. Without
    an observed part it is the model's centre. With one, it is the square root
    of the target's median, the observed part plus the median of the months
    remaining; ``width`` stays that of the months remaining.
    """
    r = forecast_held_out(
        years, totals_mm, x, detrend, cells, held_out, settings, known_mm
    )
    centre = r.centre if r.known_mm is None else np.sqrt(r.median_mm)
    return {
        "centre": centre,
        "width": r.width,
        "bounds_mm": r.bounds_mm,
        "probabilities": r.probabilities,
        "info": {
            "components_kept": r.k,
            "component_errors": r.component_errors.tolist(),
            "selected": r.fit.selected.tolist(),  # (mode, predictor) of the forecast fit, all modes
            "lasso_alpha": r.fit.alpha.tolist(),
            "explained_variance_ratio": r.fit.explained_variance_ratio.tolist(),
        },
    }
