"""The published multi-system forecast of one issue (proposed by Claude and
implemented at the user's request of 2027-01-01; awaiting review)."""

import json
from types import SimpleNamespace

import numpy as np
import pytest
import xarray as xr

from seasonal import config
from seasonal.data.c3s import store_path
from seasonal.models import calibration as cal
from seasonal.models import combine, multi_issue
from seasonal.models import eof_baseline as eof
from seasonal.models.run_heldout import IssueTotals, area_cells
from seasonal.outputs import publish
from seasonal.validation.run_skill import output_dir

SEASON = config.Season(
    key="test",
    name="Test",
    months=(2, 3, 4, 5),
    sub_seasons={"FM": (2, 3), "AM": (4, 5)},
    start_months=(1, 2, 3, 4, 5),
    record_start_year=1993,
    hindcast_period=(1993, 2002),
    tercile_reference_period=(1994, 2001),
    c3s_variables=("rainfall",),
)
DOMAIN = SimpleNamespace(key="dom", resolution=1.0)
LAT, LON = np.array([5.0, 6.0, 7.0]), np.array([35.0, 36.0, 37.0, 38.0])
YEARS = np.arange(1993, 2006)  # hindcast 1993 to 2002, then real-time years
ISSUE_YEAR = 2005


def _cells():
    area = xr.DataArray(
        np.ones((LAT.size, LON.size), bool),
        dims=("lat", "lon"),
        coords={"lat": LAT, "lon": LON},
    )
    return area_cells(area)


def _synthetic(slope=0.8, n_years=24, n_members=10, seed=0):
    rng = np.random.default_rng(seed)
    n_cells = 12
    signal = rng.normal(0, 1.5, (n_years, 1)) + rng.normal(0, 0.3, (n_years, n_cells))
    obs = 12 + slope * signal + rng.normal(0, 1.0, (n_years, n_cells))
    members = (
        13 + signal[:, None, :] + rng.normal(0, 0.8, (n_years, n_members, n_cells))
    )
    return members.clip(0) ** 2, obs.clip(0) ** 2


def test_draws_are_subsets_of_the_hindcast_size_without_repeats():
    rng = np.random.default_rng(1)
    index = cal.member_draws(51, 25, 100, rng)
    assert index.shape == (100, 25)
    assert all(len(set(row)) == 25 for row in index)
    assert index.max() < 51
    # no more members than the hindcast: one draw of every member
    np.testing.assert_array_equal(cal.member_draws(10, 25, 100, rng), [np.arange(10)])


def test_an_ensemble_of_the_hindcast_size_is_calibrated_as_a_held_out_year():
    members, obs = _synthetic()
    years = np.arange(1993, 2017)
    cells = eof.Cells(np.repeat(np.arange(3.0), 4) + 5, np.tile(np.arange(4.0), 3) + 35)
    nb = cal.window_neighbours(cells, 1, 1.0)
    held = cal.calibrate_held_out(years, members, obs, 2016, nb)
    rt = cal.calibrate_realtime(
        members[:-1],
        obs[:-1],
        members[-1],
        nb,
        held.bounds_mm,
        draws=100,
        rng=np.random.default_rng(0),
    )
    assert (rt.n_draws, rt.n_members_per_draw) == (1, 10)
    np.testing.assert_allclose(rt.probabilities, held.probabilities)
    np.testing.assert_allclose(rt.centre, held.centre)
    np.testing.assert_allclose(rt.median_mm, held.median_mm)


