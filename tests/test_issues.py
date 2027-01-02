"""Issues with an observed part, complete targets and the monthly run (phase 6)."""

import datetime as dt
import json
import math
from functools import cache

import numpy as np
import polars as pl
import pytest
import xarray as xr

from seasonal import config
from seasonal.data import mask
from seasonal.data.sample import INDEX_SAMPLE_PATH, MASK_SAMPLE_PATH, SAMPLE_PATH
from seasonal.data.targets import issue_parts, season_totals
from seasonal.models import eof_baseline as eof
from seasonal.models import run_heldout as run
from seasonal.outputs import publish
from seasonal.pipeline import run_monthly

SEASON = config.Season(
    key="test",
    name="Test",
    months=(2, 3, 4, 5),
    sub_seasons={"FM": (2, 3), "AM": (4, 5)},
    start_months=(1, 2, 3, 4, 5),
    record_start_year=1993,
    hindcast_period=(1993, 2004),
    tercile_reference_period=(1994, 2002),
    c3s_variables=("rainfall",),
)
FAST = config.EofSettings(
    min_components=2, max_components=3, n_alphas=10, alpha_ratio=0.01, max_iter=100000
)
NAMES = list(config.predictor_settings()["predictors"])


def test_issue_parts_split_the_target_at_the_start_month():
    months = (2, 3, 4, 5)
    assert issue_parts(months, 1) == ((), (2, 3, 4, 5))
    assert issue_parts(months, 2) == ((), (2, 3, 4, 5))
    assert issue_parts(months, 3) == ((2,), (3, 4, 5))
    assert issue_parts(months, 5) == ((2, 3, 4), (5,))
    assert issue_parts((2, 3), 4) == ((2, 3), ())


def test_plan_of_every_issue_from_configuration():
    assert run_monthly.plan(SEASON, 1) == {
        "season": "forecast",
        "FM": "forecast",
        "AM": "forecast",
    }
    assert run_monthly.plan(SEASON, 3)["FM"] == "forecast"  # February observed
    for month in (4, 5):
        assert run_monthly.plan(SEASON, month) == {
            "season": "forecast",
            "FM": "observed",
            "AM": "forecast",
        }
    assert list(run_monthly.plan(SEASON, 5)) == ["season", "FM", "AM"]
    with pytest.raises(ValueError, match="not one of"):
        run_monthly.plan(SEASON, 6)


def test_issue_of_today_is_the_current_start_month_only():
    assert run_monthly.issue_of(dt.date(2027, 3, 11), SEASON) == (2027, 3)
    assert run_monthly.issue_of(dt.date(2026, 12, 30), SEASON) is None


def test_combined_probabilities_without_an_observed_part_are_the_plain_ones():
    rng = np.random.default_rng(0)
    centre, width = rng.uniform(5, 15, 50), rng.uniform(1, 3, 50)
    bounds = np.sort(rng.uniform(20, 200, (2, 50)), axis=0)
    np.testing.assert_allclose(
        eof.combined_probabilities(centre, width, np.zeros(50), bounds),
        eof.tercile_probabilities(centre, width, np.sqrt(bounds)),
        atol=1e-12,
    )


def test_combined_probabilities_match_a_simulation():
    centre, width, known = np.array([6.0]), np.array([2.0]), np.array([40.0])
    bounds = np.array([[60.0], [110.0]])
    p = eof.combined_probabilities(centre, width, known, bounds)[:, 0]
    draws = np.random.default_rng(1).normal(6.0, 2.0, 400_000)
    total = 40.0 + np.clip(draws, 0, None) ** 2
    sim = [(total < 60).mean(), ((total >= 60) & (total <= 110)).mean()]
    sim.append((total > 110).mean())
    np.testing.assert_allclose(p, sim, atol=3e-3)
    # by hand: P(total < 60) = Phi((sqrt(20) - 6) / 2)
    phi = 0.5 * (1 + math.erf((math.sqrt(20) - 6) / 2 / math.sqrt(2)))
    assert p[0] == pytest.approx(phi)


