"""Monthly predictor indices from the ERSST and ERA5 stores.

Run as ``python -m seasonal.predictors.indices``. It computes every predictor
defined in ``config/predictors.yaml`` for every month the stores hold and
writes ``<SEASONAL_DATA_DIR>/predictors/indices_monthly.parquet`` (a ``month``
column and one column per predictor, raw values in the predictor's units),
with ``indices_monthly.json`` beside it recording the definitions and sources.

The definitions are fixed (decision of 2026-12-22) and applied as written:

- A cell belongs to a box when its centre lies inside, edges included. Boxes
  use signed longitudes; a box whose west edge is greater than its east edge
  crosses the date line.
- Area means are weighted by the cosine of latitude. SST means use sea cells
  only: the cells that hold SST in every month of the record. A box cell that
  holds SST in some months but not others stops the run, as does any missing
  ERA5 value.
- ``box_difference`` is the first box mean minus the second.
- ``max_latitude`` averages the zonal wind over the longitude band first and
  takes the latitude of the maximum within the latitude range, on the field's
  own grid.
- No anomalies or standardisation here: predictors are standardised inside the
  cross-validation loop, from the training years only.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import polars as pl
import xarray as xr

from seasonal import config

EDGE = 1e-6


def _lon_mask(lon: xr.DataArray, west: float, east: float) -> xr.DataArray:
    if west <= east:
        return (lon >= west - EDGE) & (lon <= east + EDGE)
    return (lon >= west - EDGE) | (lon <= east + EDGE)  # crosses the date line


def select_box(da: xr.DataArray, box: dict) -> xr.DataArray:
    lat_ok = (da["lat"] >= box["south"] - EDGE) & (da["lat"] <= box["north"] + EDGE)
    lon_ok = _lon_mask(da["lon"], box["west"], box["east"])
    out = da.isel(lat=np.flatnonzero(lat_ok.values), lon=np.flatnonzero(lon_ok.values))
    if out.sizes["lat"] == 0 or out.sizes["lon"] == 0:
        raise ValueError(f"No grid cell centre lies inside the box {box}")
    return out


def box_mean(da: xr.DataArray, box: dict, sea_only: bool = False) -> xr.DataArray:
    """Cosine-of-latitude weighted mean over the box, one value per month."""
    cells = select_box(da, box).load()
    valid_always = cells.notnull().all("time")
    valid_sometimes = cells.notnull().any("time")
    if sea_only:
        partial = valid_sometimes & ~valid_always
        if bool(partial.any()):
            raise ValueError(
                f"{int(partial.sum())} cells in box {box} hold data in some months only"
            )
        if not bool(valid_always.any()):
            raise ValueError(f"No sea cell in box {box}")
    elif not bool(valid_always.all()):
        raise ValueError(f"Missing values in box {box}")
    weights = np.cos(np.deg2rad(cells["lat"])) * valid_always
    out = (cells.where(valid_always) * weights).sum(["lat", "lon"]) / weights.sum()
    out.attrs = {"cells": int(valid_always.sum())}
    return out


def max_latitude(da: xr.DataArray, lon_band: dict, lat_range: dict) -> xr.DataArray:
    """Latitude of the maximum of the band-mean field, one value per month."""
    band = select_box(
        da,
        {
            "south": lat_range["south"],
            "north": lat_range["north"],
            "west": lon_band["west"],
            "east": lon_band["east"],
        },
    ).load()
    if bool(band.isnull().any()):
        raise ValueError("Missing values in the jet band")
    profile = band.mean("lon")
    return profile.idxmax("lat")


def compute(definition: dict, field: xr.DataArray) -> xr.DataArray:
    sea_only = definition["field"] == "ersst"
    kind = definition["kind"]
    if kind == "box_mean":
        return box_mean(field, definition["box"], sea_only)
    if kind == "box_difference":
        return box_mean(field, definition["first"], sea_only) - box_mean(
            field, definition["second"], sea_only
        )
    if kind == "max_latitude":
        return max_latitude(field, definition["lon_band"], definition["lat_range"])
    raise ValueError(f"Unknown predictor kind '{kind}'")


def load_fields(data_dir: Path | None = None) -> dict[str, xr.DataArray]:
    from seasonal.data.era5 import open_era5
    from seasonal.data.ersst import open_ersst

    return {
        "ersst": open_ersst(data_dir)["sst"],
        "era5_u": open_era5("pl", data_dir)["u"],
        "era5_msl": open_era5("sl", data_dir)["msl"],
    }


def field_for(definition: dict, fields: dict[str, xr.DataArray]) -> xr.DataArray:
    field = fields[definition["field"]]
    if "level" in definition:
        field = field.sel(level=definition["level"])
    return field


def monthly_indices(
    definitions: dict[str, dict], fields: dict[str, xr.DataArray]
) -> pl.DataFrame:
    series = {
        key: compute(d, field_for(d, fields)).drop_vars("level", errors="ignore")
        for key, d in definitions.items()
    }
    joined = xr.Dataset(series)  # outer join on month; gaps stay as nulls
    months = joined["time"].values.astype("datetime64[D]")
    columns = {"month": months}
    columns.update({key: joined[key].values.astype("float64") for key in definitions})
    return pl.DataFrame(columns).with_columns(pl.col("month").cast(pl.Date))


def new_rows(
    definitions: dict[str, dict],
    fields: dict[str, xr.DataArray],
    months: list[str],
) -> pl.DataFrame:
    """The table rows of the given months ('YYYY-MM'), computed as the whole
    table is (the scheduled run, phase 9). The ERSST field must hold the
    whole record up to the last of them, because an SST mean uses the cells
    that hold SST in every month of the record; the ERA5 fields need hold
    only those months. Every value must be there."""
    table = monthly_indices(definitions, fields)
    wanted = [np.datetime64(m, "D") for m in months]
    rows = table.filter(pl.col("month").is_in(wanted)).sort("month")
    found = [str(np.datetime64(d, "M")) for d in rows["month"].to_list()]
    if found != list(months):
        raise ValueError(f"the fields give the months {found}, not {list(months)}")
    # a gap in a field is NaN after the join, not null: count both
    values = rows.drop("month").to_numpy()
    bad = [c for c, ok in zip(rows.columns[1:], np.isfinite(values).all(0)) if not ok]
    if bad:
        raise ValueError(f"missing predictor values in {months}: {bad}")
    return rows


def extend(table: pl.DataFrame, rows: pl.DataFrame) -> pl.DataFrame:
    """The table with rows added after its last month, without a gap. The
    rows already there are kept as they are: they are the hindcasts' values."""
    if rows.columns != table.columns:
        raise ValueError("the new rows have other columns than the table")
    last = np.datetime64(table["month"][-1], "M")
    one = np.timedelta64(1, "M")
    months = [np.datetime64(d, "M") for d in rows["month"].to_list()]
    expected = list(np.arange(last + one, last + one * (len(months) + 1)))
    if months != expected:
        raise ValueError(
            f"new months {[str(m) for m in months]} do not follow {last} without a gap"
        )
    return pl.concat([table, rows])


