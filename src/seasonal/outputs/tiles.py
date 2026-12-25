"""Pre-rendered map tiles: one PMTiles file per published layer.

The coloured grid is enlarged by whole cells (nearest neighbour) until it is a
little finer than the tile resolution one zoom below the maximum, so that GDAL's
MBTiles driver, asked for the zoom just above, writes the maximum zoom with
sharp cell edges. Lower zooms are added as nearest-neighbour overviews. The
MBTiles file is then converted to PMTiles with the pmtiles package and removed.

MapLibre reads the PMTiles file straight from storage by range requests; beyond
the maximum zoom it enlarges the tiles, which stays sharp with nearest
resampling (methodology, Frontend).
"""

from __future__ import annotations

import math
import sqlite3
from pathlib import Path

import numpy as np
import rasterio
import rasterio.shutil
from pmtiles.convert import mbtiles_to_pmtiles
from rasterio.enums import Resampling
from rasterio.io import MemoryFile

from seasonal.outputs.rasters import CRS, resolution, transform

TILE_SIZE = 256


def tile_resolution_deg(zoom: int) -> float:
    """Degrees of longitude per tile pixel at the equator."""
    return 360.0 / (TILE_SIZE * 2**zoom)


def enlargement(res: float, max_zoom: int) -> int:
    """Whole-cell enlargement that puts the grid between zooms max_zoom - 1 and max_zoom."""
    f = max(1, math.ceil(res / tile_resolution_deg(max_zoom - 1)))
    if res / f <= tile_resolution_deg(max_zoom):
        raise ValueError(
            f"the grid ({res} degrees) is already finer than zoom {max_zoom}"
        )
    return f


def write_pmtiles(
    rgba: np.ndarray,
    lat: np.ndarray,
    lon: np.ndarray,
    path: Path,
    max_zoom: int,
    name: str,
) -> dict:
    """Write (4, lat, lon) RGBA, lat increasing, as PNG raster PMTiles.

    Returns the zoom range and tile count written.
    """
    if rgba.shape != (4, lat.size, lon.size) or rgba.dtype != np.uint8:
        raise ValueError("rgba must be uint8 of shape (4, lat, lon)")
    res = resolution(lat, lon)
    f = enlargement(res, max_zoom)
    big = rgba[:, ::-1].repeat(f, axis=1).repeat(f, axis=2)  # north up, enlarged
    t = transform(lat, lon) @ rasterio.Affine.scale(1.0 / f)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    mbtiles = path.with_suffix(".mbtiles")
    mbtiles.unlink(missing_ok=True)
    profile = {
        "driver": "GTiff",
        "width": big.shape[2],
        "height": big.shape[1],
        "count": 4,
        "dtype": "uint8",
        "crs": CRS,
        "transform": t,
        "photometric": "RGB",
        "alpha": "YES",
    }
    try:
        with MemoryFile() as mem:
            with mem.open(**profile) as tmp:
                tmp.write(big)
            with mem.open() as src:
                rasterio.shutil.copy(
                    src,
                    mbtiles,
                    driver="MBTiles",
                    TILE_FORMAT="PNG",
                    RESAMPLING="NEAREST",
                    ZOOM_LEVEL_STRATEGY="UPPER",
                    NAME=name,
                    DESCRIPTION=name,
                )
        with rasterio.open(mbtiles, "r+") as dst:
            # one zoom per halving, while the larger side keeps half a tile or more
            side = max(dst.width, dst.height)
            levels = [2**i for i in range(1, max_zoom) if side / 2**i >= TILE_SIZE / 2]
            if levels:
                dst.build_overviews(levels, Resampling.nearest)
        with sqlite3.connect(mbtiles) as conn:
            zooms = conn.execute(
                "SELECT zoom_level, count(*) FROM tiles GROUP BY zoom_level"
            ).fetchall()
        conn.close()
        top = max(z for z, _ in zooms)
        if top != max_zoom:
            raise RuntimeError(f"GDAL wrote zoom {top}, not the zoom {max_zoom} asked")
        path.unlink(missing_ok=True)
        mbtiles_to_pmtiles(str(mbtiles), str(path), None)
    finally:
        mbtiles.unlink(missing_ok=True)
    return {
        "min_zoom": min(z for z, _ in zooms),
        "max_zoom": top,
        "tiles": int(sum(n for _, n in zooms)),
        "enlargement": f,
    }
