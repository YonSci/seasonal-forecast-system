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
- ``GET /v1/forecasts/{domain}/{season}/{issue}/{target}/threshold?lat=&lon=&mm=&event=``:
  the chance that the target total at that cell falls below (or above) an
  amount in millimetres, read from the distribution parameters the pipeline
  stored there (methodology, Threshold chosen by the reader). This is
  arithmetic on stored values, as the methodology says, not model
  computation: the mean over the kept systems of each system's normal chance
  in square-root rainfall, with the measured part added. Amounts rarer than
  the stored bounds (the 10th and 90th percentiles) are refused with a code.
- ``GET /v1/scorecard/{domain}/{season}/{record}``: the public scorecard,
  ``issued`` or ``demonstration`` (the two records are never mixed), as the
  pipeline wrote it

Environment:

- ``SEASONAL_API_SOURCE``: where the published forecasts are read from,
  ``local`` (the default) or ``r2`` (on Render, phase 8).
- ``SEASONAL_DATA_DIR``: with ``local``, this project's data folder, holding
  ``outputs/published``. Required: the API does not guess a path.
- ``R2_ACCOUNT_ID``, ``R2_ACCESS_KEY_ID``, ``R2_SECRET_ACCESS_KEY``,
  ``R2_PUBLIC_BUCKET``: with ``r2``, the public bucket, whose root is the
  published tree the pipeline writes. A read-only key for that bucket alone
  is enough; the API never sees the private state bucket. The catalogue is read again after a minute; a
  forecast's files are kept until the catalogue changes.
- ``SEASONAL_API_CORS_ORIGINS``: comma-separated origins allowed to call the API,
  such as the frontend's address. None when empty.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
import time
from pathlib import Path, PurePosixPath
from typing import Any

import duckdb
import orjson
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response

DATA_DIR_VAR = "SEASONAL_DATA_DIR"
SOURCE_VAR = "SEASONAL_API_SOURCE"
R2_VARS = (
    "R2_ACCOUNT_ID",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "R2_PUBLIC_BUCKET",
)
CATALOG_SECONDS = 60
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


def source() -> str:
    value = os.environ.get(SOURCE_VAR, "local").strip() or "local"
    if value not in ("local", "r2"):
        raise NotConfigured(f"{SOURCE_VAR} must be local or r2, not {value!r}")
    return value


def _safe(rel: str) -> str:
    """A path inside the published tree: relative, with no '..' part."""
    parts = PurePosixPath(rel).parts
    if not parts or PurePosixPath(rel).is_absolute() or ".." in parts:
        raise HTTPException(status_code=404, detail="forecast_not_found")
    return "/".join(parts)


_r2: dict[str, Any] = {}  # the filesystem, the catalogue and its time, the cache folder


def _r2_filesystem():
    """s3fs on R2, made once; imported only when the API reads from R2."""
    if "fs" not in _r2:
        missing = [v for v in R2_VARS if not os.environ.get(v, "").strip()]
        if missing:
            raise NotConfigured(f"{', '.join(missing)} not set: needed to read from R2")
        import s3fs

        _r2["fs"] = s3fs.S3FileSystem(
            key=os.environ["R2_ACCESS_KEY_ID"].strip(),
            secret=os.environ["R2_SECRET_ACCESS_KEY"].strip(),
            endpoint_url=f"https://{os.environ['R2_ACCOUNT_ID'].strip()}.r2.cloudflarestorage.com",
            client_kwargs={"region_name": "auto"},
        )
    return _r2["fs"]


def _r2_path(rel: str) -> str:
    return f"{os.environ['R2_PUBLIC_BUCKET'].strip().rstrip('/')}/{rel}"


def _empty_catalog() -> dict[str, Any]:
    return {"schema": None, "updated_utc": None, "domains": {}, "forecasts": []}


def catalog() -> dict[str, Any]:
    if source() == "local":
        path = published_root() / "catalog.json"
        return _read_json(path) if path.is_file() else _empty_catalog()
    fs = _r2_filesystem()
    now = time.monotonic()
    if "catalog" not in _r2 or now - _r2["catalog_at"] > CATALOG_SECONDS:
        path = _r2_path("catalog.json")
        _r2["catalog"] = (
            json.loads(fs.cat_file(path)) if fs.exists(path) else _empty_catalog()
        )
        _r2["catalog_at"] = now
    return _r2["catalog"]


def local_file(rel: str) -> Path:
    """A published file as a local path: the file itself, or a copy from R2 kept
    until the catalogue changes (a republished demonstration then is read again)."""
    rel = _safe(rel)
    if source() == "local":
        root = published_root().resolve()
        path = (root / rel).resolve()
        if root not in path.parents or not path.is_file():
            raise HTTPException(status_code=404, detail="forecast_not_found")
        return path
    version = hashlib.sha256(str(catalog().get("updated_utc")).encode()).hexdigest()[
        :16
    ]
    cache = Path(_r2.setdefault("dir", tempfile.mkdtemp(prefix="seasonal_api_")))
    path = cache / version / rel
    if not path.is_file():
        fs = _r2_filesystem()
        if not fs.exists(_r2_path(rel)):
            raise HTTPException(status_code=404, detail="forecast_not_found")
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        fs.get_file(_r2_path(rel), str(part))
        part.replace(path)
    return path


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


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


def forecast_file(entry: dict[str, Any], name: str) -> Path:
    return local_file(f"{_safe(entry['path'])}/{_safe(name)}")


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
    # fails, naming the variable, when one is missing
    if source() == "local":
        published_root()
    else:
        _r2_filesystem()
    return {"status": "ok"}


