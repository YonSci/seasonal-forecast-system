"""Publish one forecast of the EOF baseline as maps, point values and metadata.

Run as::

    python -m seasonal.outputs.publish --domain <key> --season <key> \\
        --target <season|sub-season key> --year <season year> \\
        [--start-month M] --status demonstration

The model is trained on every season before ``--year`` and its categories come
from the fixed tercile reference period of the season (decision of 2026-12-22).
Cells where the cross-validated skill of the same model, target and issue is
at or below the threshold of ``config/maps.yaml`` have no reliable forecast:
their forecast values are withheld and they are drawn grey (decision of
2026-12-25). Cells of the country masked as dry are outside the season.

Writes, under ``<SEASONAL_DATA_DIR>/outputs/published/<domain>/<season>/
<issue YYYY-MM>/<target>/``:

- ``<layer>.tif``: one COG per layer of ``config/maps.yaml``, and ``status.tif``;
- ``<layer>.pmtiles``: the coloured map tiles of each layer;
- ``points.parquet``: the values of every cell of the country, for point queries;
- ``status.geojson``: outlines of the cells outside the season or with no
  reliable forecast, for the map's texture over them;
- ``metadata.json``: codes, legends, file names and the summary; no display text;
- ``archive/fit.json`` and ``archive/forecast.zarr``: everything fitted, and the
  forecast before the skill mask.

and ``published/<domain>/outline.geojson``, the national border drawn on the
map (the geoBoundaries ADM0 polygon of the country mask, decision of
2026-12-25), and rewrites ``published/catalog.json``, the list of published
forecasts.

Only demonstrations are written in this phase. A forecast already published
with another status is never overwritten (CLAUDE.md, rule 11).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import time
from pathlib import Path

import numpy as np
import polars as pl
import xarray as xr
from rasterio.features import shapes

from seasonal import config
from seasonal.data import mask
from seasonal.data.chirps import open_chirps
from seasonal.data.targets import season_totals, target_months
from seasonal.models import eof_baseline as eof
from seasonal.models.run_heldout import (
    _git_commit,
    assemble,
    check_no_observed_part,
    predictor_month,
    predictor_rows,
    record,
)
from seasonal.outputs import rasters, tiles
from seasonal.predictors import indices
from seasonal.validation import run_skill

MODEL = "eof_baseline"
SCHEMA = 1
STATUSES = ("demonstration",)  # issued forecasts and their archive come with phase 8
STATUS_CODES = {"outside_season": 1, "no_reliable_forecast": 2, "forecast": 3}
STATUS_NODATA = 0  # outside the country
CATEGORIES = ("below", "near", "above")
POINT_COLUMNS = (
    "percent_of_normal",
    "prob_below",
    "prob_near",
    "prob_above",
    "median_mm",
    "normal_mm",
    "tercile_lower_mm",
    "tercile_upper_mm",
    "rpss",
)
WITHHELD = (  # forecast values withheld where there is no reliable forecast
    "percent_of_normal",
    "prob_below",
    "prob_near",
    "prob_above",
    "median_mm",
    "most_likely",
)


def published_root() -> Path:
    return config.data_dir() / "outputs" / "published"


def issue_label(season_year: int, start_month: int) -> str:
    return f"{season_year:04d}-{start_month:02d}"


def published_dir(
    root: Path, domain: str, season: str, issue: str, target: str
) -> Path:
    return root / domain / season / issue / target


def load_skill(
    domain: str,
    season: str,
    target: str,
    start_month: int,
    maps: config.MapSettings,
) -> tuple[xr.DataArray, dict]:
    """The skill score grid of the model's hindcast, and where it came from."""
    folder = run_skill.output_dir(MODEL, domain, season, target, start_month)
    store, summary = folder / f"skill_{maps.skill_period}.zarr", folder / "skill.json"
    if not store.exists() or not summary.is_file():
        raise FileNotFoundError(
            f"no hindcast skill at {folder}: run python -m seasonal.validation.run_skill "
            f"--domain {domain} --season {season} --target {target} --model {MODEL} "
            f"--start-month {start_month}"
        )
    info = json.loads(summary.read_text())
    score = xr.open_zarr(store, consolidated=False)[maps.skill_score].load()
    period = info["periods"][maps.skill_period]
    source = {
        "model": info["model"],
        "score": maps.skill_score,
        "period": maps.skill_period,
        "years": list(period["years"]),
        "greater_than": maps.skill_greater_than,
        "hindcast_created_utc": info["created_utc"],
        "hindcast_code_commit": info["code_commit"],
        "path": store.relative_to(config.data_dir()).as_posix(),
    }
    return score, source