def test_an_observed_part_above_a_boundary_settles_that_category():
    centre, width = np.array([3.0, 3.0]), np.array([1.0, 1.0])
    bounds = np.array([[50.0, 50.0], [100.0, 100.0]])
    known = np.array([60.0, 120.0])  # already above the lower, then the upper
    p = eof.combined_probabilities(centre, width, known, bounds)
    assert p[0, 0] == 0.0 and p[1, 0] > 0
    np.testing.assert_allclose(p[:, 1], [0.0, 0.0, 1.0])
    np.testing.assert_allclose(p.sum(axis=0), 1.0)


@cache
def march_issue():
    """The March issue of the whole season on the sample: February observed."""
    chirps = xr.open_zarr(SAMPLE_PATH, consolidated=False)
    totals = season_totals(chirps, SEASON)
    flags = mask.dry_mask_components(totals, config.DryMask(50, 25, True, (1993, 2004)))
    country = xr.open_zarr(MASK_SAMPLE_PATH, consolidated=False).load()
    area = mask.forecast_area(country, flags, "season")
    parts = run.issue_totals(chirps, SEASON, "season", 3)
    table = pl.read_parquet(INDEX_SAMPLE_PATH)
    defs = config.predictor_settings()["predictors"]
    detrend = np.array([defs[n].get("detrend") == "linear" for n in NAMES])
    years, cells, mm, x = run.assemble(parts.forecast, area, table, NAMES, 3, 1)
    known = run.known_cells(parts, cells)
    target = cells.take(parts.target.transpose("year", "lat", "lon").compute())
    return years, cells, mm, x, detrend, known, target, country["inside_country"]


def test_issue_totals_are_the_observed_part_plus_the_months_remaining():
    years, cells, mm, _, _, known, target, _ = march_issue()
    assert years.tolist() == list(range(1993, 2005))
    np.testing.assert_allclose(known + mm, target, rtol=1e-5)
    chirps = xr.open_zarr(SAMPLE_PATH, consolidated=False)
    feb = chirps["precip"].sel(time=chirps["time"].dt.month == 2)
    feb = feb.groupby(feb["time"].dt.year).sum().sel(year=years)
    np.testing.assert_allclose(
        known, cells.take(feb.transpose("year", "lat", "lon").compute()), rtol=1e-5
    )
    none = run.issue_totals(chirps, SEASON, "season", 2)
    assert none.known is None and none.observed_months == ()


def test_held_out_forecast_with_an_observed_part():
    years, cells, mm, x, detrend, known, target, _ = march_issue()
    r = eof.forecast_held_out(years, mm, x, detrend, cells, 2000, FAST, known)
    held = years == 2000
    # the observed part of the held-out year is used: it is known at the issue
    np.testing.assert_allclose(r.known_mm, known[held][0])
    np.testing.assert_allclose(
        r.median_mm, known[held][0] + np.clip(r.centre, 0, None) ** 2
    )
    # categories of the whole target, from the training years
    np.testing.assert_allclose(
        r.bounds_mm, eof.tercile_bounds_mm(target[~held]), rtol=1e-5
    )
    np.testing.assert_allclose(
        r.training_median_mm, np.median(target[~held], axis=0), rtol=1e-5
    )
    np.testing.assert_allclose(r.probabilities.sum(axis=0), 1.0)
    # the model is fitted on the months remaining only
    plain = eof.forecast_held_out(years, mm, x, detrend, cells, 2000, FAST)
    np.testing.assert_array_equal(r.centre, plain.centre)
    np.testing.assert_array_equal(r.width, plain.width)


def test_no_information_from_the_months_remaining_of_the_held_out_year():
    """Leakage: the held-out year's rainfall still to come never reaches the fit."""
    years, cells, mm, x, detrend, known, _, _ = march_issue()
    base = eof.hindcast_year(2000, years, mm, x, detrend, cells, FAST, known)
    mm2 = mm.copy()
    mm2[years == 2000] = mm2[years == 2000] * 7 + 300
    again = eof.hindcast_year(2000, years, mm2, x, detrend, cells, FAST, known)
    for k in ("centre", "width", "bounds_mm", "probabilities"):
        np.testing.assert_array_equal(again[k], base[k])
    # the hindcast centre is the target's median, in square-root rainfall
    r = eof.forecast_held_out(years, mm, x, detrend, cells, 2000, FAST, known)
    np.testing.assert_allclose(base["centre"], np.sqrt(r.median_mm))


