"""The scheduled run without the laptop (phase 8, decisions of 2027-01-02).

Nothing here touches R2, the Climate Data Store or CHIRPS: R2 is a local
folder through fsspec, and the downloads are planned, not made.
"""

import json
import subprocess
import sys
from pathlib import Path

import fsspec
import numpy as np
import pytest
import xarray as xr
from fastapi.testclient import TestClient

from seasonal import config
from seasonal.data import c3s, download
from seasonal.outputs import publish
from seasonal.pipeline import remote as rm
from seasonal.pipeline import scheduled

ROOT = Path(__file__).resolve().parents[1]
BELG = config.seasons()["belg"]
ETHIOPIA = config.domain("ethiopia")


# --- planning the downloads ---


def test_realtime_requests_are_the_season_year_and_start_month_only(tmp_path):
    jobs = download.c3s_realtime_jobs(ETHIOPIA, BELG, 2027, 3, tmp_path)
    systems = config.c3s_settings().systems
    assert [j.key for j in jobs] == [k for k, s in systems.items() if 3 in s.systems]
    ukmo = next(j for j in jobs if j.key == "ukmo")
    req = ukmo.request()
    assert req["system"] == "605"  # the configured system of the March start
    assert req["year"] == ["2027"] and req["month"] == ["03"]
    assert req["leadtime_month"] == ["1", "2", "3"]  # March to May
    assert req["variable"] == ["total_precipitation"] or req["variable"]
    assert ukmo.dest.name == "ukmo_s605_rainfall_start03_2027.grib"
    with pytest.raises(ValueError, match="hindcast year"):
        download.c3s_realtime_jobs(ETHIOPIA, BELG, 2010, 3, tmp_path)
    with pytest.raises(ValueError, match="not one of"):
        download.c3s_realtime_jobs(ETHIOPIA, BELG, 2027, 7, tmp_path)


def _entry(centre, system, years, month="01", variable=None):
    return {
        "originating_centre": [centre],
        "system": [system],
        "variable": [variable or download.C3S_VARIABLES["rainfall"]],
        "product_type": ["monthly_mean"],
        "month": [month],
        "year": [str(y) for y in years],
    }


def test_only_what_the_catalogue_offers_is_requested(tmp_path):
    jobs = download.c3s_realtime_jobs(ETHIOPIA, BELG, 2027, 1, tmp_path)
    catalogue = [
        _entry("ecmwf", "51", range(1993, 2028)),
        _entry("ecmwf", "52", [2027]),  # a newer system at the same centre
        _entry("ukmo", "604", range(1994, 2027)),  # no 2027 yet
        _entry("eccc", "4", [2027]),  # two configured systems of one centre
        _entry("eccc", "5", [2027]),
    ]
    keep, notes = scheduled.offered_jobs(jobs, catalogue)
    assert [j.key for j in keep] == ["ecmwf", "eccc_4", "eccc_5"]
    assert any("ukmo system 604" in n and "not requested" in n for n in notes)
    newer = scheduled.newer_systems(catalogue, jobs)
    assert newer == [
        (
            "ecmwf: the catalogue also offers system(s) ['52'] for 2027 start 01; "
            "the configured one is 51"
        )
    ]


def test_chirps_months_to_fetch():
    finals, observed = scheduled.chirps_plan(np.datetime64("2026-11"), BELG, 2027, 3)
    assert finals == [("2026", "12"), ("2027", "01"), ("2027", "02")]
    assert observed == [2]
    finals, observed = scheduled.chirps_plan(np.datetime64("2026-11"), BELG, 2027, 1)
    assert finals == [("2026", "12")] and observed == []
    finals, _ = scheduled.chirps_plan(np.datetime64("2027-02"), BELG, 2027, 2)
    assert finals == []


