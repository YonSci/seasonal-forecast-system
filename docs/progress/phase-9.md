# Phase 9: decision-support features

Status: **built, for review. Nothing is committed, uploaded to R2 or deployed.**

The phase is done when threshold probabilities, analogue years and the scorecard are "each verified as the methodology says". Each one was built to the decisions of 2027-01-02:
- **Thresholds:** the chance is read from each kept system; the presets are the percentiles of 1991 to 2020; points only for now; maps masked by the rule of the tercile maps.
- **Analogues:** weights from the EOF baseline; same ENSO direction only; the check's forecast is the counts plus one.
- **Scorecard:** demonstrations are scored, in a record of their own.

Each feature is verified in cross-validation or against the published files (section 3). Where the methodology left a detail open, I proposed one and implemented it.

Then, on 2027-01-02, you accepted my recommendations for the open questions. They are recorded as decisions in `docs/methodology.md` and implemented; section 5 gives each answer and what was done.

The 2026 demonstrations (five issues, 13 targets) were republished with the new layers on 2027-01-02, and the scorecard was run on them.

## 1. What was built

### Threshold chosen by the reader

| File | What it does |
| --- | --- |
| `src/seasonal/models/thresholds.py` (new) | Pure NumPy, used in these ways: <ul><li>percentiles of the CHIRPS totals;</li><li>the chance below a threshold for one system, Φ((√(T − measured) − centre)/width), which is 0 once the measured part passes T;</li><li>the mean over the kept systems;</li><li>below and above events;</li><li>Brier scores, the Brier skill score per cell and per area, and the reliability table.</li></ul> |
| `src/seasonal/validation/run_thresholds.py` (new) | Cross-validated skill of the presets over the 1993 to 2016 hindcast of the multi-system model. <ul><li>The percentiles of each fold come from its training years only.</li><li>It checks that the stored centres and widths give back the hindcast's tercile probabilities, each system against its own fold bounds (tolerance 1e-5).</li><li>It writes `thresholds.json` and `skill_thresholds.zarr` beside the multi-system hindcast.</li></ul> |
| `src/seasonal/outputs/threshold_layers.py` (new) | The preset grids of a published forecast: <ul><li>the chance, masked where the preset's own BSS is not above 0;</li><li>the amount in mm and the BSS;</li><li>the 10th and 90th percentiles;</li><li>each kept system's centre and width.</li></ul> It also writes the `thresholds` record of the metadata. |
| `src/seasonal/config.py`, `config/models.yaml`, `config/maps.yaml` | <ul><li>A `thresholds:` section: rarest percentile 10; presets dry 1 in 5 (20th, below), dry 1 in 10 (10th, below) and wet 1 in 5 (80th, above); `triggers: {}`; mask BSS above 0; 10 reliability bins.</li><li>Three map layers with `mask: own`.</li><li>`colours.categories` for the observed category map.</li></ul> |
| `src/seasonal/validation/run_c3s.py`, `hindcast.py` | The remaining centre is stored in square-root rainfall (`centre_remaining_sqrt`). |
| `src/seasonal/outputs/publish.py` | <ul><li>Adds the threshold grids and columns to the multi-system forecast.</li><li>A layer with its own mask gets its own grey cells (`<key>_no_skill.geojson`).</li><li>Calls the analogue layers for both models.</li></ul> |
| `api/main.py` | <ul><li>`GET /v1/forecasts/{…}/threshold?lat&lon&mm&event`: plain-Python arithmetic on the stored parameters, using `math.erf`, with no model computation.</li><li>Codes `event_not_known` (422) and `no_threshold_for_forecast` (404), and the statuses `outside_country` and `threshold_too_rare`, the latter with the amounts offered.</li><li>The chance is withheld where the cell's forecast is.</li><li>The point route hides the distribution parameters.</li></ul> |

### Analogue years