def test_issue_with_an_observed_part_reads_no_later_season():
    years, cells, mm, x, detrend, known, _, _ = march_issue()
    ref = (1994, 2001)
    new = known[years == 2003][0]
    base = eof.forecast_issue(
        years, mm, x, x[-2], 2003, detrend, cells, ref, FAST, known, new
    )
    late = years >= 2003
    mm2, k2 = mm.copy(), known.copy()
    mm2[late], k2[late] = mm2[late] * 3 + 50, k2[late] * 2 + 10
    again = eof.forecast_issue(
        years, mm2, x, x[-2], 2003, detrend, cells, ref, FAST, k2, new
    )
    for name in ("centre", "width", "bounds_mm", "normal_mm", "probabilities"):
        np.testing.assert_array_equal(getattr(again, name), getattr(base, name))
    np.testing.assert_allclose(base.median_mm, new + np.clip(base.centre, 0, None) ** 2)
    with pytest.raises(ValueError, match="both"):
        eof.forecast_issue(years, mm, x, x[-2], 2003, detrend, cells, ref, FAST, known)


def _skill(cells: eof.Cells) -> xr.DataArray:
    return cells.grid(np.where(np.arange(cells.size) % 2 == 0, 0.1, -0.05), {})


@pytest.mark.filterwarnings("ignore::rasterio.errors.NotGeoreferencedWarning")
def test_published_forecast_with_an_observed_part(tmp_path):
    years, cells, mm, x, detrend, known, _, country = march_issue()
    new = known[years == 2004][0]
    issue = eof.forecast_issue(
        years, mm, x, x[-1], 2004, detrend, cells, (1994, 2002), FAST, known, new
    )
    fields = publish.build_fields(issue, cells, country, _skill(cells), 0.0)
    # the observed part is shown in every cell of the area, also the grey ones
    np.testing.assert_allclose(cells.take(fields[publish.OBSERVED_PART]), new)
    assert publish.point_columns(fields)[-1] == publish.OBSERVED_PART
    out = tmp_path / "dom" / "test" / "2004-03" / "season"
    meta = publish.write_outputs(
        fields, out, config.map_settings(), {"status": "demonstration"}
    )
    # every layer whose values the forecast has: the EOF baseline has no
    # threshold presets, which are the multi-system forecast's
    assert set(meta["layers"]) == {
        k for k, v in config.map_settings().layers.items() if v.variable in fields
    }
    points = pl.read_parquet(out / "points.parquet")
    assert publish.OBSERVED_PART in points.columns
    assert (
        points.filter(pl.col("status") != "outside_season")[publish.OBSERVED_PART]
        .is_not_null()
        .all()
    )


@pytest.mark.filterwarnings("ignore::rasterio.errors.NotGeoreferencedWarning")
def test_a_complete_target_is_published_as_observed(tmp_path):
    years, cells, _, _, _, _, target, country = march_issue()
    ref = (years >= 1994) & (years <= 2002)
    bounds = eof.tercile_bounds_mm(target[ref])
    normal = np.median(target[ref], axis=0)
    observed = target[years == 2004][0]
    fields = publish.build_observed_fields(observed, normal, bounds, cells, country)
    assert publish.kind_of(fields) == "observed"
    status = fields["status"].values
    in_area = cells.grid(np.ones(cells.size), {}).notnull().values
    assert (status[in_area] == publish.STATUS_CODES["observed"]).all()
    assert (status[~country.values] == publish.STATUS_NODATA).all()
    np.testing.assert_allclose(
        cells.take(fields["percent_of_normal"]), 100 * observed / normal
    )
    np.testing.assert_array_equal(
        cells.take(fields["observed_category"]), eof.category(observed, bounds)
    )
    shares = publish.category_shares(fields)
    assert sum(shares.values()) == pytest.approx(1.0)
    assert shares["no_reliable_forecast"] == 0.0

    maps = config.map_settings()
    out = tmp_path / "dom" / "test" / "2004-04" / "season"
    context = {
        "status": "demonstration",
        "kind": "observed",
        "model": publish.EOF_MODEL,
        "domain": "dom",
        "season": "test",
        "target": "season",
        "season_year": 2004,
        "start_month": 4,
        "issue": "2004-04",
    }
    meta = publish.write_outputs(fields, out, maps, context)
    assert list(meta["layers"]) == ["outlook"]  # no chances or skill layers
    assert not (out / "skill.pmtiles").exists()
    points = pl.read_parquet(out / "points.parquet")
    assert points["most_likely"].is_null().all()
    inside = points.filter(pl.col("status") == "observed")
    assert set(inside["observed_category"]) <= set(publish.CATEGORIES)
    assert meta["point_columns"] == points.columns
    assert "rpss" not in points.columns

    publish.write_observed_archive(fields, out, {"kind": "observed"})
    archived = xr.open_zarr(out / "archive" / "observed.zarr", consolidated=False)
    np.testing.assert_allclose(cells.take(archived["observed_mm"]), observed, rtol=1e-6)
    assert json.loads((out / "archive" / "record.json").read_text()) == {
        "kind": "observed"
    }
    catalog = publish.update_catalog(tmp_path)
    assert [e["kind"] for e in catalog["forecasts"]] == ["observed"]


