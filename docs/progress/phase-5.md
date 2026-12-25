# Phase 5: end-to-end slice for the whole season

Status: **part A done** (the pipeline's published outputs), part B (the API and the map on the frontend) not started. Part A was reviewed and committed as `53f7315` on 2026-12-25, with CI passing on Linux.

Decisions of 2026-12-25 used here:
- the map shows a **2026 demonstration**: the January 2026 issue as it would have been made, labelled a demonstration and not archived as an issued forecast;
- a cell has **no reliable forecast** where the cross-validated RPSS of the same model, target and issue over 1981 to 2026 is 0 or below;
- the **rainfall outlook** is the forecast median as a percent of the 1991 to 2020 median;
- the frontend builds the full map route plus a basic home page (part B).

The first two are recorded in `docs/methodology.md`.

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

## 6. Not done

- **Part B:** the API (`api/main.py`, `api/requirements.txt`), the frontend, the CI frontend job, the Playwright screenshot, and the test that the API does not import the pipeline.
- **A real January 2027 issue.** The December 2026 ERSST and ERA5 arrive about 6 to 10 January, and the ERA5 download needs your approval.
- **Issued forecasts** and the archive that is never recomputed: phase 8. Today only the refusal to overwrite a non-demonstration forecast exists, tested by hand-editing the status.
- **COG validation** was checked through GDAL's `LAYOUT=COG` tag, not with GDAL's `validate_cloud_optimized_geotiff.py`, which needs the GDAL Python bindings.