| File | What it does |
| --- | --- |
| `src/seasonal/models/analogues.py` (new) | <ul><li>Weights, the square root of Σ coef² over the modes kept.</li><li>Predictors with the trend removed and standardised as the fit does.</li><li>The weighted distance.</li><li>The Niño 3.4 change over the 3 months before the predictor month (NaN means unknown).</li><li>The choice among same-direction years only: 5 computed, 3 shown, ties to the earlier year.</li><li>The probabilities (n + 1)/8 and the area category.</li></ul> |
| `src/seasonal/validation/run_analogues.py` (new) | Leave-one-year-out check over 1981 to 2026. <ul><li>Each fold's EOF baseline is refitted on its training years, with the number of components read from the hindcast; the refit must keep the hindcast's predictors.</li><li>Scores: the RPSS per cell and per area, the label, and the share of analogues from the last ten years.</li><li>Writes `skill.json` and `skill_all.zarr`.</li></ul> |
| `src/seasonal/outputs/analogue_layers.py` (new) | The analogues of one issue: <ul><li>the map of each year shown (the whole target as a percent of the reference median, in the outlook colours);</li><li>the record: how each year ended, the agreement codes, the label and the check.</li></ul> It returns `available: false, why: no_predictor_values` when the index table lacks the predictor month. |
| `src/seasonal/pipeline/run_monthly.py` | The hindcast step runs `run_thresholds` after the multi-system hindcast. When the index table exists, it also runs the EOF hindcast if missing, then `run_analogues`. |

### Scorecard

| File | What it does |
| --- | --- |
| `src/seasonal/outputs/scorecard.py` (new) | Scores every published forecast whose target is complete in the final CHIRPS, from the published files only. <ul><li>The cells where the forecast was shown, against the tercile bounds it was published with.</li><li>Scores: the share where the most likely category occurred, the RPSS against a third each, and the reliability of the below and above chances.</li><li>Writes `scorecard_issued.json` and `scorecard_demonstration.json`, and the observed category map (`observed/<year>/<target>/observed_category.{tif,pmtiles}`).</li><li>An issued entry, once written, is never rescored.</li></ul> CLI: `python -m seasonal.outputs.scorecard`. |
| `api/main.py` | `GET /v1/scorecard/{domain}/{season}/{issued\|demonstration}`, with code `scorecard_not_found`. |
| `src/seasonal/pipeline/scheduled.py`, `remote.py` | The scheduled run scores after publishing and uploads the scorecards and observed maps, with a five-minute cache. |

### Site

| File | What it does |
| --- | --- |
| `frontend/src/components/map/MapView.tsx`, `ForecastMap.tsx`, `Legend.tsx` | <ul><li>The three preset layers, each with its own grey cells and caption.</li><li>The analogue years' maps as layers.</li><li>`ForecastMap` reads only the grid and status file from the metadata (`MapMeta`).</li></ul> |
| `frontend/src/components/map/PointPanel.tsx` | The preset chances at a place; an amount of the reader's own, answered by the API; "Whether to act on it is your decision." |
| `frontend/src/app/[lang]/[country]/[season]/page.tsx` | "Years like this one" on the landing page: the three years, how they ended, the agreement and the illustration-only label. |
| `frontend/src/app/[lang]/[country]/[season]/scorecard/page.tsx` (new), `frontend/src/components/map/ComparisonMaps.tsx` (new) | <ul><li>The scorecard page: the issued record, then the demonstrations apart.</li><li>A summary sentence per season, a table per forecast and the reliability table.</li><li>The forecast map beside the map of what happened, one pair at a time.</li></ul> |
| `frontend/src/components/Header.tsx`, `lib/published.ts`, `lib/types.ts`, `lib/format.ts`, `config/site.ts`, `messages/en.json` | <ul><li>A Scorecard link, the loaders and the types.</li><li>A number that rounds to zero is shown without a minus sign: the table showed "-0.00".</li><li>The English texts.</li></ul> |
| `frontend/e2e/screenshots.spec.ts` | Three phase 9 tests: the threshold layers and an amount at Addis Ababa; the analogue years and one year's map; the scorecard and its maps. |

### Docs and review

- `docs/methodology.md`: 10 proposal bullets under "Decision-support features" and 4 Open decisions items.
- `docs/download_list.md` section 9: first a proposal; approved on 2027-01-02 (section 5).
- `README.md`: the phase 9 commands.
- `docs/deployment.md`: the scorecard in the scheduled run and its cache.
- `notebooks/phase9_review.py`: the two review figures.

### After the answers of 2027-01-02