def build_fields(
    issue: eof.Issue,
    cells: eof.Cells,
    inside_country: xr.DataArray,
    score: xr.DataArray,
    greater_than: float,
) -> xr.Dataset:
    """The published grids: status, forecast values (withheld where unreliable) and skill."""
    lead: dict[str, np.ndarray] = {}
    if (issue.normal_mm <= 0).any():
        raise ValueError("the reference median is zero at a cell of the forecast area")
    s = cells.take(score)
    if not np.isfinite(s).all():
        raise ValueError(
            "the skill store has no score at some cells of the forecast area: "
            "rerun the hindcast for the current mask"
        )
    reliable = s > greater_than
    values = {
        "percent_of_normal": 100.0 * issue.median_mm / issue.normal_mm,
        "prob_below": issue.probabilities[0],
        "prob_near": issue.probabilities[1],
        "prob_above": issue.probabilities[2],
        "median_mm": issue.median_mm,
        "most_likely": issue.probabilities.argmax(axis=0).astype(float),
    }
    ds = xr.Dataset(
        {
            name: cells.grid(np.where(reliable, v, np.nan), lead)
            for name, v in values.items()
        }
    )
    ds["normal_mm"] = cells.grid(issue.normal_mm, lead)
    ds["tercile_lower_mm"] = cells.grid(issue.bounds_mm[0], lead)
    ds["tercile_upper_mm"] = cells.grid(issue.bounds_mm[1], lead)
    ds["rpss"] = cells.grid(s, lead)
    in_area = cells.grid(np.ones(cells.size), lead).notnull()
    country = inside_country.transpose("lat", "lon").reindex_like(in_area).values
    if (in_area.values & ~country).any():
        raise ValueError("forecast cells lie outside the country")
    status = np.full(in_area.shape, STATUS_NODATA, dtype=np.uint8)
    status[country] = STATUS_CODES["outside_season"]
    status[in_area.values] = STATUS_CODES["no_reliable_forecast"]
    status[
        in_area.values & cells.grid(reliable.astype(float), lead).values.astype(bool)
    ] = STATUS_CODES["forecast"]
    ds["status"] = xr.DataArray(status, dims=("lat", "lon"), coords=in_area.coords)
    return ds


def category_shares(fields: xr.Dataset) -> dict[str, float]:
    """Area-weighted share of the country (cos latitude) in each state.

    below, near and above: cells with a reliable forecast where that category
    is the most likely one. The shares sum to one.
    """
    status = fields["status"].values
    w = np.broadcast_to(np.cos(np.deg2rad(fields["lat"].values))[:, None], status.shape)
    country = status != STATUS_NODATA
    total = w[country].sum()
    likely = fields["most_likely"].values
    shares = {
        c: float(
            w[status == STATUS_CODES["forecast"]][
                likely[status == STATUS_CODES["forecast"]] == i
            ].sum()
            / total
        )
        for i, c in enumerate(CATEGORIES)
    }
    for key in ("no_reliable_forecast", "outside_season"):
        shares[key] = float(w[status == STATUS_CODES[key]].sum() / total)
    return shares


def points_table(fields: xr.Dataset) -> pl.DataFrame:
    """One row per cell of the country; codes, not text."""
    status = fields["status"].values
    inside = status != STATUS_NODATA
    lat2, lon2 = np.meshgrid(fields["lat"].values, fields["lon"].values, indexing="ij")
    names = {v: k for k, v in STATUS_CODES.items()}
    likely = fields["most_likely"].values[inside]
    columns = {
        "lat": lat2[inside],
        "lon": lon2[inside],
        "status": [names[int(s)] for s in status[inside]],
        "most_likely": [None if np.isnan(v) else CATEGORIES[int(v)] for v in likely],
    }
    for c in POINT_COLUMNS:
        v = fields[c].values[inside].astype(float)
        columns[c] = [None if np.isnan(x) else float(x) for x in v]
    schema = {
        "lat": pl.Float64,
        "lon": pl.Float64,
        "status": pl.Utf8,
        "most_likely": pl.Utf8,
    }
    schema |= {c: pl.Float64 for c in POINT_COLUMNS}
    return pl.DataFrame(columns, schema=schema)