@app.get("/v1/catalog")
def get_catalog() -> ORJSONResponse:
    return ORJSONResponse(catalog(), headers={"Cache-Control": CACHE})


@app.get("/v1/forecasts/{domain}/{season}/{issue}/{target}")
def get_forecast(domain: str, season: str, issue: str, target: str) -> ORJSONResponse:
    entry = forecast_entry(domain, season, issue, target)
    return ORJSONResponse(
        _read_json(forecast_file(entry, "metadata.json")),
        headers={"Cache-Control": CACHE},
    )


THRESHOLD_EVENTS = ("below", "above")


def normal_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def chance_below(row: dict[str, Any], custom: dict[str, Any], mm: float) -> float:
    """The mean over the kept systems of each one's normal chance that the total
    is below mm; the pipeline's seasonal.models.thresholds, in plain Python."""
    known = row.get("observed_part_mm") if custom["observed_part"] else None
    rest = mm - (known or 0.0)
    chances = []
    for key in custom["systems"]:
        centre = row[custom["centre_prefix"] + key]
        width = row[custom["width_prefix"] + key]
        chances.append(
            normal_cdf((math.sqrt(rest) - centre) / width) if rest > 0 else 0.0
        )
    return sum(chances) / len(chances)


def _parameters(custom: dict[str, Any] | None) -> tuple[str, ...]:
    if not custom:
        return ()
    return (custom["centre_prefix"], custom["width_prefix"])


def _cell(entry: dict[str, Any], lat: float, lon: float):
    meta = _read_json(forecast_file(entry, "metadata.json"))
    c_lat, c_lon = cell_centre(meta["grid"], lat, lon)
    row = point_row(
        forecast_file(entry, meta["points"]),
        c_lat,
        c_lon,
        meta["grid"]["resolution_deg"],
    )
    return meta, c_lat, c_lon, row


@app.get("/v1/forecasts/{domain}/{season}/{issue}/{target}/point")
def get_point(
    domain: str,
    season: str,
    issue: str,
    target: str,
    lat: float = Query(ge=-90, le=90),
    lon: float = Query(ge=-180, le=180),
) -> ORJSONResponse:
    entry = forecast_entry(domain, season, issue, target)
    meta, c_lat, c_lon, row = _cell(entry, lat, lon)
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
        hidden = _parameters((meta.get("thresholds") or {}).get("custom"))
        body["values"] = {k: v for k, v in row.items() if not k.startswith(hidden)}
    return ORJSONResponse(body, headers={"Cache-Control": CACHE})


@app.get("/v1/forecasts/{domain}/{season}/{issue}/{target}/threshold")
def get_threshold(
    domain: str,
    season: str,
    issue: str,
    target: str,
    lat: float = Query(ge=-90, le=90),
    lon: float = Query(ge=-180, le=180),
    mm: float = Query(ge=0),
    event: str = Query("below"),
) -> ORJSONResponse:
    if event not in THRESHOLD_EVENTS:
        raise HTTPException(status_code=422, detail="event_not_known")
    entry = forecast_entry(domain, season, issue, target)
    meta, c_lat, c_lon, row = _cell(entry, lat, lon)
    custom = (meta.get("thresholds") or {}).get("custom")
    if not custom:  # an observed target, or a model without the parameters
        raise HTTPException(status_code=404, detail="no_threshold_for_forecast")
    body: dict[str, Any] = {
        "domain": domain,
        "season": season,
        "issue": issue,
        "target": target,
        "status_of_forecast": meta["status"],
        "query": {"lat": lat, "lon": lon, "mm": mm, "event": event},
        "cell": {"lat": c_lat, "lon": c_lon},
        "chance": None,
    }
    if row is None:
        body["status"] = "outside_country"
        return ORJSONResponse(body, headers={"Cache-Control": CACHE})
    body["status"] = row["status"]
    low, high = row[custom["lowest_mm"]], row[custom["highest_mm"]]
    body["offered_mm"] = {
        "lowest": low,
        "highest": high,
        "lowest_percentile": custom["lowest_percentile"],
        "highest_percentile": custom["highest_percentile"],
    }
    if row["status"] != "forecast":
        # outside the season, or no reliable forecast at the cell: withheld as
        # the tercile chances are (proposed 2027-01-02; awaiting review)
        return ORJSONResponse(body, headers={"Cache-Control": CACHE})
    if low is None or high is None or not low <= mm <= high:
        body["status"] = "threshold_too_rare"
        return ORJSONResponse(body, headers={"Cache-Control": CACHE})
    below = chance_below(row, custom, mm)
    body["chance"] = below if event == "below" else 1.0 - below
    return ORJSONResponse(body, headers={"Cache-Control": CACHE})


SCORECARD_RECORDS = ("issued", "demonstration")


@app.get("/v1/scorecard/{domain}/{season}/{record}")
def get_scorecard(domain: str, season: str, record: str) -> ORJSONResponse:
    if record not in SCORECARD_RECORDS:
        raise HTTPException(status_code=404, detail="scorecard_not_found")
    try:
        path = local_file(f"{_safe(domain)}/{_safe(season)}/scorecard_{record}.json")
    except HTTPException:
        raise HTTPException(status_code=404, detail="scorecard_not_found") from None
    return ORJSONResponse(_read_json(path), headers={"Cache-Control": CACHE})