def test_a_larger_ensemble_is_drawn_at_the_hindcast_size_and_averaged():
    members, obs = _synthetic(n_members=10)
    big, _ = _synthetic(n_members=40, seed=1)
    cells = eof.Cells(np.repeat(np.arange(3.0), 4) + 5, np.tile(np.arange(4.0), 3) + 35)
    nb = cal.window_neighbours(cells, 1, 1.0)
    bounds = eof.tercile_bounds_mm(obs)
    padded = np.full((60, 12), np.nan)  # absent members are NaN, as in the stores
    padded[:40] = big[0]
    a = cal.calibrate_realtime(
        members, obs, padded, nb, bounds, 50, np.random.default_rng(3)
    )
    b = cal.calibrate_realtime(
        members, obs, padded, nb, bounds, 50, np.random.default_rng(3)
    )
    assert (a.n_realtime_members, a.n_draws, a.n_members_per_draw) == (40, 50, 10)
    np.testing.assert_array_equal(a.probabilities, b.probabilities)  # fixed by the seed
    np.testing.assert_allclose(a.probabilities.sum(0), 1.0)
    # an ensemble no larger than the hindcast one is used whole
    one = cal.calibrate_realtime(
        members, obs, padded[:10], nb, bounds, 50, np.random.default_rng(3)
    )
    assert one.n_draws == 1
    partial = padded.copy()
    partial[45, 0] = 1.0  # a member present at one cell only
    with pytest.raises(ValueError, match="missing at some cells"):
        cal.calibrate_realtime(
            members, obs, partial, nb, bounds, 50, np.random.default_rng(3)
        )


def test_the_multi_system_mean_keeps_the_systems_above_the_threshold():
    probs = {
        "a": np.array([[0.2], [0.3], [0.5]]),
        "b": np.array([[0.4], [0.3], [0.3]]),
        "c": np.array([[0.6], [0.2], [0.2]]),
    }
    centres = {"a": np.array([3.0]), "b": np.array([5.0]), "c": np.array([9.0])}
    scores = {"a": 0.1, "b": 0.02, "c": -0.01}
    p, centre, kept = combine.realtime_multi_system(probs, centres, scores, 0.0)
    assert kept == ["a", "b"]
    np.testing.assert_allclose(p[:, 0], [0.3, 0.3, 0.4])
    np.testing.assert_allclose(centre, [4.0])
    with pytest.raises(ValueError, match="no system"):
        combine.realtime_multi_system(probs, centres, {k: -1.0 for k in probs}, 0.0)


# --- the forecast of one issue, from stores and hindcast scores on disk ---