def test_final_chirps_stops_at_the_first_month_not_published(tmp_path, monkeypatch):
    import urllib.error

    tried = []

    def fake_fetch(url, dest, receipts):
        tried.append(dest.name)
        if "2027.01" in dest.name:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return "downloaded"

    monkeypatch.setattr(download, "fetch", fake_fetch)
    got = download.chirps_try_final(
        [("2026", "12"), ("2027", "01"), ("2027", "02")], tmp_path
    )
    assert got == ["2026-12"]
    assert tried == ["chirps-v3.0.2026.12.tif", "chirps-v3.0.2027.01.tif"]  # no gap


def test_forecast_pairs_come_from_the_predictor_pools():
    assert scheduled.forecast_pairs() == [("belg", "ethiopia")]


# --- adding a real-time year to a C3S store ---


def _store(years, n_members):
    lat, lon = np.array([5.0, 5.25]), np.array([35.0, 35.25, 35.5])
    values = np.random.default_rng(0).uniform(0, 100, (len(years), n_members, 2, 2, 3))
    ds = xr.Dataset(
        {
            "rainfall": (
                ("year", "member", "lead", "lat", "lon"),
                values.astype("float32"),
            )
        },
        coords={
            "year": years,
            "member": np.arange(n_members),
            "lead": [1, 2],
            "lat": lat,
            "lon": lon,
            "valid_month": ("lead", [3, 4]),
        },
        attrs={
            "start_month": 3,
            "system": "605",
            "members_by_year": json.dumps({str(y): n_members for y in years}),
            "source_files": json.dumps({"hindcast.grib": {"bytes": 1}}),
        },
    )
    ds["rainfall"].attrs = {"units": "mm per month"}
    ds[c3s.LAG] = c3s.lag_array(
        {(y, m): 5 * m for y in years for m in range(n_members)}, ds["rainfall"]
    )
    return ds


NEW_LAGS = {(2027, m): m for m in range(6)}  # a member started on each of 6 days


def test_a_real_time_year_is_added_and_recorded():
    existing = _store([1993, 1994], 4)
    part = _store([2027], 6)["rainfall"].drop_vars("valid_month")
    receipt = {"members_by_year": {"03": {"2027": 6}}, "sha256": "x"}
    name = "ukmo_s605_rainfall_start03_2027.grib"
    ds = c3s.add_year(existing, part, name, receipt, NEW_LAGS)
    assert list(ds["year"].values) == [1993, 1994, 2027]
    assert ds.sizes["member"] == 6  # the hindcast years padded with empty members
    assert np.isnan(ds["rainfall"].sel(year=1993).isel(member=5)).all()
    np.testing.assert_array_equal(
        ds["rainfall"].sel(year=1994).isel(member=slice(0, 4)),
        existing["rainfall"].sel(year=1994),
    )
    assert json.loads(ds.attrs["members_by_year"]) == {"1993": 4, "1994": 4, "2027": 6}
    assert set(json.loads(ds.attrs["source_files"])) == {
        "hindcast.grib",
        "ukmo_s605_rainfall_start03_2027.grib",
    }
    assert list(ds["valid_month"].values) == [3, 4]
    lags = ds[c3s.LAG]
    assert list(lags.sel(year=1994).values[:4]) == [0, 5, 10, 15]  # kept
    assert np.isnan(lags.sel(year=1994).values[4:]).all()
    assert list(lags.sel(year=2027).values) == [0, 1, 2, 3, 4, 5]
    with pytest.raises(ValueError, match="already in the store"):
        c3s.add_year(ds, part, name, receipt, NEW_LAGS)
    with pytest.raises(ValueError, match="already holds the years"):
        c3s.add_year(ds, part, "another.grib", receipt, NEW_LAGS)
    short = {"members_by_year": {"03": {"2027": 5}}}
    with pytest.raises(ValueError, match="members"):
        c3s.add_year(existing, part, "x.grib", short, NEW_LAGS)
    with pytest.raises(ValueError, match="start dates differ"):
        c3s.add_year(existing, part, "x.grib", receipt, {(2027, 0): 0})
    with pytest.raises(ValueError, match="no member start dates"):
        c3s.add_year(existing.drop_vars(c3s.LAG), part, "x.grib", receipt, NEW_LAGS)