| File | What it does |
| --- | --- |
| `src/seasonal/pipeline/scheduled.py` | <ul><li>**Step 2b, predictor values** (download list section 9): `extend_predictors` adds to the index table the months it lacks up to the issue's predictor month. It downloads ERSST and ERA5 for those months only, appends the ERSST month to the store and computes the new rows. A month not yet published leaves the table as it is, and the run page says the forecast went out without analogue years.</li><li>**The scorecard run after the season:** `--scorecard`, in the second month after a season's last month (`scorecard_month`: July for Belg), or any month with `--force`. It fetches the final CHIRPS months still missing, scores and pushes the scorecard, and asks the site to rebuild. Scheduled on the 16th of every month; it does nothing outside its month (section 5).</li><li>`--workers`, by default the machine's processors, for the hindcasts.</li><li>After a forecast, the EOF hindcasts of the issue's targets are pushed back to the state with their caches.</li></ul> |
| `src/seasonal/pipeline/remote.py` | The state now holds: <ul><li>the ERSST store, the index table and its record;</li><li>the ERSST and monthly-ERA5 receipts;</li><li>the EOF baseline's hindcast folder of each target and start month (`eof_hindcast_dir`).</li></ul> The ERA5 stores stay out. |
| `src/seasonal/data/ersst.py` | `append`: new monthly files after the store's last month, without a gap, on the store's grid, matching their receipts. A month the store holds is left as it is. |
| `src/seasonal/data/era5.py` | `read_months`: the scheduled run's month files, read as the stores are. |
| `src/seasonal/data/download.py` | `download_era5_months`: one request per kind and year, named by month (`era5_pl_202612.grib`), into `raw/era5_monthly/`. A refused request is counted, not raised. |
| `src/seasonal/predictors/indices.py` | `new_rows`, the rows of given months computed as the whole table is, refusing a missing value (NaN or null); `extend`, rows added after the last month without a gap, the earlier rows unchanged. |
| `frontend/playwright.config.ts` | `workers: 1`. |
| `frontend/e2e/screenshots.spec.ts` | The scorecard test reads the pair to choose and its tile address from the scorecard record, so it also runs against R2 in the workflow's site check. |
| `docs/methodology.md` | <ul><li>The ten proposals are decisions.</li><li>New decision bullets: reliability above one half; analogues shown without skill; predictor values in the scheduled run; the scorecard run after the season.</li><li>Open decisions: five items checked, among them section 10 of the download list.</li><li>The ENSO-direction bullet: the 1980 ERSST is fetched.</li></ul> |
| `docs/download_list.md` | Section 9 approved, with how the runner uses it; section 10, the final CHIRPS of the scorecard run, approved on 2027-01-02. |
| `.github/workflows/monthly_forecast.yml` | <ul><li>The scorecard run: a schedule on the 16th (`"0 6 16 * *"`) and a `scorecard` input for a manual run, both adding `--scorecard`.</li><li>The job's limit raised from 3 to 6 hours: the first issue of a year recomputes the EOF hindcasts of its targets.</li></ul> |
| `docs/deployment.md` | The new state, the predictor step, the run time and the scorecard run. |

Data, in this project's `data/` only (download list section 9):
- the ERSST files for September to November 1980: `ersst: {'downloaded': 3, 'kept': 0, 'failed': 0}`;
- the ERSST store rebuilt, 555 months, 1980-09 to 2026-11, and the index table rebuilt, 555 months. The ERA5 columns have no value for 1980-09 to 1980-11 (3 each), which no issue uses. Every row held before is unchanged: the largest difference is 0.0, so the EOF hindcast caches stay valid;
- the nine January to March analogue checks rerun, and the 2026 January to March demonstrations republished (section 3).

New tests (11):
- `tests/test_ersst_era5.py`, 2: <ul><li>an append gives the store a rebuild would, and a retry adds nothing twice;</li><li>a gap or a changed file is refused, leaving the store as it was.</li></ul>
- `tests/test_indices.py`, 2: <ul><li>a new month is the row the whole table would have, with the sea cells of the record;</li><li>a gap, a month the fields lack and a missing ERA5 value are refused.</li></ul>
- `tests/test_download.py`, 2: <ul><li>ERA5 months are one request per kind and year, named by month, in their own folder;</li><li>a refused request is counted.</li></ul>
- `tests/test_scheduled.py`, 5: <ul><li>the predictor months are those the table lacks;</li><li>a scheduled run adds the predictor month as the whole table would, keeping the earlier rows, and a second run downloads nothing;</li><li>a month not yet published leaves the table and the ERSST store as they were, and the run page says so;</li><li>the scorecard month comes from each season's configuration;</li><li>the scorecard run happens only in its month.</li></ul>
- The state test now expects the ERSST store, the index table and the start month's EOF hindcasts, and no ERA5 store.

### Tests (32 new, 261 in all; 272 after the answers)

