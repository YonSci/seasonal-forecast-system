"""The public scorecard (methodology, Public scorecard; decision of 2027-01-02).

Run as::

    python -m seasonal.outputs.scorecard --domain <key> --season <key>

It reads only the published forecasts as they were written (``catalog.json``,
each forecast's ``metadata.json`` and ``points.parquet``), never recomputes
them, and scores each forecast whose target months the final CHIRPS store
holds for its season year. The preliminary CHIRPS is never used.

- **Cells scored:** those where the forecast was shown (status ``forecast``):
  a reader was told nothing at a grey cell (proposed by Claude and
  implemented at the user's request of 2027-01-02; awaiting review).
- **Observed category:** the whole target's final CHIRPS total against the
  tercile boundaries the forecast was published with.
- **Per forecast:** the share of the shown area (cos latitude) where the most
  likely category occurred, the ranked probability skill score against a
  third each, and the observed category map, a COG and PMTiles beside the
  forecast's own layers.
- **Running record:** the same scores pooled over every forecast scored, the
  reliability of the below and above probabilities, and per season year the
  share where the most likely category occurred, for the plain summary the
  site writes from its translations.

Two records, never mixed: ``scorecard_issued.json`` for issued forecasts and
``scorecard_demonstration.json``, labelled ``demonstration_not_issued``, for
the demonstrations. An issued forecast's entry, once written, is kept as it
is; the demonstration record is scored afresh each time, since a
demonstration may be republished.

Written under ``published/<domain>/<season>/``: the two records, and
``observed/<season year>/<target>/observed_category.tif`` and ``.pmtiles``.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path

import numpy as np
import polars as pl
import xarray as xr

from seasonal import config
from seasonal.data.chirps import open_chirps
from seasonal.data.targets import season_totals, target_months
from seasonal.models import eof_baseline as eof
from seasonal.models.run_heldout import _git_commit
from seasonal.outputs import publish, rasters, tiles

RECORDS = {"issued": "issued", "demonstration": "demonstration_not_issued"}
CATEGORIES = publish.CATEGORIES
BINS = 10


def record_path(root: Path, domain: str, season: str, status: str) -> Path:
    return root / domain / season / f"scorecard_{status}.json"


def observed_dir(root: Path, domain: str, season: str, year: int, target: str) -> Path:
    return root / domain / season / "observed" / str(year) / target


def rps_terms(probs: np.ndarray, category: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(cell,) ranked probability score of probs (3, cell) and of a third each."""
    obs = np.stack([category == c for c in range(3)]).astype(float)
    cum_o = np.cumsum(obs, axis=0)[:2]
    score = np.sum((np.cumsum(probs, axis=0)[:2] - cum_o) ** 2, axis=0)
    ref = np.sum(
        (np.cumsum(np.full_like(probs, 1 / 3), axis=0)[:2] - cum_o) ** 2, axis=0
    )
    return score, ref


def _bins(prob: np.ndarray, hit: np.ndarray, w: np.ndarray) -> list[dict]:
    """Weighted sums per probability bin, to be pooled over forecasts."""
    edges = np.linspace(0.0, 1.0, BINS + 1)
    index = np.clip(np.digitize(prob, edges[1:-1]), 0, BINS - 1)
    return [
        {
            "low": float(edges[b]),
            "high": float(edges[b + 1]),
            "n": int((index == b).sum()),
            "w": float(w[index == b].sum()),
            "w_chance": float((w * prob)[index == b].sum()),
            "w_occurred": float((w * hit)[index == b].sum()),
        }
        for b in range(BINS)
    ]