def status_geojson(fields: xr.Dataset) -> dict:
    """Outlines of the cells outside the season and of those with no reliable forecast.

    Cells of one state that touch are joined into one polygon, on exact cell
    edges. The map draws a texture over them, so that a state is never told
    by its colour alone (methodology, Landing page design requirements).
    """
    lat, lon = fields["lat"].values, fields["lon"].values
    status = rasters.north_up(fields["status"]).astype(np.uint8)
    names = {v: k for k, v in STATUS_CODES.items()}
    keep = (status == STATUS_CODES["outside_season"]) | (
        status == STATUS_CODES["no_reliable_forecast"]
    )
    features = [
        {
            "type": "Feature",
            "properties": {"status": names[int(value)]},
            "geometry": {
                "type": geom["type"],
                "coordinates": [
                    [[round(x, 6), round(y, 6)] for x, y in ring]
                    for ring in geom["coordinates"]
                ],
            },
        }
        for geom, value in shapes(
            status, mask=keep, connectivity=4, transform=rasters.transform(lat, lon)
        )
    ]
    return {"type": "FeatureCollection", "features": features}


def write_outputs(
    fields: xr.Dataset, out: Path, maps: config.MapSettings, context: dict
) -> dict:
    """Write the COGs, tiles, point table and metadata.json; return the metadata."""
    out.mkdir(parents=True, exist_ok=True)
    lat, lon = fields["lat"].values, fields["lon"].values
    grey = fields["status"].values == STATUS_CODES["no_reliable_forecast"]
    rasters.write_cog(
        fields["status"],
        out / "status.tif",
        dtype="uint8",
        nodata=STATUS_NODATA,
        tags={"codes": json.dumps(STATUS_CODES)},
    )
    layers = {}
    for key, layer in maps.layers.items():
        da = fields[layer.variable]
        if layer.masked_by_skill:
            da = da.where(~grey)  # grey cells hold no value in the layer itself
        rasters.write_cog(
            da, out / f"{key}.tif", tags={"layer": key, "units": layer.units}
        )
        rgba = rasters.colourise(
            da.values,
            layer.breaks,
            layer.colours,
            grey=grey if layer.masked_by_skill else None,
            grey_colour=maps.no_reliable_forecast,
        )
        written = tiles.write_pmtiles(
            rgba, lat, lon, out / f"{key}.pmtiles", maps.max_zoom, key
        )
        layers[key] = {
            "variable": layer.variable,
            "units": layer.units,
            "cog": f"{key}.tif",
            "pmtiles": f"{key}.pmtiles",
            "breaks": list(layer.breaks),
            "colours": list(layer.colours),
            "masked_by_skill": layer.masked_by_skill,
            "no_reliable_forecast_colour": maps.no_reliable_forecast,
            "min_zoom": written["min_zoom"],
            "max_zoom": written["max_zoom"],
            "tiles": written["tiles"],
        }
    points_table(fields).write_parquet(out / "points.parquet")
    (out / "status.geojson").write_text(json.dumps(status_geojson(fields)))
    status = fields["status"].values
    meta = {
        "schema": SCHEMA,
        **context,
        "grid": {
            "crs": rasters.CRS,
            "resolution_deg": rasters.resolution(lat, lon),
            "bounds": rasters.bounds(lat, lon),
        },
        "status_cog": "status.tif",
        "status_geojson": "status.geojson",
        "status_codes": STATUS_CODES,
        "categories": list(CATEGORIES),
        "cells": {
            key: int((status == code).sum()) for key, code in STATUS_CODES.items()
        },
        "category_shares": category_shares(fields),
        "layers": layers,
        "points": "points.parquet",
        "point_columns": ["lat", "lon", "status", "most_likely", *POINT_COLUMNS],
    }
    (out / "metadata.json").write_text(json.dumps(meta, indent=1))
    return meta