| File | Tests |
| --- | --- |
| `tests/test_thresholds.py` (new) | 11, among them: <ul><li>a Monte Carlo check of the chance;</li><li>the chance at the tercile bounds equals the tercile probability;</li><li>no held-out year reaches its fold's percentiles;</li><li>the check uses each system's own bounds;</li><li>the published layers have their own grey cells.</li></ul> |
| `tests/test_analogues.py` (new) | 10, among them: <ul><li>the held-out year never reaches its own analogue forecast;</li><li>the refitted fold uses the training years only.</li></ul> |
| `tests/test_scorecard.py` (new) | 6, among them: <ul><li>scored on the shown cells only;</li><li>waiting for final CHIRPS;</li><li>an issued entry kept as written and never mixed with the demonstrations;</li><li>the API route.</li></ul> |
| `tests/test_api.py` | 5 new: <ul><li>the custom amount equals the pipeline's arithmetic;</li><li>amounts outside the 10th to 90th percentiles refused;</li><li>the chance withheld where the forecast is;</li><li>the error codes;</li><li>no parameters at the point route.</li></ul> |
| `tests/test_issues.py`, `test_publish.py`, `test_outputs.py` | Updated for the new hindcast steps and layers. The monthly-run tests point the index table at a temporary file, so they never reach this project's real `data/`. |

## 2. Test results

```
.venv/Scripts/ruff check .
All checks passed!

.venv/Scripts/ruff format --check .
95 files already formatted

.venv/Scripts/pytest -q -p no:cacheprovider
261 passed in 318.87s (0:05:18)

.venv/Scripts/pytest -q -p no:cacheprovider --durations=20      (the same suite, run again)
261 passed in 199.88s (0:03:19)
slowest: 32.84s setup tests/test_api.py::test_health_and_catalog (the API fixture, which now also publishes the multi-system sample)
         12.70s tests/test_cca.py::test_the_months_remaining_of_the_held_out_year_never_reach_the_fit
         12.06s tests/test_api.py::test_point_returns_the_row_of_the_cell
         10.14s tests/test_hindcast.py::test_worker_processes_give_the_same_years
          7.50s tests/test_analogues.py::test_standardised_predictors_are_those_of_the_fit
```

The 32 phase 9 tests on their own (`pytest -p no:cacheprovider -v tests/test_thresholds.py tests/test_analogues.py tests/test_scorecard.py` plus the 5 new API tests): `32 passed in 64.97s`. Each one PASSED.

The suite is well over the one-minute budget of CLAUDE.md:
- phase 8's CI run took 43 s;
- on this machine, the suite at HEAD took 152.82 s, and 199.88 s to 318.87 s now.

Phase 9 adds about 65 s. See section 6.

After the answers of 2027-01-02:

```
.venv/Scripts/ruff check .
All checks passed!

.venv/Scripts/ruff format --check .
96 files already formatted

.venv/Scripts/pytest -q -p no:cacheprovider
272 passed in 159.23s (0:02:39)

.venv/Scripts/pytest -q -p no:cacheprovider tests/test_scheduled.py
24 passed in 10.18s

frontend: npx tsc --noEmit (no errors); npx eslint src e2e (no problems)
PW_CHANNEL=msedge npx playwright test (workers: 1 from the config), in two runs:
6 passed (23.2s)              the phase 9 tests, into docs/progress/figures/phase-9
10 passed, 2 skipped (27.4s)  the earlier phases' tests
```

After the second answers (the 1980 ERSST, the rerun and the schedule), before the commit:

```
.venv/Scripts/ruff check .
All checks passed!

.venv/Scripts/ruff format --check .
96 files already formatted

.venv/Scripts/pytest -q -p no:cacheprovider
272 passed in 224.12s (0:03:44)

frontend: npx tsc --noEmit (no errors); npx eslint src e2e (no problems)
```

On CI, after the push of 6a8047a (run 53351594760 of the `tests` workflow, success):

```
Lint   All checks passed!
Test   ============================= 272 passed in 57.29s =============================
```

Frontend (`frontend/`):

```
npx tsc --noEmit            no errors
npx eslint src e2e          no problems
npm run build               7 static pages, among them /en/ethiopia/belg/scorecard

FIGURES_DIR=docs/progress/figures/phase-9 PW_CHANNEL=msedge npx playwright test --workers 1 -g "dry season and an amount|years like this one|scorecard page"
6 passed (18.7s)
PW_CHANNEL=msedge npx playwright test --workers 1 --grep-invert "…the same three…"   (the earlier phases' tests)
10 passed, 2 skipped (25.8s)   (skipped: the latest issue uses no preliminary rainfall)
```

With the default two workers, map-page tests failed now and then on desktop with `page.goto: net::ERR_ABORTED` or a page that never hydrated:
- 2 of 6 runs of phase 6's "layers, legend and a tapped place";
- 2 of 6 runs of the new threshold test.

With one worker, every run passed. The local static server seems to stall when two browsers load map pages at once. The site's pages are not the cause: the phase 6 test fails the same way.

