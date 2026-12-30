"""Calibration of C3S rainfall against CHIRPS (phase 7)."""

import numpy as np
import pytest

from seasonal.models import calibration as cal
from seasonal.models import eof_baseline as eof


def _cells(n_lat: int = 6, n_lon: int = 7, step: float = 0.25) -> eof.Cells:
    lat, lon = np.meshgrid(
        5 + step * np.arange(n_lat), 35 + step * np.arange(n_lon), indexing="ij"
    )
    return eof.Cells(lat.ravel(), lon.ravel())


def _synthetic(slope=0.7, noise=1.0, n_years=24, n_members=15, seed=0):
    """CHIRPS square-root totals = mean + slope * signal + noise; each member = signal + spread."""
    rng = np.random.default_rng(seed)
    cells = _cells()
    years = np.arange(1993, 1993 + n_years)
    signal = rng.normal(0, 1.5, (n_years, 1)) + rng.normal(
        0, 0.3, (n_years, cells.size)
    )
    base = 12 + rng.uniform(-2, 2, cells.size)
    obs = base + slope * signal + rng.normal(0, noise, (n_years, cells.size))
    members = (
        base
        + 1.0
        + signal[:, None, :]
        + rng.normal(0, 0.8, (n_years, n_members, cells.size))
    )
    return years, cells, members.clip(0) ** 2, obs.clip(0) ** 2


def test_window_holds_the_cell_and_its_neighbours_inside_the_area():
    cells = _cells(3, 3)
    nb = cal.window_neighbours(cells, half_width=1, step=0.25)
    assert nb.shape == (9, 9)
    centre = 4  # middle of the 3 by 3 grid: every neighbour is inside
    assert sorted(nb[centre]) == list(range(9))
    corner = nb[0]
    assert (corner >= 0).sum() == 4 and 0 in corner


def test_regression_recovers_the_slope_and_the_spread():
    years, cells, members, obs = _synthetic(
        slope=0.7, noise=1.0, n_years=40, n_members=40
    )
    nb = cal.window_neighbours(cells, 2, 0.25)
    out = cal.calibrate_held_out(years, members, obs, years[0], nb, "regression")
    # the ensemble mean carries the signal plus a little member noise: slope just under 0.7
    assert 0.55 < np.median(out.slope) < 0.8
    assert 0.9 < np.median(out.width) < 1.3
    np.testing.assert_allclose(out.probabilities.sum(0), 1.0)


@pytest.mark.parametrize("method", cal.METHODS)
def test_the_held_out_years_rainfall_never_reaches_the_fit(method):
    years, cells, members, obs = _synthetic()
    nb = cal.window_neighbours(cells, 2, 0.25)
    held = years[7]
    before = cal.calibrate_held_out(years, members, obs, held, nb, method)
    changed = obs.copy()
    changed[7] = changed[7] * 5.0 + 100.0
    after = cal.calibrate_held_out(years, members, changed, held, nb, method)
    np.testing.assert_array_equal(before.probabilities, after.probabilities)
    np.testing.assert_array_equal(before.bounds_mm, after.bounds_mm)
    # but its own ensemble is what it is forecast from
    moved = members.copy()
    moved[7] = moved[7] * 3.0
    assert not np.allclose(
        cal.calibrate_held_out(years, moved, obs, held, nb, method).probabilities,
        before.probabilities,
    )


def test_no_skill_returns_towards_climatology():
    years, cells, members, obs = _synthetic(slope=0.0, noise=1.5)
    nb = cal.window_neighbours(cells, 2, 0.25)
    probs = np.stack(
        [
            cal.calibrate_held_out(years, members, obs, y, nb).probabilities
            for y in years
        ]
    )
    assert np.abs(probs.mean((0, 2)) - 1 / 3).max() < 0.06
    assert probs.max() < 0.75  # never confident without skill


def test_elr_probabilities_are_ordered_and_agree_with_the_regression():
    years, cells, members, obs = _synthetic(n_years=30)
    nb = cal.window_neighbours(cells, 2, 0.25)
    for y in years[:5]:
        r = cal.calibrate_held_out(
            years, members, obs, y, nb, "regression"
        ).probabilities
        e = cal.calibrate_held_out(years, members, obs, y, nb, "elr").probabilities
        assert (e >= -1e-12).all() and np.allclose(e.sum(0), 1.0)
        assert np.abs(r - e).mean() < 0.08


