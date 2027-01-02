"""The reader's threshold: its arithmetic, its cross-validated skill and its
published grids (methodology, Threshold chosen by the reader; decisions of
2027-01-02)."""

import dataclasses
import json
from functools import cache

import numpy as np
import polars as pl
import pytest
import rasterio
import xarray as xr
from test_publish import SEASON, sample, skill_score

from seasonal import config
from seasonal.models import calibration as cal
from seasonal.models import eof_baseline as eof
from seasonal.models import multi_issue
from seasonal.models import thresholds as th
from seasonal.outputs import publish, threshold_layers
from seasonal.validation import run_thresholds

SETTINGS = config.threshold_settings()
KEPT = ("sys_a", "sys_b")


# --- the arithmetic -----------------------------------------------------------


def test_chance_below_is_the_share_of_the_distribution_below_the_threshold():
    """Against a large sample of the distribution, with and without a measured part."""
    rng = np.random.default_rng(1)
    centre, width = np.array([12.0, 9.0, 15.0]), np.array([2.0, 1.5, 3.0])
    draws = np.clip(rng.normal(centre, width, (200_000, 3)), 0.0, None) ** 2
    for known in (None, np.array([30.0, 0.0, 120.0])):
        total = draws + (0.0 if known is None else known)
        for threshold in (
            np.array([100.0, 60.0, 200.0]),
            np.array([160.0, 90.0, 300.0]),
        ):
            expected = (total < threshold).mean(0)
            got = th.chance_below(centre, width, threshold, known)
            np.testing.assert_allclose(got, expected, atol=4e-3)


def test_a_threshold_already_passed_by_the_measured_part_has_no_chance_below():
    c, w = np.array([10.0, 10.0]), np.array([2.0, 2.0])
    got = th.chance_below(c, w, np.array([50.0, 50.0]), np.array([50.0, 80.0]))
    assert got.tolist() == [0.0, 0.0]


def test_the_threshold_chance_at_the_terciles_is_the_tercile_probability():
    """One arithmetic for both: the chance below each tercile boundary is the
    tercile probability of eof_baseline, with and without a measured part."""
    rng = np.random.default_rng(2)
    centre, width = rng.uniform(6, 14, 50), rng.uniform(1, 3, 50)
    bounds = np.sort(rng.uniform(60, 220, (2, 50)), axis=0)
    for known in (None, rng.uniform(0, 80, 50)):
        _, probs = eof._target_outputs(centre, width, bounds, known)
        np.testing.assert_allclose(
            th.chance_below(centre, width, bounds[0], known), probs[0], atol=1e-12
        )
        np.testing.assert_allclose(
            1 - th.chance_below(centre, width, bounds[1], known), probs[2], atol=1e-12
        )


def test_the_mixture_is_the_mean_of_the_systems_and_the_events_split_every_outcome():
    c = np.array([[10.0, 8.0], [12.0, 9.0]])
    w = np.array([[2.0, 1.0], [1.0, 2.0]])
    t = np.array([100.0, 70.0])
    one = [th.chance_below(c[i], w[i], t) for i in range(2)]
    np.testing.assert_allclose(th.mixture_below(c, w, t), np.mean(one, 0))
    below, above = th.event_chance("below", c, w, t), th.event_chance("above", c, w, t)
    np.testing.assert_allclose(below + above, 1.0)
    obs = np.array([[99.0, 70.0], [100.0, 69.0]])
    hit_b, hit_a = th.occurred("below", obs, t), th.occurred("above", obs, t)
    assert (hit_b ^ hit_a).all()  # a total on the threshold is above it
    with pytest.raises(ValueError, match="no system"):
        th.mixture_below(c[:0], w[:0], t)


