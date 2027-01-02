"""CHIRPS ingest on small made-up GeoTIFFs written to a temporary folder."""

import json
from pathlib import Path

import dask.array
import numpy as np
import pytest
import xarray as xr

from seasonal import config
from seasonal.data import chirps
from seasonal.data.readonly import compare_snapshots, snapshot

# The made-up files cover 2.5-4.0 N, 32.5-34.0 E at 0.05 degrees (30 x 30 cells);
# the test domain is 3.0-3.5 N, 33.0-33.5 E, which is 2 x 2 cells of 0.25 degrees.
DOMAIN = config.Domain(
    key="test",
    name="Test",
    south=3.0,
    north=3.5,
    west=33.0,
    east=33.5,
    resolution=0.25,
    min_valid_fraction=0.5,
    country_mask=config.CountryMask("test boundaries", "TST", 0.5),
    dry_mask=config.DryMask(50, 25, True, (1981, 2026)),
)
WEST, NORTH, SIZE = 32.5, 4.0, 30


def _raster(month_number: int) -> np.ndarray:
    """Values for one month, rows north to south, with missing cells in two blocks."""
    rng = np.random.default_rng(month_number)
    a = rng.uniform(0, 200, (SIZE, SIZE)).astype("float32")
    # Domain rows 10-19 (3.5 to 3.0 N) and columns 10-19 (33.0 to 33.5 E).
    south_west = a[15:20, 10:15].reshape(-1)  # analysis cell lat 3.125, lon 33.125
    south_west[:12] = -9999  # 13 of 25 valid: kept
    a[15:20, 10:15] = south_west.reshape(5, 5)
    north_east = a[10:15, 15:20].reshape(-1)  # analysis cell lat 3.375, lon 33.375
    north_east[:13] = -9999  # 12 of 25 valid: missing
    a[10:15, 15:20] = north_east.reshape(5, 5)
    return a


