"""Read-only API over the published forecasts.

Run locally with ``uvicorn api.main:app --reload``.

The API does no model computation: it serves the files the pipeline wrote under
``<SEASONAL_DATA_DIR>/outputs/published/`` and looks up one cell of the point
table for a point query. It returns codes, never display text, and it does not
import the pipeline package or its numerical stack (CLAUDE.md, rule 8).

Routes:

- ``GET /health``
- ``GET /v1/catalog``: the published forecasts
- ``GET /v1/forecasts/{domain}/{season}/{issue}/{target}``: that forecast's metadata
- ``GET /v1/forecasts/{domain}/{season}/{issue}/{target}/point?lat=&lon=``:
  the values of the grid cell holding the point

Environment:

- ``SEASONAL_DATA_DIR``: this project's data folder, holding ``outputs/published``.
  Required: the API does not guess a path.
- ``SEASONAL_API_CORS_ORIGINS``: comma-separated origins allowed to call the API,
  such as the frontend's address. None when empty.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

import duckdb
import orjson
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response

DATA_DIR_VAR = "SEASONAL_DATA_DIR"
CORS_VAR = "SEASONAL_API_CORS_ORIGINS"
CACHE = "public, max-age=300"


class ORJSONResponse(Response):
    """JSON written by orjson (CLAUDE.md, Performance rules).

    FastAPI's own class of this name is deprecated from 0.16x on, so the API
    keeps this small one: it only calls orjson.dumps.
    """

    media_type = "application/json"

    def render(self, content: Any) -> bytes:
        return orjson.dumps(content)


class NotConfigured(RuntimeError):
    """A required environment variable is missing."""


def published_root() -> Path:
    value = os.environ.get(DATA_DIR_VAR, "").strip()
    if not value:
        raise NotConfigured(
            f"{DATA_DIR_VAR} is not set: it must name the folder holding outputs/published"
        )
    return Path(value) / "outputs" / "published"


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def catalog() -> dict[str, Any]:
    path = published_root() / "catalog.json"
    if not path.is_file():
        return {"schema": None, "updated_utc": None, "domains": {}, "forecasts": []}
    return _read_json(path)


def forecast_entry(domain: str, season: str, issue: str, target: str) -> dict[str, Any]:
    """The catalog entry of one forecast; only catalogued paths are ever opened."""
    for entry in catalog()["forecasts"]:
        if (entry["domain"], entry["season"], entry["issue"], entry["target"]) == (
            domain,
            season,
            issue,
            target,
        ):
            return entry
    raise HTTPException(status_code=404, detail="forecast_not_found")


def forecast_folder(entry: dict[str, Any]) -> Path:
    root = published_root().resolve()
    folder = (root / entry["path"]).resolve()
    if root not in folder.parents:
        raise HTTPException(status_code=404, detail="forecast_not_found")
    return folder


def cell_centre(grid: dict[str, Any], lat: float, lon: float) -> tuple[float, float]:
    """The centre of the grid cell holding the point; 404 outside the grid.

    A point on a cell edge belongs to the cell to its north and east, except
    on the north and east edges of the grid.
    """
    b, res = grid["bounds"], grid["resolution_deg"]
    if not (b["south"] <= lat <= b["north"] and b["west"] <= lon <= b["east"]):
        raise HTTPException(status_code=404, detail="outside_grid")
    rows = round((b["north"] - b["south"]) / res)
    cols = round((b["east"] - b["west"]) / res)
    i = min(math.floor((lat - b["south"]) / res), rows - 1)
    j = min(math.floor((lon - b["west"]) / res), cols - 1)
    return b["south"] + (i + 0.5) * res, b["west"] + (j + 0.5) * res


def point_row(
    points: Path, lat: float, lon: float, res: float
) -> dict[str, Any] | None:
    tol = res / 100
    with duckdb.connect() as con:
        cursor = con.execute(
            "SELECT * FROM read_parquet(?) WHERE abs(lat - ?) < ? AND abs(lon - ?) < ?",
            [str(points), lat, tol, lon, tol],
        )
        names = [d[0] for d in cursor.description]
        row = cursor.fetchone()
    return None if row is None else dict(zip(names, row, strict=True))


def _origins() -> list[str]:
    return [o.strip() for o in os.environ.get(CORS_VAR, "").split(",") if o.strip()]


app = FastAPI(
    title="Seasonal forecast API",
    default_response_class=ORJSONResponse,
    docs_url="/docs",
)
app.add_middleware(
    CORSMiddleware, allow_origins=_origins(), allow_methods=["GET"], allow_headers=[]
)


@app.exception_handler(NotConfigured)
def not_configured(_request: Request, exc: NotConfigured) -> ORJSONResponse:
    return ORJSONResponse({"detail": str(exc)}, status_code=503)


@app.get("/health")
def health() -> dict[str, str]:
    published_root()  # fails, naming the variable, when it is missing
    return {"status": "ok"}


@app.get("/v1/catalog")
def get_catalog() -> ORJSONResponse:
    return ORJSONResponse(catalog(), headers={"Cache-Control": CACHE})


@app.get("/v1/forecasts/{domain}/{season}/{issue}/{target}")
def get_forecast(domain: str, season: str, issue: str, target: str) -> ORJSONResponse:
    folder = forecast_folder(forecast_entry(domain, season, issue, target))
    return ORJSONResponse(
        _read_json(folder / "metadata.json"), headers={"Cache-Control": CACHE}
    )


@app.get("/v1/forecasts/{domain}/{season}/{issue}/{target}/point")
def get_point(
    domain: str,
    season: str,
    issue: str,
    target: str,
    lat: float = Query(ge=-90, le=90),
    lon: float = Query(ge=-180, le=180),
) -> ORJSONResponse:
    folder = forecast_folder(forecast_entry(domain, season, issue, target))
    meta = _read_json(folder / "metadata.json")
    c_lat, c_lon = cell_centre(meta["grid"], lat, lon)
    row = point_row(
        folder / meta["points"], c_lat, c_lon, meta["grid"]["resolution_deg"]
    )
    body: dict[str, Any] = {
        "domain": domain,
        "season": season,
        "issue": issue,
        "target": target,
        "status_of_forecast": meta["status"],
        "kind": meta.get("kind", "forecast"),
        "query": {"lat": lat, "lon": lon},
        "cell": {"lat": c_lat, "lon": c_lon},
    }
    if row is None:
        body["status"] = "outside_country"
        body["values"] = None
    else:
        body["status"] = row.pop("status")
        body["most_likely"] = row.pop("most_likely")
        if "observed_category" in row:  # a target already complete at the issue
            body["observed_category"] = row.pop("observed_category")
        row.pop("lat"), row.pop("lon")
        body["values"] = row
    return ORJSONResponse(body, headers={"Cache-Control": CACHE})
