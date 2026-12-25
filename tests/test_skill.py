"""Skill scores of a hindcast, checked against values worked out by hand."""

import numpy as np
import xarray as xr
import xskillscore as xs

from seasonal.validation import skill
from seasonal.validation.run_skill import one_sided_p

RNG = np.random.default_rng(3)


def _cases(n_year=20, lat=(5.0, 14.0)):
    """Two cells at different latitudes, random forecasts and observations."""
    cells = xr.Dataset(coords={"lat": ("cell", np.array(lat))})
    obs = xr.DataArray(RNG.gamma(4.0, 3.0, (n_year, len(lat))), dims=("year", "cell"))
    centre = obs + xr.DataArray(RNG.normal(0, 2, obs.shape), dims=obs.dims)
    p = RNG.dirichlet([2, 2, 2], obs.shape)
    probs = xr.DataArray(p, dims=("year", "cell", "category"))
    cat = xr.DataArray(RNG.integers(0, 3, obs.shape), dims=obs.dims)
    clim = skill.loo_climatology(obs)
    return cells, obs, centre, clim, probs, cat


def test_rps_by_hand():
    probs = xr.DataArray([[0.2, 0.3, 0.5]], dims=("year", "category"))
    cat = xr.DataArray([0], dims="year")
    # cumulative forecast 0.2, 0.5, 1.0 against observed 1, 1, 1
    np.testing.assert_allclose(skill.rps(probs, cat).values, [0.8**2 + 0.5**2])
    cat = xr.DataArray([1], dims="year")
    np.testing.assert_allclose(skill.rps(probs, cat).values, [0.2**2 + 0.5**2])


def test_climatology_scores_zero_and_perfect_scores_one():
    cells, obs, _, clim, probs, cat = _cases()
    clim_probs = skill.climatology_probs(probs)
    perfect = skill.one_hot(cat)
    s = skill.cell_scores(clim, obs, clim, clim_probs, cat)
    np.testing.assert_allclose(s["rpss"].values, 0.0, atol=1e-12)
    np.testing.assert_allclose(s["rmsess"].values, 0.0, atol=1e-12)
    s = skill.cell_scores(obs, obs, clim, perfect, cat)
    np.testing.assert_allclose(s["rpss"].values, 1.0)
    np.testing.assert_allclose(s["rmsess"].values, 1.0)
    np.testing.assert_allclose(s["roc_below"].values, 1.0)
    np.testing.assert_allclose(s["roc_above"].values, 1.0)
    member = xr.DataArray([True, True], dims="cell")
    a = skill.area_scores(obs, obs, clim, perfect, cat, cells, member)
    assert a["rpss"] == 1.0 and a["rmsess"] == 1.0
    assert a["roc_below"] == 1.0 and a["roc_above"] == 1.0


def test_cell_scores_match_numpy():
    _, obs, centre, clim, probs, cat = _cases()
    s = skill.cell_scores(centre, obs, clim, probs, cat)
    for c in range(2):
        o, f, k = obs.values[:, c], centre.values[:, c], clim.values[:, c]
        np.testing.assert_allclose(s["acc"].values[c], np.corrcoef(f, o)[0, 1])
        expect = 1 - ((f - o) ** 2).sum() / ((k - o) ** 2).sum()
        np.testing.assert_allclose(s["rmsess"].values[c], expect)
        cum_f = np.cumsum(probs.values[:, c], axis=1)
        cum_o = np.cumsum(np.eye(3)[cat.values[:, c]], axis=1)
        cum_c = np.cumsum(np.full((len(o), 3), 1 / 3), axis=1)
        expect = 1 - ((cum_f - cum_o) ** 2).sum() / ((cum_c - cum_o) ** 2).sum()
        np.testing.assert_allclose(s["rpss"].values[c], expect)


