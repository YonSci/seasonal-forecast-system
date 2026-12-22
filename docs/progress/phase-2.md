# Phase 2: CHIRPS v3.0 to Zarr on the analysis grid, and the sample dataset

Date: 2026-12-22

## 1. What was built

| File | What it does |
| --- | --- |
| `config/domains.yaml` | The `ethiopia` entry: bounds 3 to 15 N and 33 to 48 E (cell edges), 0.25 degree grid, `min_valid_fraction: 0.5`. Also the dry-cell mask values from the methodology (50 mm season, 25 mm sub-season, mask where the lower tercile boundary is zero), which are stored now and used from phase 3. |
| `src/seasonal/config.py` | Adds `Domain`, `DryMask`, `domains()` and `domain(key)`. Bounds must be ordered and lie on the grid lines; an unknown key lists the known ones. |
| `src/seasonal/data/grid.py` | The analysis grid of a domain (cell centres, ascending), the fine grid of a source over the same bounds, and `block_factor()`, which refuses a source grid that does not nest. |
| `src/seasonal/data/chirps.py` | `python -m seasonal.data.chirps --domain <key> [--rebuild]`. Here is what it does: <ul><li>Finds the `chirps-v3.0.YYYY.MM.tif` files under `SEASONAL_CHIRPS_DIR` and reads only the domain window of each, lazily, one month per dask chunk. `-9999` counts as missing.</li><li>Averages 5 x 5 blocks with xarray `coarsen`. A cell is missing when fewer than 13 of its 25 cells are valid. Writes `precip` (mm) and `valid_cells` to `<SEASONAL_DATA_DIR>/zarr/chirps_v3_monthly_<domain>.zarr` in chunks of 120 months by the full grid.</li><li>Stores the name, size and SHA-256 of every source file.</li><li>On a later run, verifies that ingested files are unchanged and appends only months after the last one, in chunks that line up with the store. It refuses gaps, earlier months and a store inside a source folder.</li><li>Checks the source folders before and after.</li></ul>`open_chirps()` opens the store lazily. |
| `src/seasonal/data/sample.py` | `python -m seasonal.data.sample --domain <key>`. It takes 1993 to 2004 from the store and averages 4 x 4 blocks to 1 degree, with the same valid-cell rule. It writes `tests/data/chirps_sample.zarr` with one chunk per variable. |
| `src/seasonal/data/readonly.py` | `snapshot()` and `compare_snapshots()`, moved out of `inventory.py`, which now imports them, so that the inventory and the ingest share them. |
| `tests/data/chirps_sample.zarr` | The sample: 144 months by 12 by 15 cells, 112 KB in 9 files. CHIRPS is in the public domain. |
| `tests/test_chirps.py` | 8 tests on made-up GeoTIFFs. They check block means and valid counts against values worked out cell by cell, including a cell with 13 of 25 valid (kept) and one with 12 (missing). They also cover: lazy opening; appending only new months, with earlier values unchanged and a second run adding none; a changed source file stopping the run unless `rebuild`; refusal of a gap, a misaligned file and a store inside the source folder; an unchanged source folder with no `.aux.xml` files. |
| `tests/test_grid.py` | 4 tests: the Ethiopia grid (48 x 60, centres 3.125 to 14.875 N and 33.125 to 47.875 E, factor 5 from 0.05 degrees), a non-nesting grid refused, an unknown domain, and a bound off the grid lines. |
| `tests/test_sample.py` | 2 tests: the committed sample opens lazily with the expected months, grid and values, and `build_sample` block means and year selection on a tiny case. |
| `docs/methodology.md` | Data table: "CHIRPS" → "CHIRPS v3.0", with a dated decision note. You decided this. |

## 2. Test results

```
$ uv run ruff check .
All checks passed!

$ uv run pytest -W error
platform win32 -- Python 3.12.16, pytest-9.2.0, pluggy-1.7.0
collected 27 items

tests\test_chirps.py ........                                            [ 29%]
tests\test_config.py ......                                              [ 51%]
tests\test_grid.py ....                                                  [ 66%]
tests\test_inventory.py ......                                           [ 88%]
tests\test_package.py .                                                  [ 92%]
tests\test_sample.py ..                                                  [100%]

============================= 27 passed in 14.55s =============================
```

`-W error` turns every warning into a failure; none was raised.

The real ingest, with an independent `find` listing of `D:\calibrated_seasonal_rainfall\data\raw\chirps` (path, size, modification time) before and after:

```
$ uv run python -W error -m seasonal.data.chirps --domain ethiopia
D:\seasonal_forecast_system\data\zarr\chirps_v3_monthly_ethiopia.zarr: 407 months written; holds 407 months, 1993-01 to 2026-11
real    0m45.174s

entries: 869 / 869
find check: identical

$ uv run python -m seasonal.data.chirps --domain ethiopia      (second run)
D:\seasonal_forecast_system\data\zarr\chirps_v3_monthly_ethiopia.zarr: 0 months written; holds 407 months, 1993-01 to 2026-11
real    0m17.668s

$ uv run python -W error -m seasonal.data.sample --domain ethiopia
Wrote D:\seasonal_forecast_system\tests\data\chirps_sample.zarr: {'lon': 15, 'lat': 12, 'time': 144}
```

