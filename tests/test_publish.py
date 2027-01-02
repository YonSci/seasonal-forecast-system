"""The published forecast: the issue fit, the skill mask and the output files."""

import json
from functools import cache

import numpy as np
import polars as pl
import pytest
import rasterio
import xarray as xr

from seasonal import config
from seasonal.data import mask
from seasonal.data.sample import INDEX_SAMPLE_PATH, MASK_SAMPLE_PATH, SAMPLE_PATH
from seasonal.data.targets import season_totals
from seasonal.models import eof_baseline as eof
from seasonal.models import run_heldout as run
from seasonal.outputs import publish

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


@cache
def sample():
    """Years, cells, totals, predictors, detrend flags and the country of the sample."""
    chirps = xr.open_zarr(SAMPLE_PATH, consolidated=False)
    totals = season_totals(chirps, SEASON)
    flags = mask.dry_mask_components(totals, config.DryMask(50, 25, True, (1993, 2004)))
    country = xr.open_zarr(MASK_SAMPLE_PATH, consolidated=False).load()
    area = mask.forecast_area(country, flags, "season")
    table = pl.read_parquet(INDEX_SAMPLE_PATH)
    defs = config.predictor_settings()["predictors"]
    detrend = np.array([defs[n].get("detrend") == "linear" for n in NAMES])
    years, cells, mm, x = run.assemble(totals["season"], area, table, NAMES, 1, 1)
    return years, cells, mm, x, detrend, country["inside_country"]


@cache
def issue_2004() -> eof.Issue:
    years, cells, mm, x, detrend, _ = sample()
    return eof.forecast_issue(
        years, mm, x, x[-1], 2004, detrend, cells, SEASON.tercile_reference_period, FAST
    )


def test_issue_fit_is_the_held_out_fit_of_the_last_year():
    years, cells, mm, x, detrend, _ = sample()
    issue = issue_2004()
    held = eof.forecast_held_out(years, mm, x, detrend, cells, 2004, FAST)
    assert issue.fit.years.tolist() == list(range(1993, 2004))
    assert issue.k == held.k
    np.testing.assert_array_equal(issue.centre, held.centre)
    np.testing.assert_array_equal(issue.width, held.width)
    # categories from the fixed reference period, not from the training years
    ref = (years >= 1994) & (years <= 2002)
    np.testing.assert_array_equal(issue.bounds_mm, eof.tercile_bounds_mm(mm[ref]))
    np.testing.assert_array_equal(issue.normal_mm, np.median(mm[ref], axis=0))
    assert not np.array_equal(issue.bounds_mm, held.bounds_mm)
    np.testing.assert_allclose(issue.probabilities.sum(axis=0), 1.0)


def test_issue_reads_no_season_of_the_forecast_year_or_later():
    """Leakage: rows of the forecast year and after never reach the fit."""
    years, cells, mm, x, detrend, _ = sample()
    ref = (1994, 2001)
    base = eof.forecast_issue(years, mm, x, x[-2], 2003, detrend, cells, ref, FAST)
    late = years >= 2003
    mm2, x2 = mm.copy(), x.copy()
    mm2[late] = mm2[late] * 5 + 100
    x2[late] = -x2[late] + 3
    again = eof.forecast_issue(years, mm2, x2, x[-2], 2003, detrend, cells, ref, FAST)
    for name in ("centre", "width", "bounds_mm", "normal_mm", "probabilities"):
        np.testing.assert_array_equal(getattr(again, name), getattr(base, name))
    assert again.k == base.k and again.fit.years.max() == 2002
    # the issue's own predictors do move the forecast
    other = eof.forecast_issue(years, mm, x, x[0], 2003, detrend, cells, ref, FAST)
    assert not np.allclose(other.centre, base.centre)


def test_issue_refuses_a_reference_period_outside_the_training_years():
    years, cells, mm, x, detrend, _ = sample()
    with pytest.raises(ValueError, match="reference period 1994-2004"):
        eof.forecast_issue(
            years, mm, x, x[-1], 2004, detrend, cells, (1994, 2004), FAST
        )


def skill_score(cells: eof.Cells) -> xr.DataArray:
    """A stand-in skill grid: every other cell of the forecast area above zero."""
    s = np.where(np.arange(cells.size) % 2 == 0, 0.1, -0.05)
    s[1] = 0.0  # exactly at the threshold: no reliable forecast
    return cells.grid(s, {})


