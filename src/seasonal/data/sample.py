"""Build the small sample dataset committed in tests/data.

Run as ``python -m seasonal.data.sample --domain <key>``. It takes a few years
of the domain's CHIRPS store and averages blocks of cells to a coarser grid,
with the same valid-cell rule as the ingest. The result is
``tests/data/chirps_sample.zarr``, one chunk per variable.

It also writes ``tests/data/country_mask_sample.zarr``: the country area
fraction and mask on the same coarse grid, from the geoBoundaries border
(ODbL 1.0, see tests/data/README.md).

And ``tests/data/indices_sample.parquet``: the monthly predictor indices of
``python -m seasonal.predictors.indices`` from the December before the first
sample year to the end of the last, unchanged.

And ``tests/data/ersst_sample.zarr``: the ERSST v5 values of the CCA box
(``config/models.yaml``) in the Decembers before the sample seasons, at every
``step``-th cell of the 2 degree grid, values unchanged (public domain).

``--only`` rebuilds one of the four files and leaves the others as they are.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import json
import math
from pathlib import Path

import polars as pl
import xarray as xr

from seasonal import config
from seasonal.data import mask
from seasonal.data.chirps import open_chirps
from seasonal.data.ersst import open_ersst
from seasonal.predictors import indices

SAMPLE_PATH = config.REPO_ROOT / "tests" / "data" / "chirps_sample.zarr"
MASK_SAMPLE_PATH = config.REPO_ROOT / "tests" / "data" / "country_mask_sample.zarr"
INDEX_SAMPLE_PATH = config.REPO_ROOT / "tests" / "data" / "indices_sample.parquet"
ERSST_SAMPLE_PATH = config.REPO_ROOT / "tests" / "data" / "ersst_sample.zarr"
PARTS = ("chirps", "mask", "indices", "ersst")


def build_sample(
    store: xr.Dataset, years: tuple[int, int], factor: int, min_valid_fraction: float
) -> xr.Dataset:
    """Months of the given years, with factor x factor blocks of cells averaged."""
    y0, y1 = years
    precip = store["precip"].sel(time=slice(f"{y0}-01", f"{y1}-12"))
    blocks = precip.coarsen(lat=factor, lon=factor, boundary="exact")
    valid = blocks.count()
    need = math.ceil(min_valid_fraction * factor * factor - 1e-9)
    sample = blocks.mean(skipna=True).where(valid >= need).astype("float32")
    sample.attrs = dict(store["precip"].attrs)
    sample.attrs["cell_methods"] = (
        f"area: mean of valid cells of the CHIRPS store, {factor} x {factor} blocks; "
        f"missing when fewer than {need} of {factor * factor} are valid"
    )
    ds = sample.to_dataset(name="precip")
    ds.attrs = {
        "title": "Sample of CHIRPS v3.0 monthly precipitation for tests",
        "source": store.attrs.get("title", ""),
        "domain": store.attrs.get("domain", ""),
        "years": [y0, y1],
        "block_factor": factor,
        "created_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "built_by": "python -m seasonal.data.sample",
    }
    return ds


def write_sample(ds: xr.Dataset, path: Path = SAMPLE_PATH) -> None:
    ds = ds.chunk({"time": -1, "lat": -1, "lon": -1})
    encoding = {"precip": {"chunks": tuple(ds["precip"].shape)}}
    ds.to_zarr(path, mode="w", encoding=encoding, consolidated=False)


def build_mask_sample(domain: config.Domain, factor: int) -> xr.Dataset:
    """The country mask computed directly on the coarse sample grid."""
    coarse = dataclasses.replace(domain, resolution=domain.resolution * factor)
    features = json.loads(mask.boundary_file(domain).read_text())["features"]
    fraction = mask.area_fraction([f["geometry"] for f in features], coarse)
    inside = fraction >= domain.country_mask.min_area_fraction
    ds = xr.Dataset({"country_fraction": fraction, "inside_country": inside})
    ds.attrs = {
        "title": "Sample country mask for tests",
        "boundary": f"{mask.GEOBOUNDARIES}, {domain.country_mask.iso3}",
        "licence": "ODbL 1.0; derived from geoBoundaries (www.geoboundaries.org)",
        "resolution_deg": coarse.resolution,
        "built_by": "python -m seasonal.data.sample",
    }
    return ds


def build_index_sample(table: pl.DataFrame, years: tuple[int, int]) -> pl.DataFrame:
    """Rows from December of the year before the first to December of the last."""
    y0, y1 = years
    first, last = dt.date(y0 - 1, 12, 1), dt.date(y1, 12, 1)
    sample = table.filter(pl.col("month").is_between(first, last))
    expected = (y1 - y0 + 1) * 12 + 1
    if sample.height != expected:
        raise ValueError(
            f"index table holds {sample.height} of {expected} months {first} to {last}"
        )
    return sample


def build_ersst_sample(
    sst: xr.DataArray, box: dict, years: tuple[int, int], step: int
) -> xr.Dataset:
    """Decembers before the seasons y0 to y1, every step-th cell of the box."""
    y0, y1 = years
    region = indices.select_box(sst, box)
    region = region.isel(lat=slice(None, None, step), lon=slice(None, None, step))
    months = [f"{y}-12" for y in range(y0 - 1, y1)]
    picked = xr.concat([region.sel(time=m) for m in months], dim="time")
    if picked.sizes["time"] != len(months):
        raise ValueError(f"ERSST store lacks some of the months {months}")
    ds = picked.astype("float32").to_dataset(name="sst")
    ds["sst"].attrs = dict(sst.attrs)
    ds.attrs = {
        "title": "Sample of NOAA ERSST v5 December SST for tests",
        "box": json.dumps(box),
        "step": step,
        "note": "values unchanged; every step-th cell of the 2 degree grid",
        "built_by": "python -m seasonal.data.sample",
    }
    return ds.chunk({"time": -1, "lat": -1, "lon": -1})


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", required=True, help="a key in config/domains.yaml")
    parser.add_argument(
        "--years", type=int, nargs=2, default=(1993, 2004), metavar=("FIRST", "LAST")
    )
    parser.add_argument(
        "--factor", type=int, default=4, help="cells per side of each block"
    )
    parser.add_argument(
        "--ersst-step", type=int, default=2, help="every n-th ERSST cell of the box"
    )
    parser.add_argument("--only", choices=PARTS, help="rebuild one file only")
    args = parser.parse_args(argv)
    config.load_env()
    domain = config.domain(args.domain)
    years = tuple(args.years)
    parts = [args.only] if args.only else list(PARTS)
    if "chirps" in parts:
        ds = build_sample(
            open_chirps(domain), years, args.factor, domain.min_valid_fraction
        )
        write_sample(ds)
        print(f"Wrote {SAMPLE_PATH}: {dict(ds.sizes)}")
    if "mask" in parts:
        masks = build_mask_sample(domain, args.factor)
        masks.to_zarr(MASK_SAMPLE_PATH, mode="w", consolidated=False)
        print(
            f"Wrote {MASK_SAMPLE_PATH}: {int(masks['inside_country'].sum())} of "
            f"{masks['inside_country'].size} cells inside"
        )
    if "indices" in parts:
        parquet, _ = indices.output_paths()
        if not parquet.exists():
            raise FileNotFoundError(
                f"{parquet} is missing: run python -m seasonal.predictors.indices first"
            )
        table = build_index_sample(pl.read_parquet(parquet), years)
        table.write_parquet(INDEX_SAMPLE_PATH)
        print(
            f"Wrote {INDEX_SAMPLE_PATH}: {table.height} months, "
            f"{table.width - 1} indices"
        )
    if "ersst" in parts:
        box = config.cca_settings().sst_box
        sst = build_ersst_sample(open_ersst()["sst"], box, years, args.ersst_step)
        sst.to_zarr(ERSST_SAMPLE_PATH, mode="w", consolidated=False)
        print(f"Wrote {ERSST_SAMPLE_PATH}: {dict(sst.sizes)}")


if __name__ == "__main__":
    main()