## 3. Evidence

### Threshold chances: cross-validated skill (1993 to 2016 hindcast, multi-system mean)

The country Brier skill score of each preset, with the share of cells above 0 in brackets. "Check" is the largest difference between the stored parameters' chance at the tercile bounds and the hindcast's tercile probabilities. The records are in `data/outputs/hindcast/c3s_multi_regression/ethiopia/belg/<target>/startMM/thresholds.json`.

| Target | Start | Dry 1 in 5 | Dry 1 in 10 | Wet 1 in 5 | Check |
| --- | --- | --- | --- | --- | --- |
| season | 1 | +0.067 (75%) | +0.067 (75%) | +0.080 (74%) | 1.7e-07 |
| season | 2 | +0.066 (76%) | +0.065 (78%) | +0.064 (71%) | 1.8e-07 |
| season | 3 | +0.123 (88%) | +0.101 (83%) | +0.139 (86%) | 1.9e-07 |
| season | 4 | +0.178 (88%) | +0.144 (81%) | +0.318 (98%) | 2.2e-07 |
| season | 5 | +0.448 (97%) | +0.387 (93%) | +0.546 (99%) | 1.5e-06 |
| FM | 1 | +0.141 (92%) | +0.129 (85%) | +0.031 (61%) | 1.2e-07 |
| FM | 2 | +0.102 (90%) | +0.089 (87%) | +0.004 (50%) | 1.1e-07 |
| FM | 3 | +0.295 (99%) | +0.260 (95%) | +0.192 (87%) | 1.2e-07 |
| AM | 1 | +0.032 (66%) | +0.042 (71%) | +0.044 (71%) | 2.2e-07 |
| AM | 2 | +0.053 (73%) | +0.057 (74%) | +0.055 (71%) | 1.9e-07 |
| AM | 3 | +0.061 (78%) | +0.062 (77%) | +0.067 (75%) | 1.9e-07 |
| AM | 4 | +0.075 (82%) | +0.073 (83%) | +0.099 (86%) | 1.7e-07 |
| AM | 5 | +0.415 (99%) | +0.397 (97%) | +0.402 (98%) | 5.4e-07 |

**Time:** about 2 s per target after the multi-system hindcast.

**Reliability:** figure `docs/progress/figures/phase-9/reliability_thresholds.png`, made by `notebooks/phase9_review.py`. Below a chance of 0.5 the presets are reliable. Above it they are underconfident: an event given more than half a chance happened more often than the chance said.

Reliability of dry 1 in 5, whole season, January issue:

| Chance given | Mean chance | Happened | Cell-years |
| --- | --- | --- | --- |
| 0.0 to 0.1 | 0.079 | 0.038 | 2,247 |
| 0.1 to 0.2 | 0.158 | 0.143 | 13,236 |
| 0.2 to 0.3 | 0.243 | 0.269 | 15,289 |
| 0.3 to 0.4 | 0.339 | 0.360 | 3,516 |
| 0.4 to 0.5 | 0.439 | 0.446 | 831 |
| 0.5 to 0.6 | 0.535 | 0.780 | 224 |
| 0.6 to 0.7 | 0.636 | 0.970 | 33 |

**Preset maps of January 2026:** `docs/progress/figures/phase-9/preset_maps_2026-01.png`.

**Published forecasts:** the largest difference at the tercile bounds between the stored parameters and the published tercile probabilities (`tercile_difference_max`) is 0.0024 to 0.0081 over the 2026 demonstrations. That is 0.2 to 0.8 percentage points, the expected difference between the mean centre and the mean over the real-time subsets (section 4).

### Analogue years: leave-one-year-out check, 1981 to 2026

The records are in `data/outputs/hindcast/analogues/ethiopia/belg/<target>/startMM/skill.json`. The areas are south-southeast and northeast, the domain's rainfall regimes.