OUTLINE_DECIMALS = 4  # about 11 m, well below the 0.25 degree cells


def write_outline(
    domain: config.Domain, root: Path, data_dir: Path | None = None
) -> Path:
    """The national border of the country mask, for the map; returns its path."""
    path = mask.boundary_file(domain, data_dir)
    source = json.loads(path.read_text(encoding="utf-8"))

    def rounded(c):
        if isinstance(c[0], (int, float)):
            return [round(c[0], OUTLINE_DECIMALS), round(c[1], OUTLINE_DECIMALS)]
        return [rounded(x) for x in c]

    features = [
        {
            "type": "Feature",
            "properties": {"iso3": domain.country_mask.iso3},
            "geometry": {
                "type": f["geometry"]["type"],
                "coordinates": rounded(f["geometry"]["coordinates"]),
            },
        }
        for f in source["features"]
    ]
    outline = {
        "type": "FeatureCollection",
        "source": domain.country_mask.source,
        "licence": "ODbL 1.0",
        "credit": "geoBoundaries (www.geoboundaries.org)",
        "boundary_file": path.name,
        "boundary_sha256": mask.sha256(path),
        "features": features,
    }
    out = root / domain.key / "outline.geojson"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(outline, separators=(",", ":")))
    return out


def data_sources(pool: dict, definitions: dict, fields: dict) -> list[str]:
    """Codes of the datasets behind a forecast: the rainfall, then the predictor fields."""
    used = {fields[definitions[n]["field"]]["source"] for n in pool["predictors"]}
    return ["chirps", *sorted(used)]


def refuse_to_overwrite(out: Path) -> None:
    existing = out / "metadata.json"
    if existing.is_file():
        status = json.loads(existing.read_text()).get("status")
        if status != "demonstration":
            raise FileExistsError(
                f"{out} holds a forecast with status {status!r}; it is never overwritten"
            )


def write_archive(
    issue: eof.Issue, cells: eof.Cells, out: Path, fit_record: dict
) -> None:
    """The forecast before the skill mask, and everything fitted."""
    archive = out / "archive"
    if archive.exists():
        shutil.rmtree(archive)
    archive.mkdir(parents=True)
    lead: dict[str, np.ndarray] = {}
    ds = xr.Dataset(
        {
            "centre_sqrt": cells.grid(issue.centre, lead),
            "width_sqrt": cells.grid(issue.width, lead),
            "median_mm": cells.grid(issue.median_mm, lead),
            "normal_mm": cells.grid(issue.normal_mm, lead),
            "tercile_lower_mm": cells.grid(issue.bounds_mm[0], lead),
            "tercile_upper_mm": cells.grid(issue.bounds_mm[1], lead),
            "prob_below": cells.grid(issue.probabilities[0], lead),
            "prob_near": cells.grid(issue.probabilities[1], lead),
            "prob_above": cells.grid(issue.probabilities[2], lead),
        }
    ).astype("float32")
    ds.to_zarr(archive / "forecast.zarr", mode="w", consolidated=False)
    (archive / "fit.json").write_text(json.dumps(fit_record, indent=1))


