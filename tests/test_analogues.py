"""Analogue years: weights, distances, the ENSO direction, the check and the
published record (methodology, Analogue years; decisions of 2027-01-02)."""

import datetime as dt

import numpy as np
import polars as pl
import pytest
from test_publish import FAST, sample

from seasonal.models import analogues as an
from seasonal.models import eof_baseline as eof
from seasonal.outputs import analogue_layers
from seasonal.validation import run_analogues


def _fold(coef, k, n_pred):
    return an.FoldFit(
        coef=np.asarray(coef, float),
        k=k,
        trend_slope=np.zeros(n_pred),
        trend_intercept=np.zeros(n_pred),
        x_mean=np.zeros(n_pred),
        x_std=np.ones(n_pred),
    )


def test_weights_are_the_size_of_each_predictor_s_effect_over_the_modes_kept():
    coef = [[3.0, 0.0, 1.0], [4.0, 0.0, 0.0], [100.0, 100.0, 100.0]]
    w = an.weights(_fold(coef, 2, 3))  # the third mode is not kept
    np.testing.assert_allclose(w, [5.0, 0.0, 1.0])  # dropped by the lasso: no weight


def test_standardised_predictors_are_those_of_the_fit():
    years, cells, mm, x, detrend, _ = sample()
    f = eof.fit(years[:-1], np.sqrt(mm[:-1]), x[:-1], detrend, cells, FAST)
    z = an.standardised(an.FoldFit.of(f, 1), x, years)
    xd = eof.remove_trend(x[:-1], years[:-1], f.trend_slope, f.trend_intercept)
    np.testing.assert_allclose(
        z[:-1], (xd - xd.mean(0)) / xd.std(0, ddof=1), atol=1e-12
    )


def test_the_closest_years_of_the_same_enso_direction_are_chosen():
    years = np.arange(2000, 2008)
    x = np.array([[0.0, 0.0], [0.1, 9.0], [0.2, 0.0], [1.0, 0.0],
                  [0.3, 0.0], [5.0, 0.0], [0.05, 0.0], [0.0, 0.0]])  # fmt: skip
    change = np.array([0.5, 0.2, 0.1, 0.3, -0.4, 0.2, -0.1, np.nan])
    f = _fold([[1.0, 0.0]], 1, 2)  # the second predictor has no weight
    c = an.choose(2000, years, x, change, f, years != 2000, n=3)
    # 2004 and 2006 are closer but weakening; 2007 has no known direction
    assert c.years.tolist() == [2001, 2002, 2003]
    np.testing.assert_allclose(c.distance, [0.1, 0.2, 1.0])
    assert c.candidates == 4 and c.direction == an.STRENGTHENING
    np.testing.assert_allclose(c.weights, [1.0, 0.0])
    with pytest.raises(ValueError, match="own analogue"):
        an.choose(2000, years, x, change, f, np.ones(8, bool))
    with pytest.raises(ValueError, match="not known"):
        an.choose(2007, years, x, change, f, years != 2007)
    # ties go to the earlier year
    flat = an.choose(
        2000, years, x, change, _fold([[0.0, 0.0]], 1, 2), years != 2000, 2
    )
    assert flat.years.tolist() == [2001, 2002]