# Skill against the observed part (phase 6, open question 1, answered 2026-12-30)


def _da(values) -> xr.DataArray:
    v = np.asarray(values, dtype=float)
    return xr.DataArray(v, dims=("year", "cell"), coords={"year": np.arange(len(v))})


def test_observed_part_reference_by_hand():
    from seasonal.validation import skill

    known = _da([[10.0], [50.0], [0.0]])
    remaining = np.array([[5.0], [20.0], [40.0]])
    observed = known + remaining
    lower, upper = _da([[30.0]] * 3), _da([[60.0]] * 3)
    ref = skill.observed_part_reference(known, observed, lower, upper).values
    # year 0: 10 + 20, 10 + 40 -> near (30 is not below 30), near
    np.testing.assert_allclose(ref[0, 0], [0.0, 1.0, 0.0])
    # year 1: 50 + 5, 50 + 40 -> near, above
    np.testing.assert_allclose(ref[1, 0], [0.0, 0.5, 0.5])
    # year 2: 0 + 5, 0 + 20 -> below, below
    np.testing.assert_allclose(ref[2, 0], [1.0, 0.0, 0.0])


def test_observed_part_reference_never_sees_the_year_it_scores():
    from seasonal.validation import skill

    rng = np.random.default_rng(3)
    known = _da(rng.uniform(0, 50, (12, 4)))
    observed = known + rng.uniform(0, 100, (12, 4))
    lower, upper = _da(np.full((12, 4), 60.0)), _da(np.full((12, 4), 110.0))
    before = skill.observed_part_reference(known, observed, lower, upper)
    changed = observed.copy()
    changed[5] = changed[5] + 1000.0  # only year 5's months remaining
    after = skill.observed_part_reference(known, changed, lower, upper)
    np.testing.assert_array_equal(before.values[5], after.values[5])
    assert not np.array_equal(before.values[0], after.values[0])


def test_added_skill_is_zero_for_a_forecast_equal_to_the_reference():
    from seasonal.validation import skill

    rng = np.random.default_rng(4)
    known = _da(rng.uniform(0, 50, (15, 3)))
    observed = known + rng.uniform(0, 100, (15, 3))
    lower, upper = _da(np.full((15, 3), 60.0)), _da(np.full((15, 3), 110.0))
    ref = skill.observed_part_reference(known, observed, lower, upper)
    cat = xr.DataArray(
        eof.category(observed.values, np.array([lower.values, upper.values])),
        dims=("year", "cell"),
    )
    sqrt = np.sqrt(observed)
    scores = skill.cell_scores(sqrt, sqrt, sqrt, ref, cat, ref)
    np.testing.assert_allclose(scores["rpss_added"].values, 0.0, atol=1e-12)
    assert (
        scores["rpss"] > scores["rpss_added"]
    ).any()  # the old score credits the known months


