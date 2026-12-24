# Phase 3: EOF baseline for the whole season

Status: **part A (data, masks and predictor indices) done and stopped for review.** Part B (the EOF model itself) has not started.

## 1. What was built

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

Run on 2026-12-24, after the ERA5 ingest and the index build:

```
uv run ruff check .
All checks passed!

uv run ruff check notebooks
All checks passed!

uv run pytest -q
............................................................             [100%]
60 passed in 19.65s
```

`uv` was called as `C:\Python313\python -m uv` because the shell now starts with `.venv` active, where `python -m uv` is not available. The commands are otherwise the ones above.

## 3. Evidence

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

The figure shows a rise of about 1 °C from 1981 to 2026 in December Mediterranean, western Indian Ocean and central Indian Ocean SST (see open question 2).

## 4. Deviations from the methodology

Checked section by section (Domain and season split, Data, Predictors and Index definitions, Stage 1, Validation, Workflow, Development plan, Packages and file formats, and CLAUDE.md).

1. **ERSST is opened with the netcdf4 engine, not h5netcdf.** CLAUDE.md says to open NetCDF with `engine="h5netcdf"`. The ERSST v5 files are NetCDF3 classic, which h5netcdf cannot read (it fails with "file signature not found"). netcdf4 is already a core dependency.
2. **ERA5 is downloaded in 3 requests per dataset, not 47.** The approved download list gave one request per year. The Climate Data Store allows one queued request per dataset at a time, and the first yearly request waited more than 50 minutes in the queue, so 94 sequential requests would take days. The requests are now 1980-12, 1981 to 2025 and 2026-01 to 2026-11. Variables, levels, area, months and format are unchanged. The one queued yearly request this session had submitted was cancelled. The six requests waited between 4 and 13 hours each in the queue and ran in 1 to 2 minutes. Two of them (sea level pressure 1981 to 2025, job a70996de, and 2026, job 9d35a0a8) were collected by job id with a one-off script outside the repository, after the download process had lost its connection (a network name-resolution fault on this machine) and then stopped with the session: it checked that the job's dataset and request were exactly those of `era5_request`, counted the GRIB messages and wrote the same receipt as `download.py`. No request was sent twice.
3. **The ERSST and ERA5 stores are rebuilt on every run, not appended.** The methodology says the Zarr stores persist and only the new month is appended. The CHIRPS store appends; the two predictor stores are small and are rebuilt for now. Appending them belongs to the scheduled pipeline (phase 8).

Not deviations, but choices made where the text did not say:

- A box cell counts when its centre lies inside the box, edges included.
- "Sea cells only" means the cells that hold SST in every month of the record; a box cell with SST in some months only stops the run (none does).
- The jet latitude is the grid latitude (0.25 degrees) of the maximum, with no interpolation between grid points.
- The tercile boundary is the numpy linear quantile at 1/3.

## 5. Open questions

Answered on 2026-12-22: one dry mask per target; Lake Tana stays outside.
Answered on 2026-12-23: the 25 mm threshold stays for FM, including the 142 southeast cells; a zero lower tercile means exactly zero. Both are in the methodology and in `config/domains.yaml`; the masks are unchanged by these answers.

Answered on 2026-12-23: the 5 Black Sea cells stay in the Mediterranean box; WPG is the plain difference of the two box means, not standardised (the methodology table said "standardised difference" and now says this). Like every predictor, WPG is still standardised inside the cross-validation loop before the regression. The stored indices are unchanged by these answers.

1. **The second held-out year** for the part B map: to be asked when part B reaches that step.
Answered on 2026-12-24: the trend is removed inside the cross-validation loop, fitted on the training years only (written into the methodology: Predictors, Stage 1 step 4, Validation design, Open decisions). Nothing in part A changes: the stored indices are not detrended.

Answered on 2026-12-24: the trend is a straight line in time, removed from the six SST predictors only (WPG and IOD count as SST predictors); the wind and pressure predictors and the rainfall are not detrended. In the methodology under Predictors and Open decisions.

## 6. Not done

- Part B: the EOF baseline, the lasso regression and the forecast map for a held-out year.
- The index sample was written with `build_index_sample` directly, not with `python -m seasonal.data.sample`, so the committed CHIRPS sample was not rewritten. The command writes the same index sample.
- `docs/data_inventory.md` was not rerun: it describes the read-only folders, reviewed in phase 1, and still says CHIRPS there starts in 1993. The 1981 to 1992 months now come from this project's own downloads.