def test_brier_skill_and_reliability():
    hit = np.array([[1, 0], [0, 0], [0, 1], [0, 0], [1, 0]], bool)
    perfect = hit.astype(float)
    np.testing.assert_allclose(th.brier_skill(perfect, hit, 0.2), 1.0)
    np.testing.assert_allclose(th.brier_skill(np.full(hit.shape, 0.2), hit, 0.2), 0.0)
    w = np.array([1.0, 3.0])
    assert th.area_brier_skill(perfect, hit, 0.2, w) == pytest.approx(1.0)
    prob = np.array([[0.05, 0.15], [0.95, 0.55], [0.5, 1.0], [0.0, 0.2], [0.3, 0.3]])
    table = th.reliability(prob, hit, 10, w)
    assert sum(r["n"] for r in table) == prob.size
    assert table[-1]["n"] == 2  # 0.95 and 1.0 are both in the top bin
    top = table[-1]
    assert top["mean_chance"] == pytest.approx((0.95 * 1 + 1.0 * 3) / 4)
    assert top["observed_frequency"] == pytest.approx(3 / 4)  # 1.0 hit, 0.95 missed


def test_threshold_settings_refuse_presets_rarer_than_the_limit(tmp_path):
    import shutil

    for name in ("models.yaml",):
        shutil.copy(config.CONFIG_DIR / name, tmp_path / name)
    text = (tmp_path / "models.yaml").read_text()
    (tmp_path / "models.yaml").write_text(
        text.replace("{percentile: 10, event: below}", "{percentile: 5, event: below}")
    )
    with pytest.raises(config.ConfigError, match="percentile"):
        config.threshold_settings(tmp_path)
    assert [p.percentile for p in SETTINGS.presets] == [20, 10, 80]
    assert SETTINGS.rarest_percentile == 10 and SETTINGS.mask_bss_above == 0.0


# --- cross-validation ---------------------------------------------------------


def _folds(n_years=12, n_cells=7, seed=3):
    rng = np.random.default_rng(seed)
    years = np.arange(1993, 1993 + n_years)
    observed = rng.gamma(4.0, 40.0, (n_years, n_cells))
    parts = {}
    for k in KEPT:
        c = np.sqrt(observed) + rng.normal(0, 1.0, observed.shape)
        w = np.full(observed.shape, 1.8)
        lo, hi = np.quantile(observed, (1 / 3, 2 / 3), axis=0)
        parts[k] = (c, w, np.broadcast_to(lo, c.shape), np.broadcast_to(hi, c.shape))
    kept = {int(y): list(KEPT) for y in years}
    kept[int(years[3])] = []  # no system kept: the climatological chance
    kept[int(years[4])] = [KEPT[1]]
    return years, observed, parts, kept


def test_preset_thresholds_come_from_the_training_years_only():
    """No information from the held-out year reaches its threshold or chance:
    changing its observed total changes only whether its event happened."""
    years, observed, parts, kept = _folds()
    base = run_thresholds.evaluate_presets(years, observed, None, kept, parts, SETTINGS)
    i = 6
    changed = observed.copy()
    changed[i] *= 3.0
    other = run_thresholds.evaluate_presets(years, changed, None, kept, parts, SETTINGS)
    for key in base:
        np.testing.assert_array_equal(
            base[key]["threshold_mm"][i], other[key]["threshold_mm"][i]
        )
        np.testing.assert_array_equal(base[key]["chance"][i], other[key]["chance"][i])
        p = next(x for x in SETTINGS.presets if x.key == key).percentile
        np.testing.assert_allclose(
            base[key]["threshold_mm"][i],
            np.quantile(np.delete(observed, i, 0), p / 100, axis=0),
        )
    # with no system kept the chance is the climatological one
    np.testing.assert_allclose(base["dry_1_in_10"]["chance"][3], 0.1)
    np.testing.assert_allclose(base["wet_1_in_5"]["chance"][3], 0.2)


