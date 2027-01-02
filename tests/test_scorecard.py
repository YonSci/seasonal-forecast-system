"""The public scorecard: it reads only what was published, keeps issued entries
as they were written and never mixes the issued and demonstration records
(methodology, Public scorecard; decision of 2027-01-02)."""

import json
import shutil
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest
import xarray as xr
from fastapi.testclient import TestClient
from test_publish import SEASON, issue_2004, sample, skill_score

from seasonal import config
from seasonal.data.sample import SAMPLE_PATH
from seasonal.data.targets import season_totals
from seasonal.models import eof_baseline as eof
from seasonal.outputs import publish, scorecard

DOM = SimpleNamespace(key="dom")


def _points(status, probs, lower, upper, lat=None):
    n = len(status)
    return pl.DataFrame(
        {
            "lat": np.full(n, 0.0) if lat is None else lat,
            "lon": np.arange(n, dtype=float),
            "status": status,
            "prob_below": probs[0],
            "prob_near": probs[1],
            "prob_above": probs[2],
            "tercile_lower_mm": lower,
            "tercile_upper_mm": upper,
        }
    )


def test_a_forecast_is_scored_on_the_cells_where_it_was_shown():
    status = ["forecast", "forecast", "no_reliable_forecast", "outside_season"]
    probs = np.array(
        [
            [0.6, 0.2, np.nan, np.nan],
            [0.3, 0.3, np.nan, np.nan],
            [0.1, 0.5, np.nan, np.nan],
        ]
    )
    points = _points(status, probs, [100.0] * 4, [200.0] * 4)
    observed = np.array([50.0, 150.0, 300.0, 0.0])  # below, near, above
    scores, category = scorecard.score_forecast(points, observed)
    assert category[:3].tolist() == [0, 1, 2]
    assert scores["cells_shown"] == 2 and scores["cells_in_area"] == 3
    # cell 0: below most likely and below happened; cell 1: above most likely, near happened
    assert scores["share_most_likely_occurred"] == pytest.approx(0.5)
    score, ref = scorecard.rps_terms(probs[:, :2], category[:2])
    assert scores["rpss"] == pytest.approx(1 - score.sum() / ref.sum())
    assert score[0] == pytest.approx((0.6 - 1) ** 2 + (0.9 - 1) ** 2)
    assert scores["observed_shares"] == pytest.approx(
        {"below": 1 / 3, "near": 1 / 3, "above": 1 / 3}
    )
    nothing, _ = scorecard.score_forecast(
        points.with_columns(pl.lit("no_reliable_forecast").alias("status")), observed
    )
    assert nothing["scored"] is False


def test_the_running_record_pools_the_sums_of_every_forecast():
    rng = np.random.default_rng(0)
    entries, all_p, all_c = [], [], []
    for year in (2001, 2002):
        p = rng.dirichlet(np.ones(3), 5).T
        status = ["forecast"] * 5
        points = _points(status, p, [100.0] * 5, [200.0] * 5)
        obs = rng.uniform(0, 300, 5)
        scores, cat = scorecard.score_forecast(points, obs)
        entries.append({"season_year": year, "scores": scores})
        all_p.append(p)
        all_c.append(cat)
    run = scorecard.pooled(entries)
    p, c = np.concatenate(all_p, 1), np.concatenate(all_c)
    score, ref = scorecard.rps_terms(p, c)
    assert run["rpss"] == pytest.approx(
        1 - score.sum() / ref.sum()
    )  # lat 0: equal weights
    hits = (p.argmax(0) == c).mean()
    assert run["share_most_likely_occurred"] == pytest.approx(hits)
    assert [r["season_year"] for r in run["by_season_year"]] == [2001, 2002]
    assert sum(r["n"] for r in run["reliability"]["below"]) == 10
    assert scorecard.pooled([]) == {"forecasts_scored": 0}


@pytest.fixture
def tree(tmp_path):
    """A published tree with the sample's 2004 forecast, as a demonstration."""
    root = tmp_path / "outputs" / "published"
    _, cells, _, _, _, country = sample()
    fields = publish.build_fields(issue_2004(), cells, country, skill_score(cells), 0.0)
    out = publish.published_dir(root, "dom", "test", "2004-01", "season")
    context = {
        "status": "demonstration",
        "model": publish.EOF_MODEL,
        "domain": "dom",
        "season": "test",
        "target": "season",
        "season_year": 2004,
        "start_month": 1,
        "issue": "2004-01",
    }
    maps = config.map_settings()
    maps = type(maps)(
        **{**maps.__dict__, "layers": {"outlook": maps.layers["outlook"]}}
    )
    publish.write_outputs(fields, out, maps, context)
    publish.update_catalog(root)
    return root, out