def update_catalog(root: Path) -> dict:
    """Rewrite catalog.json from the metadata of every published forecast."""
    entries = []
    for path in sorted(root.glob("*/*/*/*/metadata.json")):
        m = json.loads(path.read_text())
        entries.append(
            {
                "domain": m["domain"],
                "season": m["season"],
                "issue": m["issue"],
                "target": m["target"],
                "season_year": m["season_year"],
                "start_month": m["start_month"],
                "status": m["status"],
                "model": m["model"],
                "path": path.parent.relative_to(root).as_posix(),
            }
        )
    domains = {}
    for key in sorted({e["domain"] for e in entries}):
        outline = root / key / "outline.geojson"
        domains[key] = {
            "outline": outline.relative_to(root).as_posix()
            if outline.is_file()
            else None
        }
    catalog = {
        "schema": SCHEMA,
        "updated_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "domains": domains,
        "forecasts": entries,
    }
    root.mkdir(parents=True, exist_ok=True)
    (root / "catalog.json").write_text(json.dumps(catalog, indent=1))
    return catalog


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--year", type=int, required=True, help="season year forecast")
    parser.add_argument("--start-month", type=int)
    parser.add_argument("--status", required=True, choices=STATUSES)
    args = parser.parse_args(argv)
    config.load_env()
    started = time.monotonic()

    domain, season = config.domain(args.domain), config.seasons()[args.season]
    targets = target_months(season)
    if args.target not in targets:
        raise SystemExit(f"target must be one of {list(targets)}")
    start_month = args.start_month or season.start_months[0]
    if start_month not in season.start_months:
        raise SystemExit(f"start month must be one of {season.start_months}")
    check_no_observed_part(targets[args.target], start_month)
    maps = config.map_settings()
    issue_key = issue_label(args.year, start_month)
    root = published_root()
    out = published_dir(root, domain.key, season.key, issue_key, args.target)
    refuse_to_overwrite(out)

    pool = config.predictor_pool(season.key, domain.key)
    predictor_config = config.predictor_settings()
    definitions = predictor_config["predictors"]
    names = list(pool["predictors"])
    detrend = np.array([definitions[n].get("detrend") == "linear" for n in names])
    settings = config.eof_settings()
    lag = int(pool["lag_months"])

    chirps = open_chirps(domain)
    totals = season_totals(chirps, season)[args.target]
    totals = totals.sel(year=totals["year"] >= season.record_start_year)
    country = xr.open_zarr(mask.country_store(domain), consolidated=False)
    flags = xr.open_zarr(mask.dry_store(season, domain), consolidated=False)
    area = mask.forecast_area(country, flags, args.target)
    parquet, sidecar = indices.output_paths()
    table = pl.read_parquet(parquet)

    years, cells, mm, x = assemble(totals, area, table, names, start_month, lag)
    x_new = predictor_rows(table, names, np.array([args.year]), start_month, lag)[0]
    issue = eof.forecast_issue(
        years,
        mm,
        x,
        x_new,
        args.year,
        detrend,
        cells,
        season.tercile_reference_period,
        settings,
    )
    score, skill_source = load_skill(
        domain.key, season.key, args.target, start_month, maps
    )
    fields = build_fields(
        issue, cells, country["inside_country"].load(), score, maps.skill_greater_than
    )

    side = json.loads(sidecar.read_text())
    context = {
        "status": args.status,
        "model": MODEL,
        "domain": domain.key,
        "season": season.key,
        "target": args.target,
        "target_months": list(targets[args.target]),
        "season_targets": {k: list(v) for k, v in targets.items()},
        "season_start_months": list(season.start_months),
        "data_sources": data_sources(pool, definitions, predictor_config["fields"]),
        "season_year": args.year,
        "start_month": start_month,
        "issue": issue_key,
        "predictor_month": str(predictor_month(args.year, start_month, lag)),
        "training_years": [int(issue.fit.years.min()), int(issue.fit.years.max())],
        "tercile_reference_period": list(issue.reference_years),
        "components_kept": issue.k,
        "skill_mask": skill_source,
        "created_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "code_commit": _git_commit(),
        "inputs": {
            "chirps_last_month": chirps.attrs.get("last_month"),
            "dry_mask_period": flags.attrs.get("period"),
            "indices_created_utc": side.get("created_utc"),
        },
    }
    meta = write_outputs(fields, out, maps, context)
    write_outline(domain, root)
    fit_record = record(issue, names, detrend, settings, context)
    fit_record.pop("held_out_year")
    fit_record["season_year"] = args.year
    fit_record["tercile_reference_period"] = list(issue.reference_years)
    fit_record["run_seconds"] = round(time.monotonic() - started, 1)
    write_archive(issue, cells, out, fit_record)
    catalog = update_catalog(root)

    print(f"wrote {out}")
    print(
        f"{args.status} {issue_key} {args.target}: trained {context['training_years']}, "
        f"terciles {context['tercile_reference_period']}, {issue.k} components"
    )
    print(f"cells: {meta['cells']}")
    print(
        "share of the country: "
        + ", ".join(f"{k} {v:.3f}" for k, v in meta["category_shares"].items())
    )
    print(f"catalog: {len(catalog['forecasts'])} forecast(s)")
    print(f"run time {fit_record['run_seconds']} s")


if __name__ == "__main__":
    main()
