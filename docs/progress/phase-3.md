# Phase 3: EOF baseline for the whole season

Status: **part A (data, masks and predictor indices) reviewed and committed (`2427c56`); part B (the EOF baseline and the held-out forecast maps for 2017 and 2026) done and reviewed; committed with this report.**

## 1. What was built

### Part B: the EOF baseline

New files:

| File | What it does |
| --- | --- |
| `src/seasonal/models/eof_baseline.py` | The model as plain functions, no file input or output. `fit`: straight-line trend of the predictors marked `detrend: linear`, fitted on the training years; standardised predictors; square-root totals standardised at each cell; EOF analysis with xeofs (`use_coslat`, full SVD, 6 modes); one `LassoCV` per principal component with leave-one-out over the training years. `forecast_held_out`: the whole fit again for each training year left out (45 inner fits), which chooses the number of components and gives the width at each cell; then the forecast centre, the median in mm, the tercile boundaries of the training years and the three probabilities. The held-out row of the rainfall is never passed on |
| `src/seasonal/models/run_heldout.py` | `python -m seasonal.models.run_heldout --domain --season --target --year [--start-month]`: assembles the totals of the forecast area and the predictors of the month before the issue, runs the model and writes `data/outputs/eof_baseline/<domain>/<season>/<target>/start<MM>/heldout_<year>.zarr` and `.json` (every fitted value, inputs, settings, code commit). Refuses an issue with an observed part (phase 6) |
| `src/seasonal/validation/folds.py` | Leave-one-year-out folds |
| `config/models.yaml` | `eof_baseline`: components 4 to 6; lasso candidate strengths (100, smallest 0.001 of the largest), iteration limit |
| `notebooks/phase3_forecast_maps.py` | Part B review figures (exploration only, not imported) |
| `tests/test_eof_baseline.py`, `tests/test_run_heldout.py`, `tests/test_folds.py` | Tests, listed under Test results |

Changed files:

| File | Change |
| --- | --- |
| `src/seasonal/config.py` | `EofSettings` and `eof_settings()` read `models.yaml`; a predictor's `detrend` must be `linear` or absent |
| `config/predictors.yaml` | `detrend: linear` on the six SST predictors |
| `docs/methodology.md` | Stage 1 steps 2, 3, 5 and 6 and the CCA paragraph: the decisions of 2026-12-24 (latitude weighting, choice of the number of components, median shown in mm, width as RMS error, CCA with the benchmarks in phase 4); the trend details |
| `CLAUDE.md` | `config/models.yaml` added to the repository layout |
| `pyproject.toml` | One more warning filter: an xarray FutureWarning raised inside xeofs' own preprocessing |
| `src/seasonal/models/.gitkeep`, `src/seasonal/validation/.gitkeep` | Removed; the packages now have `__init__.py` |

### Part A: data, masks and predictor indices

New files:

| File | What it does |
| --- | --- |
| `src/seasonal/data/download.py` | Downloads the approved list (`docs/download_list.md`) into `data/raw/`, with a size and SHA-256 receipt per file in `receipts.json`. CHIRPS, ERSST and geoBoundaries over HTTPS; ERA5 through the Climate Data Store, with the number of GRIB messages checked. Waits and retries when a server answers 429 Too Many Requests. Sends ERA5 requests one at a time per dataset |
| `src/seasonal/data/ersst.py` | ERSST v5 files to `data/zarr/ersst_v5_monthly.zarr`: 2 degree grid kept, longitude made signed, months checked contiguous, every file checked against its receipt |
| `src/seasonal/data/era5.py` | ERA5 GRIB files to `data/zarr/era5_u_monthly.zarr` (u at 200 and 850 hPa) and `era5_msl_monthly.zarr`, each GRIB read once with cfgrib; 0.25 degree ERA5 grid kept |
| `src/seasonal/data/targets.py` | Whole-season and sub-season totals from the CHIRPS store, lazily; a total is missing where any of its months is missing; a season crossing the calendar year is refused because its year label is not decided |
| `src/seasonal/data/mask.py` | Country mask (geoBoundaries ADM0, at least half the cell area inside; Lake Tana outside) and one dry mask per target, `masked_<target>`, from that target's own mean and lower tercile, computed once from 1981 to 2026, with the flags behind it; `forecast_area()` gives the cells modelled for a target |
| `src/seasonal/predictors/indices.py` | The ten predictor indices of `config/predictors.yaml`, monthly, to `data/predictors/indices_monthly.parquet` with a JSON record of definitions and sources |
| `config/predictors.yaml` | Fixed index definitions, each marked published (with reference) or project definition, and the pool for Belg over Ethiopia |
| `notebooks/phase3_review_maps.py` | Review figures (exploration only, not imported) |
| `tests/data/country_mask_sample.zarr`, `tests/data/indices_sample.parquet`, `tests/data/README.md` | 1 degree country mask sample (ODbL 1.0); the ten monthly indices, December 1992 to December 2004, to go with the CHIRPS sample years (ERSST public domain, ERA5 CC-BY 4.0); the licences of the sample files |
| `tests/test_targets.py`, `test_mask.py`, `test_indices.py`, `test_ersst_era5.py`, `test_download.py` | Tests for the above |

