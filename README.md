# Seasonal forecast system

Gridded seasonal rainfall forecasts for East Africa: an EOF-based statistical model, calibrated C3S dynamical forecasts and a hybrid of the two, served as maps through a FastAPI backend and a Next.js frontend. The first season and country are Belg (February to May) over Ethiopia; season and country are configuration.

The specification is [docs/methodology.md](docs/methodology.md). Working rules and build phases are in [CLAUDE.md](CLAUDE.md).

## Quick start

Requires [uv](https://docs.astral.sh/uv/).

```
pip install uv
uv sync
copy .env.example .env      # then fill in the values (cp on macOS and Linux)
uv run pytest
uv run ruff check .
```

## The site, locally

A published forecast is written by the pipeline, for example the 2026 demonstration:

```
uv run python -m seasonal.outputs.publish --domain ethiopia --season belg --target season --year 2026 --status demonstration
```

Then, in three terminals (Node 22; `npm ci` once in `frontend/`):

```
cd frontend && npm run published        # the published store on port 8081, standing in for R2
uv run uvicorn api.main:app --port 8000 # the API: set SEASONAL_DATA_DIR and SEASONAL_API_CORS_ORIGINS=http://localhost:3000
cd frontend && npm run build && npm run serve   # the static site on port 3000
```

`frontend/.env.example` lists the frontend's variables. With the three servers running, `npm run screenshots` takes the screenshots of the phase report (`PW_CHANNEL=msedge` uses the installed Edge).
