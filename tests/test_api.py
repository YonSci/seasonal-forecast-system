"""The read-only API over published forecasts, on a forecast published from the sample."""

import importlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from fastapi.testclient import TestClient
from test_issues import march_issue
from test_publish import issue_2004, sample, skill_score
from test_thresholds import KEPT, multi_sample, publish_multi_sample

from seasonal import config
from seasonal.outputs import publish

ROOT = Path(__file__).resolve().parents[1]
BASE = "/v1/forecasts/dom/test/2004-01/season"
# The pipeline package and its numerical stack; the API must load none of them.
BANNED = (
    "seasonal",
    "xarray",
    "rasterio",
    "dask",
    "sklearn",
    "xeofs",
    "xskillscore",
    "zarr",
    "polars",
    "pandas",
    "numba",
    "numpy",
    "pyarrow",
)


@pytest.fixture(scope="module")
def published(tmp_path_factory) -> Path:
    """A data folder holding one demonstration forecast of the sample."""
    data = tmp_path_factory.mktemp("data")
    root = data / "outputs" / "published"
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
    publish.write_outputs(fields, out, config.map_settings(), context)

    # a target already complete at its issue, published as observed
    years, cells, _, _, _, _, target, country = march_issue()
    ref = (years >= 1994) & (years <= 2002)
    observed = publish.build_observed_fields(
        target[years == 2004][0],
        np.median(target[ref], axis=0),
        np.quantile(target[ref], (1 / 3, 2 / 3), axis=0),
        cells,
        country,
    )
    out = publish.published_dir(root, "dom", "test", "2004-04", "season")
    context |= {"kind": "observed", "start_month": 4, "issue": "2004-04"}
    publish.write_outputs(observed, out, config.map_settings(), context)

    # a multi-system forecast with a measured part: the threshold parameters
    publish_multi_sample(
        publish.published_dir(root, "dom", "test", "2004-03", "season")
    )
    publish.update_catalog(root)
    return data


@pytest.fixture
def client(published, monkeypatch):
    monkeypatch.setenv("SEASONAL_DATA_DIR", str(published))
    from api import main

    return TestClient(main.app)


def _points(published: Path) -> pl.DataFrame:
    return pl.read_parquet(
        published / "outputs/published/dom/test/2004-01/season/points.parquet"
    )


def test_health_and_catalog(client, published):
    assert client.get("/health").json() == {"status": "ok"}
    response = client.get("/v1/catalog")
    assert response.status_code == 200
    stored = json.loads((published / "outputs/published/catalog.json").read_text())
    assert response.json() == stored
    assert [f["path"] for f in stored["forecasts"]] == [
        "dom/test/2004-01/season",
        "dom/test/2004-03/season",
        "dom/test/2004-04/season",
    ]
    assert response.headers["cache-control"].startswith("public")


def test_missing_data_folder_names_the_variable(monkeypatch):
    monkeypatch.delenv("SEASONAL_DATA_DIR", raising=False)
    from api import main

    response = TestClient(main.app).get("/v1/catalog")
    assert response.status_code == 503
    assert "SEASONAL_DATA_DIR" in response.json()["detail"]


def test_forecast_metadata_is_served_as_stored(client, published):
    response = client.get(BASE)
    assert response.status_code == 200
    stored = published / "outputs/published/dom/test/2004-01/season/metadata.json"
    assert response.json() == json.loads(stored.read_text())


@pytest.mark.parametrize(
    "path",
    [
        "/v1/forecasts/dom/test/2004-02/season",
        "/v1/forecasts/dom/other/2004-01/season",
        "/v1/forecasts/dom/test/2004-01/..",
        "/v1/forecasts/dom/test/2004-01/%2E%2E",
        "/v1/forecasts/dom/test/2004-01/season%2F..%2F..",
    ],
)
def test_only_catalogued_forecasts_are_opened(client, path):
    response = client.get(path)
    assert response.status_code == 404