Changed files:

| File | Change |
| --- | --- |
| `src/seasonal/data/chirps.py` | Also reads the 1981 to 1992 files this project downloaded (`data/raw/chirps_v3/africa_monthly/`); a month found twice stops the ingest |
| `src/seasonal/data/sample.py` | Also builds the country mask sample and the index sample (`build_index_sample`, which refuses a table with a month missing) |
| `src/seasonal/config.py` | `Season.tercile_reference_period`, `Domain.country_mask`, `DryMask.period`, predictor settings and pools; empty `.env` values no longer hide `~/.cdsapirc` |
| `config/seasons.yaml`, `config/domains.yaml` | Record from 1981, tercile reference 1991 to 2020, country mask, dry-mask period 1981 to 2026 |
| `docs/methodology.md`, `CLAUDE.md`, `docs/download_list.md` | The decision of 2026-12-24 to remove the trend inside the cross-validation loop; the decisions of 2026-12-22, as approved, including one dry mask per target and Lake Tana outside the country; the decisions of 2026-12-23: mask thresholds kept and "zero" meaning exactly zero, WPG not standardised, the Black Sea cells kept (Domain section, index table and Open decisions) |
| `config/predictors.yaml`, `config/domains.yaml` | Comments only, recording the decisions of 2026-12-23; no value changed |
| `pyproject.toml`, `uv.lock` | matplotlib as a dev dependency; warnings fail the tests, except one raised inside flox's own import code |
| `tests/test_config.py`, `test_chirps.py`, `test_grid.py`, `test_inventory.py`, `test_sample.py` | Updated for the new configuration fields; mask sample test; index sample tests |

## 2. Test results

Run on 2026-12-24 after part B:

```
uv run ruff check .
All checks passed!

uv run ruff check notebooks
All checks passed!

uv run pytest -q
........................................................................ [ 98%]
.                                                                        [100%]
73 passed in 17.15s
```

Part A ended with 60 tests (`60 passed in 19.65s`). The 13 new tests:

| Test | What it checks |
| --- | --- |
| `test_eof_baseline.py::test_no_information_from_the_held_out_year_reaches_the_fit` | The leakage test required by CLAUDE.md. The held-out year's rainfall set to 1,000,000 mm: every fitted value (trend, standardisation, EOF patterns and scores, lasso strengths and coefficients), the number of components, the inner errors, the selection counts, the width, the tercile boundaries, the forecast and the probabilities are identical. Its predictors set to ±50: every fitted value is identical and the forecast moves |
| `test_eof_baseline.py::test_width_is_the_rms_of_inner_errors_without_the_held_out_year` | The width equals the RMS of leave-one-out errors recomputed by hand from the training years only |
| `test_eof_baseline.py::test_trend_is_fitted_on_the_given_years_and_only_where_marked` | Exact trend removed; unmarked predictor untouched |
| `test_eof_baseline.py::test_full_rank_field_is_rebuilt_exactly_and_matches_xeofs` | With all modes and the true scores the field comes back to 1e-8, and the rebuild agrees with xeofs' `inverse_transform` |
| `test_eof_baseline.py::test_lasso_keeps_the_driving_predictor_for_each_pattern` | Synthetic rainfall driven by two predictors: each of the first two modes has its driver as largest coefficient |
| `test_eof_baseline.py::test_component_errors_are_area_weighted_and_pick_the_smallest` | Area weighting by cos(latitude) and the choice of the smallest error |
| `test_eof_baseline.py::test_tercile_probabilities_by_hand` | Normal probabilities against hand values; categories at the boundaries |
| `test_eof_baseline.py::test_held_out_year_must_be_in_the_record_once` | An absent held-out year is refused |
| `test_run_heldout.py::test_sample_run_from_assembly_to_output` | The committed samples (CHIRPS 1993 to 2004, mask, indices) from assembly to the output Dataset: December predictors, probabilities sum to 1, NaN outside the forecast area |
| `test_run_heldout.py::test_predictor_month_is_the_month_before_the_issue`, `::test_issues_with_an_observed_part_are_refused` | Predictor month; February-issue allowed, March refused for the whole season |
| `test_folds.py` (2 tests) | Each year held out once; absent or repeated years refused |

