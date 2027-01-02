"""COG and PMTiles writers, colours and the map settings."""

import math
from pathlib import Path

import numpy as np
import pytest
import rasterio
import xarray as xr
from pmtiles.reader import MmapSource, Reader
from rasterio.io import MemoryFile

from seasonal import config
from seasonal.outputs import rasters, tiles

LAT = np.arange(3.5, 15.0, 1.0)  # the 1 degree sample grid
LON = np.arange(33.5, 48.0, 1.0)


def grid(values: np.ndarray) -> xr.DataArray:
    return xr.DataArray(values, dims=("lat", "lon"), coords={"lat": LAT, "lon": LON})


def test_grid_geometry():
    assert rasters.resolution(LAT, LON) == 1.0
    assert tuple(rasters.transform(LAT, LON))[:6] == (1.0, 0.0, 33.0, 0.0, -1.0, 15.0)
    assert rasters.bounds(LAT, LON) == {
        "west": 33.0,
        "south": 3.0,
        "east": 48.0,
        "north": 15.0,
    }
    with pytest.raises(ValueError, match="regular"):
        rasters.resolution(np.array([0.5, 1.5, 3.0]), LON)
    with pytest.raises(ValueError, match="increasing"):
        rasters.resolution(LAT[::-1], LON)


def test_cog_round_trip(tmp_path):
    v = np.add.outer(LAT * 100, LON)
    v[0, 0] = np.nan
    path = rasters.write_cog(grid(v), tmp_path / "a.tif", tags={"units": "mm"})
    with rasterio.open(path) as d:
        assert d.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG"
        assert d.crs.to_epsg() == 4326
        assert tuple(d.transform)[:6] == (1.0, 0.0, 33.0, 0.0, -1.0, 15.0)
        assert d.tags()["units"] == "mm"
        back = d.read(1)
        assert np.isnan(d.nodata)
    np.testing.assert_array_equal(back[::-1], v.astype("float32"))  # north row first
    assert back[0, 0] == pytest.approx(14.5 * 100 + 33.5)

    status = np.ones(v.shape)
    rasters.write_cog(grid(status), tmp_path / "s.tif", dtype="uint8", nodata=0)
    with rasterio.open(tmp_path / "s.tif") as d:
        assert d.dtypes[0] == "uint8" and d.nodata == 0
    with pytest.raises(ValueError, match="integer"):
        rasters.write_cog(grid(v), tmp_path / "bad.tif", dtype="uint8", nodata=0)


def test_colourise_classes_edges_gaps_and_grey():
    breaks, colours = (10.0, 20.0), ("#000001", "#000002", "#000003")
    v = np.array([5.0, 10.0, 19.9, 20.0, 99.0, np.nan])
    grey = np.array([False, False, False, False, True, False])
    rgba = rasters.colourise(v, breaks, colours, grey=grey, grey_colour="#C9CFCB")
    assert rgba.shape == (4, 6) and rgba.dtype == np.uint8
    assert rgba[2].tolist() == [
        1,
        2,
        2,
        3,
        0xCB,
        0,
    ]  # an edge value is in the upper class
    assert rgba[:3, 4].tolist() == [0xC9, 0xCF, 0xCB]  # grey wins over the value
    assert rgba[3].tolist() == [255, 255, 255, 255, 255, 0]  # NaN transparent
    with pytest.raises(ValueError, match="one more colour"):
        rasters.colourise(v, breaks, colours[:2])


def test_enlargement_puts_the_grid_between_two_zooms():
    for res in (0.25, 1.0):
        f = tiles.enlargement(res, 7)
        assert tiles.tile_resolution_deg(7) < res / f <= tiles.tile_resolution_deg(6)
    assert tiles.enlargement(0.25, 7) == 12
    with pytest.raises(ValueError, match="finer"):
        tiles.enlargement(0.001, 7)