def output_paths(data_dir: Path | None = None) -> tuple[Path, Path]:
    folder = (data_dir or config.data_dir()) / "predictors"
    return folder / "indices_monthly.parquet", folder / "indices_monthly.json"


def main(argv: list[str] | None = None) -> None:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args(argv)
    config.load_env()
    settings = config.predictor_settings()
    fields = load_fields()
    table = monthly_indices(settings["predictors"], fields)
    parquet, sidecar = output_paths()
    parquet.parent.mkdir(parents=True, exist_ok=True)
    table.write_parquet(parquet)
    from seasonal.data.era5 import open_era5
    from seasonal.data.ersst import open_ersst

    stores = {
        "ersst": open_ersst(),
        "era5_u": open_era5("pl"),
        "era5_msl": open_era5("sl"),
    }
    sources = {
        key: {k: ds.attrs.get(k) for k in ("source", "first_month", "last_month")}
        for key, ds in stores.items()
    }
    sidecar.write_text(
        json.dumps(
            {
                "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
                "definitions": settings["predictors"],
                "sources": sources,
            },
            indent=1,
        )
    )
    first, last = table["month"][0], table["month"][-1]
    print(f"wrote {parquet}: {table.height} months, {first} to {last}")
    # a month a field lacks is NaN after the join: count it with the nulls
    values = table.drop("month").to_numpy()
    gaps = {
        c: int(n) for c, n in zip(table.columns[1:], (~np.isfinite(values)).sum(0)) if n
    }
    print(f"missing values: {gaps or 'none'}")


if __name__ == "__main__":
    main()
