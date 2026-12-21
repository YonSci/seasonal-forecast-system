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