def test_the_check_uses_each_system_s_own_tercile_boundaries():
    """A system with other folds (a hindcast year fewer) has other boundaries;
    the multi-system probabilities average each system's own, so the check does."""
    years, observed, parts, kept = _folds()
    c, w, lo, hi = parts[KEPT[1]]
    parts[KEPT[1]] = (c, w, lo * 1.1, hi * 0.95)  # other boundaries
    below, above = [], []
    for i, y in enumerate(years):
        sel = kept[int(y)]
        if not sel:
            below.append(np.full(observed.shape[1], 1 / 3))
            above.append(np.full(observed.shape[1], 1 / 3))
            continue
        probs = [
            eof._target_outputs(
                parts[k][0][i],
                parts[k][1][i],
                np.stack([parts[k][2][i], parts[k][3][i]]),
                None,
            )[1]
            for k in sel
        ]
        below.append(np.mean([p[0] for p in probs], 0))
        above.append(np.mean([p[2] for p in probs], 0))
    below, above = np.array(below), np.array(above)
    worst = run_thresholds.tercile_check(below, above, years, kept, parts, None)
    assert worst < 1e-12
    shifted = run_thresholds.tercile_check(
        below + 0.01, above, years, kept, parts, None
    )
    assert shifted == pytest.approx(0.01)


# --- the published grids --------------------------------------------------------


def _realtime(centre, width, bounds, known):
    _, probs = eof._target_outputs(centre, width, bounds, known)
    return cal.Realtime(
        centre=centre,
        width=width,
        slope=np.ones_like(centre),
        median_mm=centre**2,
        probabilities=probs,
        n_hindcast_members=25,
        n_realtime_members=51,
        n_draws=100,
        n_members_per_draw=25,
    )


def reference_mm(cells_mm, years):
    r0, r1 = SEASON.tercile_reference_period
    return cells_mm[(years >= r0) & (years <= r1)]


@cache
def multi_sample(with_known: bool = True):
    """A multi-system issue on the sample grid: two systems kept, one not."""
    years, cells, mm, _, _, country = sample()
    ref = reference_mm(mm, years)
    bounds, normal = eof.tercile_bounds_mm(ref), np.median(ref, axis=0)
    rng = np.random.default_rng(5)
    known = 0.3 * mm[-1] if with_known else None
    rest = np.sqrt(0.7 * np.median(ref, axis=0))
    systems = {
        k: _realtime(
            rest + rng.normal(0, 0.8, cells.size),
            rng.uniform(1.0, 2.5, cells.size),
            bounds,
            known,
        )
        for k in (*KEPT, "sys_c")
    }
    probs = np.mean([systems[k].probabilities for k in KEPT], 0)
    centre = np.mean([systems[k].centre for k in KEPT], 0)
    issue = multi_issue.MultiIssue(
        year=2004,
        centre=centre,
        median_mm=centre**2,
        reference_years=tuple(SEASON.tercile_reference_period),
        bounds_mm=bounds,
        normal_mm=normal,
        probabilities=probs,
        known_mm=known,
        kept=list(KEPT),
        systems=systems,
        records={},
        hindcast_years=(1993, 2003),
    )
    bss = np.where(np.arange(cells.size) % 3 == 0, -0.02, 0.05)
    bss[2] = 0.0  # on the threshold: masked
    skill = xr.Dataset(
        {
            threshold_layers.bss_name(p.key): cells.grid(bss + 0.01 * i, {})
            for i, p in enumerate(SETTINGS.presets)
        }
    )
    return issue, cells, ref, skill, country


def test_preset_grids_are_read_from_the_kept_systems_and_masked_by_their_own_skill():
    issue, cells, ref, skill, _ = multi_sample()
    grids, record = threshold_layers.build(issue, cells, ref, skill, SETTINGS)
    c = np.stack([issue.systems[k].centre for k in KEPT])
    w = np.stack([issue.systems[k].width for k in KEPT])
    for preset in SETTINGS.presets:
        t = np.quantile(ref, preset.percentile / 100, axis=0)
        np.testing.assert_allclose(
            cells.take(grids[threshold_layers.threshold_name(preset.key)]), t, rtol=1e-6
        )
        chance = th.event_chance(preset.event, c, w, t, issue.known_mm)
        bss = cells.take(skill[threshold_layers.bss_name(preset.key)])
        got = cells.take(grids[threshold_layers.chance_name(preset.key)])
        shown = bss > SETTINGS.mask_bss_above
        np.testing.assert_allclose(got[shown], chance[shown], atol=1e-6)  # float32
        assert np.isnan(got[~shown]).all()
        assert record["presets"][preset.key]["cells_shown"] == int(shown.sum())
    # the custom threshold's parameters: the kept systems only
    names = set(grids.data_vars)
    assert {f"centre_sqrt_{k}" for k in KEPT} <= names
    assert "centre_sqrt_sys_c" not in names
    assert record["custom"]["systems"] == list(KEPT)
    np.testing.assert_allclose(
        cells.take(grids["percentile_10_mm"]), np.quantile(ref, 0.1, axis=0), rtol=1e-6
    )
    # the system probabilities here have one centre each, so the stored
    # parameters give back the published tercile probabilities exactly
    assert record["tercile_difference_max"] < 1e-12
    assert record["percentiles_of"] == list(SEASON.tercile_reference_period)