def _expected(a: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Block means and valid counts, worked out cell by cell, south to north."""
    window = a[10:20, 10:20][::-1]
    mean, valid = np.full((2, 2), np.nan), np.zeros((2, 2), int)
    for i in range(2):
        for j in range(2):
            block = window[5 * i : 5 * i + 5, 5 * j : 5 * j + 5]
            ok = block > -9999
            valid[i, j] = ok.sum()
            if ok.sum() >= 13:
                mean[i, j] = block[ok].mean()
    return mean, valid


def _write_tif(
    folder: Path, month: str, values: np.ndarray, west: float = WEST
) -> Path:
    import rasterio
    from rasterio.transform import from_origin

    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"chirps-v3.0.{month.replace('-', '.')}.tif"
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=SIZE,
        height=SIZE,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(west, NORTH, 0.05, 0.05),
    ) as dst:
        dst.write(values[None])
    return path


@pytest.fixture
def source(tmp_path):
    folder = tmp_path / "chirps" / "africa_monthly"
    for i, month in enumerate(["1993-01", "1993-02", "1993-03"], start=1):
        _write_tif(folder, month, _raster(i))
    (folder / "chirps-v3.0.1993.01.tif.download.json").write_text("{}")
    return tmp_path / "chirps"


def test_block_means_and_valid_cell_rule(source, tmp_path):
    store = tmp_path / "data" / "store.zarr"
    assert chirps.ingest([source], DOMAIN, store) == 3
    ds = xr.open_zarr(store, consolidated=False)
    assert list(ds["lat"].values) == [3.125, 3.375]
    assert list(ds["lon"].values) == [33.125, 33.375]
    assert [str(t)[:7] for t in ds["time"].values] == ["1993-01", "1993-02", "1993-03"]
    for k in range(3):
        mean, valid = _expected(_raster(k + 1))
        np.testing.assert_allclose(ds["precip"].values[k], mean, rtol=1e-5)
        np.testing.assert_array_equal(ds["valid_cells"].values[k], valid)
    assert ds["valid_cells"].values[0, 0, 0] == 13 and not np.isnan(
        ds["precip"].values[0, 0, 0]
    )
    assert ds["valid_cells"].values[0, 1, 1] == 12 and np.isnan(
        ds["precip"].values[0, 1, 1]
    )


def test_store_opens_lazily(source, tmp_path):
    chirps.ingest([source], DOMAIN, chirps.store_path(DOMAIN, tmp_path))
    ds = chirps.open_chirps(DOMAIN, tmp_path)
    assert isinstance(ds["precip"].data, dask.array.Array)
    assert ds["precip"].dtype == np.float32


def test_only_new_months_are_appended(source, tmp_path):
    store = tmp_path / "store.zarr"
    assert chirps.ingest([source], DOMAIN, store, time_chunk=2) == 3
    first = xr.open_zarr(store, consolidated=False)["precip"].values.copy()
    folder = source / "africa_monthly"
    _write_tif(folder, "1993-04", _raster(4))
    _write_tif(folder, "1993-05", _raster(5))
    assert chirps.ingest([source], DOMAIN, store, time_chunk=2) == 2
    ds = xr.open_zarr(store, consolidated=False)
    assert ds.sizes["time"] == 5
    np.testing.assert_array_equal(ds["precip"].values[:3], first)
    np.testing.assert_allclose(
        ds["precip"].values[4], _expected(_raster(5))[0], rtol=1e-5
    )
    assert len(json.loads(ds.attrs["source_files"])) == 5
    assert chirps.ingest([source], DOMAIN, store, time_chunk=2) == 0


def test_changed_source_file_stops_the_run(source, tmp_path):
    store = tmp_path / "store.zarr"
    chirps.ingest([source], DOMAIN, store)
    _write_tif(source / "africa_monthly", "1993-02", _raster(9))
    with pytest.raises(ValueError, match="changed since it was ingested"):
        chirps.ingest([source], DOMAIN, store)
    assert chirps.ingest([source], DOMAIN, store, rebuild=True) == 3


def test_gap_in_source_months_is_refused(tmp_path):
    folder = tmp_path / "chirps"
    _write_tif(folder, "1993-01", _raster(1))
    _write_tif(folder, "1993-03", _raster(3))
    with pytest.raises(
        ValueError, match="Months missing from the source files: 1993-02"
    ):
        chirps.ingest([folder], DOMAIN, tmp_path / "store.zarr")


def test_misaligned_file_is_refused(tmp_path):
    folder = tmp_path / "chirps"
    _write_tif(folder, "1993-01", _raster(1), west=WEST + 0.02)
    with pytest.raises(ValueError, match="do not line up"):
        chirps.ingest([folder], DOMAIN, tmp_path / "store.zarr")


def test_source_folder_is_unchanged(source, tmp_path):
    before = snapshot([source])
    chirps.ingest([source], DOMAIN, tmp_path / "store.zarr")
    assert compare_snapshots(before, snapshot([source])) == []
    assert not list(source.rglob("*.aux.xml"))


def test_store_inside_source_folder_is_refused(source):
    with pytest.raises(ValueError, match="read-only source folder"):
        chirps.ingest([source], DOMAIN, source / "store.zarr")


def test_the_scheduled_run_extends_a_store_without_its_earlier_files(source, tmp_path):
    """Phase 8: the runner has only the months it downloaded; the store is the
    record of the rest. A file that is present is still checked."""
    store = tmp_path / "store.zarr"
    chirps.ingest([source], DOMAIN, store)
    runner = tmp_path / "runner" / "africa_monthly"
    _write_tif(runner, "1993-04", _raster(4))
    with pytest.raises(ValueError, match="no longer in the source folders"):
        chirps.ingest([runner.parent], DOMAIN, store)
    assert chirps.ingest([runner.parent], DOMAIN, store, absent_ok=True) == 1
    ds = xr.open_zarr(store, consolidated=False)
    assert [str(t)[:7] for t in ds["time"].values][-1] == "1993-04"
    assert len(json.loads(ds.attrs["source_files"])) == 4
    # nothing new: nothing written, and a changed file that is present is refused
    assert chirps.ingest([runner.parent], DOMAIN, store, absent_ok=True) == 0
    _write_tif(runner, "1993-04", _raster(7))
    with pytest.raises(ValueError, match="changed since it was ingested"):
        chirps.ingest([runner.parent], DOMAIN, store, absent_ok=True)
