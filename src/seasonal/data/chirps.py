"""CHIRPS v3.0 monthly rainfall: ingest to a Zarr store on the analysis grid.

Run as ``python -m seasonal.data.chirps --domain <key>``. It reads the CHIRPS
v3.0 monthly 0.05 degree GeoTIFFs (``chirps-v3.0.YYYY.MM.tif``) found under
SEASONAL_CHIRPS_DIR and, when present, the months this project downloaded itself
into ``<SEASONAL_DATA_DIR>/raw/chirps_v3/africa_monthly/`` (1981 to 1992). A month
found in both places stops the ingest. It cuts each file to the domain, averages 5 x 5 blocks up to the
0.25 degree analysis grid with xarray ``coarsen``, and writes
``<SEASONAL_DATA_DIR>/zarr/chirps_v3_monthly_<domain>.zarr``.

- A source cell of -9999 is missing. An analysis cell is missing when fewer
  than ``min_valid_fraction`` of its source cells hold data; the number of
  valid source cells is stored as ``valid_cells``.
- Files are read lazily, one month per dask chunk, never the whole record.
- When the store exists, only months after its last month are appended. The
  size and SHA-256 of every source file are stored, and a run stops if an
  ingested file has changed since; rebuild with ``--rebuild``.
- The source folders are read-only: their files are checked before and after.

With ``--preliminary`` it builds instead the preliminary store,
``<SEASONAL_DATA_DIR>/zarr/chirps_v3_prelim_monthly_<domain>.zarr``, from the
CHIRPS v3.0 global preliminary monthly GeoTIFFs downloaded into
``<SEASONAL_DATA_DIR>/raw/chirps_v3/prelim_global_monthly/``
(``python -m seasonal.data.download chirps_prelim``), cut and averaged in the
same way. That store is rewritten whole each time, holds only the months
downloaded, may have gaps, and is never mixed into the final store. It serves
only the observed months of an issue whose final file is not out yet
(methodology, Preliminary CHIRPS, decisions of 2026-12-30).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
from pathlib import Path

import dask
import dask.array as da
import numpy as np
import xarray as xr

from seasonal import config
from seasonal.data.grid import analysis_grid, block_factor, fine_grid
from seasonal.data.readonly import compare_snapshots, snapshot

FILE_PATTERN = re.compile(r"^chirps-v3\.0\.(\d{4})\.(\d{2})\.tif$")
MISSING_VALUE = -9999.0
SOURCE_RESOLUTION = 0.05
TIME_CHUNK = 120


def source_folders(data_dir: Path | None = None, read_only: bool = True) -> list[Path]:
    """The read-only SEASONAL_CHIRPS_DIR folders, plus this project's own downloads.
    The scheduled run, which has no such folder, takes its own downloads only
    (read_only=False)."""
    folders = config.data_folders(config.CHIRPS_DIR_VAR) if read_only else []
    downloaded = (
        (data_dir or config.data_dir()) / "raw" / "chirps_v3" / "africa_monthly"
    )
    if downloaded.is_dir():
        folders.append(downloaded)
    return folders


def store_path(domain: config.Domain, data_dir: Path | None = None) -> Path:
    return (
        (data_dir or config.data_dir())
        / "zarr"
        / f"chirps_v3_monthly_{domain.key}.zarr"
    )


def prelim_folder(data_dir: Path | None = None) -> Path:
    return (
        (data_dir or config.data_dir()) / "raw" / "chirps_v3" / "prelim_global_monthly"
    )


def prelim_store_path(domain: config.Domain, data_dir: Path | None = None) -> Path:
    return (
        (data_dir or config.data_dir())
        / "zarr"
        / f"chirps_v3_prelim_monthly_{domain.key}.zarr"
    )


def open_preliminary(
    domain: config.Domain, data_dir: Path | None = None
) -> xr.Dataset | None:
    """The preliminary CHIRPS store of a domain, or None when there is none."""
    path = prelim_store_path(domain, data_dir)
    if not path.exists():
        return None
    return xr.open_zarr(path, chunks={}, consolidated=False)


def ingest_preliminary(folder: Path, domain: config.Domain, store: Path) -> int:
    """Rewrite the preliminary store from every file in folder; returns its months."""
    sources = find_sources([folder])
    if not sources:
        raise FileNotFoundError(
            f"No chirps-v3.0.YYYY.MM.tif files under {folder}. Run: "
            "python -m seasonal.data.download chirps_prelim --first YYYY-MM --last YYYY-MM"
        )
    ds = to_analysis_grid(_lazy_fine(sources, domain), domain)
    ds = ds.chunk({"time": 1, "lat": -1, "lon": -1})
    files = [
        {"name": p.name, "bytes": p.stat().st_size, "sha256": _sha256(p)}
        for _, p in sources
    ]
    ds.attrs = _attrs(domain, files) | {
        "title": f"CHIRPS v3.0 preliminary monthly precipitation on the "
        f"{domain.resolution} degree {domain.name} grid",
        "source": "CHIRPS v3.0 monthly, preliminary, global, 0.05 degree GeoTIFF "
        "(prelim/monthly/global/tifs/chirps-v3.0.YYYY.MM.tif)",
    }
    if store.exists():
        shutil.rmtree(store)
    ds.to_zarr(store, mode="w", consolidated=False)
    return len(sources)


def open_chirps(domain: config.Domain, data_dir: Path | None = None) -> xr.Dataset:
    """The CHIRPS store of a domain, opened lazily with dask."""
    path = store_path(domain, data_dir)
    if not path.exists():
        raise FileNotFoundError(
            f"No CHIRPS store at {path}. Run: python -m seasonal.data.chirps --domain {domain.key}"
        )
    return xr.open_zarr(path, chunks={}, consolidated=False)


def find_sources(folders: list[Path]) -> list[tuple[np.datetime64, Path]]:
    """(month, path) of every CHIRPS v3.0 monthly GeoTIFF, sorted by month."""
    found: dict[np.datetime64, Path] = {}
    for root in folders:
        for dirpath, _, names in os.walk(root):
            for name in names:
                m = FILE_PATTERN.match(name)
                if not m:
                    continue
                month = np.datetime64(f"{m.group(1)}-{m.group(2)}", "M")
                path = Path(dirpath) / name
                if month in found:
                    raise ValueError(
                        f"Two CHIRPS files for {month}: {found[month]} and {path}"
                    )
                found[month] = path
    return sorted(found.items())


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _window(path: Path, domain: config.Domain):
    import rasterio
    from rasterio.windows import Window, from_bounds

    with rasterio.Env(GDAL_PAM_ENABLED="NO"), rasterio.open(path) as r:
        if (
            abs(r.res[0] - SOURCE_RESOLUTION) > 1e-6
            or abs(r.res[1] - SOURCE_RESOLUTION) > 1e-6
        ):
            raise ValueError(
                f"{path.name}: resolution {r.res}, expected {SOURCE_RESOLUTION}"
            )
        w = from_bounds(
            domain.west, domain.south, domain.east, domain.north, r.transform
        )
        offsets = (w.col_off, w.row_off, w.width, w.height)
        if any(abs(v - round(v)) > 1e-3 for v in offsets):
            raise ValueError(
                f"{path.name}: its cells do not line up with the domain bounds."
            )
        col, row, width, height = (round(v) for v in offsets)
        if col < 0 or row < 0 or col + width > r.width or row + height > r.height:
            raise ValueError(f"{path.name}: the domain reaches outside the file.")
        return Window(col, row, width, height)


def _read(path: str, domain: config.Domain) -> np.ndarray:
    """The domain window of one file, south to north, missing as NaN."""
    import rasterio

    window = _window(Path(path), domain)
    with rasterio.Env(GDAL_PAM_ENABLED="NO"), rasterio.open(path) as r:
        a = r.read(1, window=window).astype("float32")
    a[a <= MISSING_VALUE + 0.5] = np.nan
    return a[::-1]  # raster rows run north to south


def _lazy_fine(
    sources: list[tuple[np.datetime64, Path]], domain: config.Domain
) -> xr.DataArray:
    lat, lon = fine_grid(domain, SOURCE_RESOLUTION)
    months = [
        da.from_delayed(
            dask.delayed(_read)(str(p), domain), (lat.size, lon.size), np.float32
        )
        for _, p in sources
    ]
    time = np.array([m for m, _ in sources]).astype("datetime64[ns]")
    return xr.DataArray(
        da.stack(months),
        dims=("time", "lat", "lon"),
        coords={"time": time, "lat": lat, "lon": lon},
    )


def to_analysis_grid(fine: xr.DataArray, domain: config.Domain) -> xr.Dataset:
    """Block means of the fine cells on the analysis grid, with the valid-cell rule."""
    f = block_factor(SOURCE_RESOLUTION, domain)
    blocks = fine.coarsen(lat=f, lon=f)
    valid = blocks.count()
    need = math.ceil(domain.min_valid_fraction * f * f - 1e-9)
    precip = blocks.mean(skipna=True).where(valid >= need)
    lat, lon = analysis_grid(domain)
    precip = precip.assign_coords(lat=lat, lon=lon).astype("float32")
    valid = valid.assign_coords(lat=lat, lon=lon).astype("uint8")
    precip.attrs = {
        "units": "mm",
        "long_name": "monthly precipitation total",
        "cell_methods": f"area: mean of valid {SOURCE_RESOLUTION} degree cells",
    }
    valid.attrs = {
        "long_name": f"valid {SOURCE_RESOLUTION} degree cells in the cell (of {f * f})",
        "min_needed": need,
    }
    return xr.Dataset({"precip": precip, "valid_cells": valid})


def _attrs(domain: config.Domain, files: list[dict]) -> dict:
    return {
        "title": f"CHIRPS v3.0 monthly precipitation on the {domain.resolution} degree {domain.name} grid",
        "source": "CHIRPS v3.0 monthly, final, Africa, 0.05 degree GeoTIFF (chirps-v3.0.YYYY.MM.tif)",
        "domain": domain.key,
        "bounds_south_north_west_east": [
            domain.south,
            domain.north,
            domain.west,
            domain.east,
        ],
        "aggregation": (
            f"mean of the valid {SOURCE_RESOLUTION} degree cells in each {domain.resolution} degree cell; "
            f"missing when fewer than {domain.min_valid_fraction:g} of them are valid; "
            f"source value {MISSING_VALUE:g} is missing"
        ),
        "source_files": json.dumps(files),
    }


def _chunks(n_existing: int, n_new: int, chunk: int) -> tuple[int, ...]:
    """Time chunks for new months so that they line up with the store's chunks."""
    sizes = []
    first = (chunk - n_existing % chunk) % chunk
    if first:
        sizes.append(min(first, n_new))
    rest = n_new - sum(sizes)
    sizes += [chunk] * (rest // chunk) + ([rest % chunk] if rest % chunk else [])
    return tuple(sizes)


def ingest(
    source_dirs: list[Path],
    domain: config.Domain,
    store: Path,
    rebuild: bool = False,
    time_chunk: int = TIME_CHUNK,
    absent_ok: bool = False,
) -> int:
    """Write or extend the store; returns the number of months written.

    absent_ok: a file the store was built from may be absent from the source
    folders (the scheduled run has only the months it downloaded itself); the
    store is then the record of it. A file that is present is still checked
    against its record (decision of 2027-01-02)."""
    for folder in source_dirs:
        if store.resolve().is_relative_to(folder.resolve()):
            raise ValueError(
                f"The store would be written inside a read-only source folder: {store}"
            )
    before = snapshot(source_dirs)
    sources = find_sources(source_dirs)
    if not sources and absent_ok and store.exists():
        return 0
    if not sources:
        raise FileNotFoundError(f"No chirps-v3.0.YYYY.MM.tif files under {source_dirs}")
    if rebuild and store.exists():
        shutil.rmtree(store)

    recorded: list[dict] = []
    if store.exists():
        existing = xr.open_zarr(store, chunks={}, consolidated=False)
        recorded = json.loads(existing.attrs["source_files"])
        done = set(existing["time"].values.astype("datetime64[M]"))
        last = max(done)
        by_name = {p.name: p for _, p in sources}
        for rec in recorded:
            path = by_name.get(rec["name"])
            if path is None and absent_ok:
                continue
            if path is None:
                raise ValueError(
                    f"{rec['name']} was ingested but is no longer in the source folders."
                )
            if path.stat().st_size != rec["bytes"] or _sha256(path) != rec["sha256"]:
                raise ValueError(
                    f"{rec['name']} changed since it was ingested. Run again with --rebuild."
                )
        new = [(m, p) for m, p in sources if m not in done]
        early = [m for m, _ in new if m < last]
        if early:
            raise ValueError(
                f"Months before the store's last month {last} are not in the store: "
                f"{', '.join(str(m) for m in early)}. Run again with --rebuild."
            )
        n_existing = existing.sizes["time"]
    else:
        new, n_existing, last = sources, 0, None

    if new:
        months = [m for m, _ in new]
        start = months[0] if last is None else last + np.timedelta64(1, "M")
        gaps = sorted(
            set(np.arange(start, months[-1] + np.timedelta64(1, "M"))) - set(months)
        )
        if gaps:
            raise ValueError(
                f"Months missing from the source files: {', '.join(str(g) for g in gaps)}"
            )
        ds = to_analysis_grid(_lazy_fine(new, domain), domain)
        ds = ds.chunk(
            {"time": _chunks(n_existing, len(new), time_chunk), "lat": -1, "lon": -1}
        )
        files = recorded + [
            {"name": p.name, "bytes": p.stat().st_size, "sha256": _sha256(p)}
            for _, p in new
        ]
        ds.attrs = _attrs(domain, files)
        if n_existing:
            ds.to_zarr(store, mode="a", append_dim="time", consolidated=False)
            import zarr

            zarr.open_group(store, mode="r+").attrs.update(ds.attrs)
        else:
            encoding = {
                v: {"chunks": (time_chunk, ds.sizes["lat"], ds.sizes["lon"])}
                for v in ds.data_vars
            }
            ds.to_zarr(store, mode="w", encoding=encoding, consolidated=False)

    changes = compare_snapshots(before, snapshot(source_dirs))
    if changes:
        raise RuntimeError(
            "The CHIRPS source folders changed during the ingest:\n"
            + "\n".join(changes)
        )
    return len(new)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", required=True, help="a key in config/domains.yaml")
    parser.add_argument(
        "--rebuild", action="store_true", help="rewrite the store from scratch"
    )
    parser.add_argument(
        "--preliminary",
        action="store_true",
        help="build the preliminary store from the downloaded preliminary files",
    )
    args = parser.parse_args(argv)
    config.load_env()
    domain = config.domain(args.domain)
    if args.preliminary:
        store = prelim_store_path(domain)
        n = ingest_preliminary(prelim_folder(), domain, store)
        months = [str(v)[:7] for v in open_preliminary(domain)["time"].values]
        print(f"{store}: {n} preliminary months: {', '.join(months)}")
        return
    store = store_path(domain)
    n = ingest(source_folders(), domain, store, rebuild=args.rebuild)
    ds = open_chirps(domain)
    first, last = (str(v)[:7] for v in ds["time"].values[[0, -1]])
    print(
        f"{store}: {n} months written; holds {ds.sizes['time']} months, {first} to {last}"
    )


if __name__ == "__main__":
    main()