| Target | Start | RPSS country | South-southeast | Northeast | Cells > 0 | Years checked | From the last ten years | Label |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| season | 1 | −0.029 | −0.066 | +0.044 | 0.32 | 46/46 | 0.21 | illustration only |
| season | 2 | −0.024 | −0.010 | −0.006 | 0.36 | 46/46 | 0.22 | illustration only |
| season | 3 | −0.121 | −0.148 | −0.140 | 0.03 | 46/46 | 0.27 | illustration only |
| season | 4 | +0.001 | +0.059 | −0.042 | 0.50 | 46/46 | 0.27 | **shown** |
| season | 5 | −0.012 | −0.029 | −0.061 | 0.42 | 46/46 | 0.22 | illustration only |
| FM | 1 | −0.035 | −0.081 | +0.022 | 0.31 | 46/46 | 0.23 | illustration only |
| FM | 2 | −0.041 | −0.047 | −0.049 | 0.28 | 46/46 | 0.17 | illustration only |
| FM | 3 | −0.087 | −0.106 | −0.069 | 0.07 | 46/46 | 0.25 | illustration only |
| AM | 1 | −0.057 | −0.075 | −0.038 | 0.18 | 46/46 | 0.19 | illustration only |
| AM | 2 | −0.127 | −0.211 | +0.034 | 0.13 | 46/46 | 0.11 | illustration only |
| AM | 3 | −0.074 | −0.094 | −0.026 | 0.11 | 46/46 | 0.23 | illustration only |
| AM | 4 | −0.074 | −0.012 | −0.140 | 0.19 | 46/46 | 0.27 | illustration only |
| AM | 5 | −0.063 | −0.051 | −0.126 | 0.19 | 46/46 | 0.22 | illustration only |

- **The analogue forecast has no skill** at 12 of 13 targets and start months, and only +0.001 at the season's April issue. So the site labels the analogues "illustration only" almost everywhere, as the methodology says.
- **The trend removal holds:** about 0.22 of the analogues come from the last ten years, the same as those years' share of the candidates (10 of 45 other years).
- **1981 is now checked for the January to March issues too.** After the ERSST for September to November 1980 was fetched (section 1, "After the answers"), the nine January to March checks were rerun over 46 of 46 years. The table shows the rerun. Before it, with 45 years, the country RPSS was −0.024, −0.029 and −0.112 for the whole season; −0.043, −0.041 and −0.083 for FM; −0.056, −0.120 and −0.067 for AM (starts 1 to 3). No label changed.
- **1981 as an analogue:** in those nine checks it is among the five analogues of 3 to 8 of the other 45 years, except for AM from February, where it is among them for 22 years. 23 to 42 of the 45 years kept all their five analogues.
- **Time:** 25 to 152 s per target with 4 to 6 workers; the rerun took 24 to 42 s per target with 6 workers, 291 s in all. Logs: `data/outputs/logs/analogues_check.log` and `analogues_check_1980.log`.

Analogue years of the republished 2026 demonstrations (from `data/outputs/logs/publish_2026_phase9.log`; all done in 526 s):

| Issue | Whole season | FM | AM |
| --- | --- | --- | --- |
| 2026-01 | 2001, 1985, 1988 | 2009, 2001, 1984 | 2001, 1985, 1988 |
| 2026-02 | 2019, 2014, 2007 | 2014, 2019, 2007 | 1981, 1985, 1986 |
| 2026-03 | 1982, 1994, 2001 | 1994, 2001, 2023 | 1994, 2012, 2022 |
| 2026-04 | 2023, 2015, 1985 (shown) | observed | 2023, 2015, 1985 |
| 2026-05 | 2017, 1990, 2014 | observed | 2017, 1990, 2014 |

After the 1980 ERSST, the January to March issues were republished again (`data/outputs/logs/publish_2026_jan_mar_1981.log`, 190 s). Only one shown set changed: the February AM issue, 1985, 1986, 1988 before. The label stayed "illustration only" throughout, and the tercile differences are as before (0.0024 to 0.0081). The scorecard rerun afterwards gave the same numbers as below: analogue years do not enter the tercile forecast.

### Scorecard: the 2026 demonstrations

`python -m seasonal.outputs.scorecard --domain ethiopia --season belg` on the published tree, after the republish:

```
issued: 0 forecasts scored, 0 waiting for final CHIRPS
demonstration_not_issued: 13 forecasts scored, 0 waiting for final CHIRPS; most likely category occurred over 49.0% of the area shown, RPSS 0.160
```

The record is in `data/outputs/published/ethiopia/belg/scorecard_demonstration.json`; final CHIRPS runs to 2026-11.

| Issue | Target | Cells shown / in area | Most likely occurred | RPSS |
| --- | --- | --- | --- | --- |
| 2026-01 | AM | 1052 / 1475 | 0.388 | −0.006 |
| 2026-01 | FM | 864 / 1157 | 0.488 | +0.131 |
| 2026-01 | season | 1135 / 1474 | 0.477 | +0.065 |
| 2026-02 | AM | 1142 / 1475 | 0.380 | −0.005 |
| 2026-02 | FM | 783 / 1157 | 0.288 | −0.030 |
| 2026-02 | season | 1152 / 1474 | 0.471 | +0.055 |
| 2026-03 | AM | 1195 / 1475 | 0.307 | −0.065 |
| 2026-03 | FM | 1002 / 1157 | 0.449 | +0.139 |
| 2026-03 | season | 1289 / 1474 | 0.520 | +0.148 |
| 2026-04 | AM | 1348 / 1475 | 0.422 | +0.060 |
| 2026-04 | season | 1355 / 1474 | 0.600 | +0.392 |
| 2026-05 | AM | 1399 / 1475 | 0.647 | +0.395 |
| 2026-05 | season | 1391 / 1474 | 0.762 | +0.578 |