def test_point_returns_the_row_of_the_cell(client, published):
    """Every cell of the country, queried at its centre and near a corner."""
    points = _points(published)
    res = 1.0  # the sample grid
    for row in points.iter_rows(named=True):
        for d_lat, d_lon in ((0.0, 0.0), (0.49 * res, -0.49 * res)):
            r = client.get(
                f"{BASE}/point",
                params={"lat": row["lat"] + d_lat, "lon": row["lon"] + d_lon},
            )
            assert r.status_code == 200
            body = r.json()
            assert body["cell"] == {"lat": row["lat"], "lon": row["lon"]}
            assert body["status"] == row["status"]
            assert body["most_likely"] == row["most_likely"]
            assert body["status_of_forecast"] == "demonstration"
            for column in publish.POINT_COLUMNS:
                assert body["values"][column] == row[column]


def test_point_withholds_the_forecast_where_there_is_none(client, published):
    points = _points(published)
    grey = points.filter(pl.col("status") == "no_reliable_forecast").row(0, named=True)
    body = client.get(
        f"{BASE}/point", params={"lat": grey["lat"], "lon": grey["lon"]}
    ).json()
    assert body["status"] == "no_reliable_forecast"
    assert body["most_likely"] is None
    for column in publish.WITHHELD:
        if column in body["values"]:
            assert body["values"][column] is None
    assert body["values"]["rpss"] == grey["rpss"]  # the skill is still shown


def test_point_outside_the_country_and_outside_the_grid(client, published):
    inside = {(r["lat"], r["lon"]) for r in _points(published).iter_rows(named=True)}
    # the sample grid's south-west cell lies outside the sample country
    assert (3.5, 33.5) not in inside
    body = client.get(f"{BASE}/point", params={"lat": 3.5, "lon": 33.5}).json()
    assert body["status"] == "outside_country" and body["values"] is None
    for lat, lon in ((2.9, 40.0), (15.1, 40.0), (9.0, 32.9), (9.0, 48.1)):
        r = client.get(f"{BASE}/point", params={"lat": lat, "lon": lon})
        assert r.status_code == 404 and r.json()["detail"] == "outside_grid"
    # the north and east edges belong to the last row and column
    body = client.get(f"{BASE}/point", params={"lat": 15.0, "lon": 48.0}).json()
    assert body["cell"] == {"lat": 14.5, "lon": 47.5}
    r = client.get(f"{BASE}/point", params={"lat": "x", "lon": 40})
    assert r.status_code == 422


def test_cors_allows_only_the_configured_origins(published, monkeypatch):
    monkeypatch.setenv("SEASONAL_DATA_DIR", str(published))
    monkeypatch.setenv(
        "SEASONAL_API_CORS_ORIGINS", "http://localhost:3000, https://a.example"
    )
    from api import main

    try:
        app = importlib.reload(main).app
        c = TestClient(app)
        ok = c.get("/v1/catalog", headers={"Origin": "https://a.example"})
        assert ok.headers["access-control-allow-origin"] == "https://a.example"
        other = c.get("/v1/catalog", headers={"Origin": "https://b.example"})
        assert "access-control-allow-origin" not in other.headers
    finally:
        monkeypatch.delenv("SEASONAL_API_CORS_ORIGINS")
        importlib.reload(main)


