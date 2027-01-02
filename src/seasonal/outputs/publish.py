"""Publish one forecast of the published model as maps, point values and metadata.

Run as::

    python -m seasonal.outputs.publish --domain <key> --season <key> \\
        --target <season|sub-season key> --year <season year> \\
        [--start-month M] --status demonstration

The model is ``published.model`` of ``config/models.yaml``: the EOF baseline, or
the multi-system mean of the calibrated C3S systems (proposed by Claude and
implemented at the user's request of 2027-01-01; awaiting review). The EOF
baseline is trained on every season before ``--year``; the C3S systems are
calibrated on their hindcast years (``seasonal.models.multi_issue``). The
categories come from the fixed tercile reference period of the season
(decision of 2026-12-22).
Cells where the cross-validated skill of the same model, target and issue is
at or below the threshold of ``config/maps.yaml`` have no reliable forecast:
their forecast values are withheld and they are drawn grey (decision of
2026-12-25). Cells of the country masked as dry are outside the season.

Writes, under ``<SEASONAL_DATA_DIR>/outputs/published/<domain>/<season>/
<issue YYYY-MM>/<target>/``:

- ``<layer>.tif``: one COG per layer of ``config/maps.yaml``, and ``status.tif``;
- ``<layer>.pmtiles``: the coloured map tiles of each layer;
- ``points.parquet``: the values of every cell of the country, for point queries;
- ``analogue_<year>.tif`` and ``.pmtiles``: the observed maps of the three
  analogue years shown, for a forecast whose predictor month has predictor
  values (``seasonal.outputs.analogue_layers``);
- ``status.geojson``: outlines of the cells outside the season or with no
  reliable forecast, for the map's texture over them, and
  ``<layer>_no_skill.geojson`` for a layer with a skill mask of its own (the
  threshold presets);
- ``metadata.json``: codes, legends, file names and the summary; no display text;
- ``archive/fit.json`` and ``archive/forecast.zarr``: everything fitted, and the
  forecast before the skill mask.

and ``published/<domain>/outline.geojson``, the national border drawn on the
map (the geoBoundaries ADM0 polygon of the country mask, decision of
2026-12-25), and rewrites ``published/catalog.json``, the list of published
forecasts.

A multi-system forecast also has the threshold presets, each masked by its
own cross-validated Brier skill score, and in the point table the parameters
a custom threshold is answered from (``seasonal.outputs.threshold_layers``;
decisions of 2027-01-02).

When some months of the target are already observed at the issue, the model
forecasts the months remaining and the observed part is added; when all are,
the target is published as observed rainfall, with no chances or skill layers
(decisions of 2026-12-30). ``kind`` in the metadata says which.

A forecast is a demonstration unless issued forecasts are enabled in
``config/models.yaml`` (decision of 2027-01-02). A forecast already published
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
from seasonal.data.chirps import open_chirps, open_preliminary
from seasonal.data.targets import issue_parts, season_totals, target_months
from seasonal.models import eof_baseline as eof
from seasonal.models import multi_issue
from seasonal.models.run_heldout import (
    IssueTotals,
    _git_commit,
    area_cells,
    assemble,
    issue_totals,
    known_cells,
    observed_part,
    predictor_month,
    predictor_rows,
    record,
)
from seasonal.outputs import analogue_layers, rasters, threshold_layers, tiles
from seasonal.predictors import indices
from seasonal.validation import run_skill

EOF_MODEL = "eof_baseline"
MULTI_MODEL = multi_issue.MODEL
SCHEMA = 1
# "issued" only once models.yaml published.issued_enabled is true (decision of
# 2027-01-02); an issued forecast is archived and never overwritten (rule 11).
STATUSES = ("demonstration", "issued")
STATUS_CODES = {
    "outside_season": 1,
    "no_reliable_forecast": 2,
    "forecast": 3,
    "observed": 4,  # a target already complete at the issue (decision of 2026-12-30)
}
KINDS = ("forecast", "observed")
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
OBSERVED_PART = "observed_part_mm"  # forecasts with months already observed
OBSERVED_COLUMNS = (
    "percent_of_normal",
    "observed_mm",
    "normal_mm",
    "tercile_lower_mm",
    "tercile_upper_mm",
)
ADDED = {"rpss": "rpss_added"}  # score against the observed part, where there is one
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


def skill_period(model: str, maps: config.MapSettings) -> str:
    """The period of the skill mask: the whole record of the model's hindcast.
    For a model built on C3S that is its hindcast period (1993 to 2016)."""
    if maps.skill_period == "all" and model == MULTI_MODEL:
        return "hindcast_period"
    return maps.skill_period


def hindcast_command(
    model: str, domain: str, season: str, target: str, start: int
) -> str:
    if model == MULTI_MODEL:
        return (
            "python -m seasonal.validation.run_combined --domain "
            f"{domain} --season {season} --target {target} --start-month {start} --kind multi"
        )
    return (
        f"python -m seasonal.validation.run_skill --domain {domain} --season {season} "
        f"--target {target} --model {model} --start-month {start}"
    )


def load_skill(
    domain: str,
    season: str,
    target: str,
    start_month: int,
    maps: config.MapSettings,
    model: str,
) -> tuple[xr.DataArray, dict]:
    """The skill score grid of the model's hindcast, and where it came from: the
    mask of a forecast is always its own model's (methodology, Validation)."""
    folder = run_skill.output_dir(model, domain, season, target, start_month)
    period = skill_period(model, maps)
    store, summary = folder / f"skill_{period}.zarr", folder / "skill.json"
    if not store.exists() or not summary.is_file():
        raise FileNotFoundError(
            f"no hindcast skill at {folder}: run "
            + hindcast_command(model, domain, season, target, start_month)
        )
    info = json.loads(summary.read_text())
    if info["model"] != model:
        raise ValueError(f"{summary} is the skill of {info['model']}, not {model}")
    grids = xr.open_zarr(store, consolidated=False)
    # With months already measured, the mask judges only what the forecast adds
    # to them (phase 6, open question 1, answered 2026-12-30).
    name = (
        ADDED[maps.skill_score]
        if ADDED.get(maps.skill_score) in grids
        else maps.skill_score
    )
    score = grids[name].load()
    record = info["periods"][period]
    source = {
        "model": info["model"],
        "score": name,
        "period": period,
        "years": list(record["years"]),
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
    if issue.known_mm is not None:  # observed, so never withheld
        ds[OBSERVED_PART] = cells.grid(issue.known_mm, lead)
    codes = np.where(
        reliable, STATUS_CODES["forecast"], STATUS_CODES["no_reliable_forecast"]
    )
    ds["status"] = _status_grid(cells, inside_country, codes)
    return ds


def _status_grid(
    cells: eof.Cells, inside_country: xr.DataArray, in_area_code: np.ndarray
) -> xr.DataArray:
    """uint8 status: nodata outside the country, outside_season elsewhere in it,
    and in_area_code (cell,) at the cells of the forecast area."""
    lead: dict[str, np.ndarray] = {}
    in_area = cells.grid(np.ones(cells.size), lead).notnull()
    country = inside_country.transpose("lat", "lon").reindex_like(in_area).values
    if (in_area.values & ~country).any():
        raise ValueError("forecast cells lie outside the country")
    status = np.full(in_area.shape, STATUS_NODATA, dtype=np.uint8)
    status[country] = STATUS_CODES["outside_season"]
    codes = cells.grid(in_area_code.astype(float), lead).values
    status[in_area.values] = codes[in_area.values].astype(np.uint8)
    return xr.DataArray(status, dims=("lat", "lon"), coords=in_area.coords)


def build_observed_fields(
    observed_mm: np.ndarray,
    normal_mm: np.ndarray,
    bounds_mm: np.ndarray,
    cells: eof.Cells,
    inside_country: xr.DataArray,
) -> xr.Dataset:
    """The published grids of a target already complete at the issue.

    The observed total as a percent of the reference median, and its category
    against the reference terciles (decision of 2026-12-30). Nothing is
    forecast, so nothing is withheld and there is no skill.
    """
    lead: dict[str, np.ndarray] = {}
    if (normal_mm <= 0).any():
        raise ValueError("the reference median is zero at a cell of the forecast area")
    if not np.isfinite(observed_mm).all():
        raise ValueError("the observed total is missing at a cell of the forecast area")
    ds = xr.Dataset(
        {
            "percent_of_normal": cells.grid(100.0 * observed_mm / normal_mm, lead),
            "observed_mm": cells.grid(observed_mm, lead),
            "normal_mm": cells.grid(normal_mm, lead),
            "tercile_lower_mm": cells.grid(bounds_mm[0], lead),
            "tercile_upper_mm": cells.grid(bounds_mm[1], lead),
            "observed_category": cells.grid(
                eof.category(observed_mm, bounds_mm).astype(float), lead
            ),
        }
    )
    ds["status"] = _status_grid(
        cells, inside_country, np.full(cells.size, STATUS_CODES["observed"])
    )
    return ds


def kind_of(fields: xr.Dataset) -> str:
    return "observed" if "observed_category" in fields else "forecast"


def category_shares(fields: xr.Dataset) -> dict[str, float]:
    """Area-weighted share of the country (cos latitude) in each state.

    below, near and above: for a forecast, cells with a reliable forecast where
    that category is the most likely one; for an observed target, cells whose
    observed total fell in that category. The shares sum to one.
    """
    status = fields["status"].values
    w = np.broadcast_to(np.cos(np.deg2rad(fields["lat"].values))[:, None], status.shape)
    country = status != STATUS_NODATA
    total = w[country].sum()
    observed = kind_of(fields) == "observed"
    code = STATUS_CODES["observed" if observed else "forecast"]
    category = fields["observed_category" if observed else "most_likely"].values
    shares = {
        c: float(w[status == code][category[status == code] == i].sum() / total)
        for i, c in enumerate(CATEGORIES)
    }
    for key in ("no_reliable_forecast", "outside_season"):
        shares[key] = float(w[status == STATUS_CODES[key]].sum() / total)
    return shares


def point_columns(fields: xr.Dataset) -> list[str]:
    """The value columns of the point table, in order."""
    if kind_of(fields) == "observed":
        return list(OBSERVED_COLUMNS)
    extra = [OBSERVED_PART] if OBSERVED_PART in fields else []
    threshold = [
        str(v) for v in fields.data_vars if threshold_layers.is_threshold_column(str(v))
    ]
    return [*POINT_COLUMNS, *extra, *threshold]


def points_table(fields: xr.Dataset) -> pl.DataFrame:
    """One row per cell of the country; codes, not text.

    ``most_likely`` is the forecast category; an observed target has none, and
    has ``observed_category`` instead.
    """
    status = fields["status"].values
    inside = status != STATUS_NODATA
    lat2, lon2 = np.meshgrid(fields["lat"].values, fields["lon"].values, indexing="ij")
    names = {v: k for k, v in STATUS_CODES.items()}

    def categories(var: str) -> list[str | None]:
        return [
            None if np.isnan(v) else CATEGORIES[int(v)]
            for v in fields[var].values[inside]
        ]

    observed = kind_of(fields) == "observed"
    columns = {
        "lat": lat2[inside],
        "lon": lon2[inside],
        "status": [names[int(s)] for s in status[inside]],
        "most_likely": [None] * int(inside.sum())
        if observed
        else categories("most_likely"),
    }
    schema = {
        "lat": pl.Float64,
        "lon": pl.Float64,
        "status": pl.Utf8,
        "most_likely": pl.Utf8,
    }
    if observed:
        columns["observed_category"] = categories("observed_category")
        schema["observed_category"] = pl.Utf8
    for c in point_columns(fields):
        v = fields[c].values[inside].astype(float)
        columns[c] = [None if np.isnan(x) else float(x) for x in v]
        schema[c] = pl.Float64
    return pl.DataFrame(columns, schema=schema)


def status_geojson(fields: xr.Dataset, status_da: xr.DataArray | None = None) -> dict:
    """Outlines of the cells outside the season and of those with no reliable forecast.

    Cells of one state that touch are joined into one polygon, on exact cell
    edges. The map draws a texture over them, so that a state is never told
    by its colour alone (methodology, Landing page design requirements).
    status_da replaces the status grid, for a layer with its own skill mask.
    """
    lat, lon = fields["lat"].values, fields["lon"].values
    grid = fields["status"] if status_da is None else status_da
    status = rasters.north_up(grid).astype(np.uint8)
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


def own_status(fields: xr.Dataset, da: xr.DataArray) -> xr.DataArray:
    """The status grid of a layer with its own skill mask: a cell of the forecast
    area where the layer's value is withheld has no reliable forecast in it."""
    status = fields["status"]
    in_area = (status == STATUS_CODES["forecast"]) | (
        status == STATUS_CODES["no_reliable_forecast"]
    )
    codes = xr.where(
        da.notnull(), STATUS_CODES["forecast"], STATUS_CODES["no_reliable_forecast"]
    )
    return xr.where(in_area, codes, status).astype(np.uint8)


def write_outputs(
    fields: xr.Dataset, out: Path, maps: config.MapSettings, context: dict
) -> dict:
    """Write the COGs, tiles, point table and metadata.json; return the metadata."""
    out.mkdir(parents=True, exist_ok=True)
    lat, lon = fields["lat"].values, fields["lon"].values
    tercile_grey = fields["status"].values == STATUS_CODES["no_reliable_forecast"]
    rasters.write_cog(
        fields["status"],
        out / "status.tif",
        dtype="uint8",
        nodata=STATUS_NODATA,
        tags={"codes": json.dumps(STATUS_CODES)},
    )
    layers = {}
    for key, layer in maps.layers.items():
        if layer.variable not in fields:  # an observed target has no forecast layers
            continue
        da = fields[layer.variable]
        grey, extra = tercile_grey, {}
        if layer.masked_by_skill and layer.mask == "own":
            status = own_status(fields, da)
            grey = status.values == STATUS_CODES["no_reliable_forecast"]
            name = f"{key}_no_skill.geojson"
            (out / name).write_text(json.dumps(status_geojson(fields, status)))
            extra = {"status_geojson": name}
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
            "skill_mask": layer.mask if layer.masked_by_skill else None,
            **extra,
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
        "point_columns": list(points_table(fields).columns),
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
                "kind": m.get("kind", "forecast"),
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


def _base_context(
    model: str,
    status: str,
    domain: config.Domain,
    season: config.Season,
    target: str,
    season_year: int,
    start_month: int,
    data_codes: list[str],
    observed_months: tuple[int, ...],
    remaining_months: tuple[int, ...],
) -> dict:
    targets = target_months(season)
    return {
        "status": status,
        "kind": "forecast" if remaining_months else "observed",
        "model": model,
        "domain": domain.key,
        "season": season.key,
        "target": target,
        "target_months": list(targets[target]),
        "observed_months": list(observed_months),
        "forecast_months": list(remaining_months),
        "season_targets": {k: list(v) for k, v in targets.items()},
        "season_start_months": list(season.start_months),
        "data_sources": data_codes,
        "season_year": season_year,
        "start_month": start_month,
        "issue": issue_label(season_year, start_month),
    }


def publish(
    domain_key: str,
    season_key: str,
    target: str,
    season_year: int,
    start_month: int,
    status: str,
    root: Path | None = None,
) -> dict:
    """Publish one target of one issue; returns its metadata."""
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    if status == "issued" and not config.issued_enabled():
        raise ValueError(
            "issued forecasts are not enabled: models.yaml published.issued_enabled is false"
        )
    started = time.monotonic()
    domain, season = config.domain(domain_key), config.seasons()[season_key]
    targets = target_months(season)
    if target not in targets:
        raise ValueError(f"target must be one of {list(targets)}")
    if start_month not in season.start_months:
        raise ValueError(f"start month must be one of {season.start_months}")
    observed_months, remaining_months = issue_parts(targets[target], start_month)
    model = config.published_model()
    maps = config.map_settings()
    root = published_root() if root is None else root
    out = published_dir(
        root, domain.key, season.key, issue_label(season_year, start_month), target
    )
    refuse_to_overwrite(out)

    pool = config.predictor_pool(season.key, domain.key)
    predictor_config = config.predictor_settings()
    definitions = predictor_config["predictors"]
    chirps = open_chirps(domain)
    preliminary = open_preliminary(domain)
    country = xr.open_zarr(mask.country_store(domain), consolidated=False)
    flags = xr.open_zarr(mask.dry_store(season, domain), consolidated=False)
    area = mask.forecast_area(country, flags, target)
    inside_country = country["inside_country"].load()
    codes = (
        MULTI_SOURCES
        if model == MULTI_MODEL
        else data_sources(pool, definitions, predictor_config["fields"])
    )
    context = _base_context(
        model,
        status,
        domain,
        season,
        target,
        season_year,
        start_month,
        codes,
        observed_months,
        remaining_months,
    )
    inputs = {
        "chirps_last_month": chirps.attrs.get("last_month"),
        "dry_mask_period": flags.attrs.get("period"),
    }

    if not remaining_months:
        fields, extra, archive = _observed(
            chirps, season, target, season_year, area, preliminary
        )
        fields = build_observed_fields(*fields, inside_country=inside_country)
        context |= extra | {
            "created_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "code_commit": _git_commit(),
            "inputs": inputs | extra["inputs"],
        }
        meta = write_outputs(fields, out, maps, context)
        write_outline(domain, root)
        archive_record = {**context, **archive}
        archive_record["run_seconds"] = round(time.monotonic() - started, 1)
        write_observed_archive(fields, out, archive_record)
        update_catalog(root)
        return meta

    if model == MULTI_MODEL:
        meta, fit_record, issue, cells = _multi_forecast(
            domain,
            season,
            target,
            season_year,
            start_month,
            area,
            chirps,
            preliminary,
            observed_months,
            inside_country,
            maps,
            context,
            inputs,
            out,
        )
        write_outline(domain, root)
        fit_record["run_seconds"] = round(time.monotonic() - started, 1)
        write_multi_archive(issue, cells, out, fit_record)
        update_catalog(root)
        return meta

    names = list(pool["predictors"])
    detrend = np.array([definitions[n].get("detrend") == "linear" for n in names])
    settings = config.eof_settings()
    lag = int(pool["lag_months"])
    parts = issue_totals(chirps, season, target, start_month)
    parquet, sidecar = indices.output_paths()
    table = pl.read_parquet(parquet)

    years, cells, mm, x = assemble(parts.forecast, area, table, names, start_month, lag)
    known = known_cells(parts, cells)
    known_new, preliminary_months = None, ()
    if known is not None:
        part = observed_part(chirps, observed_months, season_year, preliminary)
        known_new = cells.take(part.total).astype(float)
        preliminary_months = part.preliminary_months
    x_new = predictor_rows(table, names, np.array([season_year]), start_month, lag)[0]
    issue = eof.forecast_issue(
        years,
        mm,
        x,
        x_new,
        season_year,
        detrend,
        cells,
        season.tercile_reference_period,
        settings,
        known_mm=known,
        known_new=known_new,
    )
    score, skill_source = load_skill(
        domain.key, season.key, target, start_month, maps, EOF_MODEL
    )
    fields = build_fields(issue, cells, inside_country, score, maps.skill_greater_than)
    out.mkdir(parents=True, exist_ok=True)
    analogues = analogue_layers.build(
        domain,
        season,
        target,
        season_year,
        start_month,
        parts,
        area,
        cells,
        chirps,
        preliminary,
        fields,
        STATUS_CODES["forecast"],
        out,
        maps,
        eof_issue=issue,
    )

    side = json.loads(sidecar.read_text())
    context |= {
        "predictor_month": str(predictor_month(season_year, start_month, lag)),
        "training_years": [int(issue.fit.years.min()), int(issue.fit.years.max())],
        "tercile_reference_period": list(issue.reference_years),
        "components_kept": issue.k,
        "skill_mask": skill_source,
        "analogues": analogues,
        "preliminary_months": list(preliminary_months),
        "created_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "code_commit": _git_commit(),
        "inputs": inputs
        | {"indices_created_utc": side.get("created_utc")}
        | _preliminary_inputs(preliminary, season_year, preliminary_months),
    }
    meta = write_outputs(fields, out, maps, context)
    write_outline(domain, root)
    fit_record = record(issue, names, detrend, settings, context)
    fit_record.pop("held_out_year")
    fit_record["season_year"] = season_year
    fit_record["tercile_reference_period"] = list(issue.reference_years)
    fit_record["run_seconds"] = round(time.monotonic() - started, 1)
    write_archive(issue, cells, out, fit_record)
    update_catalog(root)
    return meta


MULTI_SOURCES = ["chirps", "c3s"]  # data codes of the multi-system forecast


def reference_totals(
    parts: IssueTotals, cells: eof.Cells, season: config.Season
) -> np.ndarray:
    """(year, cell) the whole target's totals in the fixed reference period."""
    r0, r1 = season.tercile_reference_period
    ref = parts.target.sel(year=slice(r0, r1))
    if ref.sizes["year"] != r1 - r0 + 1:
        raise ValueError(f"the record does not hold all of {r0}-{r1}")
    ref_mm = cells.take(ref.transpose("year", "lat", "lon").compute()).astype(float)
    if not np.isfinite(ref_mm).all():
        raise ValueError("missing totals at cells of the forecast area")
    return ref_mm


def reference_terciles(
    parts: IssueTotals, cells: eof.Cells, season: config.Season
) -> tuple[np.ndarray, np.ndarray]:
    """Tercile boundaries (2, cell) and median (cell,) of the whole target in the
    fixed reference period (decision of 2026-12-22)."""
    ref_mm = reference_totals(parts, cells, season)
    return eof.tercile_bounds_mm(ref_mm), np.median(ref_mm, axis=0)


def _multi_forecast(
    domain: config.Domain,
    season: config.Season,
    target: str,
    season_year: int,
    start_month: int,
    area: xr.DataArray,
    chirps: xr.Dataset,
    preliminary: xr.Dataset | None,
    observed_months: tuple[int, ...],
    inside_country: xr.DataArray,
    maps: config.MapSettings,
    context: dict,
    inputs: dict,
    out: Path,
) -> tuple[dict, dict, multi_issue.MultiIssue, eof.Cells]:
    """Write the outputs of a multi-system forecast; returns its metadata, the
    record for the archive, the forecast and its cells."""
    parts = issue_totals(chirps, season, target, start_month)
    cells = area_cells(area)
    ref_mm = reference_totals(parts, cells, season)
    bounds, normal = eof.tercile_bounds_mm(ref_mm), np.median(ref_mm, axis=0)
    known_new, preliminary_months = None, ()
    if parts.known is not None:
        part = observed_part(chirps, observed_months, season_year, preliminary)
        known_new = cells.take(part.total).astype(float)
        if not np.isfinite(known_new).all():
            raise ValueError("the observed part of the issue year is missing at a cell")
        preliminary_months = part.preliminary_months
    issue = multi_issue.forecast_issue(
        domain,
        season,
        target,
        season_year,
        start_month,
        parts,
        cells,
        bounds,
        normal,
        known_new,
    )
    score, skill_source = load_skill(
        domain.key, season.key, target, start_month, maps, MULTI_MODEL
    )
    fields = build_fields(issue, cells, inside_country, score, maps.skill_greater_than)
    skill, threshold_source = threshold_layers.load_skill(
        domain.key, season.key, target, start_month
    )
    grids, threshold_record = threshold_layers.build(
        issue, cells, ref_mm, skill, config.threshold_settings()
    )
    fields = fields.merge(grids)
    out.mkdir(parents=True, exist_ok=True)
    analogues = analogue_layers.build(
        domain,
        season,
        target,
        season_year,
        start_month,
        parts,
        area,
        cells,
        chirps,
        preliminary,
        fields,
        STATUS_CODES["forecast"],
        out,
        maps,
    )
    settings = config.c3s_settings()
    context |= {
        "training_years": list(issue.hindcast_years),
        "tercile_reference_period": list(issue.reference_years),
        "systems_used": sorted(issue.systems),
        "systems_kept": list(issue.kept),
        "skill_mask": skill_source,
        "thresholds": threshold_record | {"skill_mask": threshold_source},
        "analogues": analogues,
        "preliminary_months": list(preliminary_months),
        "created_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "code_commit": _git_commit(),
        "inputs": inputs
        | _preliminary_inputs(preliminary, season_year, preliminary_months),
    }
    meta = write_outputs(fields, out, maps, context)
    fit_record = {
        **context,
        "keep_rpss_above": config.multi_system_settings().keep_rpss_above,
        "pool_half_width": settings.pool_half_width,
        "realtime_members": {
            "draws": settings.realtime_draws,
            "seed": settings.realtime_seed,
        },
        "systems": issue.records,
    }
    return meta, fit_record, issue, cells


def write_multi_archive(
    issue: multi_issue.MultiIssue, cells: eof.Cells, out: Path, fit_record: dict
) -> None:
    """The multi-system forecast before the skill mask, each system's calibrated
    forecast, and everything fitted, with the system versions and hindcast
    years (CLAUDE.md, rule 10)."""
    archive = out / "archive"
    if archive.exists():
        shutil.rmtree(archive)
    archive.mkdir(parents=True)
    multi_issue.archive_dataset(issue, cells).to_zarr(
        archive / "forecast.zarr", mode="w", consolidated=False
    )
    (archive / "fit.json").write_text(json.dumps(fit_record, indent=1))


def _preliminary_inputs(
    preliminary: xr.Dataset | None, season_year: int, months: tuple[int, ...]
) -> dict:
    """The preliminary CHIRPS files used, by name, size and SHA-256; {} if none."""
    if not months:
        return {}
    names = {f"chirps-v3.0.{season_year:04d}.{m:02d}.tif" for m in months}
    files = json.loads(preliminary.attrs["source_files"])
    return {"chirps_preliminary_files": [f for f in files if f["name"] in names]}


def _observed(
    chirps: xr.Dataset,
    season: config.Season,
    target: str,
    season_year: int,
    area: xr.DataArray,
    preliminary: xr.Dataset | None = None,
) -> tuple[tuple, dict, dict]:
    """Inputs of build_observed_fields for a complete target, and its record."""
    full = season_totals(chirps, season)[target]
    r0, r1 = season.tercile_reference_period
    ref = full.sel(year=slice(r0, r1))
    if ref.sizes["year"] != r1 - r0 + 1:
        raise ValueError(f"the record does not hold all of {r0}-{r1}")
    cells = area_cells(area)
    ref_mm = cells.take(ref.transpose("year", "lat", "lon").compute()).astype(float)
    if not np.isfinite(ref_mm).all():
        raise ValueError("missing totals at cells of the forecast area")
    years = ref["year"].values
    months = target_months(season)[target]
    part = observed_part(chirps, months, season_year, preliminary)
    observed_mm = cells.take(part.total).astype(float)
    bounds = eof.tercile_bounds_mm(ref_mm)
    normal = np.median(ref_mm, axis=0)
    extra = {
        "tercile_reference_period": [int(r0), int(r1)],
        "preliminary_months": list(part.preliminary_months),
    }
    extra["inputs"] = _preliminary_inputs(
        preliminary, season_year, part.preliminary_months
    )
    archive = {"reference_years": [int(y) for y in years]}
    return (observed_mm, normal, bounds, cells), extra, archive


def write_observed_archive(fields: xr.Dataset, out: Path, archive_record: dict) -> None:
    """The observed grids as published, and where they came from."""
    archive = out / "archive"
    if archive.exists():
        shutil.rmtree(archive)
    archive.mkdir(parents=True)
    keep = [v for v in fields.data_vars if v != "status"]
    fields[keep].astype("float32").to_zarr(
        archive / "observed.zarr", mode="w", consolidated=False
    )
    (archive / "record.json").write_text(json.dumps(archive_record, indent=1))


def summary_lines(meta: dict) -> list[str]:
    head = f"{meta['status']} {meta['issue']} {meta['target']} ({meta['kind']})"
    if meta["kind"] == "forecast":
        head += (
            f": {meta['model']}, trained {meta['training_years']}, terciles "
            f"{meta['tercile_reference_period']}"
        )
        if "components_kept" in meta:
            head += f", {meta['components_kept']} components"
        if "systems_kept" in meta:
            head += f", systems kept {meta['systems_kept']} of {meta['systems_used']}"
        if meta["observed_months"]:
            head += f", months {meta['observed_months']} observed"
    else:
        head += f": terciles {meta['tercile_reference_period']}"
    if meta.get("preliminary_months"):
        head += f", months {meta['preliminary_months']} preliminary"
    return [
        head,
        f"cells: {meta['cells']}",
        "share of the country: "
        + ", ".join(f"{k} {v:.3f}" for k, v in meta["category_shares"].items()),
    ]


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
    season = config.seasons()[args.season]
    start_month = args.start_month or season.start_months[0]
    try:
        meta = publish(
            args.domain, args.season, args.target, args.year, start_month, args.status
        )
    except ValueError as e:
        raise SystemExit(str(e)) from e
    root = published_root()
    out = published_dir(
        root, meta["domain"], meta["season"], meta["issue"], meta["target"]
    )
    catalog = json.loads((root / "catalog.json").read_text())
    print(f"wrote {out}")
    for line in summary_lines(meta):
        print(line)
    print(f"catalog: {len(catalog['forecasts'])} forecast(s)")
    print(f"run time {round(time.monotonic() - started, 1)} s")


if __name__ == "__main__":
    main()