def _chirps():
    return xr.open_zarr(SAMPLE_PATH, consolidated=False)


def test_the_scorecard_reads_the_published_forecast_and_final_chirps(tree):
    root, out = tree
    chirps = _chirps()
    records = scorecard.update(DOM, SEASON, root, chirps)
    demo, issued = records["demonstration"], records["issued"]
    assert demo["label"] == "demonstration_not_issued" and issued["label"] == "issued"
    assert issued["entries"] == [] and len(demo["entries"]) == 1
    entry = demo["entries"][0]
    assert entry["status"] == "demonstration" and entry["season_year"] == 2004
    # the observed category is the final CHIRPS total against the published boundaries
    points = pl.read_parquet(out / "points.parquet")
    total = season_totals(chirps, SEASON)["season"].sel(year=2004)
    obs = np.array(
        [
            float(total.sel(lat=a, lon=b))
            for a, b in zip(points["lat"], points["lon"], strict=True)
        ]
    )
    bounds = points.select("tercile_lower_mm", "tercile_upper_mm").to_numpy().T
    shown = (points["status"] == "forecast").to_numpy()
    cat = eof.category(obs, bounds)[shown]
    likely = (
        points.filter(pl.col("status") == "forecast")
        .select("prob_below", "prob_near", "prob_above")
        .to_numpy()
        .argmax(1)
    )
    w = np.cos(np.deg2rad(points["lat"].to_numpy()[shown]))
    assert entry["scores"]["share_most_likely_occurred"] == pytest.approx(
        w[likely == cat].sum() / w.sum(), rel=1e-6
    )
    assert (root / entry["observed"]["category_cog"]).is_file()
    assert (root / entry["observed"]["category_pmtiles"]).is_file()
    stored = json.loads((root / "dom/test/scorecard_demonstration.json").read_text())
    assert stored["entries"] == json.loads(json.dumps(demo["entries"]))


def test_a_season_not_yet_in_final_chirps_waits(tree):
    root, _ = tree
    chirps = _chirps()
    short = chirps.sel(time=chirps["time"] < np.datetime64("2004-05-01"))
    records = scorecard.update(DOM, SEASON, root, short)
    assert records["demonstration"]["entries"] == []
    assert records["demonstration"]["waiting_for_final_chirps"] == ["2004-01 season"]


def test_an_issued_entry_is_kept_as_written_and_never_mixed_with_demonstrations(tree):
    root, out = tree
    chirps = _chirps()
    # the same forecast, issued, beside a demonstration of another issue
    issued_dir = publish.published_dir(root, "dom", "test", "2004-02", "season")
    shutil.copytree(out, issued_dir)
    meta = json.loads((issued_dir / "metadata.json").read_text())
    meta |= {"status": "issued", "issue": "2004-02", "start_month": 2}
    (issued_dir / "metadata.json").write_text(json.dumps(meta))
    publish.update_catalog(root)
    first = scorecard.update(DOM, SEASON, root, chirps)
    assert [e["issue"] for e in first["issued"]["entries"]] == ["2004-02"]
    assert [e["issue"] for e in first["demonstration"]["entries"]] == ["2004-01"]
    # the published points change (a republished demonstration, a tampered issued file)
    for folder in (out, issued_dir):
        p = pl.read_parquet(folder / "points.parquet")
        p = p.with_columns(
            pl.col("prob_above").alias("prob_below"),
            pl.col("prob_below").alias("prob_above"),
        )
        p.write_parquet(folder / "points.parquet")
    second = scorecard.update(DOM, SEASON, root, chirps)
    assert second["issued"]["entries"] == json.loads(
        json.dumps(first["issued"]["entries"])
    )
    d1 = first["demonstration"]["entries"][0]["scores"]["rpss"]
    d2 = second["demonstration"]["entries"][0]["scores"]["rpss"]
    assert d1 != d2  # the demonstration record is scored afresh


def test_the_api_serves_each_record_apart(tree, monkeypatch):
    root, _ = tree
    scorecard.update(DOM, SEASON, root, _chirps())
    monkeypatch.setenv("SEASONAL_DATA_DIR", str(root.parents[1]))
    monkeypatch.setenv("SEASONAL_API_SOURCE", "local")
    from api import main

    client = TestClient(main.app)
    body = client.get("/v1/scorecard/dom/test/demonstration").json()
    assert body["label"] == "demonstration_not_issued" and len(body["entries"]) == 1
    assert client.get("/v1/scorecard/dom/test/issued").json()["entries"] == []
    for bad in ("/v1/scorecard/dom/test/other", "/v1/scorecard/dom/none/issued"):
        r = client.get(bad)
        assert r.status_code == 404 and r.json()["detail"] == "scorecard_not_found"