- **Pooled:** the most likely category occurred over 0.490 of the area shown (a third by chance alone), RPSS 0.160.
- **The April and May issues score highest:** most of the season was already measured.
- **Reliability of the "drier" chance, pooled:** low chances happened less often than given (0.34 given, 0.25 happened). High chances happened more often (0.65 given, 0.83 happened). This is one season only.
- **Independent check:** for the May whole season, I recomputed the share from the observed category tif at the shown cells and got 0.7617, the same as the record's 0.762. At five cells the tif agreed with the points table and the forecast; at Addis Ababa, for example, wetter was most likely (51%) and the category was wetter.

### Site screenshots (`docs/progress/figures/phase-9/`)

Each file comes in a desktop and a phone version.

**Threshold layers and an amount at Addis Ababa**
- Files: `site_map_{desktop,phone}_threshold_dry_1_in_5.png`, `_threshold_wet_1_in_5.png`, `_threshold_point.png` and `_threshold_point_panel.png`.
- At Addis Ababa on the May 2026 whole-season forecast, 269 mm had already fallen, so the chance of less than 259 mm and of less than 228 mm is 0%.
- The chance of 409 mm or more is 25%.
- For an amount of the reader's own, the chance of less than 333 mm is 24%. The test checks that the panel shows the API's number.

**Years like this one** (May 2026: 2017, 1990, 2014)
- `site_home_{desktop,phone}_analogues.png`: the years did not all end the same way, most did not end as the forecast expects, and the label is "illustration only".
- `site_map_{desktop,phone}_analogue_2017.png`: the map of 2017, opened from the section's link.

**Scorecard**
- `site_scorecard_{desktop,phone}.png`: the whole page.
- `site_scorecard_{desktop,phone}_maps.png`: the May 2026 whole-season forecast beside what happened.

## 4. Deviations from the methodology

Checked section by section.

### Threshold chosen by the reader

- **Stored parameters:** one centre and width per kept system, not "the two distribution parameters". The published forecast is the mean of the kept systems, not one normal distribution (decision of 2027-01-02).
- **Presets and tercile probabilities differ slightly:** each system's centre is the mean over its real-time subsets, as decided. Its published tercile probabilities are the mean of the subsets' probabilities. So the chance at the tercile bounds differs from the published tercile probabilities by 0.2 to 0.8 percentage points. The difference is recorded in the metadata (`tercile_difference_max`).
- **Percentiles inside cross-validation:** they come from the 23 training years of the 1993 to 2016 hindcast, as the tercile bounds do. The published maps use 1991 to 2020 (decision of 2027-01-02).
- **Custom amounts:** points only; areas are not answered (decision of 2027-01-02; section 6).
- **A custom amount is answered only where the tercile forecast is shown** (decision of 2027-01-02).
- **Preset chances above 0.5 are underconfident** (section 3). The methodology asks for the reliability diagram and the skill mask, both built, and says nothing about recalibrating. Nothing is recalibrated for now (decision of 2027-01-02).

### Analogue years

- **Years with no known ENSO direction:** none now. Until the ERSST for September to November 1980 was fetched on 2027-01-02, the January to March issues could not use 1981; their checks now cover 1981 to 2026, as the methodology says (section 3).
- **The measured part:** for an issue with months already measured, the analogue years and the check use the whole target, without the measured part (decision of 2027-01-02).
- **A scheduled forecast can miss its analogue years.** The scheduled run now downloads the predictor month (section 9, approved). When ERSST or ERA5 has not yet published it, the forecast goes out without analogue years, and the run page says so. A retry on the 13th or 15th does not add them to an issue already complete.
- **The map of an analogue year** is its whole target as a percent of the 1991 to 2020 median, in the outlook colours (decision of 2027-01-02).

### Public scorecard

