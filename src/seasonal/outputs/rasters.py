"""Published rasters: Cloud Optimised GeoTIFFs on the analysis grid, and colours.

A layer is a (lat, lon) DataArray on a regular grid of cell centres, as the
Zarr stores hold it. The COG is the master copy of a published layer
(methodology, Packages, file formats and caching): EPSG:4326, one band, its
pixels exactly the analysis cells, north up, NaN (or a given value) where there
is no value.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import rasterio
import rasterio.shutil
import xarray as xr
from rasterio.io import MemoryFile
from rasterio.transform import Affine

CRS = "EPSG:4326"


def resolution(lat: np.ndarray, lon: np.ndarray) -> float:
    """The cell size of a regular, increasing, square grid of cell centres."""
    lat, lon = np.asarray(lat, float), np.asarray(lon, float)
    steps = np.concatenate([np.diff(lat), np.diff(lon)])
    if steps.size == 0 or (steps <= 0).any():
        raise ValueError("lat and lon must be increasing with at least two values")
    res = float(np.median(steps))
    if not np.allclose(steps, res, rtol=0, atol=1e-6 * res):
        raise ValueError("the grid is not regular and square")
    return res


def transform(lat: np.ndarray, lon: np.ndarray) -> Affine:
    """North-up transform whose pixels are the cells of the grid."""
    res = resolution(lat, lon)
    return Affine(
        res, 0.0, float(lon[0]) - res / 2, 0.0, -res, float(lat[-1]) + res / 2
    )


def bounds(lat: np.ndarray, lon: np.ndarray) -> dict[str, float]:
    """Cell edges of the grid."""
    res = resolution(lat, lon)
    return {
        "west": float(lon[0]) - res / 2,
        "south": float(lat[0]) - res / 2,
        "east": float(lon[-1]) + res / 2,
        "north": float(lat[-1]) + res / 2,
    }


def north_up(da: xr.DataArray) -> np.ndarray:
    """(lat, lon) values with the northern row first."""
    da = da.transpose("lat", "lon")
    if (np.diff(da["lat"].values) <= 0).any():
        raise ValueError("lat must be increasing")
    return da.values[::-1]


def write_cog(
    da: xr.DataArray,
    path: Path,
    *,
    dtype: str = "float32",
    nodata: float = np.nan,
    tags: dict[str, str] | None = None,
) -> Path:
    """Write one layer as a Cloud Optimised GeoTIFF, deflate-compressed."""
    lat, lon = da["lat"].values, da["lon"].values
    values = north_up(da)
    if np.issubdtype(np.dtype(dtype), np.integer) and not np.isfinite(values).all():
        raise ValueError("an integer layer must have a value at every cell")
    values = values.astype(dtype)
    profile = {
        "driver": "GTiff",
        "width": lon.size,
        "height": lat.size,
        "count": 1,
        "dtype": dtype,
        "crs": CRS,
        "transform": transform(lat, lon),
        "nodata": nodata,
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with MemoryFile() as mem:
        with mem.open(**profile) as tmp:
            tmp.write(values, 1)
            tmp.update_tags(**(tags or {}))
        with mem.open() as src:
            rasterio.shutil.copy(
                src, path, driver="COG", COMPRESS="DEFLATE", OVERVIEWS="NONE"
            )
    return path


def colourise(
    values: np.ndarray,
    breaks: tuple[float, ...],
    colours: tuple[str, ...],
    grey: np.ndarray | None = None,
    grey_colour: str = "#C9CFCB",
) -> np.ndarray:
    """(4, ...) RGBA uint8 of values classed by breaks; NaN is transparent.

    A value on a break belongs to the class above it. Where grey is True the
    cell takes grey_colour, whatever its value.
    """
    if len(colours) != len(breaks) + 1:
        raise ValueError("need one more colour than breaks")
    values = np.asarray(values, float)
    table = np.array([_rgb(c) for c in colours], dtype=np.uint8)
    classes = np.searchsorted(np.asarray(breaks, float), values, side="right")
    rgba = np.zeros((4, *values.shape), dtype=np.uint8)
    rgba[:3] = np.moveaxis(table[np.clip(classes, 0, len(colours) - 1)], -1, 0)
    rgba[3] = np.where(np.isfinite(values), 255, 0)
    if grey is not None:
        grey = np.asarray(grey, bool)
        rgba[:3, grey] = np.array(_rgb(grey_colour), dtype=np.uint8)[:, None]
        rgba[3, grey] = 255
    rgba[:3, rgba[3] == 0] = 0
    return rgba


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    h = hex_colour.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
