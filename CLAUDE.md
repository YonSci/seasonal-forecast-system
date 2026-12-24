# Seasonal forecast system

Gridded seasonal rainfall forecasts for East Africa. The first season and country are Belg (February to May) over Ethiopia; Kiremt and other countries such as Kenya come later, so nothing in code, paths, routes or outputs is named after Belg or Ethiopia. Season and country are configuration and parameters.

The Belg system is: an EOF-based statistical model, calibrated C3S dynamical forecasts and a hybrid of the two, served as maps through a FastAPI backend and a Next.js frontend.

## Source of truth

`docs/methodology.md` is the specification. Read it before writing any code.

- Follow it as written. Do not substitute a different method because it is easier to implement.
- Anything listed under "Open decisions" there, or not specified at all, is not decided. Stop and ask; do not guess and hard-code.
- If the specification and this file disagree, ask.

## Working rules

1. Work one phase at a time, in the order under "Build phases". Stop at the end of each phase and report results for review. Do not start the next phase unasked.
2. Every phase ends with tests that pass on the sample data in `tests/data/`.
3. The existing data folders (`SEASONAL_CHIRPS_DIR`, `SEASONAL_C3S_DIR`) belong to other projects. They are read-only: never write, move, rename or delete anything in them, and never copy them into this repository.
4. Never commit data, secrets or `.env`. Keys live in `.env` locally, in GitHub Actions secrets for the pipeline and in Render environment variables for the API.
5. Do not download anything from the Climate Data Store before the inventory phase has shown what is missing and the download list has been approved.
6. Standardisation, EOF analysis, predictor selection, regularisation tuning, bias correction and calibration are always fitted inside the cross-validation loop. Never fit them on the full record and then score.
7. Open large datasets lazily with dask chunks. Do not load a full CHIRPS or C3S record into memory.
8. The API does no model computation. It only reads stored outputs. It must not import the pipeline package's heavy dependencies.
9. Ethiopia is one model domain on a 0.25 degree grid aligned with CHIRPS; never split the model by region. Keep the domain, the grid and the targets as configuration, not as hard-coded values. Each season has three targets, the whole season and its two sub-seasons, fitted separately; never derive the whole-season category from the sub-season categories.
10. Record the C3S system version and hindcast period used for every fitted calibration, next to the fitted parameters.
11. Every issued forecast is archived unchanged at issue time and never recomputed; the scorecard reads only that archive.

## Phase report

At the end of every phase, before stopping, write `docs/progress/phase-<number>.md` with exactly these sections:

1. **What was built:** files added or changed, and what each does.
2. **Test results:** the exact commands run and their real output.
3. **Evidence:** the numbers, tables or plots the phase asked for, with file paths.
4. **Deviations from the methodology:** every difference from `docs/methodology.md`, and why. Write "None" only after checking section by section.
5. **Open questions:** decisions that were needed and are unanswered.
6. **Not done:** anything left out or partly done.

Give real numbers, never "all tests pass" alone. Do not hide a deviation by describing it as an improvement.

## Repository layout

Create this structure in phase 0. Add files inside the packages as each phase needs them; do not create empty placeholder modules for later phases.

```
seasonal-forecast/
├── CLAUDE.md                  this file
├── README.md                  short project description and quick start
├── pyproject.toml             package metadata and dependencies
├── .env.example               variable names only, no values
├── .gitignore
├── docs/
│   ├── methodology.md         the specification
│   ├── data_inventory.md      written by the inventory phase
│   └── progress/              one report per phase, in the fixed format
├── config/
│   ├── domains.yaml           one entry per country: bounds, 0.25 degree grid, dry-cell mask threshold (Ethiopia first)
│   ├── seasons.yaml           one entry per season: months, sub-seasons, start months (Belg first)
│   ├── predictors.yaml        predictor pool per season and country
│   └── models.yaml            model settings, such as the range for the number of EOF components
├── src/
│   └── seasonal/
│       ├── config.py          reads .env and the YAML files
│       ├── data/              inventory, CHIRPS, C3S, SST, ERA5 readers; Zarr stores
│       ├── predictors/        index and field construction
│       ├── models/            EOF baseline, CCA benchmark, calibration, hybrid
│       ├── validation/        cross-validation loop and skill metrics
│       ├── outputs/           COG and PMTiles writing, R2 upload
│       └── pipeline/          monthly run entry point
├── api/                       FastAPI app deployed on Render
│   ├── main.py
│   └── requirements.txt       slim, separate from the pipeline dependencies
├── frontend/                  Next.js app deployed on Vercel
├── tests/
│   ├── data/                  small sample dataset: a few years, coarsened grid
│   └── test_*.py
├── notebooks/                 exploration only; nothing here is imported
├── .github/
│   └── workflows/
│       ├── tests.yml          runs pytest and ruff on every push
│       └── monthly_forecast.yml   scheduled run, added in the pipeline phase
└── data/                      git-ignored: local Zarr stores and outputs
```