The held-out runs:

```
uv run python -m seasonal.models.run_heldout --domain ethiopia --season belg --target season --year 2017
wrote D:\seasonal_forecast_system\data\outputs\eof_baseline\ethiopia\belg\season\start01\heldout_2017.zarr
wrote D:\seasonal_forecast_system\data\outputs\eof_baseline\ethiopia\belg\season\start01\heldout_2017.json
held-out 2017: 1474 cells, 45 training years, 4 components kept (errors [1.0126, 1.0126, 1.0126])
most likely category, share of cells (below/near/above): [0.48, 0.151, 0.369]
run time 53.9 s

uv run python -W ignore -m seasonal.models.run_heldout --domain ethiopia --season belg --target season --year 2026
wrote D:\seasonal_forecast_system\data\outputs\eof_baseline\ethiopia\belg\season\start01\heldout_2026.zarr
wrote D:\seasonal_forecast_system\data\outputs\eof_baseline\ethiopia\belg\season\start01\heldout_2026.json
held-out 2026: 1474 cells, 45 training years, 4 components kept (errors [1.0215, 1.0215, 1.0215])
most likely category, share of cells (below/near/above): [0.132, 0.109, 0.759]
run time 60.2 s
```

The first run printed the xeofs FutureWarning on the console (the second was run with `-W ignore`); the results do not depend on it.

`uv` was called as `C:\Python313\python -m uv` because the shell now starts with `.venv` active, where `python -m uv` is not available. The commands are otherwise the ones above.

## 3. Evidence

### Part B: held-out forecasts for the whole season, January issue

Figures: `docs/progress/figures/phase-3/forecast_2017.png`, `forecast_2026.png` (forecast median, share of normal, most likely category, observed share and category, width), `tercile_probabilities.png`, `eof_patterns.png` (training years 1981 to 2025).

Each run: 1,474 cells, the 45 other seasons of 1981 to 2026 as training years, December predictors (2016-12 for 2017, 2025-12 for 2026), 45 inner fits plus one outer fit.

| | 2017 | 2026 |
| --- | --- | --- |
| Components kept | 4 | 4 |
| Inner-loop error for 4 / 5 / 6 components | 1.0126 / 1.0126 / 1.0126 | 1.0215 / 1.0215 / 1.0215 |
| Same measure for a leave-one-out climatology forecast | 45/44 = 1.0227 | 1.0227 |
| Variance of modes 1 to 6 (%) | 40.6, 14.7, 9.9, 5.0, 3.5, 2.8 | 40.4, 14.8, 10.1, 5.1, 3.3, 2.8 |
| Width, square-root mm, min / median / max | 1.80 / 2.97 / 5.57 | 1.71 / 3.00 / 5.67 |
| Most likely category, share of area (below / near / above) | 0.478 / 0.152 / 0.370 | 0.131 / 0.109 / 0.759 |
| Highest category probability, min / median / max | 0.334 / 0.415 / 0.659 | 0.335 / 0.434 / 0.648 |
| Forecast median as share of normal, 5th / 50th / 95th percentile | 0.80 / 0.99 / 1.15 | 0.94 / 1.10 / 1.31 |
| Observed category, share of area (below / near / above) | 0.389 / 0.293 / 0.318 | 0.143 / 0.426 / 0.431 |
| Observed total as share of normal, 5th / 50th / 95th percentile | 0.51 / 0.97 / 1.99 | 0.71 / 1.13 / 1.55 |
| Area where the most likely category was observed | 0.252 | 0.299 |
| Mean probability given to the observed category (1/3 = climatology) | 0.323 | 0.345 |
| Cells with a negative forecast centre | 0 | 0 |
| Run time | 53.9 s | 60.2 s |