def test_member_start_lags_are_read_from_the_true_start_dates():
    # (nominal start, true start, member, lead) as ecCodes gives them
    messages = [
        (20260101, 20251227, 0, 2),
        (20260101, 20251227, 0, 3),
        (20260101, 20251212, 5, 2),
        (20260201, 20260131, 0, 1),  # another start month: not this table
        (19930101, 19930101, 0, 2),  # a burst member: lag 0
    ]
    table = c3s.lag_table(messages, 1)
    assert table == {(2026, 0): 5, (2026, 5): 20, (1993, 0): 0}
    with pytest.raises(ValueError, match="several start dates"):
        c3s.lag_table(messages + [(20260101, 20251228, 0, 4)], 1)


# --- R2, as a local folder ---


@pytest.fixture
def bucket(tmp_path):
    root = tmp_path / "bucket"
    root.mkdir()
    return rm.Remote(fsspec.filesystem("file"), root.as_posix())


def _issue(folder: Path, status: str, marker: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "metadata.json").write_text(json.dumps({"status": status}))
    (folder / f"{marker}.tif").write_text(marker)
    return folder


def test_push_and_pull_round_trip_and_replace_leaves_no_old_file(bucket, tmp_path):
    local = _issue(tmp_path / "a" / "season", "demonstration", "old")
    assert rm.push_issue_folder(bucket, local, "published/x/season") == 2
    (local / "old.tif").unlink()
    (local / "new.tif").write_text("new")
    rm.push_issue_folder(bucket, local, "published/x/season")
    back = tmp_path / "back"
    assert bucket.pull("published/x/season", back) == 2
    assert sorted(p.name for p in back.iterdir()) == ["metadata.json", "new.tif"]
    assert bucket.pull("published/missing", tmp_path / "none") == 0


def test_an_issued_forecast_on_r2_is_never_replaced(bucket, tmp_path):
    issued = _issue(tmp_path / "i" / "season", "issued", "first")
    rm.push_issue_folder(bucket, issued, "published/y/season")
    again = _issue(tmp_path / "j" / "season", "demonstration", "second")
    with pytest.raises(FileExistsError, match="never overwritten"):
        rm.push_issue_folder(bucket, again, "published/y/season")
    assert bucket.exists("published/y/season/first.tif")


def test_the_seed_uploads_the_state_once_and_keeps_what_is_there(
    bucket, tmp_path, monkeypatch
):
    public = tmp_path / "public"
    public.mkdir()
    buckets = rm.Buckets(bucket, rm.Remote(bucket.fs, public.as_posix()))
    data = tmp_path / "data"
    monkeypatch.setenv(config.DATA_DIR_VAR, str(data))
    paths = rm.state_paths(ETHIOPIA, BELG, None, data)
    for p in paths[:3]:  # a few of the state's files exist here
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x")
    pub = data / "outputs" / "published"
    _issue(pub / "ethiopia" / "belg" / "2026-01" / "season", "demonstration", "m")
    (pub / "catalog.json").write_text("{}")
    counts = rm.seed(buckets, ETHIOPIA, BELG, data_dir=data)
    assert counts["uploaded"] == 4 and counts["missing here"] == len(paths) - 3
    # the published tree at the root of the public bucket, the state only in
    # the private one
    assert (public / "catalog.json").is_file()
    assert (public / "ethiopia/belg/2026-01/season/metadata.json").is_file()
    assert not any(public.glob("state*")) and not bucket.exists("catalog.json")
    assert bucket.exists(rm.rel_state(paths[0], data))
    paths[0].write_text("changed here")
    again = rm.seed(buckets, ETHIOPIA, BELG, data_dir=data)
    assert again["present"] == 3  # a path R2 holds is never overwritten by the seed
    assert bucket.fs.cat_file(bucket.path(rm.rel_state(paths[0], data))) == b"x"


