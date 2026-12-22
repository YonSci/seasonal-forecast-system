"""Build the small sample dataset committed in tests/data.

Run as ``python -m seasonal.data.sample --domain <key>``. It takes a few years
of the domain's CHIRPS store and averages blocks of cells to a coarser grid,
with the same valid-cell rule as the ingest. The result is
``tests/data/chirps_sample.zarr``, one chunk per variable.
"""

from __future__ import annotations

import argparse
import datetime as dt
import math
from pathlib import Path

import xarray as xr

from seasonal import config
from seasonal.data.chirps import open_chirps

SAMPLE_PATH = config.REPO_ROOT / "tests" / "data" / "chirps_sample.zarr"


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


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", required=True, help="a key in config/domains.yaml")
    parser.add_argument(
        "--years", type=int, nargs=2, default=(1993, 2004), metavar=("FIRST", "LAST")
    )
    parser.add_argument(
        "--factor", type=int, default=4, help="cells per side of each block"
    )
    args = parser.parse_args(argv)
    config.load_env()
    domain = config.domain(args.domain)
    ds = build_sample(
        open_chirps(domain), tuple(args.years), args.factor, domain.min_valid_fraction
    )
    write_sample(ds)
    print(f"Wrote {SAMPLE_PATH}: {dict(ds.sizes)}")


if __name__ == "__main__":
    main()