Shares of area are weighted by cos(latitude); percentiles and min / median / max are over cells, unweighted (the run printout gives unweighted shares of cells, hence 0.48 there and 0.478 here). "Normal" is the median total of the training years.

What the numbers say, without reading skill into two years:

- **The inner-loop error is almost that of climatology.** The leave-one-out error of a climatology forecast in this measure is n/(n-1) = 45/44 = 1.0227. The model's 1.0126 (training years without 2017) and 1.0215 (without 2026) are 1 % and 0.1 % lower: averaged over the country, the model with these predictors adds very little. Phase 4 maps this cell by cell.
- **The three candidate numbers of components tie.** Modes 5 and 6 never had a predictor kept, in any of the 45 inner fits or the outer fit, so their predicted scores are zero and adding them changes nothing. The fewest, 4, are kept, as decided on 2026-12-24.
- **2017 was missed.** Observed: wet north (above normal over the northern highlands), dry southeast (below normal, about half of normal and less in the Somali region). Forecast: below normal most likely over the centre and northeast, above normal in the west and the southeast. The observed category got a mean probability of 0.323, below climatology.
- **2026 was forecast wet** (above normal most likely over 76 % of the area); 43 % of the area was observed above normal and 14 % below. The observed category got a mean probability of 0.345.
- **Near normal is rarely the most likely category** (11 to 15 % of the area), and its probability stays close to 33 %, as expected for a normal distribution about as wide as the tercile range.

How often each predictor was kept, of the 45 inner fits (held-out 2017; 2026 in brackets where different). "Outer" is the fit on all 45 training years used for the forecast:

| Mode | Outer, 2017 | Outer, 2026 | Niño 3.4 | WPG | WIO | IOD | CIO | Mediterranean | u850 | Jet latitude | Red Sea trough | Arabian High |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | WPG, Mediterranean, u850, jet | same | 0 | 26 (21) | 1 | 0 | 1 | 45 | 45 | 45 | 1 | 0 |
| 2 | none | none | 0 | 0 | 6 (0) | 0 | 4 (11) | 0 | 0 | 0 | 0 | 0 |
| 3 | Niño 3.4, u850, jet, Arabian High | Niño 3.4, u850, jet | 35 (33) | 0 | 0 | 0 | 0 | 0 (1) | 45 (44) | 45 | 0 (1) | 42 (8) |
| 4 | none | none | 0 | 5 (4) | 0 (1) | 0 (2) | 0 | 0 (4) | 0 | 1 (4) | 0 (1) | 5 (4) |
| 5 | none | none | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 6 | none | none | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

The mode numbers of the inner fits are counted by position; a pattern that changes rank between folds would be counted under another mode. Modes 1 to 3 explain about the same variance in every fold, which suggests the order is stable, but it is not checked pattern by pattern.

Mode 1 (40 % of the variance, one sign over the centre and east) is the one with a stable predictor set: the Mediterranean, the 850 hPa wind and the jet latitude are kept in all 45 inner fits of both runs. Mode 2 (northwest against southeast) has no predictor in the outer fits. The western Indian Ocean and the Niño 3.4 index, named in the methodology as predictors for the south and the northeast, are kept rarely or only for mode 3.

Trends removed (fitted on the training years without 2026; per year, and over 46 years): Niño 3.4 -0.003 °C (-0.12), WPG -0.020 °C (-0.92), western Indian Ocean +0.016 °C (+0.73), IOD +0.003 °C (+0.15), central Indian Ocean +0.012 °C (+0.56), Mediterranean +0.036 °C (+1.67). The lasso strengths chosen for modes 1 to 6 (2026 run): 2.60, 3.93, 1.67, 1.82, 1.16, 1.42.