def test_the_state_is_this_projects_own_files(tmp_path):
    paths = rm.state_paths(ETHIOPIA, BELG, (1,), tmp_path)
    assert all(p.is_relative_to(tmp_path) for p in paths)
    names = [p.name for p in paths]
    assert "c3s_ecmwf_rainfall_start01_ethiopia.zarr" in names
    assert not any("start02" in n for n in names)  # only the issue's start month
    assert not any("era5" in n or "ersst" in n for n in names)
    assert "geoBoundaries-ETH-ADM0.geojson" in names
    assert not any("ADM2" in n for n in names)  # its regime store is there instead


def test_missing_r2_variables_are_named(monkeypatch):
    for v in rm.R2_VARS:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("R2_BUCKET", "b")
    with pytest.raises(
        config.ConfigError,
        match="R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_PUBLIC_BUCKET",
    ):
        rm.r2_settings()
    for v in rm.R2_VARS:
        monkeypatch.setenv(v, "same")
    with pytest.raises(config.ConfigError, match="must differ"):
        rm.r2_buckets()


# --- the issued status stays off ---


def test_issued_forecasts_are_refused_until_enabled(tmp_path):
    assert config.issued_enabled() is False
    with pytest.raises(ValueError, match="issued_enabled is false"):
        publish.publish("ethiopia", "belg", "season", 2027, 1, "issued", root=tmp_path)
    (tmp_path / "models.yaml").write_text(
        "published:\n  model: c3s_multi_regression\n  issued_enabled: yes please\n"
    )
    with pytest.raises(config.ConfigError, match="true or false"):
        config.issued_enabled(tmp_path)


# --- the API reading from R2 ---


def test_the_api_reads_the_published_tree_from_r2(tmp_path, monkeypatch):
    from api import main

    bucket = tmp_path / "bucket"
    folder = bucket / "dom" / "test" / "2027-01" / "season"
    folder.mkdir(parents=True)
    (folder / "metadata.json").write_text(
        json.dumps({"status": "demonstration", "n": 1})
    )
    catalog = {
        "schema": 1,
        "updated_utc": "2027-01-11T06:00:00+00:00",
        "domains": {},
        "forecasts": [
            {
                "domain": "dom",
                "season": "test",
                "issue": "2027-01",
                "target": "season",
                "path": "dom/test/2027-01/season",
            }
        ],
    }
    (bucket / "catalog.json").write_text(json.dumps(catalog))
    monkeypatch.setenv("SEASONAL_API_SOURCE", "r2")
    for v in main.R2_VARS:
        monkeypatch.setenv(v, "test")
    monkeypatch.setenv("R2_PUBLIC_BUCKET", bucket.as_posix())
    monkeypatch.setattr(main, "_r2", {"fs": fsspec.filesystem("file")})
    c = TestClient(main.app)
    assert c.get("/health").json() == {"status": "ok"}
    assert c.get("/v1/catalog").json()["forecasts"][0]["issue"] == "2027-01"
    assert c.get("/v1/forecasts/dom/test/2027-01/season").json() == {
        "status": "demonstration",
        "n": 1,
    }
    assert c.get("/v1/forecasts/dom/test/2026-01/season").status_code == 404
    monkeypatch.setattr(main, "_r2", {})
    monkeypatch.delenv("R2_SECRET_ACCESS_KEY")
    bad = c.get("/health")
    assert bad.status_code == 503 and "R2_SECRET_ACCESS_KEY" in bad.json()["detail"]


