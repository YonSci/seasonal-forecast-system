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

The monthly run publishes every target of an issue: the whole season and its sub-seasons, each forecast or, once complete, observed. For example the 2026 demonstration, all five issues:

```
uv run python -m seasonal.pipeline.run_monthly --domain ethiopia --season belg --year 2026 --all-issues --status demonstration --workers 4
```

A missing hindcast is run first, which takes a while; `--year 2026 --start-month 3` runs one issue, and with no year and month the current month's issue is run. One target alone: `python -m seasonal.outputs.publish --domain ethiopia --season belg --target season --year 2026 --start-month 3 --status demonstration`.

When the final CHIRPS of an observed month is not out yet (it comes about mid-month, the preliminary file on the 2nd), fetch the preliminary month and build its store first; a final month, once ingested, always wins:

```
uv run python -m seasonal.data.download chirps_prelim --first 2027-02 --last 2027-02
uv run python -m seasonal.data.chirps --domain ethiopia --preliminary
```

Then, in three terminals (Node 22; `npm ci` once in `frontend/`):

```
cd frontend && npm run published        # the published store on port 8081, standing in for R2
uv run uvicorn api.main:app --port 8000 # the API: set SEASONAL_DATA_DIR and SEASONAL_API_CORS_ORIGINS=http://localhost:3000
cd frontend && npm run build && npm run serve   # the static site on port 3000
```

The decision-support outputs (phase 9) come with the monthly run: its hindcast step also runs the threshold check of the multi-system model and, when the predictor index table exists, the analogue-year check. One of them alone, for one target and start month:

```
uv run python -m seasonal.validation.run_thresholds --domain ethiopia --season belg --target season --start-month 3
uv run python -m seasonal.validation.run_analogues --domain ethiopia --season belg --target season --start-month 3 --workers 4
uv run python -m seasonal.outputs.scorecard --domain ethiopia --season belg   # scores the published forecasts whose season is complete
```

`frontend/.env.example` lists the frontend's variables. With the three servers running, `npm run screenshots` takes the screenshots of the phase report (`PW_CHANNEL=msedge` uses the installed Edge).