@pytest.mark.parametrize("method", cal.METHODS)
def test_an_observed_part_above_the_upper_boundary_settles_the_category(method):
    years, cells, members, obs = _synthetic()
    nb = cal.window_neighbours(cells, 2, 0.25)
    known = np.full_like(obs, 50.0)
    known[3] = 10_000.0  # the held-out year already has more than any season
    out = cal.calibrate_held_out(years, members, obs, years[3], nb, method, known)
    np.testing.assert_allclose(out.probabilities[2], 1.0)
    assert (out.median_mm > 10_000.0).all()


def test_raw_probabilities_count_the_members():
    years = np.arange(4)
    members = np.zeros((4, 3, 1))
    members[:3, :, 0] = [[1, 2, 3], [4, 5, 6], [7, 8, 9]]
    members[3, :, 0] = [0, 5, 100]
    p = cal.raw_probabilities(years, members, 3)
    np.testing.assert_allclose(p[:, 0], [1 / 3, 1 / 3, 1 / 3])


# The runner's pieces on the sample (no C3S file is read)


def _sample_march():
    from tests.test_issues import march_issue

    years, cells, mm, _, _, known, _, _ = march_issue()
    rng = np.random.default_rng(5)
    members = (
        np.sqrt(mm)[:, None, :] + rng.normal(0, 1.0, (len(years), 9, cells.size))
    ).clip(0) ** 2
    return years, cells, mm, known, members


def test_forecast_members_sum_the_leads_of_the_months_forecast():
    import xarray as xr

    from seasonal.validation import run_c3s

    years, cells, _, _, _ = _sample_march()
    lat, lon = np.unique(cells.lat), np.unique(cells.lon)
    leads = np.array([1, 2, 3])  # a March start: March, April, May
    rain = np.ones((len(years), 2, 3, lat.size, lon.size))
    rain[:, :, 2] = 10.0  # May
    store = xr.Dataset(
        {"rainfall": (("year", "member", "lead", "lat", "lon"), rain)},
        coords={
            "year": years,
            "member": [0, 1],
            "lead": leads,
            "lat": lat,
            "lon": lon,
            "valid_month": ("lead", [3, 4, 5]),
        },
    )
    got = run_c3s.forecast_members(store, (4, 5), cells, years)
    np.testing.assert_allclose(got, 11.0)
    with pytest.raises(ValueError, match="lacks leads"):
        run_c3s.forecast_members(store, (5, 6), cells, years)


@pytest.mark.parametrize("method", ("raw", "regression", "elr"))
def test_runner_hindcast_scores_with_and_without_an_observed_part(method):
    import xarray as xr

    from seasonal.validation import hindcast, run_c3s, run_skill

    years, cells, mm, known, members = _sample_march()
    step = float(np.diff(np.unique(cells.lat)).min())  # the sample's grid step
    nb = cal.window_neighbours(cells, 2, step)
    k = None if method == "raw" else known
    results = run_c3s.held_out_results(method, years, members, mm, nb, k)
    ds = hindcast.to_dataset(results, cells, mm if k is None else k + mm, k)
    out = run_skill.evaluate(
        ds, cells, {"country": np.ones(cells.size, bool)}, {"p": years}
    )
    grid, summary = out["p"]
    area = summary["areas"]["country"]
    assert np.isfinite(area["rpss"]) and np.isfinite(area["acc_mean"])
    if k is None:
        assert "rpss_added" not in grid
    else:
        assert "rpss_added" in grid and np.isfinite(area["rpss_added"])
        assert (
            area["rpss"] > area["rpss_added"]
        )  # the measured February is no longer credited
    assert isinstance(grid, xr.Dataset)


def test_parallel_folds_match_the_serial_ones():
    from seasonal.validation import run_c3s

    years, cells, members, obs = _synthetic(n_years=10, n_members=5)
    nb = cal.window_neighbours(cells, 1, 0.25)
    serial = run_c3s.held_out_results("elr", years, members, obs, nb, None, workers=1)
    parallel = run_c3s.held_out_results("elr", years, members, obs, nb, None, workers=2)
    for y in years:
        np.testing.assert_array_equal(
            serial[int(y)]["probabilities"], parallel[int(y)]["probabilities"]
        )