### Downloads

| Item | Files | Bytes | Notes |
| --- | --- | --- | --- |
| CHIRPS v3.0, 1981-01 to 1992-12 | 144 | 754,622,772 | Server dates: 108 files 28 Nov 2024; all October and November files 29 Nov 2024; all June files 2 Dec 2024. Same v3.0 product. 16 files first failed with HTTP 429 and were fetched on retry |
| ERSST v5, 1980-12 to 2026-11 | 552 | 82,012,923 | NetCDF3 classic |
| ERA5 u at 200 and 850 hPa, 1980-12 to 2026-11 | 3 | 369,387,360 | 1,104 GRIB messages (2 + 1,080 + 22), as expected: months x levels |
| ERA5 mean sea level pressure, 1980-12 to 2026-11 | 3 | 184,693,680 | 552 GRIB messages (1 + 540 + 11), as expected |
| geoBoundaries ETH ADM0 | 1 | 125,115 | ODbL 1.0 |

### Stores

| Store | Content |
| --- | --- |
| `data/zarr/chirps_v3_monthly_ethiopia.zarr` | 551 months, 1981-01 to 2026-11, 48 x 60 cells; all 1,475 cells inside the country hold data in every month |
| `data/zarr/ersst_v5_monthly.zarr` | 552 months, 1980-12 to 2026-11, 89 x 180 cells, longitude -180 to 178 |
| `data/zarr/era5_u_monthly.zarr` | 552 months, 1980-12 to 2026-11, levels 200 and 850 hPa, 321 x 521 cells (30° S to 50° N, 20° W to 110° E); no missing value |
| `data/zarr/era5_msl_monthly.zarr` | 552 months, 1980-12 to 2026-11, 321 x 521 cells; units Pa; no missing value. January 1990 ranges from 1,006 to 1,036 hPa |

Check on ERSST: Niño 3.4 (cosine-weighted, 130 cells) is 28.9 °C in December 1997 and 25.0 °C in December 2010.

### Country mask

Figure: `docs/progress/figures/phase-3/country_mask.png`

- 1,475 of the 2,880 cells of the box are inside (at least half their area inside the border); 1,601 have some part inside; 34 have a fraction between 0.4 and 0.6.
- Area of the cells by fraction: about 1,133,600 km²; by the mask: about 1,128,300 km².
- Lake Tana is a hole in the geoBoundaries polygon, so four cells over the lake are outside (fractions 0.33, 0.10, 0.23, 0.04), although CHIRPS has values there. They stay outside (decision of 2026-12-22).
- The fraction is counted on a 0.005 degree sampling grid, 50 fine cells per side, so a half cell is a whole number of fine cells. A first version at 0.01 degrees gave 0.52 for an exact half cell; the count of inside cells is 1,475 with both.

### Season totals and dry-mask conditions, 1981 to 2026, cells inside the country

Figures: `docs/progress/figures/phase-3/mean_totals.png`, `docs/progress/figures/phase-3/dry_mask_flags.png`

| Target | Mean total, min / median / max (mm) | Mean below the minimum | Lower tercile exactly zero | Smallest lower tercile (mm) |
| --- | --- | --- | --- | --- |
| Whole season, Feb to May (minimum 50 mm) | 49.2 / 258.3 / 800.9 | 1 cell (12.375 N, 42.125 E, Afar, 49.2 mm) | 0 | 32.0 |
| FM (minimum 25 mm) | 0.9 / 66.0 / 297.8 | 318 cells | 0 | 0.0007 |
| AM (minimum 25 mm) | 30.7 / 192.8 / 597.5 | 0 | 0 | 21.4 |

- The 318 FM cells: 171 west of 40° E (the northwest and the western lowlands, as the methodology expects), 145 east of 42° E, of which 142 are in the southeast (south of 9° N), and 2 in between.
- One mask per target (decision of 2026-12-22). Forecast area: whole season 1,474 cells, FM 1,157, AM 1,475 (of 1,475 inside the country).
- No cell has a lower tercile of exactly zero, because CHIRPS v3 totals are rarely exactly zero (averaging 25 source cells leaves traces). For FM, 54 cells have a lower tercile below 1 mm and 214 below 5 mm.