def score_forecast(
    points: pl.DataFrame, observed_mm: np.ndarray
) -> tuple[dict, np.ndarray]:
    """The scores of one forecast; observed_mm (row,) at the rows of points.
    Returns the entry's scores and the observed category of every row."""
    bounds = points.select("tercile_lower_mm", "tercile_upper_mm").to_numpy().T
    category = eof.category(observed_mm, bounds)
    shown = (points["status"] == "forecast").to_numpy()
    area = np.isin(points["status"].to_numpy(), ["forecast", "no_reliable_forecast"])
    w_all = np.cos(np.deg2rad(points["lat"].to_numpy()))
    out: dict = {
        "cells_in_area": int(area.sum()),
        "cells_shown": int(shown.sum()),
        "share_of_area_shown": float(w_all[shown].sum() / w_all[area].sum())
        if area.any()
        else 0.0,
        "observed_shares": {
            c: float(w_all[area & (category == i)].sum() / w_all[area].sum())
            for i, c in enumerate(CATEGORIES)
        }
        if area.any()
        else None,
    }
    if not shown.any():
        return out | {"scored": False}, category
    w = w_all[shown]
    probs = (
        points.filter(pl.col("status") == "forecast")
        .select("prob_below", "prob_near", "prob_above")
        .to_numpy()
        .T
    )
    cat = category[shown]
    likely = probs.argmax(axis=0)
    score, ref = rps_terms(probs, cat)
    out |= {
        "scored": True,
        "w_shown": float(w.sum()),
        "w_most_likely_occurred": float(w[likely == cat].sum()),
        "share_most_likely_occurred": float(w[likely == cat].sum() / w.sum()),
        "w_rps": float(np.sum(w * score)),
        "w_rps_climatology": float(np.sum(w * ref)),
        "rpss": float(1.0 - np.sum(w * score) / np.sum(w * ref)),
        "reliability_bins": {
            "below": _bins(probs[0], (cat == 0).astype(float), w),
            "above": _bins(probs[2], (cat == 2).astype(float), w),
        },
    }
    return out, category


def pooled(entries: list[dict]) -> dict:
    """The running record: every scored forecast's sums added up."""
    scored = [e for e in entries if e["scores"].get("scored")]
    if not scored:
        return {"forecasts_scored": 0}
    s = [e["scores"] for e in scored]

    def total(key):
        return sum(x[key] for x in s)

    reliability = {}
    for event in ("below", "above"):
        rows = []
        for b in range(BINS):
            parts = [x["reliability_bins"][event][b] for x in s]
            w = sum(p["w"] for p in parts)
            row = {
                "low": parts[0]["low"],
                "high": parts[0]["high"],
                "n": sum(p["n"] for p in parts),
            }
            if w > 0:
                row["mean_chance"] = sum(p["w_chance"] for p in parts) / w
                row["observed_frequency"] = sum(p["w_occurred"] for p in parts) / w
            rows.append(row)
        reliability[event] = rows
    years = sorted({e["season_year"] for e in scored})
    by_year = []
    for y in years:
        part = [e["scores"] for e in scored if e["season_year"] == y]
        by_year.append(
            {
                "season_year": y,
                "forecasts": len(part),
                "share_most_likely_occurred": sum(
                    p["w_most_likely_occurred"] for p in part
                )
                / sum(p["w_shown"] for p in part),
                "rpss": 1.0
                - sum(p["w_rps"] for p in part)
                / sum(p["w_rps_climatology"] for p in part),
            }
        )
    return {
        "forecasts_scored": len(scored),
        "share_most_likely_occurred": total("w_most_likely_occurred")
        / total("w_shown"),
        "rpss": 1.0 - total("w_rps") / total("w_rps_climatology"),
        "reliability": reliability,
        "by_season_year": by_year,
    }


def _write_observed_map(
    points: pl.DataFrame,
    category: np.ndarray,
    grid: dict,
    out: Path,
    maps: config.MapSettings,
) -> dict:
    """The observed category map on the forecast's grid; NaN outside its area."""
    res, b = grid["resolution_deg"], grid["bounds"]
    lat = b["south"] + res * (0.5 + np.arange(round((b["north"] - b["south"]) / res)))
    lon = b["west"] + res * (0.5 + np.arange(round((b["east"] - b["west"]) / res)))
    values = np.full((lat.size, lon.size), np.nan)
    area = np.isin(points["status"].to_numpy(), ["forecast", "no_reliable_forecast"])
    iy = np.rint((points["lat"].to_numpy() - lat[0]) / res).astype(int)
    ix = np.rint((points["lon"].to_numpy() - lon[0]) / res).astype(int)
    values[iy[area], ix[area]] = category[area]
    da = xr.DataArray(values, dims=("lat", "lon"), coords={"lat": lat, "lon": lon})
    out.mkdir(parents=True, exist_ok=True)
    rasters.write_cog(
        da, out / "observed_category.tif", tags={"codes": json.dumps(list(CATEGORIES))}
    )
    rgba = rasters.colourise(values, (0.5, 1.5), maps.category_colours)
    written = tiles.write_pmtiles(
        rgba,
        lat,
        lon,
        out / "observed_category.pmtiles",
        maps.max_zoom,
        "observed_category",
    )
    return {"min_zoom": written["min_zoom"], "max_zoom": written["max_zoom"]}