- **The 2026 demonstrations are scored after the fact.** They were first made in phase 8, in December 2026, and republished on 2027-01-02 with code written after the 2026 season. Each reads only data available at its issue (`tests/test_publish.py::test_issue_reads_no_season_of_the_forecast_year_or_later`). But they are not a prospective test, and the record says "demonstration, not issued". The archive rule applies to issued forecasts; the republish replaced only demonstrations.
- **"After each season ends":** the scorecard runs in the second month after the season (July for Belg), on the 16th, when final CHIRPS for the season's last month is usually out. Its downloads are section 10 of the download list, approved on 2027-01-02. It has not yet run on GitHub: the first is in July 2027.
- **The maps side by side** are shown one pair at a time, chosen from a menu. The forecast side is its outlook map, expected rainfall as a percent of normal (decision of 2027-01-02).
- **Reliability on the page:** the running record holds the reliability of the below and the above chances; the page shows only the below one.

### Frontend, Landing page and Languages

- **Texts are in English only.** Amharic and the other languages are not added: the site offers a language only once its translation is reviewed, as before.
- **Length:** the landing page's analogue section was about 100 words with the May 2026 texts. I shortened it to about 65 words. The rule is "about 60 words per section at most".

### Other sections

- **Monthly forecast updates:** each hindcast run now also runs the threshold check (about 2 s per target). It runs the analogue check (25 to 150 s per target) when the index table exists. Neither changes a forecast. The scheduled run now holds the index table, so it runs both.
- **Validation and the working rules:** the percentiles, the analogue folds' EOF fits and the standardisation are all fitted inside the cross-validation loop. Tests check that no held-out year reaches its fold.
- **System architecture and deployment:** no deviation. The API only reads stored outputs; its route uses `math.erf`, with no pipeline import (`tests/test_api.py` bans those imports).
- **Tests rule (CLAUDE.md, not the methodology):** the full suite takes 57 s on CI (run 53351594760), within "about a minute", and 159 to 319 s on this machine.

## 5. Open questions

Answers of 2027-01-02: you accepted my recommendation on each point. What was done:

1. **The ten proposals are decisions.** The inline marks in `docs/methodology.md` now read "(proposed by Claude; decision of 2027-01-02)", and the three Open decisions items are checked. One addition was accepted with them: a scorecard run after the season (point 7).
2. **Download list section 9 is approved.** The scheduled run downloads each issue's missing predictor months (section 1, "After the answers"). The once-only ERSST for September to November 1980 was fetched after your second answer (below).
3. **The preset chances are not recalibrated for now.** Recorded in the methodology, to be revisited when the scorecard holds a few issued seasons.
4. **The analogues stay shown with their label.** Recorded in the methodology.
5. **Test time: measure on CI first.** CI ran the 272 tests in 57.29 s (section 2), under the minute, so nothing is trimmed.
6. **Screenshot runs use one worker:** `workers: 1` in `frontend/playwright.config.ts`. 16 tests passed in a row (section 2).
7. **The scorecard run after the season** is built.

Second answers of 2027-01-02 ("yes to all three"):
- **Download list section 10 is approved.** The scorecard run is scheduled on the 16th of every month and does nothing outside its month (section 1).
- **The ERSST for September to November 1980 is fetched.** The three older months changed no value in the index table, so no EOF hindcast needed recomputing. The January to March analogue checks and demonstrations were rerun (section 3).
- **Commit and push, then read the CI test time** (section 2).

Still open:
- **The phase 8 proposals** still marked "awaiting review" in the methodology (the multi-system mean, the subsets, the lag window, the buckets, the late systems, the version changes) were not part of these answers and are unchanged.

## 6. Not done

- **Custom thresholds for areas:** they wait for the administrative boundary dataset (decision of 2027-01-02).
- **Other languages:** no Amharic or other-language texts for phase 9.
- **The scorecard run has not run on GitHub:** its first scheduled month is July 2027. It is tested with the downloads replaced.
- **Recalibration of the preset chances:** deferred by decision.
- **The scheduled-run rehearsal of phase 8 was not rerun** with the phase 9 steps. The predictor step and the scorecard run are tested with the downloads replaced (`tests/test_scheduled.py`, 24 passed); no real ERA5 month file has been requested or read.
- **Nothing is uploaded to R2 or deployed:**
  - the scorecards and observed maps exist only in the local published tree;
  - the republished 2026 demonstrations are local too;
  - the pre-phase-9 tree is backed up at `C:\Users\ymersha\AppData\Local\Temp\claude\s\295500859136\scratchpad\published_before_phase9`.
- **The issued record is empty:** "issued" is still switched off.
- **The test suite is over its one-minute budget on this machine only** (159 to 319 s); on CI it takes 57 s (section 2).
- **Nothing is committed.**