The second run spends its time checking the SHA-256 of the 407 ingested files.

## 3. Evidence

**The store opens lazily.** This was checked with a scratch script that is not part of the repository: `open_chirps()` followed by checks.

```
lazy (dask-backed): True | dims {'time': 407, 'lat': 48, 'lon': 60} | dtype float32
dask chunks (time): (120, 120, 120, 47) | lat/lon: (48,) (60,)
zarr chunks on disk: (120, 48, 60) | first/last month: 1993-01 2026-11
months consecutive: True | count 407
```

The store is 3.9 MB in 17 files, in `data/zarr/`, which git ignores.

**Cells and the valid-cell rule** (every month has the same pattern):

| Valid 0.05 degree cells of 25 | Cells | Result |
| --- | --- | --- |
| 25 | 2,631 | kept |
| 13 to 24 | 41 | kept, mean of the valid cells |
| 1 to 12 | 39 | missing |
| 0 | 169 | missing (sea) |

That gives 208 missing cells in every month, all of them sea or coast in the Red Sea and Gulf of Aden, outside Ethiopia.

**Independent comparison** with the other project's own CHIRPS v3.0 0.25 degree file (`chirps/et/et_chirps3_monthly_r25.nc`). It was made from the same GeoTIFFs with a 13-of-25 rule, by different code.

```
same grid: True | common months 404 1993-01 to 2026-08
missing in the same cells: True
max |difference| 0.000092 mm, mean 2.18e-06 mm over 1079488 values
valid counts identical: True
```

The differences are float32 rounding.

**A first look at the season totals,** which the phase 3 mask will use: the mean February to May total over 1993 to 2026 ranges from 6 to 826 mm, and 226 of the 2,672 cells with data are below 50 mm. This counts the whole box, neighbouring countries and southwest Yemen included.

**Sample dataset** `tests/data/chirps_sample.zarr`: 1993-01 to 2004-12, 12 x 15 cells at 1 degree (centres 3.5 to 14.5 N, 33.5 to 47.5 E), values 0.0 to 575.96 mm. 13 of the 180 cells are missing (sea).

## 4. Deviations from the methodology

Checked against `docs/methodology.md` section by section and against CLAUDE.md.

1. **C3S data is not yet in Zarr.** The CLAUDE.md phase table says "Ingest to Zarr on the analysis grid" without naming datasets. The methodology's Workflow finishes the statistical baseline before any dynamical data comes in, so the C3S conversion is left for phase 7. Agreed in the plan.
2. **The domain is a box, 3 to 15 N and 33 to 48 E.** It includes parts of Eritrea, Djibouti, Somalia, Kenya, Uganda, South Sudan, Sudan and Yemen. The methodology says "Ethiopia is one model domain" but does not say whether cells outside the border are used. That is a phase 3 question (see open questions).
3. **Valid-cell rule, `min_valid_fraction: 0.5`, giving 13 of 25.** This is not in the methodology. You agreed it in the plan. It only affects coastal cells outside Ethiopia.
4. **Zarr stores without consolidated metadata.** Zarr 3.4 warns that consolidated metadata is not part of the Zarr v3 specification, so the stores are written and read without it. They stay plain Zarr v3.
5. **Only the final CHIRPS product.** The methodology uses the preliminary product for the latest month and replaces it at the next run. That belongs to the monthly pipeline (phases 6 and 8) and is not built here.
6. **Sample choices:** 1993 to 2004 at 1 degree. CLAUDE.md asks for "a few years, coarsened grid". 12 years were chosen so that the phase 3 and 4 tests have enough years to leave one out. Agreed in the plan.

## 5. Open questions

1. **The model's cells.** Should the model use every cell of the box or only cells inside Ethiopia's border? Using the border needs a boundary dataset, which is an existing open decision for the bulletins. Needed at the start of phase 3.
2. **Mask thresholds (50 and 25 mm),** which the methodology itself leaves open until the first mask map is reviewed. That map comes in phase 3.
3. **Observed predictors.** Choose ERSST or OISST, and approve the ERA5 download list. The draft list follows this phase, as agreed.
4. Still open from phase 1:
   - ECMWF March and April starts;
   - ECMWF SST without members;
   - the ECMWF system version for the Jan, Feb and Sep starts.

## 6. Not done

- C3S ingest to Zarr (phase 7).
- The preliminary CHIRPS product for the latest month (pipeline phases).
- No peak-memory measurement; memory is bounded by the chunking, one month of 240 x 300 cells per read and 120 months of 48 x 60 cells per write.
- Nothing has been committed.
