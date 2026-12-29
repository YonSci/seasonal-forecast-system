# Phase 5: end-to-end slice for the whole season

Status: **done, for review.** Part A (the pipeline's published outputs) was reviewed and committed as `53f7315` on 2026-12-25, with CI passing on Linux. Part B (the API and the map on the frontend) was committed as `0d051c4` on 2026-12-28, with the CI fix `3e549c4`; CI passes on Linux for both jobs. The map shows in the browser from the stored output: section 3 has the screenshots.

Decisions of 2026-12-25 used here:
- the map shows a **2026 demonstration**: the January 2026 issue as it would have been made, labelled a demonstration and not archived as an issued forecast;
- a cell has **no reliable forecast** where the cross-validated RPSS of the same model, target and issue over 1981 to 2026 is 0 or below;
- the **rainfall outlook** is the forecast median as a percent of the 1991 to 2020 median;
- the frontend builds the full map route plus a basic home page (part B).

The first two are recorded in `docs/methodology.md`.

Decisions of 2026-12-25 for part B, also recorded in the methodology:
- **map base:** no basemap; the national border from the geoBoundaries ADM0 polygon of the country mask, credited on the map;
- **where the pages get the forecast:** the static pages are built from `catalog.json` and `metadata.json` read straight from the published store; the browser asks the API only for point values;
- **home page:** every section of the landing page, listing only the features that exist;
- **dependencies:** uvicorn and orjson (Python, dev), http-server (frontend, dev), and next, react, maplibre-gl, pmtiles, @tanstack/react-query, tailwindcss, lucide-react and next-intl.
- The map decisions accepted earlier the same day (hatch over the grey cells, outlined too-dry cells, the same map colours in both themes) are built here.

## 1. What was built

| File | What it does |
| --- | --- |
| `src/seasonal/models/eof_baseline.py` | `forecast_issue` and the `Issue` result: the published forecast of one season year, trained on every earlier year, with categories and normal from the fixed tercile reference period, which must lie wholly inside the training years. The fitting core is now `_fit_and_predict`, shared with `forecast_held_out`, whose results are unchanged (its tests pass as before). |
| `src/seasonal/models/run_heldout.py` | `predictor_rows`, split out of `assemble`, gives the predictor row of a season year whose rainfall does not exist yet. |
| `config/maps.yaml` (new) | The skill-mask rule, the finest tile zoom (7), the "No reliable forecast" grey, and the variable, units, class breaks and colours of each published layer. |
| `src/seasonal/config.py` | `map_settings()` reads and checks `maps.yaml`: known score and period, increasing breaks, one more colour than breaks, `#rrggbb` colours. |
| `src/seasonal/outputs/rasters.py` (new) | Grid geometry from the cell centres (regular, square, north-up), `write_cog` (one-band deflate COG in EPSG:4326 whose pixels are the analysis cells), `colourise` (classes to RGBA; a value on a break goes to the upper class; NaN transparent; grey cells override). |
| `src/seasonal/outputs/tiles.py` (new) | `write_pmtiles`: the coloured grid is enlarged by whole cells to just finer than zoom 6, GDAL's MBTiles driver writes zoom 7 with nearest resampling and PNG tiles, nearest-neighbour overviews add the lower zooms, and the `pmtiles` package converts the result to PMTiles. It fails if GDAL writes any other top zoom, and removes the MBTiles file. |
| `src/seasonal/outputs/publish.py` (new) | Command `python -m seasonal.outputs.publish`. Fits the issue, reads the skill of the phase 4 hindcast, builds the published grids, and writes them (see the next table). Refuses to overwrite a forecast whose status is not `demonstration`. Only `--status demonstration` is accepted in this phase. |
| `src/seasonal/outputs/__init__.py` (new) | Package marker. |
| `tests/test_outputs.py` (new, 11 tests) | Grid geometry; COG round trip and layout; colour classes; tile enlargement; the colour of chosen cells read back from the PMTiles at zoom 7; refusal of a wrong zoom; the map settings and their checks. |
| `tests/test_publish.py` (new, 9 tests) | The issue fit; **leakage**; the reference period check; the skill mask; the output files, points, metadata and catalog; the archive; the missing-skill message; the status outlines. |
| `notebooks/phase5_published_layers.py` (new) | Review figure: stitches the zoom-6 tiles of every layer and adds the legend from `metadata.json`. |
| `pyproject.toml`, `uv.lock` | `pmtiles` 3.8.2 added as a core dependency. |
| `docs/methodology.md` | The two decisions of 2026-12-25 (Validation, "Where skill is absent"; Landing page design requirements, "Map colours"). |

What one publish run writes, under `data/outputs/published/<domain>/<season>/<issue YYYY-MM>/<target>/`:

| File | Content |
| --- | --- |
| `outlook.tif`, `prob_below.tif`, `prob_near.tif`, `prob_above.tif`, `skill.tif` | One COG per layer of `maps.yaml`. Forecast values only where the forecast is reliable; NaN elsewhere. |
| `status.tif` | uint8 per cell: 1 outside the season, 2 no reliable forecast, 3 forecast; 0 (nodata) outside the country. |
| `<layer>.pmtiles` | The coloured map tiles of each layer, zooms 4 to 7. Grey where there is no reliable forecast; transparent outside the season and outside the country. |
| `status.geojson` | Outlines of the cells outside the season and of those with no reliable forecast, joined where they touch, on exact cell edges. These are for a texture over them in part B (see Open questions). |
| `points.parquet` | One row per cell of the country, with codes and numbers for the point query: `lat, lon, status, most_likely, percent_of_normal, prob_below, prob_near, prob_above, median_mm, normal_mm, tercile_lower_mm, tercile_upper_mm, rpss`. Forecast values are null where there is no reliable forecast. |
| `metadata.json` | Codes only, no display text. Holds: status; model; domain, season and target; season year; start month; issue; predictor month; training years; tercile reference period; components kept; the skill-mask source (hindcast path, its commit and creation time); grid; status codes; cell counts; category shares; per-layer file names, breaks, colours, units and zooms; the point columns; commit and creation time. |
| `archive/fit.json`, `archive/forecast.zarr` | Everything fitted (the same record as the held-out runs), and the forecast before the skill mask. |

Each run also rewrites `data/outputs/published/catalog.json`, the list of published forecasts for the API and the frontend.

### Part B

**Pipeline additions** (`src/seasonal/outputs/publish.py`, `config/predictors.yaml`, `src/seasonal/config.py`):

| What | Detail |
| --- | --- |
| `published/<domain>/outline.geojson` | `write_outline`: the geoBoundaries ADM0 polygon that the country mask is built from, checked against its download receipt, coordinates rounded to 4 decimals (about 11 m), with its licence (ODbL 1.0), credit and SHA-256. 50,195 bytes for Ethiopia, 2,879 points. |
| `catalog.json` | A `domains` entry per domain with a published forecast, naming its outline file. |
| `metadata.json` | Three more code fields: `season_targets` (each target's months), `season_start_months` and `data_sources` (`chirps`, then the source code of each predictor field). |
| `config/predictors.yaml` | Each field carries a `source` code (`ersst`, `era5`); `predictor_settings()` refuses a field without one. |

**The API** (`api/`):

| File | What it does |
| --- | --- |
| `api/main.py` | FastAPI app, read-only. `GET /health`; `GET /v1/catalog`; `GET /v1/forecasts/{domain}/{season}/{issue}/{target}` (the stored `metadata.json`); `.../point?lat=&lon=` (the row of the cell holding the point, read from `points.parquet` with DuckDB). Only paths listed in the catalog are opened. Responses are codes and numbers, written with orjson, with a 5-minute cache header. `SEASONAL_DATA_DIR` is required: without it every route answers 503, naming the variable. `SEASONAL_API_CORS_ORIGINS` lists the allowed origins. |
| `api/requirements.txt` | fastapi, uvicorn, orjson, duckdb: nothing from the modelling stack. |
| `tests/test_api.py` (new, 13 tests) | Every route on a forecast published from the sample; 404 for anything outside the catalog, including `..` paths; every cell of the sample queried at its centre and near a corner; withheld values; outside the country and outside the grid; the edges of the grid; CORS; and the import test. |

**The frontend** (`frontend/`, Next.js 16.5.3 as a static export, React 19.3, Tailwind 4.3, MapLibre GL 6.23, pmtiles 4.5, TanStack Query 5, next-intl 4.17, Lucide):

| File | What it does |
| --- | --- |
| `src/app/(root)/page.tsx`, `src/app/[lang]/page.tsx` | `/` and `/en/` forward the reader to the outlook chosen last on this device, else the first one published; with nothing published, they say so. |
| `src/app/[lang]/[country]/[season]/layout.tsx` | One page per published country and season (`generateStaticParams` from the catalog); the header. With nothing published, one placeholder page that says so. |
| `src/app/[lang]/[country]/[season]/page.tsx` | The home page: hero (title, issue month, demonstration banner, "Open the map"), latest outlook card, how reliable it is, about, what the maps show, data sources, method in brief, footer. All numbers come from `metadata.json`. |
| `src/app/[lang]/[country]/[season]/map/page.tsx` | The map page, for the latest issue. The target and layer are kept in the address (`?target=&layer=`). |
| `src/components/Header.tsx` | Site name; links to Outlook, Maps, Method and Data; country, season and language menus from the catalog and the offered languages; theme switch. Remembers the choice on the device. |
| `src/components/OutlookCard.tsx` | The share of the country where each outcome is most likely, in words, numbers, icons and a bar; also the no-reliable and too-dry shares. |
| `src/components/map/ForecastMap.tsx` | MapLibre, loaded only in the browser after the page. The PMTiles come straight from the published store through the PMTiles protocol, drawn with nearest resampling. A hatch is drawn over the no-reliable cells and an outline round the too-dry cells, both from `status.geojson`; the national border comes from `outline.geojson`. The background and border follow the theme; the layers do not. |
| `src/components/map/MapView.tsx`, `Legend.tsx`, `PointPanel.tsx` | The layer switch, the legend built from the stored breaks and colours (with the hatch and outline entries), and the values of a tapped place from the API, with a waiting message for a slow wake-up. |
| `src/lib/published.ts` | Build-time reader of the published store (`SEASONAL_PUBLISHED_SOURCE`: a folder now, an R2 address later). |
| `src/lib/format.ts`, `legend.ts`, `names.ts`, `choice.ts`, `types.ts` | Number and date formatting with Latin numerals; legend classes; display names of codes from the translation files; the remembered choice; the types of the published files. |
| `messages/en.json` | Every piece of interface text. |
| `src/app/globals.css` | The methodology's colour tokens for both themes, the type and the breakpoints, as Tailwind 4 theme tokens. |
| `src/config/site.ts` | The site name, in one value; the methodology link; the layer order. |
| `scripts/copy-maplibre-worker.mjs` | Copies MapLibre's worker into `public/` before each build (see Deviations). |
| `e2e/screenshots.spec.ts`, `playwright.config.ts` | The screenshot test on desktop and phone sizes. |
| `.env.example` | `SEASONAL_PUBLISHED_SOURCE`, `NEXT_PUBLIC_PUBLISHED_URL`, `NEXT_PUBLIC_API_URL`. |

**Other files:**
- `.github/workflows/tests.yml`: a `frontend` job runs `npm ci`, lint, type check and a build with nothing published, then checks that the page says no forecast is published.
- `.env.example`: `SEASONAL_API_CORS_ORIGINS`.
- `README.md`: running the site locally.
- `pyproject.toml`, `uv.lock`: fastapi 0.168.5, httpx2 2.18.2, orjson 3.13.0, uvicorn 0.58.0 in the dev group; `pythonpath = ["."]` so that the tests can import `api`.
- `docs/methodology.md`: the map-base and page-source decisions.
- `api/.gitkeep` and `frontend/.gitkeep` removed.

## 2. Test results

```
> python -m pytest -q
114 passed in 24.07s

> ruff check .
All checks passed!

> ruff format --check src tests
48 files already formatted
```

The same suite, rerun just before the commit `53f7315` after the methodology and report edits:

```
> python -m pytest -q
114 passed in 157.94s (0:02:37)
```

The longer time came from load on this machine, not from the code: nothing but the two documents changed between the runs, and CI ran the whole job in 47 s.

**CI on GitHub Actions (Linux)** for `53f7315`, run 51806419518, workflow `tests`: `completed success` in 47 s. All 114 tests passed there, including the tile tests. So the Linux rasterio wheel's GDAL has the MBTiles driver, as the Windows one does.

Phase 4 ended with 94 tests; phase 5 part A adds 20:

```
> python -m pytest tests/test_outputs.py tests/test_publish.py -v
tests/test_outputs.py::test_grid_geometry PASSED
tests/test_outputs.py::test_cog_round_trip PASSED
tests/test_outputs.py::test_colourise_classes_edges_gaps_and_grey PASSED
tests/test_outputs.py::test_enlargement_puts_the_grid_between_two_zooms PASSED
tests/test_outputs.py::test_pmtiles_hold_each_cell_colour_at_its_place PASSED
tests/test_outputs.py::test_pmtiles_refuse_a_zoom_gdal_did_not_write PASSED
tests/test_outputs.py::test_map_settings_follow_the_decisions PASSED
tests/test_outputs.py::test_map_settings_refuse_bad_layers[[1, 2]-["#000000", "#111111"]-colours] PASSED
tests/test_outputs.py::test_map_settings_refuse_bad_layers[[2, 1]-["#000000", "#111111", "#222222"]-increase] PASSED
tests/test_outputs.py::test_map_settings_refuse_bad_layers[[1, 2]-["#000000", "#111111", "red"]-colours] PASSED
tests/test_outputs.py::test_map_settings_refuse_an_unknown_score PASSED
tests/test_publish.py::test_issue_fit_is_the_held_out_fit_of_the_last_year PASSED
tests/test_publish.py::test_issue_reads_no_season_of_the_forecast_year_or_later PASSED
tests/test_publish.py::test_issue_refuses_a_reference_period_outside_the_training_years PASSED
tests/test_publish.py::test_fields_withhold_the_forecast_where_skill_is_absent PASSED
tests/test_publish.py::test_fields_refuse_a_skill_grid_of_another_mask PASSED
tests/test_publish.py::test_outputs_metadata_points_and_catalog PASSED
tests/test_publish.py::test_archive_keeps_the_forecast_before_the_skill_mask PASSED
tests/test_publish.py::test_missing_skill_names_the_command_to_run PASSED
tests/test_publish.py::test_status_outlines_cover_exactly_the_cells_of_each_state PASSED
============================= 20 passed in 9.94s ==============================
```

What the main tests check, all on the committed 1° sample:

- **Leakage** (`test_issue_reads_no_season_of_the_forecast_year_or_later`):
  - the setup: the 2003 issue is run twice. In the second run, the rainfall of 2003 and 2004 is multiplied by 5, plus 100 mm, and their predictors are replaced by −x + 3;
  - the result: centre, width, terciles, normal, probabilities and the number of components are identical, and the fit ends in 2002;
  - the control: changing the issue's own predictor row does move the forecast.
- **Same fit as held-out:** the 2004 issue trains on the same years as the held-out 2004 run, so its centre, width and components equal that run exactly. Its terciles and normal equal those of the reference years 1994 to 2002, not those of the training years.
- **Tiles:** each cell of a test grid gets its own colour, with red marking the column and green the row. The colour is read back at the cell's centre from the zoom-7 tile and matches for four cells; a transparent cell has alpha 0.
- **Points:** every row of `points.parquet` equals the COG at its cell, for both the status and the outlook value. Rows without a reliable forecast hold nulls, and their COG cells hold NaN.
- **Skill mask:**
  - a cell exactly at the threshold, RPSS 0, counts as no reliable forecast;
  - the withheld fields are NaN in grey cells and finite in forecast cells;
  - the skill score, normal and terciles stay in every cell of the area;
  - the category shares sum to 1.
- **Status outlines:** the polygon area of each state equals its cell count times the cell area, and every corner lies on a cell edge.

The 2026 demonstration run on the full data:

```
> python -m seasonal.outputs.publish --domain ethiopia --season belg --target season --year 2026 --status demonstration
wrote D:\seasonal_forecast_system\data\outputs\published\ethiopia\belg\2026-01\season
demonstration 2026-01 season: trained [1981, 2025], terciles [1991, 2020], 4 components
cells: {'outside_season': 1, 'no_reliable_forecast': 749, 'forecast': 725}
share of the country: below 0.048, near 0.024, above 0.419, no_reliable_forecast 0.509, outside_season 0.001
catalog: 1 forecast(s)
run time 33.6 s
```

The run was repeated after the commit, so that the outputs record committed code:

```
> python -m seasonal.outputs.publish --domain ethiopia --season belg --target season --year 2026 --status demonstration
wrote D:\seasonal_forecast_system\data\outputs\published\ethiopia\belg\2026-01\season
demonstration 2026-01 season: trained [1981, 2025], terciles [1991, 2020], 4 components
cells: {'outside_season': 1, 'no_reliable_forecast': 749, 'forecast': 725}
share of the country: below 0.048, near 0.024, above 0.419, no_reliable_forecast 0.509, outside_season 0.001
catalog: 1 forecast(s)
run time 90.9 s
```

Against the first run, `metadata.json` differs only in `created_utc` and `code_commit`, which is now `53f73150325adf665035b6362c9244799f2a2015` with no uncommitted changes. `points.parquet` is identical. The longer run time is the same machine load as in the test rerun.

The run used `PYTHONIOENCODING=utf-8` and `PYTHONWARNINGS=ignore`, as in phase 4, for the xeofs FutureWarning.

### Part B

```
> python -m pytest -q
129 passed in 43.76s

> ruff check .
All checks passed!

> ruff format --check src tests api
50 files already formatted
```

Part B adds 15 tests: 13 in `tests/test_api.py` and 2 in `tests/test_publish.py`.

```
> python -m pytest tests/test_api.py tests/test_publish.py -v -k "api or outline or data_sources"
tests/test_api.py::test_health_and_catalog PASSED
tests/test_api.py::test_missing_data_folder_names_the_variable PASSED
tests/test_api.py::test_forecast_metadata_is_served_as_stored PASSED
tests/test_api.py::test_only_catalogued_forecasts_are_opened[/v1/forecasts/dom/test/2004-02/season] PASSED
tests/test_api.py::test_only_catalogued_forecasts_are_opened[/v1/forecasts/dom/other/2004-01/season] PASSED
tests/test_api.py::test_only_catalogued_forecasts_are_opened[/v1/forecasts/dom/test/2004-01/..] PASSED
tests/test_api.py::test_only_catalogued_forecasts_are_opened[/v1/forecasts/dom/test/2004-01/%2E%2E] PASSED
tests/test_api.py::test_only_catalogued_forecasts_are_opened[/v1/forecasts/dom/test/2004-01/season%2F..%2F..] PASSED
tests/test_api.py::test_point_returns_the_row_of_the_cell PASSED
tests/test_api.py::test_point_withholds_the_forecast_where_there_is_none PASSED
tests/test_api.py::test_point_outside_the_country_and_outside_the_grid PASSED
tests/test_api.py::test_cors_allows_only_the_configured_origins PASSED
tests/test_api.py::test_api_imports_no_pipeline_or_numerical_package PASSED
tests/test_publish.py::test_status_outlines_cover_exactly_the_cells_of_each_state PASSED
tests/test_publish.py::test_outline_is_the_country_mask_border_rounded PASSED
tests/test_publish.py::test_data_sources_are_codes_of_the_pool_fields PASSED
====================== 16 passed, 8 deselected in 20.45s ======================
```

The status-outline test is from part A; the `-k` filter matched it too.

**CI on GitHub Actions (Linux).** The first run, for `0d051c4` (run 52268782031), failed: 117 passed, 2 failed and 10 errors, all in `tests/test_api.py`, with `ModuleNotFoundError: No module named 'api'`. Locally the suite had been run as `python -m pytest`, which puts the working folder on Python's path; CI runs `pytest`, which does not. The fix `3e549c4` adds `pythonpath = ["."]` to the pytest settings in `pyproject.toml`. Run locally the way CI runs it:

```
> pytest -q
129 passed in 128.88s (0:02:08)
```

The long time came from load on this machine at that moment; CI ran the same suite in 28 s. For `3e549c4`, run 52271309569, workflow `tests`: `completed success`.
- **Job `test`:** 47 s, `129 passed in 28.24s`.
- **Job `frontend`:** 31 s. Lint, typecheck and the build pass ("Compiled successfully in 2.5s"), and the empty-catalog page contains "No forecast has been published yet.".

**The demonstration after the commit.** It was rerun on `0d051c4`, so the outputs record committed code:

```
> python -m seasonal.outputs.publish --domain ethiopia --season belg --target season --year 2026 --status demonstration
wrote D:\seasonal_forecast_system\data\outputs\published\ethiopia\belg\2026-01\season
demonstration 2026-01 season: trained [1981, 2025], terciles [1991, 2020], 4 components
cells: {'outside_season': 1, 'no_reliable_forecast': 749, 'forecast': 725}
share of the country: below 0.048, near 0.024, above 0.419, no_reliable_forecast 0.509, outside_season 0.001
catalog: 1 forecast(s)
run time 159.2 s
```

Against the run before the commit:
- `metadata.json` differs only in `created_utc` and in `code_commit`, which is now `0d051c404d454b6916d70ed2181622c3f161c00f` with no uncommitted changes.
- `points.parquet` and `outline.geojson` are byte-identical (SHA-256 checked).
- The later commit `3e549c4` changes only the pytest settings, so the pipeline code is unchanged.
- The long run time is the same machine load.

**The import test** starts a fresh Python process, imports `api.main`, and checks that none of these was loaded: `seasonal`, xarray, rasterio, dask, scikit-learn, xeofs, xskillscore, zarr, polars, pandas, numba, numpy, pyarrow. Run by hand, the API process loads duckdb, orjson, pydantic and starlette, and not numpy.

**Frontend checks:**

```
> npm run lint
> eslint
(no problems)

> npm run typecheck
> next typegen && tsc --noEmit
✓ Types generated successfully

> npm run build            (SEASONAL_PUBLISHED_SOURCE=../data/outputs/published)
✓ Compiled successfully
Route (app)
┌ ○ /
├ ○ /_not-found
├   /[lang]
│ └ ● /en
├   /[lang]/[country]/[season]
│ └ ● /en/ethiopia/belg
└   /[lang]/[country]/[season]/map
  └ ● /en/ethiopia/belg/map
```

A build with no published source, as in CI, makes `/en/none/none/` and `/en/none/none/map/`. The pages `/en/`, `/en/none/none/` and `/en/none/none/map/` each contain "No forecast has been published yet.", which is what the CI job checks.

**Screenshot test**, against the three local servers (static site on 3000, published store on 8081, API on 8000). It was run first in the installed Microsoft Edge, while the Playwright Chromium download was still running:

```
> PW_CHANNEL=msedge npx playwright test
Running 6 tests using 2 workers
  ok 2 [desktop] › e2e\screenshots.spec.ts:28:3 › home page, light (4.1s)
  ok 1 [phone] › e2e\screenshots.spec.ts:28:3 › home page, light (4.6s)
  ok 3 [desktop] › e2e\screenshots.spec.ts:28:3 › home page, dark (1.7s)
  ok 4 [phone] › e2e\screenshots.spec.ts:28:3 › home page, dark (2.1s)
  ok 5 [desktop] › e2e\screenshots.spec.ts:43:1 › map page: layers, legend and a tapped place (3.7s)
  ok 6 [phone] › e2e\screenshots.spec.ts:43:1 › map page: layers, legend and a tapped place (3.8s)
  6 passed (12.0s)
```

Then in Playwright's own Chromium, once it had downloaded. This run wrote the screenshots in section 3:

```
> npx playwright test
  ok 2 [desktop] › e2e\screenshots.spec.ts:28:3 › home page, light (1.8s)
  ok 1 [phone] › e2e\screenshots.spec.ts:28:3 › home page, light (2.3s)
  ok 3 [desktop] › e2e\screenshots.spec.ts:28:3 › home page, dark (859ms)
  ok 4 [phone] › e2e\screenshots.spec.ts:28:3 › home page, dark (1.2s)
  ok 5 [desktop] › e2e\screenshots.spec.ts:43:1 › map page: layers, legend and a tapped place (4.7s)
  ok 6 [phone] › e2e\screenshots.spec.ts:43:1 › map page: layers, legend and a tapped place (4.8s)
  6 passed (9.3s)
```

What it checks:
- the heading and the demonstration banner on each page;
- the map drawing everything visible before each screenshot (MapLibre's `idle` event);
- the layer kept in the address;
- that the legend shows its title and the "No reliable forecast" entry;
- tapping the map at 9.03° N, 38.74° E (Addis Ababa), where the panel shows the API's answer, "Most likely: Wetter than usual";
- no console error and no page error.

The first runs found two faults, both fixed before the run above:
- **MapLibre's worker did not load**, so the GeoJSON sources never loaded and the map never finished drawing.
- **The map was rebuilt on every layer change**, because writing the layer into the address re-rendered the page. The address is now changed with the browser's history API, and the map lives as long as its forecast's folder.

The test's idle wait also now resets on every layer change, so it cannot pass on a stale state.

## 3. Evidence

**The published layers as their tiles draw them:** `docs/progress/figures/phase-5/published_layers.png`. The figure stitches the zoom-6 tiles of each layer, the same images MapLibre will draw, and adds the legend from `metadata.json`.

**The issue fit against the phase 3 held-out run.** The 2026 issue trains on 1981 to 2025, the same years as the phase 3 held-out 2026 run.

| Field | Largest difference from `heldout_2026.zarr` |
| --- | ---: |
| centre (square-root mm) | 0.0 |
| width (square-root mm) | 0.0 |
| median (mm) | 0.0 |
| probability below normal | 0.207: expected, because the categories now come from 1991–2020 rather than the training years |

**The demonstration, January 2026 issue, whole season:**

| | Value |
| --- | --- |
| Training years | 1981 to 2025 |
| Predictor month | December 2025 |
| Tercile reference period | 1991 to 2020 |
| Components kept | 4 |
| Cells in the country | 1,475 |
| Forecast (RPSS > 0) | 725 |
| No reliable forecast (RPSS ≤ 0) | 749 |
| Outside the season (dry mask) | 1 |
| Share of the country, by cos(latitude): below / near / above most likely | 0.048 / 0.024 / 0.419 |
| Share of the country: no reliable forecast / outside the season | 0.509 / 0.001 |

The forecast cells, read from `points.parquet`:

| | Min | Median | Max |
| --- | ---: | ---: | ---: |
| Percent of normal | 80.5 | 121.2 | 171.1 |
| Probability below normal | 0.080 | | 0.551 |
| Probability near normal | 0.104 | | 0.523 |
| Probability above normal | 0.164 | 0.557 | 0.744 |
| Cross-validated RPSS | 0.0001 | | 0.334 |

Most likely category among the 725 forecast cells: above 619, below 71, near 35.

**File sizes.** The published files total 283 KB without the archive:

| Layer | Zooms | Tiles | PMTiles (bytes) | COG (bytes) |
| --- | --- | ---: | ---: | ---: |
| outlook | 4 to 7 | 39 | 36,698 | 5,320 |
| prob_below | 4 to 7 | 39 | 33,352 | 5,326 |
| prob_near | 4 to 7 | 39 | 33,797 | 5,281 |
| prob_above | 4 to 7 | 39 | 37,095 | 5,321 |
| skill | 4 to 7 | 39 | 36,030 | 5,443 |

The remaining files:
- `points.parquet`: 59,904 bytes;
- `status.geojson`: 13,176 bytes, holding 24 no-reliable polygons and 1 outside-season polygon;
- `status.tif`: 1,506 bytes.

**Colour check** with the dataviz palette validator, comparing the grey `#C9CFCB` with each class colour. The figures are ΔE in OKLab ×100, for normal vision and for the worst colour-vision deficiency.

| Comparison | ΔE, normal / colour-blind |
| --- | --- |
| Lightest class of each ramp | 9.4 to 12.2 / 8.7 to 12.4 |
| Skill class `#bdd7e7` | 3.8 / 3.6 |
| Near-normal class `#dadaeb` | 5.3 / 5.0 |
| Outlook and above-normal class `#80cdc1` | 8.9 / 2.8 |

All of these are below the normal-vision floor of 15. The darker grey `#A7AFAA` was also tried: it moves the problem to the middle classes (ΔE down to 8.0 / 4.8). No single grey separates from every class of five ramps, so the grey needs a texture as a second signal. That is the purpose of `status.geojson` (Open questions, item 2).

### Part B: the map in the browser

Screenshots, all from the stored 2026 demonstration, in `docs/progress/figures/phase-5/`:

| File | What it shows |
| --- | --- |
| `site_map_desktop_outlook.png` | The map page, rainfall outlook: BrBG classes, hatched grey cells, the border, the legend with units. |
| `site_map_desktop_prob_above.png` | The chance of a wetter season. |
| `site_map_desktop_skill.png` | Reliability (RPSS in Blues), with the one too-dry cell outlined in the northeast. |
| `site_map_desktop_point.png` | A tap near Addis Ababa and its values from the API. |
| `site_map_phone_*.png` | The same four on a phone (Pixel 7 size), legend below the map. |
| `site_home_desktop_light.png`, `site_home_desktop_dark.png`, `site_home_phone_light.png`, `site_home_phone_dark.png` | The home page in both themes. |

**The tapped place, the API and the map agree.** The panel in `site_map_desktop_point.png` (tap at 9.05° N, 38.72° E) and the API, asked directly for 9.03° N, 38.74° E:

```
> curl "http://localhost:8000/v1/forecasts/ethiopia/belg/2026-01/season/point?lat=9.03&lon=38.74"
{"domain":"ethiopia","season":"belg","issue":"2026-01","target":"season","status_of_forecast":"demonstration",
 "query":{"lat":9.03,"lon":38.74},"cell":{"lat":9.125,"lon":38.625},"status":"forecast","most_likely":"above",
 "values":{"percent_of_normal":131.39,"prob_below":0.1257,"prob_near":0.2502,"prob_above":0.6241,"median_mm":403.41,
 "normal_mm":307.03,"tercile_lower_mm":279.39,"tercile_upper_mm":366.93,"rpss":0.1584}}
```

(Numbers shortened here; the API returns them in full.) The panel shows:
- most likely wetter than usual;
- the chances of a drier, normal and wetter season as 13%, 25% and 62%;
- expected rainfall of 131% of normal (403 mm), with a normal of 307 mm and a normal range of 279 to 367 mm;
- a skill score of 0.16.

The cell holding 9.03° N, 38.74° E spans 9.0–9.25° N and 38.5–38.75° E, centre 9.125° N, 38.625° E.

A cell with no reliable forecast, 7.0° N, 40.0° E (cell centre 7.125° N, 40.125° E):
- `status` is `no_reliable_forecast`;
- every forecast value is null;
- the normal (327 mm), the normal range and the skill score (−0.030) are still given.

**The home page numbers** come from `metadata.json`:

| On the page | Value | From |
| --- | --- | --- |
| Drier, near normal, wetter than usual | 5%, 2%, 42% | `category_shares` 0.048, 0.024, 0.419 |
| No reliable forecast; outside the season | 51%; under 1% | 0.509; 0.001 |
| Reliable over | 49% of the country | below + near + above |
| Seasons learned from | 45 seasons, 1981 to 2025 | `training_years` |
| Compared with | 1991 to 2020 | `tercile_reference_period` |
| Updates planned | January to May | `season_start_months` |

**Page weight** of the built site, every file the page loads before the map, gzip-compressed:

| Page | Files | Raw | Gzip |
| --- | ---: | ---: | ---: |
| Home | 13 | 738 KB | 256 KB (JavaScript 196, fonts 47, HTML 8, CSS 5) |
| Map page, before the map | 15 | 746 KB | 263 KB |

The methodology target is under about 500 KB, not counting the map. The map then loads its own code (1,019 KB raw, 274 KB gzip) and MapLibre's worker (494 KB raw, 140 KB gzip), plus about 37 KB of tiles per layer.

**Text contrast** (WCAG ratio) of the theme tokens:

| Pair | Light | Dark |
| --- | ---: | ---: |
| Text on background | 16.04 | 15.83 |
| Text on surface | 16.77 | 14.29 |
| Muted text on background | 6.04 | 8.10 |
| Muted text on surface | 6.31 | 7.31 |
| Accent (links) on background | 5.23 | 9.94 |
| Button text on accent | 5.47 | 8.97 |

All are above the 4.5 the methodology asks for.

## 4. Deviations from the methodology

Checked section by section:

- **Objective and scope, Domain and season split, Data, Predictors:**
  - None. The layers are the anomaly map and the three tercile probability maps on the 0.25° grid, for the whole-season target.
  - Nothing is named after Belg or Ethiopia; paths and metadata carry the configuration keys.
- **Modelling approach, Stage 1:** none. The issue fit trains on every earlier year with the predictors of the month before the issue, using the same steps as the cross-validated fit.
- **Monthly forecast updates:** January issue only, as planned; the other start months come in phase 6.
- **Validation, the skill mask:**
  - **Different categories.** The mask comes from the phase 4 hindcast, whose categories are the training-year terciles inside cross-validation, as decided. The published forecast uses 1991–2020 terciles, so the score that decides the mask was computed with slightly different category boundaries from the forecast it masks.
  - **The demonstration year is in the hindcast.** The hindcast covers 1981 to 2026, so the 2026 demonstration is masked by a score that includes the 2026 fold, one of 46. A real issue would be masked by the hindcast of earlier years only.
- **System architecture and deployment:**
  - Everything is local; R2 comes in phase 8, as planned.
  - `catalog.json` is an addition. The methodology says the country and season lists "come from the configuration and the published forecasts"; this file is how the published forecasts are listed.
- **Packages, file formats and caching:**
  - **Point values.** They come from a Parquet table, not from the COG, because the API may not import rasterio. Both are written from the same grids, and a test checks they agree. The methodology lists DuckDB over Parquet as an option.
  - **Tile tool.** MBTiles from GDAL, then the `pmtiles` package, as proposed.
  - **`pmtiles` is a core dependency, not a development one** as the approved plan said. The publish module imports it, and the pipeline will run it.
- **Frontend and Landing page design requirements:**
  - **Near-normal colour.** The near-normal chances map uses ColorBrewer Purples, not grey, because grey marks "No reliable forecast". The "Normal" label token stays grey.
  - **Brown and green ramps.** The below- and above-normal ramps are light-to-dark brown and green drawn from BrBG. They are close to single-hue but not ColorBrewer single-hue ramps.
  - **Outside-season cells.** These are transparent in the tiles, where the methodology says they are "shown as outside the Belg season". They are marked in `status.tif`, `status.geojson` and the point table; how the map shows them is part B (Open questions, item 3).
  - **"Colour is never the only signal".** For the grey this is not yet met (Evidence, colour check); the texture is planned for part B.
  - **Dark theme.** The tiles are rendered once, with the light-theme grey (Open questions, item 4).
- **Build order and safeguards:** the forecast is masked where cross-validated skill is absent. The ICPAC and EMI comparison is still not done (phase 4).
- **Development plan:** none beyond the above.

### Part B

- **System architecture and deployment:**
  - Everything runs locally; Render, Vercel and R2 come in phase 8. A local file server with Range requests stands in for R2.
  - New environment variables, which the CLAUDE.md table does not list: `SEASONAL_API_CORS_ORIGINS`, `SEASONAL_PUBLISHED_SOURCE`, `NEXT_PUBLIC_PUBLISHED_URL`, `NEXT_PUBLIC_API_URL`.
- **Packages:**
  - **`httpx2` in place of `httpx`.** Starlette 1.11, which FastAPI 0.168 uses, deprecates `httpx` for its test client and asks for `httpx2`. Both are dev only.
  - **orjson responses.** FastAPI 0.168 deprecates its own `ORJSONResponse`, so `api/main.py` has a six-line class that calls `orjson.dumps`.
  - **Tailwind theme tokens.** Tailwind 4 keeps them in `globals.css` (`@theme`), not in a JavaScript configuration file. They are still defined once.
  - **MapLibre's worker** is copied into `public/` before each build and set with `setWorkerUrl`. MapLibre 6 looks for it next to its own module, which the bundler moves.
  - **Browser.** The test can also run in the installed Microsoft Edge (`PW_CHANNEL=msedge`), which was used while the Chromium download was slow. The screenshots in this report are from Playwright's Chromium.
  - **Charts.** No chart library was added; no chart is needed yet.
- **Frontend, Choosing country, season and language:**
  - **English only**, as planned: no other language has been reviewed. The Amharic version and its Ethiopian calendar are not built.
  - `/` and `/<lang>/` forward with a script, because a static site has no server redirects. Without scripts they show links to every published outlook.
- **Landing page:**
  - **Latest outlook:** only the whole-season card; the two sub-season cards come with phase 6.
  - **Hero:** no preview image of the forecast map; only the title, the issue month and the button.
  - **What the maps show** lists only what exists: the rainfall outlook, the chances maps, the reliability map and "Your location". It leaves out season so far, choices, your threshold, similar past years and the scorecard.
  - **Data sources** lists what this model uses: CHIRPS, NOAA ERSST and ERA5, from the metadata's `data_sources`, plus the border. C3S is not listed: it is not used yet.
  - **Method in brief:** the methodology's draft has three steps, the second about the C3S models. The page shows three steps written for the EOF baseline, keyed by the model code, so a hybrid forecast will bring its own.
  - **How reliable it is** gives the share of the country with a reliable forecast. It does not yet name regions.
  - **Footer:** no next-update date. A demonstration has none, and the issue schedule comes with phases 6 and 8.
- **Landing page design requirements:**
  - **Sharing:** the title and description are set; the preview image is not made.
  - **Speed:** Lighthouse was not run. The first load was measured instead (Evidence).
  - **Keyboard:** the menus, the layer switch, the map's zoom buttons and MapLibre's keyboard panning all work. A place's values can only be reached by pointing or tapping on the map: there is no keyboard way to choose a place yet.
- **API:** the point route also returns `status_of_forecast` (`demonstration`), so a client can label the answer.

`config/maps.yaml` is a fifth configuration file, which the CLAUDE.md layout does not list.

## 5. Open questions

Items 1 to 4 were accepted as proposed on 2026-12-25 and are recorded in the methodology under "Map colours"; they are kept here as the record of what was asked.

1. **Class breaks and colours** in `config/maps.yaml` (accepted). These are my proposals and can be changed in configuration alone:
   - outlook: 50, 70, 85, 95, 105, 115, 130, 150 % of normal, in the 9 BrBG classes;
   - chances maps: 0.35, 0.40, 0.45, 0.50, 0.60;
   - skill: 0.05, 0.10, 0.20, 0.30, in Blues;
   - Purples for near normal.
2. **Texture over the grey cells** (accepted). I propose that the map in part B draws a hatch over the "No reliable forecast" cells from `status.geojson`, using a MapLibre fill pattern, crisp at every zoom. The grey fill stays.
3. **Cells outside the season** (accepted). I propose they stay transparent, with a thin outline from `status.geojson` and a legend entry "Outside the season (too dry)". The alternative is a distinct fill colour, which the methodology has no token for.
4. **Dark theme for the maps** (accepted: the same colours in both themes).
   - My recommendation: the map layers keep the same colours in both themes, and the page around them follows the theme.
   - The alternative: a second set of tiles using the dark grey `#3A4741`, which doubles the tile files.
5. **Still open from phase 4:**
   - Guji and the Oromia special zones left out of the south and southeast;
   - the 64 zones in the ADM2 file against the 74 in its metadata;
   - your approval of the ADM2 download.

Part B:

6. **The wording of the home page.** Every English sentence is mine, in `frontend/messages/en.json`, within the 60-word limit. The reliability sentence, "In past years this forecast did better than the usual rainfall over 49% of the country", needs your check in particular.
7. **A keyboard way to choose a place**, such as a coordinate or place-name box beside the map. Propose it for a later phase, or add it now?
8. **The screenshot test in CI.** It needs a published forecast. CI could publish one from the 1° sample and run the test there. Or it stays a local check run for each phase report, as now.

## 6. Not done

- **Deployment:** the API on Render, the site on Vercel and the store on R2, with its CORS rule: phase 8.
- **Languages:** Amharic, its Ethiopian calendar and the other three languages.
- **The hero map preview and the sharing image.**
- **Lighthouse:** not run.
- **A real January 2027 issue.** The December 2026 ERSST and ERA5 arrive about 6 to 10 January, and the ERA5 download needs your approval.
- **Issued forecasts** and the archive that is never recomputed: phase 8. Today only the refusal to overwrite a non-demonstration forecast exists, tested by hand-editing the status.
- **COG validation** was checked through GDAL's `LAYOUT=COG` tag, not with GDAL's `validate_cloud_optimized_geotiff.py`, which needs the GDAL Python bindings.