`.gitignore` must include `data/`, `.env`, `.venv/`, `__pycache__/`, `*.zarr`, `*.nc`, `*.grib`, `*.tif`, and `node_modules/`. The sample files under `tests/data/` are the one exception and are committed.

## Python environment

Python 3.12, in a virtual environment at `.venv`, managed with uv. Dependencies are declared in `pyproject.toml` and locked in `uv.lock`.

Write `pyproject.toml` first (package `seasonal` under `src/`, `requires-python = ">=3.12"`), then run from the repository root:

```
pip install uv
uv venv --python 3.12
uv add xarray dask zarr netcdf4 h5netcdf numpy pandas bottleneck flox numba
uv add cfgrib eccodes cdsapi
uv add xeofs scikit-learn xskillscore
uv add rioxarray rasterio obstore s3fs
uv add polars duckdb pyarrow pyyaml python-dotenv
uv add --dev pytest ruff
uv sync
```

Activate with `.venv\Scripts\activate` on Windows (Command Prompt) or `source .venv/bin/activate` on macOS and Linux, or prefix any command with `uv run`.

If uv cannot be used on this machine, stop and report it. The fallback is `python -m venv .venv`, activate, `pip install -e .` and `pip install pytest ruff`.

Dependencies to declare in `pyproject.toml`:

| Group | Packages | Purpose |
| --- | --- | --- |
| Core | xarray, dask, zarr, netcdf4, numpy, pandas | Data handling and Zarr stores |
| Core | cfgrib, eccodes | Reading GRIB files from C3S |
| Core | cdsapi | Climate Data Store downloads |
| Core | xeofs | EOF analysis |
| Core | scikit-learn | Ridge, lasso, logistic regression |
| Core | xskillscore | Skill metrics |
| Core | rioxarray, rasterio | Writing COG files |
| Core | s3fs | Reading and writing R2 through its S3-compatible interface |
| Core | pyyaml, python-dotenv | Configuration |
| Core | h5netcdf | Faster NetCDF reading engine |
| Core | obstore | Fast object-store access to R2, alongside s3fs |
| Speed | bottleneck | Faster means and NaN-aware reductions; xarray uses it automatically |
| Speed | flox | Faster groupby, for example monthly climatologies |
| Speed | numba | Compiles custom loops that cannot be vectorised |
| Tabular | polars, duckdb, pyarrow | Tables and optional Parquet point-query files |
| dev | pytest, ruff | Tests and linting |

- Do not pin versions from memory. Let uv resolve the current compatible releases, confirm the tests pass, and commit `uv.lock`.
- `cfgrib` needs the ecCodes library. If the install does not provide a working ecCodes on this machine, stop and report it; the fallback is a conda-forge environment defined in `environment.yml` with the same package list.
- Regridding uses xarray only: block-average CHIRPS up to the analysis grid and interpolate C3S down to it. xESMF is a fallback only, needs conda-forge, and must be approved first.
- The API has its own `api/requirements.txt`: fastapi, uvicorn, orjson, s3fs, and duckdb only if Parquet point queries are used. Nothing from the modelling stack.
- Map tiles are pre-rendered by the pipeline as PMTiles. Propose the tile-generation tool before adding it as a dependency.
- The frontend uses Node. Set it up inside `frontend/` only when the end-to-end slice phase starts.

## Frontend stack

Next.js (React) with static pages, MapLibre GL for the map, TanStack Query for API data, Tailwind CSS for styling, and Recharts or ECharts for charts.

- The map reads PMTiles directly from R2 through the PMTiles protocol for MapLibre. It never requests tiles from the API.
- Pages are static and are rebuilt when a new forecast is published.
- Lazy-load the map component so the page content renders first.
- The API is used only for metadata and point queries.
- Country, then season, then language are reader choices in header menus, driven by configuration and published forecasts and kept in the page address.
- The home route is the landing page specified under "Landing page" in `docs/methodology.md`; the map has its own route. Landing page content comes from the forecast metadata, never from hard-coded text.
- Landing page text is plain language for non-specialists: no jargon, about 60 words per section at most. Phones first, light and dark themes, no video or heavy images. Colours, type and spacing come from "Landing page design requirements" in the methodology, as Tailwind theme tokens. The working site name is East Africa Seasonal Outlook; keep it in one configuration value.
- The site works in five languages (English, Amharic, Afaan Oromo, Tigrinya, Somali), as "Languages" in the methodology says; English and Amharic first, and the Amharic version uses the Ethiopian calendar. All interface text lives in translation files, none in components, and the API returns codes, not display text. Mark every non-English string as a draft for review.

