"""CCA benchmark: projection, mode choice, coupled-pattern recovery and leakage."""

import numpy as np
import pytest
import xarray as xr

from seasonal.config import CcaSettings
from seasonal.data.sample import ERSST_SAMPLE_PATH
from seasonal.models import cca
from seasonal.models import eof_baseline as eof

FAST = CcaSettings(
    sst_box={"south": -10, "north": 10, "west": 40, "east": 60},
    sst_modes=(2, 3),
    rain_modes=(2, 3),
    cca_modes=(1, 2),
)


def synthetic(n_years=12, seed=1):
    """Rainfall follows one SST pattern, the SST field also has a trend and noise."""
    rng = np.random.default_rng(seed)
    years = np.arange(1990, 1990 + n_years)
    cells = eof.Cells(
        lat=np.repeat(np.arange(4.0, 9.0), 6), lon=np.tile(np.arange(35.0, 41.0), 5)
    )
    sst_cells = eof.Cells(
        lat=np.repeat(np.arange(-8.0, 9.0, 2.0), 8),
        lon=np.tile(np.arange(40.0, 56.0, 2.0), 9),
    )
    driver = rng.standard_normal(n_years)
    sst_pattern = np.where(sst_cells.lon < 48, 1.0, -0.6)
    sst = (
        25.0
        + 0.03 * (years - years[0])[:, None]
        + np.outer(driver, sst_pattern)
        + 0.3 * rng.standard_normal((n_years, sst_cells.size))
    )
    rain_pattern = np.where(cells.lat < 6, 1.0, 0.3)
    sqrt_mm = 12.0 + 2.0 * np.outer(driver, rain_pattern)
    sqrt_mm += 0.3 * rng.standard_normal((n_years, cells.size))
    return years, cells, sst_cells, sqrt_mm**2, sst, driver


def test_combinations_put_the_fewest_modes_first():
    combos = cca.combinations(FAST)
    assert combos[0] == (2, 2, 1)
    assert all(nc <= min(nx, ny) for nx, ny, nc in combos)
    totals = [sum(c) for c in combos]
    assert totals == sorted(totals)
    assert len(combos) == len(set(combos)) == 2 * 2 * 2


def test_projection_of_the_training_years_gives_their_scores():
    years, cells, sst_cells, mm, sst, _ = synthetic()
    f = cca.fit_fields(years, np.sqrt(mm), sst, cells, sst_cells, FAST)
    np.testing.assert_allclose(cca.project_sst(f, sst, years), f.sst_scores, atol=1e-8)
    # canonical correlations come in decreasing order and cannot exceed one
    _, s, _ = cca.canonical(f, 3, 3)
    assert np.all(np.diff(s) <= 0) and s[0] <= 1.0 + 1e-9


def test_coupled_pattern_is_recovered_out_of_sample():
    years, cells, sst_cells, mm, sst, driver = synthetic(n_years=16)
    r = cca.forecast_held_out(years, mm, sst, cells, sst_cells, years[-1], FAST)
    signal = 2.0 * driver[-1] * np.where(cells.lat < 6, 1.0, 0.3)  # noise-free anomaly
    anomaly = r.centre - r.fit.y_mean
    assert np.corrcoef(anomaly, signal)[0, 1] > 0.95
    assert np.sign(anomaly[cells.lat < 6].mean()) == np.sign(driver[-1])
    assert r.canonical_correlations[0] > 0.9
    assert r.choice[2] == 1  # one coupled mode: the fewest modes win
    np.testing.assert_allclose(r.probabilities.sum(axis=0), 1.0)
    assert r.fit.years.tolist() == years[:-1].tolist()


def test_held_out_rainfall_never_reaches_the_fit():
    years, cells, sst_cells, mm, sst, _ = synthetic()
    held = years[4]
    base = cca.hindcast_year(held, years, mm, sst, cells, sst_cells, FAST)
    changed = mm.copy()
    changed[4] = changed[4] * 5.0 + 100.0
    other = cca.hindcast_year(held, years, changed, sst, cells, sst_cells, FAST)
    for k in ("centre", "width", "bounds_mm", "probabilities"):
        np.testing.assert_array_equal(base[k], other[k])
    assert base["info"] == other["info"]
    # the held-out year's own SST is the predictor and does change the forecast
    sst2 = sst.copy()
    sst2[4] += 1.0
    moved = cca.hindcast_year(held, years, mm, sst2, cells, sst_cells, FAST)
    assert not np.allclose(moved["centre"], base["centre"])


def _known(mm, seed=7):
    """An observed part, months already past, of about a third of the rainfall."""
    rng = np.random.default_rng(seed)
    return mm * rng.uniform(0.2, 0.5, mm.shape)


def test_an_observed_part_is_added_to_the_forecast_of_the_months_remaining():
    years, cells, sst_cells, mm, sst, _ = synthetic(n_years=16)
    known = _known(mm)
    held = years[-1]
    plain = cca.forecast_held_out(years, mm, sst, cells, sst_cells, held, FAST)
    r = cca.forecast_held_out(years, mm, sst, cells, sst_cells, held, FAST, known)
    # the fit is that of the months remaining, unchanged by the observed part
    np.testing.assert_array_equal(r.centre, plain.centre)
    np.testing.assert_array_equal(r.width, plain.width)
    assert r.choice == plain.choice
    # the target is observed + remaining, judged against its own terciles
    np.testing.assert_allclose(r.bounds_mm, eof.tercile_bounds_mm(known[:-1] + mm[:-1]))
    np.testing.assert_allclose(
        r.median_mm, known[-1] + np.clip(plain.centre, 0, None) ** 2
    )
    np.testing.assert_allclose(
        r.probabilities,
        eof.combined_probabilities(r.centre, r.width, known[-1], r.bounds_mm),
    )
    np.testing.assert_allclose(r.probabilities.sum(axis=0), 1.0)
    h = cca.hindcast_year(held, years, mm, sst, cells, sst_cells, FAST, known)
    np.testing.assert_allclose(h["centre"], np.sqrt(r.median_mm))


def test_the_months_remaining_of_the_held_out_year_never_reach_the_fit():
    years, cells, sst_cells, mm, sst, _ = synthetic()
    known = _known(mm)
    held = years[4]
    base = cca.hindcast_year(held, years, mm, sst, cells, sst_cells, FAST, known)
    changed = mm.copy()
    changed[4] = changed[4] * 5.0 + 100.0
    other = cca.hindcast_year(held, years, changed, sst, cells, sst_cells, FAST, known)
    for k in ("centre", "width", "bounds_mm", "probabilities"):
        np.testing.assert_array_equal(base[k], other[k])
    # its observed part is known at the issue and does change the forecast
    known2 = known.copy()
    known2[4] += 50.0
    moved = cca.hindcast_year(held, years, mm, sst, cells, sst_cells, FAST, known2)
    assert not np.allclose(moved["probabilities"], base["probabilities"])


def test_sst_field_on_the_sample():
    sst = xr.open_zarr(ERSST_SAMPLE_PATH, consolidated=False)["sst"]
    box = {"south": -30, "north": 30, "west": 30, "east": -80}
    months = [np.datetime64(f"{y}-12-01") for y in range(1992, 2004)]
    values, cells = cca.sst_field(sst, box, months)
    assert values.shape == (12, cells.size)
    assert np.isfinite(values).all()
    assert cells.lon.min() < -80 + 2 and cells.lon.max() > 170  # across the date line
    assert not ((cells.lon > -80) & (cells.lon < 30)).any()
    with pytest.raises(KeyError):
        cca.sst_field(sst, box, [np.datetime64("2010-12-01")])