def _store(tmp_path, key, n_hind, n_real, seed, lags_hind=None, lags_real=None):
    """A system's store; lags are each member's start, days before the nominal
    start: 0 for every member by default (a burst ensemble)."""
    rng = np.random.default_rng(seed)
    n_members = max(n_hind, n_real)
    values = np.full((YEARS.size, n_members, 2, LAT.size, LON.size), np.nan)
    lags = np.full((YEARS.size, n_members), np.nan)
    signal = rng.normal(0, 1, (YEARS.size, 1, 1, 1, 1))
    for i, y in enumerate(YEARS):
        n = n_hind if y <= 2002 else n_real
        given = lags_hind if y <= 2002 else lags_real
        lags[i, :n] = np.zeros(n) if given is None else given
        values[i, :n] = (
            40 + 10 * signal[i] + rng.normal(0, 5, (n, 2, LAT.size, LON.size))
        ).clip(0)
    ds = xr.Dataset(
        {
            "rainfall": (("year", "member", "lead", "lat", "lon"), values),
            "start_lag_days": (("year", "member"), lags),
        },
        coords={
            "year": YEARS,
            "member": np.arange(n_members),
            "lead": [2, 3],
            "lat": LAT,
            "lon": LON,
            "valid_month": ("lead", [2, 3]),
        },
        attrs={"originating_centre": key, "system": "1", "catalogue": "test"},
    )
    path = store_path(key, "rainfall", 1, DOMAIN, tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ds.to_zarr(path, mode="w", consolidated=False)
    return signal[:, 0, 0, 0, 0]


def _skill(key, rpss, system="1"):
    folder = output_dir(f"c3s_{key}_regression", "dom", "test", "season", 1)
    folder.mkdir(parents=True, exist_ok=True)
    info = {
        "c3s": {"system": system},
        "forecast_months": [2, 3],
        "observed_months": [],
        "created_utc": "2027-01-01T00:00:00+00:00",
        "code_commit": "test",
        "periods": {"hindcast_period": {"areas": {"country": {"rpss": rpss}}}},
    }
    (folder / "skill.json").write_text(json.dumps(info))


def _parts(signal, seed=5):
    rng = np.random.default_rng(seed)
    obs = (60 + 12 * signal[:, None, None] + rng.normal(0, 6, (YEARS.size, 3, 4))).clip(
        1
    )
    da = xr.DataArray(
        obs, dims=("year", "lat", "lon"), coords={"year": YEARS, "lat": LAT, "lon": LON}
    )
    return IssueTotals(da, da, None, (), (2, 3))


@pytest.fixture
def on_disk(tmp_path, monkeypatch):
    monkeypatch.setenv(config.DATA_DIR_VAR, str(tmp_path))
    settings = config.C3sSettings(
        dataset="test",
        rainfall_margin=0.0,
        sst_area={"south": 0, "north": 1, "west": 0, "east": 1},
        sst_systems=(),
        systems={
            "a": config.C3sSystem("a", "a", {1: "1"}),
            "b": config.C3sSystem("b", "b", {1: "1"}),
            "c": config.C3sSystem("c", "c", {2: "1"}),
        },
        pool_half_width=1,
        realtime_draws=20,
        realtime_seed=7,
    )
    monkeypatch.setattr(config, "c3s_settings", lambda: settings)
    signal = _store(tmp_path, "a", n_hind=5, n_real=12, seed=1)
    _store(tmp_path, "b", n_hind=4, n_real=4, seed=2)
    _skill("a", 0.1)
    _skill("b", -0.05)
    return signal


def _issue(parts):
    cells = _cells()
    ref = parts.target.sel(year=slice(1994, 2001))
    ref_mm = cells.take(ref)
    bounds = eof.tercile_bounds_mm(ref_mm)
    return multi_issue.forecast_issue(
        DOMAIN,
        SEASON,
        "season",
        ISSUE_YEAR,
        1,
        parts,
        cells,
        bounds,
        np.median(ref_mm, 0),
        None,
    )


def test_the_issue_uses_the_kept_systems_and_records_every_one(on_disk):
    issue = _issue(_parts(on_disk))
    assert issue.kept == ["a"]
    np.testing.assert_allclose(issue.probabilities, issue.systems["a"].probabilities)
    assert issue.hindcast_years == (1993, 2002)
    a, b, c = (issue.records[k] for k in "abc")
    assert (a["members_hindcast"], a["members_realtime"]) == (5, 12)
    assert (a["draws"], a["members_per_draw"]) == (20, 5)
    assert a["kept"] and not b["kept"] and b["used"]
    assert c == {"used": False, "why": "no system for this start month"}
    assert a["system"] == "1" and a["hindcast_years"] == [1993, 2002]
    assert a["screening"]["score"] == "rpss" and a["screening"]["value"] == 0.1
    ds = multi_issue.archive_dataset(issue, _cells())
    assert list(ds["system"].values) == ["a", "b"]
    assert list(ds["kept"].values) == [True, False]


def test_real_time_members_outside_the_hindcast_start_lags_are_left_out(
    tmp_path, on_disk
):
    # a lagged ensemble: hindcast members started 2 to 8 days before the
    # nominal start, real-time members on each of the 12 days before it
    _store(
        tmp_path,
        "a",
        n_hind=5,
        n_real=12,
        seed=1,
        lags_hind=[2, 4, 4, 6, 8],
        lags_real=np.arange(12),
    )
    issue = _issue(_parts(on_disk))
    a = issue.records["a"]
    assert a["start_lags_days"] == [2.0, 8.0]
    assert (a["members_realtime_all"], a["members_realtime"]) == (12, 7)
    assert a["members_per_draw"] == 5
    b = issue.records["b"]  # a burst ensemble keeps every member
    assert (b["members_realtime_all"], b["members_realtime"]) == (4, 4)
    assert b["start_lags_days"] == [0.0, 0.0]


def test_a_store_without_member_start_dates_is_refused(tmp_path, on_disk):
    path = store_path("a", "rainfall", 1, DOMAIN, tmp_path)
    ds = xr.open_zarr(path, consolidated=False).load().drop_vars("start_lag_days")
    import shutil

    shutil.rmtree(path)
    ds.to_zarr(path, consolidated=False)
    with pytest.raises(ValueError, match="no member start dates"):
        _issue(_parts(on_disk))


def test_no_rainfall_of_the_issue_year_or_outside_the_hindcast_reaches_the_fit(on_disk):
    parts = _parts(on_disk)
    issue = _issue(parts)
    changed = parts.forecast.copy()
    changed.loc[{"year": [2003, 2004, ISSUE_YEAR]}] = 1e4  # after the hindcast period
    again = _issue(IssueTotals(parts.target, changed, None, (), (2, 3)))
    np.testing.assert_array_equal(issue.probabilities, again.probabilities)
    np.testing.assert_array_equal(issue.centre, again.centre)
    inside = parts.forecast.copy()
    inside.loc[{"year": 1995}] = 1e4  # a hindcast year does reach it
    moved = _issue(IssueTotals(parts.target, inside, None, (), (2, 3)))
    assert not np.allclose(issue.centre, moved.centre)


def test_a_hindcast_of_another_system_version_is_refused(on_disk):
    _skill("b", 0.2, system="2")
    with pytest.raises(ValueError, match="system 2"):
        _issue(_parts(on_disk))


def test_a_hindcast_year_is_not_forecast_as_real_time(on_disk):
    parts = _parts(on_disk)
    cells = _cells()
    with pytest.raises(ValueError, match="hindcast year"):
        multi_issue.forecast_issue(
            DOMAIN, SEASON, "season", 2002, 1, parts, cells, None, None, None
        )


def test_the_mask_of_the_multi_system_forecast_is_its_own_hindcast_skill(
    tmp_path, monkeypatch
):
    monkeypatch.setenv(config.DATA_DIR_VAR, str(tmp_path))
    maps = config.map_settings()
    assert publish.skill_period(publish.MULTI_MODEL, maps) == "hindcast_period"
    assert publish.skill_period(publish.EOF_MODEL, maps) == maps.skill_period
    with pytest.raises(FileNotFoundError, match="run_combined"):
        publish.load_skill("dom", "test", "season", 1, maps, publish.MULTI_MODEL)
    folder = output_dir(publish.MULTI_MODEL, "dom", "test", "season", 1)
    folder.mkdir(parents=True)
    grid = xr.Dataset(
        {"rpss": (("lat", "lon"), np.full((2, 2), 0.2))},
        coords={"lat": [1.0, 2.0], "lon": [1.0, 2.0]},
    )
    grid.to_zarr(folder / "skill_hindcast_period.zarr", consolidated=False)
    info = {
        "model": "eof_baseline",
        "created_utc": "2027-01-01T00:00:00+00:00",
        "code_commit": "test",
        "periods": {"hindcast_period": {"years": [1993, 2016]}},
    }
    (folder / "skill.json").write_text(json.dumps(info))
    with pytest.raises(ValueError, match="not c3s_multi_regression"):
        publish.load_skill("dom", "test", "season", 1, maps, publish.MULTI_MODEL)
    info["model"] = publish.MULTI_MODEL
    (folder / "skill.json").write_text(json.dumps(info))
    score, source = publish.load_skill(
        "dom", "test", "season", 1, maps, publish.MULTI_MODEL
    )
    assert source["period"] == "hindcast_period" and source["years"] == [1993, 2016]
    np.testing.assert_allclose(score.values, 0.2)


def test_the_published_model_is_read_from_configuration(tmp_path):
    assert config.published_model() == "c3s_multi_regression"
    (tmp_path / "models.yaml").write_text("published:\n  model: hybrid_cca\n")
    with pytest.raises(config.ConfigError, match="published.model"):
        config.published_model(tmp_path)