def test_publish_masks_with_the_added_skill_where_there_is_one(tmp_path, monkeypatch):
    from seasonal.validation import run_skill

    monkeypatch.setenv(config.DATA_DIR_VAR, str(tmp_path))
    maps = config.map_settings()
    folder = run_skill.output_dir(publish.EOF_MODEL, "dom", "test", "season", 3)
    folder.mkdir(parents=True)
    grid = xr.Dataset(
        {
            "rpss": (("lat", "lon"), np.full((2, 2), 0.4)),
            "rpss_added": (("lat", "lon"), np.full((2, 2), -0.1)),
        },
        coords={"lat": [1.0, 2.0], "lon": [1.0, 2.0]},
    )
    grid.to_zarr(folder / f"skill_{maps.skill_period}.zarr", consolidated=False)
    info = {
        "model": publish.EOF_MODEL,
        "created_utc": "2026-12-30T00:00:00+00:00",
        "code_commit": "test",
        "periods": {maps.skill_period: {"years": [1993, 2004]}},
    }
    (folder / "skill.json").write_text(json.dumps(info))
    score, source = publish.load_skill(
        "dom", "test", "season", 3, maps, publish.EOF_MODEL
    )
    assert source["score"] == "rpss_added"
    np.testing.assert_allclose(score.values, -0.1)
    grid[["rpss"]].to_zarr(
        folder / f"skill_{maps.skill_period}.zarr", mode="w", consolidated=False
    )
    score, source = publish.load_skill(
        "dom", "test", "season", 3, maps, publish.EOF_MODEL
    )
    assert source["score"] == "rpss"


def test_monthly_run_calls_the_hindcast_of_every_forecast_target(monkeypatch, tmp_path):
    """Phase 6 open questions 4 and 5: never reuse a hindcast without rescoring it."""
    calls, published = [], []
    # no predictor values here, so no analogue check (tests never read data/)
    none = tmp_path / "none.parquet"
    monkeypatch.setattr(run_monthly.indices, "output_paths", lambda: (none, None))
    monkeypatch.setattr(config, "seasons", lambda: {"test": SEASON})
    monkeypatch.setattr(config, "published_model", lambda: "eof_baseline")
    monkeypatch.setattr(
        run_monthly.run_skill,
        "main",
        lambda argv: calls.append(argv[argv.index("--target") + 1]),
    )

    def fake_publish(domain, season, target, year, start, status):
        published.append(target)
        return {"target": target}

    monkeypatch.setattr(run_monthly.publish, "publish", fake_publish)
    monkeypatch.setattr(run_monthly.publish, "summary_lines", lambda meta: [])
    run_monthly.run_issue("dom", "test", 2004, 4, "demonstration")
    assert published == ["season", "FM", "AM"]
    assert calls == ["season", "AM"]  # FM is complete at the April issue: observed


def test_monthly_run_reruns_every_system_then_the_multi_system_hindcast(
    monkeypatch, tmp_path
):
    """The multi-system mean's mask needs its own hindcast, from fresh system
    hindcasts, and the threshold presets' mask needs their skill, from it. The
    analogue years need the EOF baseline's folds and the predictor values."""
    calls = []
    monkeypatch.setattr(
        run_monthly.run_c3s,
        "main",
        lambda argv: calls.append(("c3s", argv[argv.index("--system") + 1])),
    )
    monkeypatch.setattr(
        run_monthly.run_combined,
        "main",
        lambda argv: calls.append(("multi", argv[argv.index("--kind") + 1])),
    )
    monkeypatch.setattr(
        run_monthly.run_thresholds, "main", lambda argv: calls.append(("thresholds",))
    )
    monkeypatch.setattr(
        run_monthly.run_skill,
        "main",
        lambda argv: calls.append(("skill", argv[argv.index("--model") + 1])),
    )
    monkeypatch.setattr(
        run_monthly.run_analogues, "main", lambda argv: calls.append(("analogues",))
    )
    table = tmp_path / "indices_monthly.parquet"
    monkeypatch.setattr(run_monthly.indices, "output_paths", lambda: (table, None))
    systems = [k for k, s in config.c3s_settings().systems.items() if 1 in s.systems]
    multi = [("c3s", k) for k in systems] + [("multi", "multi"), ("thresholds",)]
    # without predictor values (the scheduled run), no analogue years
    run_monthly.run_hindcast(publish.MULTI_MODEL, "ethiopia", "belg", "season", 1)
    assert calls == multi
    # with them, the EOF baseline's hindcast gives the analogue check its weights
    table.write_bytes(b"")
    calls.clear()
    run_monthly.run_hindcast(publish.MULTI_MODEL, "ethiopia", "belg", "season", 1)
    assert calls == [*multi, ("skill", publish.EOF_MODEL), ("analogues",)]
    calls.clear()
    run_monthly.run_hindcast(publish.EOF_MODEL, "ethiopia", "belg", "season", 1)
    assert calls == [("skill", publish.EOF_MODEL), ("analogues",)]