### Predictor indices

Figure: `docs/progress/figures/phase-3/indices_monthly.png` (every month in grey, December in blue)

`data/predictors/indices_monthly.parquet`: 552 months, 1980-12 to 2026-11, ten indices, no missing value.

Cells used per box (SST: sea cells, holding SST in every month):

| Predictor | Cells |
| --- | --- |
| Niño 3.4 | 130 |
| WPG | Niño 4 box 130 (crosses the date line), west Pacific box 66 |
| Western Indian Ocean | 120 |
| IOD | 120 and 60 |
| Central Indian Ocean | 128 |
| Mediterranean | 79, of which 5 are in the Black Sea (42 and 44° N, 30 to 34° E) |
| 850 hPa zonal wind, equatorial Indian Ocean | 4,961 (41 x 121) |
| Jet latitude | band of 121 latitudes x 161 longitudes, averaged over longitude first |
| Red Sea trough | 1,681 (41 x 41) |
| Arabian High | 2,501 (41 x 61) |

Jet latitude against the edges of its 15 to 45° N search range: never on 15° N; on 45° N in 8 of 552 months, all July or August. December, the predictor month, ranges from 24.75 to 31.0° N (median 27.6° N) and never touches an edge. The December 1981 to 2026 mean 200 hPa wind over 20 to 60° E peaks at 45.8 m/s at 27.75° N.

December values, 46 years:

| Index | Mean | Standard deviation | Min | Max |
| --- | --- | --- | --- | --- |
| Niño 3.4 (°C) | 26.57 | 1.20 | 24.64 | 29.26 |
| WPG (°C) | -0.90 | 1.05 | -2.91 | 0.71 |
| Western Indian Ocean (°C) | 28.23 | 0.37 | 27.64 | 29.35 |
| IOD (°C) | -0.39 | 0.32 | -0.83 | 0.66 |
| Central Indian Ocean (°C) | 28.39 | 0.31 | 27.86 | 29.25 |
| Mediterranean (°C) | 17.05 | 0.61 | 15.91 | 18.32 |
| 850 hPa wind (m/s) | 2.80 | 2.63 | -4.07 | 7.27 |
| Jet latitude (° N) | 27.76 | 1.55 | 24.75 | 31.00 |
| Red Sea trough (Pa) | 101,526 | 70 | 101,346 | 101,703 |
| Arabian High (Pa) | 101,572 | 74 | 101,335 | 101,728 |

Checks against known years: December 1997 (El Niño, strong positive IOD) has Niño 3.4 28.9 °C, IOD +0.63 and 850 hPa easterlies of 4.1 m/s, the most easterly December. December 2010 (La Niña) has Niño 3.4 25.0 °C and WPG -2.91, the most negative December, with westerlies of 7.1 m/s.

The figure shows a rise of about 1 °C from 1981 to 2026 in December Mediterranean, western Indian Ocean and central Indian Ocean SST. The fitted linear trends of part B put it at +1.67, +0.73 and +0.56 °C over 46 years; they are removed inside the loop (decision of 2026-12-24).

## 4. Deviations from the methodology

Checked section by section (Domain and season split, Data, Predictors and Index definitions, Stage 1, Validation, Workflow, Development plan, Packages and file formats, and CLAUDE.md).

1. **ERSST is opened with the netcdf4 engine, not h5netcdf.** CLAUDE.md says to open NetCDF with `engine="h5netcdf"`. The ERSST v5 files are NetCDF3 classic, which h5netcdf cannot read (it fails with "file signature not found"). netcdf4 is already a core dependency.
2. **ERA5 is downloaded in 3 requests per dataset, not 47.** The approved download list gave one request per year. The Climate Data Store allows one queued request per dataset at a time, and the first yearly request waited more than 50 minutes in the queue, so 94 sequential requests would take days. The requests are now 1980-12, 1981 to 2025 and 2026-01 to 2026-11. Variables, levels, area, months and format are unchanged. The one queued yearly request this session had submitted was cancelled. The six requests waited between 4 and 13 hours each in the queue and ran in 1 to 2 minutes. Two of them (sea level pressure 1981 to 2025, job a70996de, and 2026, job 9d35a0a8) were collected by job id with a one-off script outside the repository, after the download process had lost its connection (a network name-resolution fault on this machine) and then stopped with the session: it checked that the job's dataset and request were exactly those of `era5_request`, counted the GRIB messages and wrote the same receipt as `download.py`. No request was sent twice.
3. **The ERSST and ERA5 stores are rebuilt on every run, not appended.** The methodology says the Zarr stores persist and only the new month is appended. The CHIRPS store appends; the two predictor stores are small and are rebuilt for now. Appending them belongs to the scheduled pipeline (phase 8).