def test_fields_withhold_the_forecast_where_skill_is_absent():
    _, cells, _, _, _, country = sample()
    issue = issue_2004()
    fields = publish.build_fields(issue, cells, country, skill_score(cells), 0.0)
    status = fields["status"].values
    codes = publish.STATUS_CODES
    reliable = cells.take(skill_score(cells)) > 0
    grey = cells.grid((~reliable).astype(float), {}).values == 1
    assert (status[grey] == codes["no_reliable_forecast"]).all()
    assert (status == codes["forecast"]).sum() == reliable.sum()
    in_country = country.values
    assert (status[~in_country] == publish.STATUS_NODATA).all()
    for name in publish.WITHHELD:
        assert np.isnan(fields[name].values[grey]).all()
        assert np.isfinite(fields[name].values[status == codes["forecast"]]).all()
    for name in (
        "rpss",
        "normal_mm",
        "tercile_lower_mm",
    ):  # shown in every cell of the area
        assert np.isfinite(cells.take(fields[name])).all()
    expected = 100 * issue.median_mm[reliable] / issue.normal_mm[reliable]
    np.testing.assert_allclose(
        cells.take(fields["percent_of_normal"])[reliable], expected
    )

    shares = publish.category_shares(fields)
    assert sum(shares.values()) == pytest.approx(1.0)
    assert set(shares) == {
        "below",
        "near",
        "above",
        "no_reliable_forecast",
        "outside_season",
    }
    w = np.cos(np.deg2rad(fields["lat"].values))[:, None] * np.ones(status.shape)
    share_grey = w[status == codes["no_reliable_forecast"]].sum() / w[in_country].sum()
    assert shares["no_reliable_forecast"] == pytest.approx(share_grey)


def test_fields_refuse_a_skill_grid_of_another_mask():
    _, cells, _, _, _, country = sample()
    score = skill_score(cells)
    score[...] = np.nan
    with pytest.raises(ValueError, match="rerun the hindcast"):
        publish.build_fields(issue_2004(), cells, country, score, 0.0)


@pytest.mark.filterwarnings("ignore::rasterio.errors.NotGeoreferencedWarning")
def test_outputs_metadata_points_and_catalog(tmp_path):
    _, cells, _, _, _, country = sample()
    issue = issue_2004()
    fields = publish.build_fields(issue, cells, country, skill_score(cells), 0.0)
    maps = config.map_settings()
    root = tmp_path / "published"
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
    meta = publish.write_outputs(fields, out, maps, context)
    names = {p.name for p in out.iterdir()}
    tercile_layers = [k for k, v in maps.layers.items() if v.mask == "terciles"]
    assert set(meta["layers"]) == set(tercile_layers)  # no threshold presets here
    for key in tercile_layers:
        assert {f"{key}.tif", f"{key}.pmtiles"} <= names
        assert meta["layers"][key]["max_zoom"] == maps.max_zoom
    assert {"status.tif", "status.geojson", "points.parquet", "metadata.json"} <= names
    assert not any(n.endswith(".mbtiles") for n in names)
    assert json.loads((out / "metadata.json").read_text()) == meta
    assert meta["grid"]["bounds"] == {
        "west": 33.0,
        "south": 3.0,
        "east": 48.0,
        "north": 15.0,
    }
    assert meta["cells"]["forecast"] == int((cells.take(skill_score(cells)) > 0).sum())
    text = json.dumps(meta)
    assert "Below normal" not in text and "drier" not in text  # codes, not display text

    # the point table holds the same numbers as the COGs, codes for states
    points = pl.read_parquet(out / "points.parquet")
    assert points.height == int(country.sum())
    assert set(points["status"]) <= set(publish.STATUS_CODES)
    lat, lon = fields["lat"].values, fields["lon"].values
    with rasterio.open(out / "outlook.tif") as d:
        outlook = d.read(1)[::-1]
    with rasterio.open(out / "status.tif") as d:
        status = d.read(1)[::-1]
    for row in points.iter_rows(named=True):
        iy, ix = np.searchsorted(lat, row["lat"]), np.searchsorted(lon, row["lon"])
        assert publish.STATUS_CODES[row["status"]] == status[iy, ix]
        if row["status"] == "forecast":
            assert row["percent_of_normal"] == pytest.approx(outlook[iy, ix], rel=1e-6)
            assert row["most_likely"] in publish.CATEGORIES
        else:
            assert row["percent_of_normal"] is None and np.isnan(outlook[iy, ix])
            assert row["most_likely"] is None

    catalog = publish.update_catalog(root)
    assert catalog["forecasts"] == [
        {
            "domain": "dom",
            "season": "test",
            "issue": "2004-01",
            "target": "season",
            "season_year": 2004,
            "start_month": 1,
            "status": "demonstration",
            "kind": "forecast",
            "model": publish.EOF_MODEL,
            "path": "dom/test/2004-01/season",
        }
    ]
    assert catalog["domains"] == {"dom": {"outline": None}}
    assert json.loads((root / "catalog.json").read_text()) == catalog

    publish.refuse_to_overwrite(out)  # a demonstration may be replaced
    meta["status"] = "issued"
    (out / "metadata.json").write_text(json.dumps(meta))
    with pytest.raises(FileExistsError, match="never overwritten"):
        publish.refuse_to_overwrite(out)