def test_enso_change_is_over_the_three_months_before_the_predictor_month():
    months = [dt.date(2000 + (m - 1) // 12, (m - 1) % 12 + 1, 1) for m in range(1, 25)]
    table = pl.DataFrame(
        {"month": months, "nino34": [float(i) ** 2 for i in range(24)]}
    )
    # issue January 2001, lag 1: December 2000 (index 11) minus September 2000 (8)
    got = an.enso_change(table, np.array([2001, 2000]), 1, 1)
    assert got[0] == 11.0**2 - 8.0**2
    assert np.isnan(got[1])  # the table starts in January 2000
    assert an.direction(got).tolist() == [an.STRENGTHENING, an.UNKNOWN]


def test_analogue_probabilities_add_one_to_each_count():
    cats = np.array([[0, 2], [0, 2], [1, 2], [0, 2], [2, 2]])
    p = an.analogue_probabilities(cats)
    np.testing.assert_allclose(p[:, 0], [4 / 8, 2 / 8, 2 / 8])
    np.testing.assert_allclose(p[:, 1], [1 / 8, 1 / 8, 6 / 8])
    np.testing.assert_allclose(p.sum(0), 1.0)


def _check_inputs(seed=4, n_years=20, n_cells=6, n_pred=3):
    rng = np.random.default_rng(seed)
    years = np.arange(1990, 1990 + n_years)
    target = rng.gamma(4.0, 40.0, (n_years, n_cells))
    x = rng.normal(size=(n_years, n_pred))
    change = rng.normal(size=n_years)
    change[0] = np.nan
    fits = {int(y): _fold(rng.normal(size=(2, n_pred)), 1, n_pred) for y in years}
    return years, target, x, change, fits


def test_the_held_out_year_never_reaches_its_own_analogue_forecast():
    """No information of the held-out year: it is never its own analogue, and
    its own total changes only its observed category."""
    years, target, x, change, fits = _check_inputs()
    base = run_analogues.check(years, target, x, change, fits)
    i = 7
    changed = target.copy()
    changed[i] *= 5.0
    other = run_analogues.check(years, changed, x, change, fits)
    y = int(years[i])
    assert y not in base["chosen"][y]["analogues"]
    assert base["chosen"][y] == other["chosen"][y]
    row = base["years_checked"].tolist().index(y)
    np.testing.assert_array_equal(base["probs"][row], other["probs"][row])
    assert base["years_without_enso_direction"] == [
        1990
    ]  # not checked, not a candidate
    assert all(1990 not in v["analogues"] for v in base["chosen"].values())
    assert base["probs"].shape == (len(years) - 1, 3, target.shape[1])


def test_the_refitted_fold_uses_the_training_years_only(tmp_path):
    years, cells, mm, x, detrend, _ = sample()
    held = int(years[4])
    info = {"selected": None, "components_kept": 2}
    f = eof.fit(
        years[years != held],
        np.sqrt(mm[years != held]),
        x[years != held],
        detrend,
        cells,
        FAST,
    )
    info["selected"] = f.selected.tolist()
    a = run_analogues._fold(held, years, mm, x, detrend, cells, FAST, info)
    mm2, x2 = mm.copy(), x.copy()
    mm2[4] *= 3.0
    x2[4] += 5.0
    b = run_analogues._fold(held, years, mm2, x2, detrend, cells, FAST, info)
    np.testing.assert_array_equal(a.coef, b.coef)
    np.testing.assert_array_equal(a.x_mean, b.x_mean)
    assert a.k == 2
    info["selected"] = (~f.selected).tolist()  # not what the hindcast kept
    with pytest.raises(ValueError, match="other predictors"):
        run_analogues._fold(held, years, mm, x, detrend, cells, FAST, info)


def test_rpss_of_a_perfect_and_of_a_climatological_forecast():
    cat = np.array([[0, 2], [1, 1], [2, 0]])
    perfect = np.stack(
        [np.stack([cat == c for c in range(3)]).astype(float)[:, i] for i in range(3)]
    )
    per_cell, area = run_analogues.rpss(perfect, cat, np.ones(2))
    np.testing.assert_allclose(per_cell, 1.0)
    assert area == pytest.approx(1.0)
    _, clim = run_analogues.rpss(np.full((3, 3, 2), 1 / 3), cat, np.ones(2))
    assert clim == pytest.approx(0.0)


def test_agreement_codes():
    assert analogue_layers.agreement(["below", "below", "below"], "below") == {
        "among_analogues": "agree",
        "majority": "below",
        "with_forecast": "agree",
    }
    got = analogue_layers.agreement(["below", "above", "below"], "above")
    assert got == {
        "among_analogues": "differ",
        "majority": "below",
        "with_forecast": "differ",
    }
    got = analogue_layers.agreement(["below", "near", "above"], "near")
    assert got["majority"] is None and got["with_forecast"] == "differ"
    assert analogue_layers.agreement(["near"] * 3, None)["with_forecast"] == (
        "no_reliable_forecast"
    )


def test_no_predictor_values_means_no_analogues(monkeypatch, tmp_path):
    from seasonal import config

    monkeypatch.setattr(
        analogue_layers.indices,
        "output_paths",
        lambda: (tmp_path / "none.parquet", None),
    )
    got = analogue_layers.build(
        config.domain("ethiopia"),
        config.seasons()["belg"],
        "season",
        2027,
        1,
        *([None] * 9),
    )
    assert got == {"available": False, "why": "no_predictor_values"}