## Performance rules

- Do not loop a scikit-learn fit over grid cells. Ridge has a closed-form solution: solve it for all grid cells at once in NumPy. Use scikit-learn for lasso and logistic regression on principal components and pooled zones.
- Read each GRIB file once with cfgrib and convert it to Zarr. All later work reads Zarr.
- Open NetCDF with `engine="h5netcdf"`.
- Use flox-backed xarray groupby for climatologies, and numba only for a loop that cannot be vectorised.
- Use polars for tables. Do not add pandas-based table code where polars does the job.
- Use orjson responses in the API.
- No GPU code. The data is small.

## Environment variables

Create `.env.example` with these names and empty values. The real `.env` is never committed.

| Variable | Meaning |
| --- | --- |
| `SEASONAL_CHIRPS_DIR` | Folder holding the already downloaded CHIRPS data; read-only |
| `SEASONAL_C3S_DIR` | Folder holding the already downloaded C3S data; read-only |
| `SEASONAL_DATA_DIR` | Folder for this project's Zarr stores and outputs; defaults to `data/` |
| `CDSAPI_URL`, `CDSAPI_KEY` | Climate Data Store credentials, unless `~/.cdsapirc` is already set up |
| `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET` | Cloudflare R2 storage; needed from the pipeline phase on |

If a required variable is missing, fail with a message that names it. Do not fall back to a guessed path.

## Build phases

| Phase | Work | Done when |
| --- | --- | --- |
| 0 | Repository layout, environment, `.env.example`, CI for tests | `pytest` and `ruff check` run clean on an empty test suite |
| 1 | Inventory of the existing CHIRPS and C3S folders | `docs/data_inventory.md` is written and reviewed |
| 2 | Ingest to Zarr on the analysis grid; build the sample dataset | Stores open lazily; sample dataset committed |
| 3 | EOF baseline for one target, the whole season | Forecast map produced for a held-out year |
| 4 | Cross-validation and skill maps for that target | Skill metrics from the specification are reported |
| 5 | End-to-end slice: COG output, API endpoint, map on the frontend | The map shows in the browser from stored output |
| 6 | The two sub-seasons and the five monthly issues | All three targets and all start months run from configuration |
| 7 | C3S screening, bias correction, calibration, hybrid | Calibrated and hybrid skill compared with the baseline |
| 8 | Scheduled pipeline on GitHub Actions with R2 | A scheduled run publishes a forecast without the laptop |
| 9 | Decision-support features: threshold probabilities, analogue years, scorecard | Each verified as the methodology says |
| 10 | MJO sub-seasonal module | Not started until phase 8 is accepted |
| 11 | Pastoral outlooks: consecutive poor seasons, pasture, water, heat stress | Each verified on its own; no advice text; no map that ranks places against each other |
| 12 | Explanation panel and automatic bulletin | Numbers in every bulletin checked against the forecast table; nothing published without approval |

### Phase 1: inventory

Write `src/seasonal/data/inventory.py`, run as `python -m seasonal.data.inventory`. It reads the two existing data folders and writes `docs/data_inventory.md`. It downloads and modifies nothing.

Report for CHIRPS: file format, spatial resolution, spatial extent, first and last month, any missing months since 1981.

Report for C3S, per forecast system: system name and version, variables, file format, start months present, hindcast years present, real-time years present, number of ensemble members, lead months covered.

End the report with a list of what is missing against the requirement: rainfall and SST, start months January to May, hindcast years 1993 to 2016.

## Commands

Run with the environment activated, or prefix each with `uv run`.

```
pytest                              run the tests
ruff check .                        lint
python -m seasonal.data.inventory       phase 1 inventory
python -m seasonal.pipeline.run_monthly monthly forecast run (from phase 6)
uvicorn api.main:app --reload       local API (from phase 5)
```

## Tests

- Tests use only `tests/data/`. They never touch the existing data folders, the Climate Data Store or R2.
- The full suite should finish in about a minute.
- Each model has at least one test that checks no information from the held-out year reaches the fit.