def _pixel(lat: float, lon: float, zoom: int) -> tuple[int, int, int, int]:
    """Tile x, y and pixel column, row of a point in Web Mercator."""
    n = 2**zoom * tiles.TILE_SIZE
    x = (lon + 180.0) / 360.0 * n
    r = math.radians(lat)
    y = (1.0 - math.log(math.tan(r) + 1.0 / math.cos(r)) / math.pi) / 2.0 * n
    return (
        int(x // tiles.TILE_SIZE),
        int(y // tiles.TILE_SIZE),
        int(x) % tiles.TILE_SIZE,
        int(y) % tiles.TILE_SIZE,
    )


@pytest.mark.filterwarnings("ignore::rasterio.errors.NotGeoreferencedWarning")
def test_pmtiles_hold_each_cell_colour_at_its_place(tmp_path):
    rgba = np.zeros((4, LAT.size, LON.size), np.uint8)
    rgba[0] = np.arange(LON.size)[None, :] * 10 + 5  # red marks the column
    rgba[1] = np.arange(LAT.size)[:, None] * 10 + 5  # green marks the row
    rgba[3] = 255
    rgba[:, 2, 3] = 0  # one transparent cell
    path = tmp_path / "layer.pmtiles"
    info = tiles.write_pmtiles(rgba, LAT, LON, path, 7, "layer")
    assert info["max_zoom"] == 7 and info["min_zoom"] < 7
    assert not path.with_suffix(".mbtiles").exists()

    with path.open("rb") as fh:
        reader = Reader(MmapSource(fh))
        header = reader.header()
        assert header["min_zoom"] == info["min_zoom"] and header["max_zoom"] == 7
        assert header["min_lon_e7"] / 1e7 == pytest.approx(33.0, abs=0.01)
        assert header["max_lat_e7"] / 1e7 == pytest.approx(15.0, abs=0.01)
        for iy, ix in ((0, 0), (5, 9), (11, 14), (2, 3)):
            tx, ty, px, py = _pixel(LAT[iy], LON[ix], 7)
            data = reader.get(7, tx, ty)
            with MemoryFile(data) as m, m.open() as d:
                a = d.read()
            if a.shape[0] == 3:  # GDAL drops the alpha band of a fully opaque tile
                a = np.concatenate([a, np.full((1, *a.shape[1:]), 255, a.dtype)])
            assert a.shape[0] == 4
            if (iy, ix) == (2, 3):
                assert a[3, py, px] == 0
            else:
                assert a[:, py, px].tolist() == [ix * 10 + 5, iy * 10 + 5, 0, 255]


def test_pmtiles_refuse_a_zoom_gdal_did_not_write(tmp_path, monkeypatch):
    rgba = np.full((4, LAT.size, LON.size), 255, np.uint8)
    monkeypatch.setattr(tiles, "enlargement", lambda res, z: 1)  # far too coarse
    with pytest.raises(RuntimeError, match="not the zoom 7"):
        tiles.write_pmtiles(rgba, LAT, LON, tmp_path / "x.pmtiles", 7, "x")
    assert not (tmp_path / "x.mbtiles").exists()


def test_map_settings_follow_the_decisions():
    s = config.map_settings()
    assert (s.skill_score, s.skill_period, s.skill_greater_than) == ("rpss", "all", 0.0)
    assert s.no_reliable_forecast == "#C9CFCB"  # the "No reliable forecast" token
    assert set(s.layers) == {
        "outlook",
        "prob_below",
        "prob_near",
        "prob_above",
        "skill",
        "threshold_dry_1_in_5",
        "threshold_dry_1_in_10",
        "threshold_wet_1_in_5",
    }
    # one preset layer per preset, each masked by its own skill (decision 2027-01-02)
    presets = {p.key for p in config.threshold_settings().presets}
    own = {k: v for k, v in s.layers.items() if v.mask == "own"}
    assert {v.variable.removeprefix("chance_") for v in own.values()} == presets
    assert all(v.masked_by_skill for v in own.values())
    assert s.layers["outlook"].variable == "percent_of_normal"
    brbg = ("#8c510a", "#bf812d", "#dfc27d", "#f6e8c3", "#f5f5f5")
    assert s.layers["outlook"].colours[:5] == brbg  # ColorBrewer BrBG


def _maps_yaml(tmp_path: Path, text: str) -> Path:
    (tmp_path / "maps.yaml").write_text(text)
    return tmp_path


BASE = """
skill_mask: {score: rpss, period: all, greater_than: 0}
tiles: {max_zoom: 7}
colours: {no_reliable_forecast: "#C9CFCB"}
layers:
  a: {variable: a, units: x, breaks: BREAKS, colours: COLOURS, masked_by_skill: true}
"""


@pytest.mark.parametrize(
    ("breaks", "colours", "message"),
    [
        ("[1, 2]", '["#000000", "#111111"]', "colours"),
        ("[2, 1]", '["#000000", "#111111", "#222222"]', "increase"),
        ("[1, 2]", '["#000000", "#111111", "red"]', "colours"),
    ],
)
def test_map_settings_refuse_bad_layers(tmp_path, breaks, colours, message):
    d = _maps_yaml(tmp_path, BASE.replace("BREAKS", breaks).replace("COLOURS", colours))
    with pytest.raises(config.ConfigError, match=message):
        config.map_settings(d)


def test_map_settings_refuse_an_unknown_score(tmp_path):
    text = BASE.replace("BREAKS", "[1]").replace("COLOURS", '["#000000", "#111111"]')
    d = _maps_yaml(tmp_path, text.replace("score: rpss", "score: brier"))
    with pytest.raises(config.ConfigError, match="score"):
        config.map_settings(d)