def test_archive_keeps_the_forecast_before_the_skill_mask(tmp_path):
    _, cells, _, _, _, _ = sample()
    issue = issue_2004()
    publish.write_archive(issue, cells, tmp_path, {"season_year": 2004})
    ds = xr.open_zarr(tmp_path / "archive" / "forecast.zarr", consolidated=False)
    np.testing.assert_allclose(cells.take(ds["centre_sqrt"]), issue.centre, rtol=1e-6)
    assert np.isfinite(cells.take(ds["prob_above"])).all()
    assert json.loads((tmp_path / "archive" / "fit.json").read_text()) == {
        "season_year": 2004
    }


def test_missing_skill_names_the_command_to_run(tmp_path, monkeypatch):
    monkeypatch.setenv(config.DATA_DIR_VAR, str(tmp_path))
    with pytest.raises(FileNotFoundError, match="seasonal.validation.run_skill"):
        publish.load_skill(
            "dom", "test", "season", 1, config.map_settings(), publish.EOF_MODEL
        )


def _ring_area(ring: list) -> float:
    x, y = np.array(ring).T
    return 0.5 * abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1)))


def test_status_outlines_cover_exactly_the_cells_of_each_state():
    _, cells, _, _, _, country = sample()
    fields = publish.build_fields(issue_2004(), cells, country, skill_score(cells), 0.0)
    fields["status"][0, 0] = publish.STATUS_CODES["outside_season"]  # one dry cell
    geo = publish.status_geojson(fields)
    res = 1.0  # the sample grid
    for name in ("outside_season", "no_reliable_forecast"):
        area = sum(
            _ring_area(f["geometry"]["coordinates"][0])
            - sum(_ring_area(r) for r in f["geometry"]["coordinates"][1:])
            for f in geo["features"]
            if f["properties"]["status"] == name
        )
        count = int((fields["status"].values == publish.STATUS_CODES[name]).sum())
        assert count > 0 and area == pytest.approx(count * res**2)
    corners = {
        tuple(p)
        for f in geo["features"]
        for ring in f["geometry"]["coordinates"]
        for p in ring
    }
    assert all(float(v).is_integer() for p in corners for v in p)  # on cell edges


def test_outline_is_the_country_mask_border_rounded(tmp_path):
    folder = tmp_path / "raw" / "boundaries"
    folder.mkdir(parents=True)
    ring = [[33.123456, 3.0], [33.987654, 3.0], [33.5, 3.75], [33.123456, 3.0]]
    feature = {
        "type": "Feature",
        "properties": {"shapeName": "Test"},
        "geometry": {"type": "Polygon", "coordinates": [ring]},
    }
    path = folder / "geoBoundaries-TST-ADM0.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [feature]}))
    receipt = {path.name: {"bytes": path.stat().st_size, "sha256": mask.sha256(path)}}
    (folder / "receipts.json").write_text(json.dumps(receipt))
    domain = config.Domain(
        key="dom",
        name="Test",
        south=3.0,
        north=4.0,
        west=33.0,
        east=34.0,
        resolution=0.25,
        min_valid_fraction=0.5,
        country_mask=config.CountryMask("geoBoundaries gbOpen ADM0", "TST", 0.5),
        dry_mask=config.DryMask(50, 25, True, (2001, 2006)),
    )
    root = tmp_path / "published"
    out = publish.write_outline(domain, root, tmp_path)
    assert out == root / "dom" / "outline.geojson"
    outline = json.loads(out.read_text())
    assert outline["licence"] == "ODbL 1.0" and outline["boundary_file"] == path.name
    assert outline["features"][0]["geometry"]["coordinates"] == [
        [[33.1235, 3.0], [33.9877, 3.0], [33.5, 3.75], [33.1235, 3.0]]
    ]
    # the catalog points to the outline of a domain with a published forecast
    (root / "dom/test/2004-01/season").mkdir(parents=True)
    (root / "dom/test/2004-01/season/metadata.json").write_text(
        json.dumps(
            {
                "domain": "dom",
                "season": "test",
                "issue": "2004-01",
                "target": "season",
                "season_year": 2004,
                "start_month": 1,
                "status": "demonstration",
                "model": publish.EOF_MODEL,
            }
        )
    )
    assert publish.update_catalog(root)["domains"] == {
        "dom": {"outline": "dom/outline.geojson"}
    }


def test_data_sources_are_codes_of_the_pool_fields():
    settings = config.predictor_settings()
    pool = config.predictor_pool("belg", "ethiopia")
    sources = publish.data_sources(pool, settings["predictors"], settings["fields"])
    assert sources == ["chirps", "era5", "ersst"]