Part B: none found against Stage 1 steps 1 to 6, the Predictors section, Validation (design) and Monthly forecast updates (January issue, predictors of the month before). CCA is left to phase 4, as decided on 2026-12-24. The dry mask comes from 1981 to 2026, the held-out years included, as the methodology says (computed once, not refitted inside the loop).

Not deviations, but choices made where the text did not say:

- Part B: the inner-loop errors are made standardised by dividing by the standard deviation of the outer training years at each cell, so all candidate numbers are compared on one scale.
- Part B: the lasso strength is the one with the lowest mean squared leave-one-out error (scikit-learn `LassoCV`), from 100 candidates log-spaced down to 0.001 of the largest useful one (`config/models.yaml`).
- Part B: standard deviations use n - 1. EOF signs are as xeofs returns them (arbitrary), which does not change the forecast.
- Part B: where the forecast centre is negative in square-root rainfall, the median in mm is 0. No cell had a negative centre.
- Part B: a total equal to a tercile boundary counts as near normal.
- Part B: "normal" in the share-of-normal maps is the median total of the training years.
- Part B: choosing the number of components and the width from the same inner errors makes the width slightly too narrow (noted when the width rule was approved).
- A box cell counts when its centre lies inside the box, edges included.
- "Sea cells only" means the cells that hold SST in every month of the record; a box cell with SST in some months only stops the run (none does).
- The jet latitude is the grid latitude (0.25 degrees) of the maximum, with no interpolation between grid points.
- The tercile boundary is the numpy linear quantile at 1/3.

## 5. Open questions

None left for phase 3.

Answered during the phase:

- 2026-12-22: one dry mask per target; Lake Tana stays outside.
- 2026-12-23: the 25 mm threshold stays for FM, including the 142 southeast cells; a zero lower tercile means exactly zero. The 5 Black Sea cells stay in the Mediterranean box; WPG is the plain difference of the two box means, not standardised; like every predictor it is still standardised inside the loop.
- 2026-12-24: the trend is a straight line in time, removed inside the loop from the six SST predictors only (WPG and IOD count as SST predictors), fitted on the training years only; not from the wind and pressure predictors or the rainfall.
- 2026-12-24: on a tie in the inner error, the fewest components are kept (Stage 1 step 3); this is what both runs did.
- 2026-12-24: the second held-out year is 2017; components chosen by the lowest inner error of the rebuilt standardised field; width is the RMS inner error; cos(latitude) weighting in the EOF analysis; the map shows the median in mm; `config/models.yaml` added; CCA in phase 4.

## 6. Not done

- The full leave-one-year-out loop over all 46 years, the skill maps and metrics, and the CCA benchmark: phase 4. Phase 3 ran the two held-out years only, so no skill is claimed.
- The two held-out runs were made with the part B code before it was committed: their JSON records `94f1131... (uncommitted changes)`. After a commit they can be rerun for a clean record (about one minute each).
- The fixed 1991 to 2020 tercile reference of the published forecast is not used: both maps are held-out years, so their boundaries come from the training years, as the methodology says for cross-validation.
- The xeofs warning is silenced in the tests only; the command line still prints it unless run with `-W ignore`.
- The index sample was written with `build_index_sample` directly, not with `python -m seasonal.data.sample`, so the committed CHIRPS sample was not rewritten. The command writes the same index sample.
- `docs/data_inventory.md` was not rerun: it describes the read-only folders, reviewed in phase 1, and still says CHIRPS there starts in 1993. The 1981 to 1992 months now come from this project's own downloads.