def test_the_api_still_imports_no_heavy_package_when_reading_from_r2():
    code = (
        "import json, sys, os; os.environ['SEASONAL_API_SOURCE']='r2'; import api.main; "
        "print(json.dumps(sorted({m.split('.')[0] for m in sys.modules} & "
        "{'seasonal', 'xarray', 'numpy', 'dask', 'rasterio', 'sklearn'})))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(out.stdout.strip().splitlines()[-1]) == []


def test_a_push_that_fails_half_way_leaves_the_old_files(bucket, tmp_path, monkeypatch):
    local = _issue(tmp_path / "a" / "season", "demonstration", "old")
    rm.push_issue_folder(bucket, local, "published/z/season")
    (local / "old.tif").unlink()
    (local / "new.tif").write_text("new")
    put = bucket.fs.put_file
    calls = []

    def fail_second(src, dest, **kw):
        calls.append(dest)
        if len(calls) == 2:
            raise OSError("connection lost")
        return put(src, dest, **kw)

    monkeypatch.setattr(bucket.fs, "put_file", fail_second)
    with pytest.raises(OSError, match="connection lost"):
        rm.push_issue_folder(bucket, local, "published/z/season")
    assert bucket.exists("published/z/season/old.tif")  # nothing removed yet
    assert bucket.exists("published/z/season/metadata.json")


# --- late systems and what a person should look at ---


def _fit(folder: Path, systems: dict | None) -> None:
    (folder / "archive").mkdir(parents=True, exist_ok=True)
    (folder / "archive" / "fit.json").write_text(json.dumps({"systems": systems}))


def test_an_issue_is_complete_only_with_every_configured_system(tmp_path):
    issue = tmp_path / "outputs/published/ethiopia/belg/2027-03"
    assert not scheduled.published_complete(tmp_path, "2027-03", ETHIOPIA, BELG)
    _fit(
        issue / "season",
        {
            "a": {"used": True},
            "c": {"used": False, "why": "no system for this start month"},
        },
    )
    _fit(issue / "FM", None)  # an observed sub-season: no systems
    assert scheduled.published_complete(tmp_path, "2027-03", ETHIOPIA, BELG)
    _fit(
        issue / "AM",
        {"a": {"used": True}, "b": {"used": False, "why": "no forecast for 2027"}},
    )
    assert not scheduled.published_complete(tmp_path, "2027-03", ETHIOPIA, BELG)


def test_the_waiting_day_comes_from_configuration(tmp_path):
    assert config.wait_until_day() == 15
    (tmp_path / "models.yaml").write_text(
        "published:\n  wait_for_systems_until_day: 31\n"
    )
    with pytest.raises(config.ConfigError, match="a day from 1 to 28"):
        config.wait_until_day(tmp_path)


def test_points_of_attention_reach_the_github_run_page(tmp_path, monkeypatch, capsys):
    records = [
        {
            "domain": "ethiopia",
            "season": "belg",
            "issue": "2027-01",
            "notes": [
                "ecmwf: the catalogue also offers system(s) ['52'] for 2027 start 01; the configured one is 51",
                "already in the stores, not requested again: ['dwd']",
            ],
            "waiting": ["jma"],
            "systems_without_the_year": ["jma"],
            "published": [],
        },
        {
            "domain": "ethiopia",
            "season": "belg",
            "issue": "2027-02",
            "notes": [],
            "systems_without_the_year": ["bom"],
            "published": ["season"],
        },
    ]
    assert scheduled.attention(records[0]) == [
        records[0]["notes"][0],
        "waiting for ['jma']: nothing published yet",
    ]
    assert scheduled.attention(records[1]) == ["published without ['bom']"]
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)  # CI runs on GitHub itself
    scheduled.report_to_github(records)  # not on GitHub: nothing
    assert capsys.readouterr().out == ""
    summary, output = tmp_path / "summary.md", tmp_path / "output"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    scheduled.report_to_github(records)
    out = capsys.readouterr().out
    assert out.count("::warning title=ethiopia belg 2027-01::") == 2
    assert (
        "| ethiopia belg 2027-02 | season | published without ['bom'] |"
        in summary.read_text()
    )
    assert output.read_text() == "published=true\n"