def test_api_imports_no_pipeline_or_numerical_package():
    """CLAUDE.md, rule 8: the API must not import the pipeline's heavy dependencies."""
    code = (
        "import json, sys; import api.main; "
        f"banned = {BANNED!r}; "
        "print(json.dumps(sorted({m.split('.')[0] for m in sys.modules} & set(banned))))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout.strip().splitlines()[-1]) == []


def test_point_of_an_observed_target(client, published):
    """What fell, with its category beside the most likely one, which is empty."""
    points = pl.read_parquet(
        published / "outputs/published/dom/test/2004-04/season/points.parquet"
    )
    row = points.filter(pl.col("status") == "observed").row(0, named=True)
    body = client.get(
        "/v1/forecasts/dom/test/2004-04/season/point",
        params={"lat": row["lat"], "lon": row["lon"]},
    ).json()
    assert body["kind"] == "observed" and body["status"] == "observed"
    assert body["most_likely"] is None
    assert body["observed_category"] == row["observed_category"]
    assert body["observed_category"] in publish.CATEGORIES
    assert set(body["values"]) == set(publish.OBSERVED_COLUMNS)
    assert body["values"]["observed_mm"] == row["observed_mm"]


MULTI = "/v1/forecasts/dom/test/2004-03/season"


def _multi_points(published: Path) -> pl.DataFrame:
    return pl.read_parquet(
        published / "outputs/published/dom/test/2004-03/season/points.parquet"
    )


def test_custom_threshold_is_the_pipeline_s_arithmetic(client, published):
    """The API's plain-Python chance equals seasonal.models.thresholds at each cell."""
    from seasonal.models import thresholds as th

    issue, cells, _, _, _ = multi_sample()
    c = np.stack([issue.systems[k].centre for k in KEPT])
    w = np.stack([issue.systems[k].width for k in KEPT])
    rows = _multi_points(published).filter(pl.col("status") == "forecast")
    assert rows.height > 3
    rows = rows.head(8)
    index = {
        (float(a), float(b)): i
        for i, (a, b) in enumerate(zip(cells.lat, cells.lon, strict=True))
    }
    for row in rows.iter_rows(named=True):
        mm = 0.5 * (row["percentile_10_mm"] + row["percentile_90_mm"])
        i = index[(row["lat"], row["lon"])]
        expected = th.chance_below(
            c[:, i], w[:, i], np.array(mm), issue.known_mm[i]
        ).mean()
        for event in ("below", "above"):
            body = client.get(
                f"{MULTI}/threshold",
                params={"lat": row["lat"], "lon": row["lon"], "mm": mm, "event": event},
            ).json()
            assert body["status"] == "forecast"
            want = expected if event == "below" else 1 - expected
            assert body["chance"] == pytest.approx(want, abs=1e-6)  # float32 parameters
        assert body["offered_mm"]["lowest_percentile"] == 10


def test_custom_threshold_refuses_amounts_rarer_than_once_in_ten_years(
    client, published
):
    row = (
        _multi_points(published)
        .filter(pl.col("status") == "forecast")
        .row(0, named=True)
    )
    for mm in (0.9 * row["percentile_10_mm"], 1.1 * row["percentile_90_mm"]):
        body = client.get(
            f"{MULTI}/threshold",
            params={"lat": row["lat"], "lon": row["lon"], "mm": mm},
        ).json()
        assert body["status"] == "threshold_too_rare"
        assert body["chance"] is None
        assert body["offered_mm"]["lowest"] == row["percentile_10_mm"]


def test_custom_threshold_is_withheld_where_the_forecast_is(client, published):
    row = (
        _multi_points(published)
        .filter(pl.col("status") == "no_reliable_forecast")
        .row(0, named=True)
    )
    mm = 0.5 * (row["percentile_10_mm"] + row["percentile_90_mm"])
    body = client.get(
        f"{MULTI}/threshold", params={"lat": row["lat"], "lon": row["lon"], "mm": mm}
    ).json()
    assert body["status"] == "no_reliable_forecast" and body["chance"] is None


def test_custom_threshold_codes(client):
    assert (
        client.get(
            f"{MULTI}/threshold",
            params={"lat": 9, "lon": 40, "mm": 100, "event": "wet"},
        ).status_code
        == 422
    )
    # an observed target and a model without the parameters have no threshold
    for base in ("/v1/forecasts/dom/test/2004-04/season", BASE):
        r = client.get(f"{base}/threshold", params={"lat": 9, "lon": 40, "mm": 100})
        assert (
            r.status_code == 404 and r.json()["detail"] == "no_threshold_for_forecast"
        )


def test_point_shows_presets_but_not_the_distribution_parameters(client, published):
    row = (
        _multi_points(published)
        .filter(pl.col("status") == "forecast")
        .row(0, named=True)
    )
    body = client.get(
        f"{MULTI}/point", params={"lat": row["lat"], "lon": row["lon"]}
    ).json()
    assert "chance_dry_1_in_5" in body["values"]
    assert "threshold_dry_1_in_5_mm" in body["values"]
    assert not any(
        k.startswith(("centre_sqrt_", "width_sqrt_")) for k in body["values"]
    )