def update(
    domain: config.Domain,
    season: config.Season,
    root: Path | None = None,
    chirps: xr.Dataset | None = None,
) -> dict[str, dict]:
    """Score every published forecast the final CHIRPS can score; write both records."""
    root = publish.published_root() if root is None else root
    maps = config.map_settings()
    if len(maps.category_colours) != 3:
        raise config.ConfigError("maps.yaml colours.categories must give three colours")
    catalog_path = root / "catalog.json"
    catalog = (
        json.loads(catalog_path.read_text())
        if catalog_path.is_file()
        else {"forecasts": []}
    )
    chirps = open_chirps(domain) if chirps is None else chirps
    last = str(chirps["time"].values[-1].astype("datetime64[M]"))
    totals = season_totals(chirps, season)
    months = target_months(season)
    previous = {}
    path = record_path(root, domain.key, season.key, "issued")
    if path.is_file():
        previous = {
            (e["issue"], e["target"]): e
            for e in json.loads(path.read_text())["entries"]
        }
    entries: dict[str, list[dict]] = {
        "issued": list(previous.values()),
        "demonstration": [],
    }
    waiting: dict[str, list[str]] = {"issued": [], "demonstration": []}
    for f in catalog["forecasts"]:
        if (f["domain"], f["season"], f.get("kind", "forecast")) != (
            domain.key,
            season.key,
            "forecast",
        ):
            continue
        status = f["status"]
        if status == "issued" and (f["issue"], f["target"]) in previous:
            continue  # scored once, kept as it is
        year = int(f["season_year"])
        total = totals[f["target"]]
        if year not in total["year"].values:
            waiting[status].append(f"{f['issue']} {f['target']}")
            continue
        folder = root / f["path"]
        meta = json.loads((folder / "metadata.json").read_text())
        points = pl.read_parquet(folder / meta["points"])
        field = total.sel(year=year)
        observed_mm = field.sel(
            lat=xr.DataArray(points["lat"].to_numpy(), dims="p"),
            lon=xr.DataArray(points["lon"].to_numpy(), dims="p"),
            method="nearest",
            tolerance=meta["grid"]["resolution_deg"] / 100,
        ).values.astype(float)
        area = np.isin(
            points["status"].to_numpy(), ["forecast", "no_reliable_forecast"]
        )
        if not np.isfinite(observed_mm[area]).all():
            raise ValueError(f"final CHIRPS is missing at cells of {f['path']}")
        scores, category = score_forecast(points, observed_mm)
        out = observed_dir(root, domain.key, season.key, year, f["target"])
        written = _write_observed_map(points, category, meta["grid"], out, maps)
        rel = out.relative_to(root).as_posix()
        entries[status].append(
            {
                "issue": f["issue"],
                "target": f["target"],
                "target_months": list(months[f["target"]]),
                "season_year": year,
                "start_month": int(f["start_month"]),
                "status": status,
                "model": meta["model"],
                "forecast_path": f["path"],
                "forecast_created_utc": meta.get("created_utc"),
                "forecast_code_commit": meta.get("code_commit"),
                "observed": {
                    "source": "chirps_final",
                    "chirps_last_month": last,
                    "category_cog": f"{rel}/observed_category.tif",
                    "category_pmtiles": f"{rel}/observed_category.pmtiles",
                    "category_colours": list(maps.category_colours),
                    **written,
                },
                "scores": scores,
            }
        )
    now = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    written_records = {}
    for status, label in RECORDS.items():
        rows = sorted(entries[status], key=lambda e: (e["issue"], e["target"]))
        record = {
            "label": label,
            "domain": domain.key,
            "season": season.key,
            "updated_utc": now,
            "code_commit": _git_commit(),
            "chirps_last_month": last,
            "cells": "the cells where the forecast was shown",
            "entries": rows,
            "waiting_for_final_chirps": waiting[status],
            "running": pooled(rows),
        }
        p = record_path(root, domain.key, season.key, status)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(record, indent=1))
        written_records[status] = record
    return written_records


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    args = parser.parse_args(argv)
    config.load_env()
    records = update(config.domain(args.domain), config.seasons()[args.season])
    for r in records.values():
        run = r["running"]
        print(
            f"{r['label']}: {len(r['entries'])} forecasts scored, "
            f"{len(r['waiting_for_final_chirps'])} waiting for final CHIRPS"
            + (
                f"; most likely category occurred over {run['share_most_likely_occurred']:.1%}"
                f" of the area shown, RPSS {run['rpss']:.3f}"
                if run.get("forecasts_scored")
                else ""
            )
        )


if __name__ == "__main__":
    main()