def test_a_preset_score_missing_at_a_cell_stops_the_forecast():
    issue, cells, ref, skill, _ = multi_sample()
    name = threshold_layers.bss_name("dry_1_in_5")
    broken = skill.copy()
    values = broken[name].values.copy()
    values[np.isfinite(values).nonzero()[0][0], np.isfinite(values).nonzero()[1][0]] = (
        np.nan
    )
    broken[name] = (broken[name].dims, values)
    with pytest.raises(ValueError, match="missing at cells"):
        threshold_layers.build(issue, cells, ref, broken, SETTINGS)


def publish_multi_sample(out, with_known=True, maps=None):
    """Write the outputs of the multi-system sample, as publish does."""
    issue, cells, ref, skill, country = multi_sample(with_known)
    fields = publish.build_fields(issue, cells, country, skill_score(cells), 0.0)
    grids, record = threshold_layers.build(issue, cells, ref, skill, SETTINGS)
    fields = fields.merge(grids)
    context = {
        "status": "demonstration",
        "kind": "forecast",
        "model": publish.MULTI_MODEL,
        "domain": "dom",
        "season": "test",
        "target": "season",
        "season_year": 2004,
        "start_month": 3,
        "issue": "2004-03",
        "thresholds": record,
    }
    maps = config.map_settings() if maps is None else maps
    return publish.write_outputs(fields, out, maps, context), fields


def test_published_preset_layers_have_their_own_grey_cells(tmp_path):
    full = config.map_settings()
    own = [k for k, v in full.layers.items() if v.mask == "own"]
    # the preset layers and one tercile layer, to keep the test short
    maps = dataclasses.replace(
        full, layers={k: full.layers[k] for k in [*own, "prob_below"]}
    )
    meta, fields = publish_multi_sample(tmp_path, maps=maps)
    assert set(meta["layers"]) == {*own, "prob_below"}
    assert "status_geojson" not in meta["layers"]["prob_below"]
    codes = publish.STATUS_CODES
    for key in own:
        layer = meta["layers"][key]
        assert layer["skill_mask"] == "own"
        shapes = json.loads((tmp_path / layer["status_geojson"]).read_text())
        chance = fields[maps.layers[key].variable].values
        in_area = np.isin(
            fields["status"].values, [codes["forecast"], codes["no_reliable_forecast"]]
        )
        grey = in_area & np.isnan(chance)
        n_grey = sum(
            1
            for f in shapes["features"]
            if f["properties"]["status"] == "no_reliable_forecast"
        )
        assert (n_grey > 0) == grey.any()
        with rasterio.open(tmp_path / layer["cog"]) as d:
            values = d.read(1)[::-1]  # north-up in the file, south-up in the fields
            nodata = d.nodata
        withheld = (
            np.isnan(values) if nodata is None or np.isnan(nodata) else values == nodata
        )
        # a preset value is shown at a cell with a grey tercile forecast if its own
        # skill allows it, and withheld at a tercile-reliable cell if it does not
        np.testing.assert_array_equal(withheld[in_area], np.isnan(chance)[in_area])
    points = pl.read_parquet(tmp_path / "points.parquet")
    for k in KEPT:
        assert (
            f"centre_sqrt_{k}" in points.columns and f"width_sqrt_{k}" in points.columns
        )
    assert meta["thresholds"]["custom"]["observed_part"] is True