def test_area_scores_sum_weighted_errors_before_the_ratio():
    cells, obs, centre, clim, probs, cat = _cases()
    w = np.cos(np.deg2rad(cells["lat"].values))
    member = xr.DataArray([True, True], dims="cell")
    a = skill.area_scores(centre, obs, clim, probs, cat, cells, member)
    err_f = ((centre - obs) ** 2).values.sum(axis=0)
    err_c = ((clim - obs) ** 2).values.sum(axis=0)
    np.testing.assert_allclose(a["rmsess"], 1 - (w * err_f).sum() / (w * err_c).sum())
    rps_f = skill.rps(probs, cat).values.sum(axis=0)
    rps_c = skill.rps(skill.climatology_probs(probs), cat).values.sum(axis=0)
    np.testing.assert_allclose(a["rpss"], 1 - (w * rps_f).sum() / (w * rps_c).sum())
    acc = [np.corrcoef(centre.values[:, c], obs.values[:, c])[0, 1] for c in range(2)]
    np.testing.assert_allclose(a["acc_mean"], (w * acc).sum() / w.sum())
    # one cell only
    one = skill.area_scores(
        centre, obs, clim, probs, cat, cells, xr.DataArray([False, True], dims="cell")
    )
    s = skill.cell_scores(centre, obs, clim, probs, cat)
    assert one["cells"] == 1
    np.testing.assert_allclose(one["rpss"], s["rpss"].values[1])
    np.testing.assert_allclose(one["acc_mean"], s["acc"].values[1])


def test_reliability_bins_count_and_frequency():
    p_below = np.array([0.05, 0.05, 0.15, 0.55, 0.55, 0.55, 0.95, 1.0])
    probs = np.stack([p_below, np.zeros(8), 1 - p_below], axis=-1)[:, None, :]
    probs = xr.DataArray(probs, dims=("year", "cell", "category"))
    cat = xr.DataArray(
        np.array([0, 2, 2, 0, 0, 2, 0, 0])[:, None], dims=("year", "cell")
    )
    r = skill.reliability(probs, cat, xr.DataArray([True], dims="cell"))["below"]
    assert len(r) == 10 and sum(b["count"] for b in r) == 8
    assert r[0]["count"] == 2 and r[0]["observed_frequency"] == 0.5
    assert r[1]["count"] == 1 and r[1]["observed_frequency"] == 0.0
    assert r[5]["count"] == 3
    np.testing.assert_allclose(r[5]["observed_frequency"], 2 / 3)
    assert (
        r[9]["count"] == 2 and r[9]["observed_frequency"] == 1.0
    )  # 1.0 in the top bin
    assert r[3]["count"] == 0 and r[3]["mean_probability"] is None


def test_loo_climatology_is_the_mean_of_the_other_years():
    obs = xr.DataArray(RNG.normal(size=(6, 3)), dims=("year", "cell"))
    clim = skill.loo_climatology(obs)
    for y in range(6):
        others = np.delete(obs.values, y, axis=0).mean(axis=0)
        np.testing.assert_allclose(clim.values[y], others)


def test_one_sided_p_value():
    acc = xr.DataArray([0.5, -0.5])
    p = one_sided_p(acc, xr.DataArray([0.04, 0.04]))
    np.testing.assert_allclose(p.values, [0.02, 0.98])


def test_roc_area_equals_xskillscore_continuous_roc():
    hit = xr.DataArray(
        (RNG.random((30, 3)) < 0.35).astype(float), dims=("year", "cell")
    )
    prob = xr.DataArray(
        np.round(RNG.random((30, 3)) * 0.4 + 0.3 * hit.values, 2), dims=hit.dims
    )  # rounded, so that some values tie
    expect = xs.roc(hit, prob, bin_edges="continuous", dim="year")
    np.testing.assert_allclose(skill.roc_area(hit, prob, "year").values, expect.values)
    pooled = xs.roc(hit, prob, bin_edges="continuous", dim=["year", "cell"])
    np.testing.assert_allclose(skill.roc_area_1d(hit.values, prob.values), pooled)
    # by hand: events at 0.9 and 0.4, non-events at 0.4 and 0.1
    assert (
        skill.roc_area_1d([1, 1, 0, 0], [0.9, 0.4, 0.4, 0.1]) == (1 + 1 + 0.5 + 1) / 4
    )
    assert np.isnan(skill.roc_area_1d([0, 0], [0.2, 0.3]))
