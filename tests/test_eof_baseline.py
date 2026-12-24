"""The EOF baseline: trend, reconstruction, lasso, width, probabilities and leakage."""

import dataclasses
import warnings

import numpy as np
import pytest

from seasonal.config import EofSettings
from seasonal.models import eof_baseline as eof

FAST = EofSettings(
    min_components=2, max_components=3, n_alphas=10, alpha_ratio=0.01, max_iter=100000
)


def synthetic(n_years=16, seed=0):
    """Rainfall driven by predictors 0 (pattern 1) and 1 (pattern 2), plus noise.

    Predictor 0 also carries a trend, and it is the only one marked for detrending.
    """
    rng = np.random.default_rng(seed)
    years = np.arange(1990, 1990 + n_years)
    lat = np.repeat(np.arange(4.0, 9.0), 6)
    lon = np.tile(np.arange(35.0, 41.0), 5)
    cells = eof.Cells(lat=lat, lon=lon)
    x = rng.standard_normal((n_years, 4))
    x[:, 0] += 0.05 * (years - years[0])
    p1 = np.where(lon < 38, 1.0, 0.2)
    p2 = np.where(lat < 6, 1.0, -0.5)
    anomaly = (
        np.outer(x[:, 0] - 0.05 * (years - years[0]), p1)
        + np.outer(x[:, 1], p2)
        + 0.3 * rng.standard_normal((n_years, cells.size))
    )
    sqrt_mm = 12.0 + 2.0 * anomaly
    totals = sqrt_mm**2
    detrend = np.array([True, False, False, False])
    return years, cells, totals, x, detrend


def test_trend_is_fitted_on_the_given_years_and_only_where_marked():
    years = np.arange(2000, 2010)
    x = np.column_stack([3.0 + 0.5 * (years - 2000), np.arange(10.0)])
    slope, intercept = eof.fit_trend(x, years, np.array([True, False]))
    assert slope[0] == pytest.approx(0.5) and slope[1] == 0 and intercept[1] == 0
    residual = eof.remove_trend(x, years, slope, intercept)
    np.testing.assert_allclose(residual[:, 0], 0, atol=1e-9)
    np.testing.assert_array_equal(residual[:, 1], x[:, 1])


def test_full_rank_field_is_rebuilt_exactly_and_matches_xeofs():
    years, cells, totals, x, detrend = synthetic(n_years=6)
    settings = dataclasses.replace(FAST, min_components=5, max_components=5)
    f = eof.fit(years, np.sqrt(totals), x, detrend, cells, settings)
    z = (np.sqrt(totals) - f.y_mean) / f.y_std
    np.testing.assert_allclose(eof.reconstruct(f, f.scores.T, 5), z, atol=1e-8)
    model = eof._eof(z, years, cells, 5)
    with warnings.catch_warnings():  # xarray deprecation raised inside xeofs
        warnings.simplefilter("ignore", FutureWarning)
        rebuilt = model.inverse_transform(model.scores())
    via_xeofs = cells.take(rebuilt.transpose("year", ...))
    np.testing.assert_allclose(eof.reconstruct(f, f.scores.T, 5), via_xeofs, atol=1e-8)


def test_lasso_keeps_the_driving_predictor_for_each_pattern():
    years, cells, totals, x, detrend = synthetic(n_years=30)
    f = eof.fit(years, np.sqrt(totals), x, detrend, cells, FAST)
    drivers = {int(np.argmax(np.abs(f.coef[m]))) for m in range(2)}
    assert drivers == {0, 1}
    assert f.explained_variance_ratio[0] > f.explained_variance_ratio[2]


def test_component_errors_are_area_weighted_and_pick_the_smallest():
    cells = eof.Cells(lat=np.array([0.0, 60.0]), lon=np.array([0.0, 0.0]))
    obs = np.zeros((2, 2))
    preds = np.zeros((2, 2, 2))
    preds[:, 0, 0] = 1.0  # error 1 at the equator cell for k index 0
    preds[:, 1, 1] = 1.0  # error 1 at the 60 N cell for k index 1
    errors = eof.component_errors(obs, preds, np.ones(2), cells)
    w = np.cos(np.deg2rad([0.0, 60.0]))
    np.testing.assert_allclose(errors, [w[0] / w.sum(), w[1] / w.sum()])
    assert int(np.argmin(errors)) == 1


def test_tercile_probabilities_by_hand():
    bounds = np.array([[1.0], [2.0]])
    probs = eof.tercile_probabilities(np.array([1.0]), np.array([1.0]), bounds)
    assert probs[0, 0] == pytest.approx(0.5)
    assert probs[2, 0] == pytest.approx(1 - 0.8413447460685429)
    assert probs.sum(axis=0) == pytest.approx(1.0)
    assert eof.category(
        np.array([0.5, 1.5, 2.5]), np.array([[1.0] * 3, [2.0] * 3])
    ).tolist() == [0, 1, 2]


def test_width_is_the_rms_of_inner_errors_without_the_held_out_year():
    years, cells, totals, x, detrend = synthetic(n_years=9)
    held = int(years[5])
    result = eof.forecast_held_out(years, totals, x, detrend, cells, held, FAST)
    keep = years != held
    sqrt_y = np.sqrt(totals[keep])
    errs = []
    for i, year in enumerate(years[keep]):
        train = np.arange(keep.sum()) != i
        f = eof.fit(
            years[keep][train], sqrt_y[train], x[keep][train], detrend, cells, FAST
        )
        pred = eof.predict_sqrt(f, x[keep][i : i + 1], np.array([year]), result.k)[0]
        errs.append(sqrt_y[i] - pred)
    np.testing.assert_allclose(result.width, np.sqrt(np.mean(np.square(errs), axis=0)))
    assert result.fit.years.tolist() == years[keep].tolist()


def _same_fit(a: eof.HeldOut, b: eof.HeldOut) -> None:
    for field in dataclasses.fields(eof.Fit):
        np.testing.assert_array_equal(
            getattr(a.fit, field.name), getattr(b.fit, field.name)
        )
    assert a.k == b.k
    np.testing.assert_array_equal(a.width, b.width)
    np.testing.assert_array_equal(a.bounds_mm, b.bounds_mm)
    np.testing.assert_array_equal(a.component_errors, b.component_errors)
    np.testing.assert_array_equal(a.inner_selected, b.inner_selected)


def test_no_information_from_the_held_out_year_reaches_the_fit():
    years, cells, totals, x, detrend = synthetic(n_years=9)
    held = int(years[7])
    base = eof.forecast_held_out(years, totals, x, detrend, cells, held, FAST)

    wild_rain = totals.copy()
    wild_rain[7] = 1.0e6  # the held-out year's rainfall
    other = eof.forecast_held_out(years, wild_rain, x, detrend, cells, held, FAST)
    _same_fit(base, other)
    np.testing.assert_array_equal(base.centre, other.centre)
    np.testing.assert_array_equal(base.probabilities, other.probabilities)

    wild_x = x.copy()
    wild_x[7] = [50.0, -50.0, 50.0, -50.0]  # the held-out year's predictors
    moved = eof.forecast_held_out(years, totals, wild_x, detrend, cells, held, FAST)
    _same_fit(base, moved)
    assert not np.allclose(base.centre, moved.centre)


def test_held_out_year_must_be_in_the_record_once():
    years, cells, totals, x, detrend = synthetic(n_years=8)
    with pytest.raises(ValueError, match="0 times"):
        eof.forecast_held_out(years, totals, x, detrend, cells, 1800, FAST)
