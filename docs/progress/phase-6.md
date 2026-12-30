# Phase 6: the two sub-seasons and the five monthly issues

Status: **built, for review.**
- **Part A** (the sub-seasons, the five issues, the site) was committed as `6f70889` on 2026-12-30; CI passed on Linux (run 52713761844, 56 s). Every hindcast was rescored from its cache at that commit, and all five issues were republished.
- **Part B** (preliminary CHIRPS and the CCA benchmark for every issue) was committed as `1d80ead` on 2026-12-30; CI passed on Linux (run 52745444789: 151 passed in 38.88 s, about a minute per job). All 13 CCA hindcasts were rescored from their cache at that commit. See "Part B" in each section.

All three targets and all five start months run from configuration with one command, and the 2026 demonstration of every issue is published and shown on the site (latest issue). The EOF baseline and the CCA benchmark were run for every target and start month that has a forecast part: 12 leave-one-year-out hindcasts each.

Decisions of 2026-12-30 used here, recorded in `docs/methodology.md` under "Monthly forecast updates":
- **The months remaining are their own model:** when some months of a target are observed at the issue, the EOF baseline is fitted on the total of the months remaining, with its own leave-one-year-out hindcast. The observed total is added to its forecast, and the sum is judged against the whole target's terciles.
- **The sub-seasons follow the same rule,** each against its own terciles and with its own dry mask.
- **A complete sub-season is published as observed:** a percent-of-normal map in the outlook colours and the observed category; no chances or skill layers.
- **The site shows the latest issue:** all issues are published, only the latest is shown, with a menu for the three targets.

Decisions of 2026-12-30 for part B, recorded in `docs/methodology.md` under "Preliminary CHIRPS":
- **Source:** the CHIRPS v3.0 global preliminary monthly GeoTIFF (there is no Africa preliminary monthly file), cut and averaged as the final, in its own store.
- **Downloads approved:** preliminary 2026-02, 2026-03, 2026-04 and 2026-11 from data.chc.ucsb.edu, for the comparison with final.
- **Label:** `preliminary_months` in the metadata, and a line on the site.
- **Deployment:** phase 7 first; deployment stays in phase 8.

Issue plan for Belg, from `config/seasons.yaml` (`run_monthly.plan`):

| Start month | Whole season (Feb to May) | Feb to Mar | Apr to May |
| --- | --- | --- | --- |
| 1, 2 | forecast | forecast | forecast |
| 3 | Feb observed + Mar to May forecast | Feb observed + Mar forecast | forecast |
| 4 | Feb to Mar observed + Apr to May forecast | **observed** | forecast |
| 5 | Feb to Apr observed + May forecast | **observed** | Apr observed + May forecast |

## 1. What was built

| File | What it does |
| --- | --- |
| `src/seasonal/data/targets.py` | `issue_parts(months, start_month)`: splits a target into the months observed at the issue (before the start month) and the months remaining. |
| `src/seasonal/models/eof_baseline.py` | `combined_probabilities(centre, width, known_mm, bounds_mm)`: exact tercile probabilities of observed part + remaining total. The remaining total is X = max(Y, 0)², with Y normal in square-root space, so P(total < B) is 0 if B − known ≤ 0, else Φ((√(B − known) − centre)/width). `forecast_held_out`, `forecast_issue` and `hindcast_year` take an optional `known_mm`. With an observed part, the terciles and the median come from known + remaining over the training years, and the forecast median is known + clip(centre, 0)². Without one, every result is the same as before; tests and the January issue confirm it. |
| `src/seasonal/models/run_heldout.py` | `issue_totals` builds the remaining-months total (the model's target), the observed part and the whole target for every year. `observed_part` reads a season year's observed months and fails if CHIRPS lacks them. `area_cells` and `known_cells` are new helpers. `check_has_forecast_part` replaces the phase 5 refusal: only a complete target is refused a forecast. |
| `src/seasonal/validation/run_skill.py` | Scores every target and start month. The hindcast is fitted on the months remaining and scored on the whole target. The observed part is added to the cache fingerprint only when there is one, so existing caches stay valid. `observed_months` and `forecast_months` go in `skill.json`. The CCA benchmark refuses an issue with an observed part. |
| `src/seasonal/outputs/publish.py` | Now a `publish()` function, with the CLI as a wrapper. A partial target is published as a forecast with an `observed_part_mm` value per cell. A complete target is published as observed: one `outlook` layer, the observed rainfall as a percent of the 1991 to 2020 median, plus an `observed_category`. Its record goes in `archive/observed.zarr` and `record.json`. New status code `observed` (4). The catalogue gives `kind` for each entry. Point columns follow the table actually written. |
| `src/seasonal/pipeline/__init__.py`, `run_monthly.py` (new) | `python -m seasonal.pipeline.run_monthly`: publishes every target of one issue (`--year --start-month`), of all issues of a year (`--all-issues`), or of the current month's issue. It runs a missing hindcast first. `plan()` says which targets are forecast and which observed. `pipeline/.gitkeep` is removed. |
| `api/main.py` | The point response gives `kind`. For an observed target, `observed_category` is lifted to the top level beside `most_likely`, which is null. |
| `frontend/src/lib/kind.ts` (new), `types.ts`, `published.ts` | `isObserved`. The new metadata fields. The latest issue's targets are ordered as in the configuration, whole season first. |
| `frontend/src/components/OutlookCard.tsx`, `map/MapView.tsx`, `map/Legend.tsx`, `map/PointPanel.tsx`, `app/[lang]/[country]/[season]/page.tsx` | An observed target gets "…: rainfall that fell", its one layer and legend, no grey class, and a "Measured: …" point panel. A partial forecast says "Includes the rainfall already measured in …" and shows an "Already measured" row. The home page takes reliability, training years and method from the whole-season forecast. |
| `frontend/messages/en.json` | 10 new strings for the above. |
| `frontend/e2e/screenshots.spec.ts` | Figures go to `phase-6`. The Addis Ababa expectation is read from the API, not written into the test. A new test covers the observed target: menu, one layer, legend, no grey, and the point panel. Map pages are captured at the window size; the reason is under "Problems met". |
| `tests/test_issues.py` (new, 12 tests) | Issue parts, plan and current issue; combined probabilities (equal to the plain ones without an observed part, a 400,000-draw simulation match, a settled category); issue totals; the held-out forecast with an observed part; **leakage:** changing the held-out year's months remaining changes nothing; the issue reads no later season; publishing a partial forecast and an observed target. |
| `tests/test_api.py` | Publishes an observed target too; new `test_point_of_an_observed_target`. |
| `tests/test_publish.py`, `tests/test_run_heldout.py` | Catalogue `kind`; the refusal test is now "only a complete target is refused". |
| `notebooks/phase6_issue_maps.py` (new) | Review figures: the RPSS map of every target and start month, and the published outlook of every target and issue. |
| `README.md` | "The site, locally" describes `run_monthly`. |
| `docs/methodology.md` | The four decisions of 2026-12-30. |

### Part B

| File | What it does |
| --- | --- |
| `src/seasonal/data/download.py` | `chirps_prelim`: the global preliminary monthly GeoTIFF into `data/raw/chirps_v3/prelim_global_monthly/`, with receipts, size check and atomic rename like the other downloads. |
| `src/seasonal/data/chirps.py` | `--preliminary`: `ingest_preliminary` rewrites `zarr/chirps_v3_prelim_monthly_<domain>.zarr` from every downloaded preliminary file, cut and averaged exactly as the final (gaps allowed). `open_preliminary` returns it, or None. The final store is never touched. |
| `src/seasonal/models/run_heldout.py` | `observed_part` takes each month from final CHIRPS when ingested, otherwise from the preliminary store, and returns `ObservedPart(total, preliminary_months)`. With every month final it computes the total exactly as before. A month in neither store fails, naming the two commands. `issue_totals`, which gives the training years, reads final CHIRPS only. |
| `src/seasonal/outputs/publish.py` | Passes the preliminary store. Records `preliminary_months` in the metadata and the archive, and the preliminary files used (name, bytes, SHA-256) under `inputs`. The run summary names them. |
| `src/seasonal/models/cca.py` | `forecast_held_out` and `hindcast_year` take `known_mm`, the same rule as the EOF baseline: fitted on the months remaining, the observed part added, judged against the target's terciles, the centre for the deterministic scores being √(target median). |
| `src/seasonal/validation/run_skill.py` | The CCA refusal for issues with an observed part is removed. The observed part goes in the CCA cache fingerprint only when there is one. |
| `frontend/src/lib/types.ts`, `OutlookCard.tsx`, `map/PointPanel.tsx`, `map/MapView.tsx`, `messages/en.json` | "The rainfall of {months} is a first estimate and may change." on the card and in the point panel, when the forecast used preliminary months (2 strings). |
| `frontend/e2e/screenshots.spec.ts` | A test that checks the line wherever the latest issue used preliminary rainfall; it skips otherwise. |
| `tests/test_preliminary.py` (new, 7 tests) | All final gives the total as before; preliminary fills only the months without a final file, and final wins; a month in neither store names the commands; the training years read final only; the preliminary store is cut from a wider (global) file and rewritten whole; the record names the files used. |
| `tests/test_cca.py` (2 new) | The observed part is added to the CCA forecast of the months remaining; **leakage:** changing the held-out year's months remaining changes nothing, while its observed part does. |
| `notebooks/phase6_preliminary_check.py` (new) | Preliminary against final, month by month, and the effect on the published April and May issues. |
| `README.md`, `docs/methodology.md` | The preliminary commands; the decisions of 2026-12-30 under "Preliminary CHIRPS". |

## 2. Test results

```
> ruff check .
All checks passed!
> ruff format --check .
64 files already formatted
> pytest -q -p no:cacheprovider
........................................................................ [ 50%]
......................................................................   [100%]
142 passed in 84.32s (0:01:24)
```

That is 129 tests at the end of phase 5, plus 12 in `test_issues.py` and 1 in `test_api.py`; the replaced refusal test is counted once.

Frontend (`frontend/`):

```
> npx tsc --noEmit            (no output: no errors)
> npm run lint
> eslint                      (no output: no problems)
> npm run build
✓ Compiled successfully in 1836ms
✓ Generating static pages using 7 workers (6/6) in 423ms
> PW_CHANNEL=msedge npm run screenshots     (the three local servers running)
  ok 1 [phone] › home page, light (3.0s)
  ...
  ok 7 [desktop] › map page: a part of the season already measured (2.1s)
  ok 8 [phone] › map page: a part of the season already measured (2.1s)
  8 passed (9.2s)
```

CI on `6f70889` (part A): run 52713761844, success, 56 s.

Part B:

```
> ruff check .
All checks passed!
> ruff format --check .
66 files already formatted
> pytest -q -p no:cacheprovider
........................................................................ [ 95%]
.......                                                                  [100%]
151 passed in 115.04s (0:01:55)
> npx tsc --noEmit; npm run lint          (no output: no errors)
> PW_CHANNEL=msedge npx playwright test -g "preliminary"   (site built from the end-to-end check below)
  ok 1 [desktop] › a forecast with preliminary rainfall says so (37.8s)
  ok 2 [phone] › a forecast with preliminary rainfall says so (43.6s)
  2 passed (1.5m)
```

That is 142 before part B, plus 7 in `test_preliminary.py` and 2 in `test_cca.py`. Part B has not been through CI.

Downloads (approved): the first try for 2026-02 stopped at 10,649,357 of 22,348,290 bytes. The size check refused it and kept no file; the retry succeeded. Four files, 22.3 to 23.0 MB, are in `data/raw/chirps_v3/prelim_global_monthly/` with `receipts.json`.

**Problems met:**
- The first screenshot run failed 4 home-page tests. The home page now has one card per target, so "Wetter than usual" appears several times; the check now takes the first match and also looks for the observed card.
- A full-page screenshot of the observed map showed only part of the map. A full-page capture resizes the window, the map's height follows the window, and the capture came before the redraw. Measured in the browser, the canvas (770 × 628) and bounds were right, and a capture of the map element alone was correct. Map pages are now captured at the window size, with the side panel captured separately.

## 3. Evidence

### Hindcasts

Each hindcast ran from code that cannot change during the run:
- **7 issues with nothing observed:** a clean worktree of `1fa12dd`; their `skill.json` records `code_commit 1fa12dd`.
- **5 issues with an observed part:** a snapshot of the new code; their `skill.json` records `code_commit unknown`.
  - The snapshot hashes are in `data/outputs/logs/phase6_snapshot_sha256.txt`.
  - I compared them with the working tree: only `eof_baseline.py` differs, by one docstring paragraph added later.
- **Run times** under load: 775 to 1758 s each. The logs are `data/outputs/logs/phase6_hindcasts_a.log` and `_b.log`; every job ended with exit 0.
- The whole season from January is the phase 4 hindcast (`8be6b82`).

EOF baseline, leave-one-year-out, area averages for the country ("all" is 1981 to 2026):

| Target | Start | Observed | RPSS all | ACC all | RMSESS all | ROC below | ROC above | RPSS 1993–2016 | RPSS S/SE | RPSS NE |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| season | 1 | – | 0.021 | −0.017 | 0.008 | 0.622 | 0.608 | 0.023 | −0.006 | 0.109 |
| season | 2 | – | 0.008 | −0.047 | −0.004 | 0.616 | 0.600 | 0.030 | 0.005 | 0.005 |
| season | 3 | Feb | 0.009 | −0.031 | 0.007 | 0.574 | 0.564 | 0.020 | −0.022 | 0.019 |
| season | 4 | Feb–Mar | 0.190 | 0.460 | 0.312 | 0.739 | 0.765 | 0.179 | 0.189 | 0.217 |
| season | 5 | Feb–Apr | 0.493 | 0.782 | 0.650 | 0.902 | 0.910 | 0.464 | 0.519 | 0.534 |
| FM | 1 | – | 0.000 | 0.006 | −0.006 | 0.582 | 0.571 | −0.025 | −0.062 | 0.045 |
| FM | 2 | – | 0.009 | 0.050 | 0.019 | 0.605 | 0.592 | 0.012 | −0.034 | 0.044 |
| FM | 3 | Feb | 0.098 | 0.310 | 0.177 | 0.680 | 0.666 | 0.072 | 0.038 | 0.093 |
| AM | 1 | – | −0.029 | −0.136 | −0.058 | 0.541 | 0.541 | −0.013 | −0.050 | 0.020 |
| AM | 2 | – | −0.035 | −0.331 | −0.070 | 0.475 | 0.478 | −0.028 | −0.039 | −0.044 |
| AM | 3 | – | −0.011 | −0.101 | −0.032 | 0.553 | 0.551 | −0.001 | 0.005 | −0.021 |
| AM | 4 | – | −0.042 | −0.162 | −0.081 | 0.502 | 0.515 | −0.029 | −0.034 | −0.052 |
| AM | 5 | Apr | 0.343 | 0.665 | 0.463 | 0.848 | 0.840 | 0.321 | 0.396 | 0.329 |

What this shows:
- **Without an observed part the model has little or no skill.** The country RPSS is −0.04 to 0.02. April to May has negative RPSS from every start month that has nothing observed.
- **Skill rises with each observed month,** mostly because the observed months are known (see Open question 1). February adds almost nothing to the whole season (0.009 against 0.008), as February is a small share of Belg rainfall.
- The 1993 to 2016 scores, the common period with C3S, give the same picture.

Figure: `docs/progress/figures/phase-6/skill_rpss_by_issue.png`, the RPSS map of each target and start month. February to March from April and May is drawn empty, as observed.

### Published 2026 demonstration

Command:

```
python -m seasonal.pipeline.run_monthly --domain ethiopia --season belg --year 2026 --all-issues --status demonstration --workers 4
```

15 targets were published in 728.4 s, exit 0; the log is `data/outputs/logs/phase6_publish.log`. Training years are 1981 to 2025 and the terciles 1991 to 2020 for every forecast. Cells of the country, 1,475 in all:

| Issue | Target | Kind | Forecast | No reliable | Outside season | Observed | Below / near / above (share of the country) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-01 | season | forecast | 725 | 749 | 1 | – | 0.048 / 0.024 / 0.419 |
| 2026-01 | FM | forecast | 605 | 552 | 318 | – | 0.049 / 0.094 / 0.267 |
| 2026-01 | AM | forecast | 355 | 1120 | 0 | – | 0.047 / 0.009 / 0.183 |
| 2026-02 | season | forecast | 760 | 714 | 1 | – | 0.025 / 0.027 / 0.464 |
| 2026-02 | FM | forecast | 622 | 535 | 318 | – | 0.005 / 0.022 / 0.394 |
| 2026-02 | AM | forecast | 326 | 1149 | 0 | – | 0.118 / 0.032 / 0.071 |
| 2026-03 | season | forecast, Feb observed | 672 | 802 | 1 | – | 0.119 / 0.077 / 0.259 |
| 2026-03 | FM | forecast, Feb observed | 998 | 159 | 318 | – | 0.278 / 0.160 / 0.239 |
| 2026-03 | AM | forecast | 501 | 974 | 0 | – | 0.114 / 0.061 / 0.165 |
| 2026-04 | season | forecast, Feb–Mar observed | 1283 | 191 | 1 | – | 0.010 / 0.024 / 0.836 |
| 2026-04 | FM | **observed** | – | – | 318 | 1157 | 0.000 / 0.076 / 0.709 |
| 2026-04 | AM | forecast | 216 | 1259 | 0 | – | 0.013 / 0.010 / 0.124 |
| 2026-05 | season | forecast, Feb–Apr observed | 1474 | 0 | 1 | – | 0.104 / 0.255 / 0.641 |
| 2026-05 | FM | **observed** | – | – | 318 | 1157 | 0.000 / 0.076 / 0.709 |
| 2026-05 | AM | forecast, Apr observed | 1474 | 1 | 0 | – | 0.418 / 0.265 / 0.316 |

Checks:
- **The January whole-season issue is unchanged from phase 5:** 725 forecast, 749 no reliable, 1 outside the season, with the same shares. I did not record a file hash in phase 5, so there is no byte comparison.
- **The observed values match CHIRPS, recomputed outside the pipeline.** In the cell of Addis Ababa (9.125° N, 38.625° E), CHIRPS gives 197.9 mm for February to March 2026 against a 1991 to 2020 median of 107.1 mm. The published point gives 197.87 mm, 107.11 mm and 185% of normal, category above. March 2026 averaged 81.7 mm over the domain box against a 1991 to 2020 March mean of 37.4 mm, which is why February to March is above normal in 71% of the country.
- **The point values at Addis Ababa, May issue, from the API:**
  - Whole season: forecast, most likely above. Chances: below 0.013, near 0.422, above 0.565. Median 377.6 mm, of which 268.6 mm is already measured; normal 307.0 mm; RPSS 0.593.
  - February to March: observed, above.

Figures in `docs/progress/figures/phase-6/`:
- `outlook_by_issue.png`: the published outlook of every target and issue, from `outlook.tif` and `status.tif`.
- **Home page:** `site_home_{desktop,phone}_{light,dark}.png`, the May issue with three cards: the whole season (it says Feb to Apr is already measured), February to March as "rainfall that fell", and April to May.
- **Map page, whole season:** `site_map_{desktop,phone}_{outlook,prob_above,skill,point}.png`, with `_point_panel.png` showing the side panel.
- **Map page, February to March as observed:** `site_map_{desktop,phone}_observed_FM.png` and `_observed_FM_panel.png`. It has one layer, "Rainfall that fell", its own legend with no grey class, and "Measured: Wetter than usual, 185% of normal (198 mm)".

### Part A after the commit

- **Rescore:** all 13 EOF hindcasts were rescored from their cache at `6f70889`, 3 to 5 s each. The scores are identical to the table above, and every `skill.json` records `code_commit 6f70889…`. Log: `data/outputs/logs/phase6_rescore.log`.
- **Republish:** the five issues were published again in 821 s. The cell counts and shares are identical to the table above, line for line, and every `metadata.json` records `6f70889`.

### Part B: preliminary CHIRPS against final

`notebooks/phase6_preliminary_check.py`, over the 1,475 cells of the country:

| Month | Final mean | Preliminary mean | Mean difference | Mean absolute difference | Correlation | Cells off by more than 20 % |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-02 | 14.8 mm | 13.4 mm | −1.4 mm | 4.4 mm | 0.963 | 48 % |
| 2026-03 | 108.9 mm | 118.1 mm | +9.2 mm | 20.9 mm | 0.969 | 44 % |
| 2026-04 | 90.1 mm | 90.3 mm | +0.3 mm | 15.7 mm | 0.913 | 37 % |
| 2026-11 | 38.4 mm | 32.8 mm | −5.5 mm | 8.4 mm | 0.969 | 51 % |

The share off by more than 20 % is of the final value, with a floor of 1 mm, so the dry February inflates it. The differences are large and regional, as expected where the final adds stations; see `docs/progress/figures/phase-6/preliminary_vs_final.png`.

How the published issues would have changed had their observed months been preliminary:

| Target and issue | Preliminary months | Cells keeping their category | Mean change of a probability | Largest change |
| --- | --- | --- | --- | --- |
| Feb to Mar, April issue (observed) | Feb, Mar | 92.5 % | – | – |
| Whole season, April issue | Feb, Mar | 96.8 % | 0.038 | 0.357 |
| Apr to May, May issue | Apr | 79.3 % | 0.075 | 0.568 |
| Whole season, May issue | Feb to Apr | 85.2 % | 0.080 | 0.661 |

**End to end.** I published the May 2026 issue into a scratch folder through the real `publish`, with a final store cut off after February 2026 to stand in for a month whose final file is not out:
- **Training unchanged:** the training years are still 1981 to 2025, with the same components (4 each).
- **Recorded:** each metadata names the preliminary months and files:
  - whole season: `[3, 4]`, `chirps-v3.0.2026.03.tif` and `.04.tif`;
  - February to March (observed): `[3]`;
  - April to May: `[4]`.
- **Shares:** close to the all-final run. Above normal for the whole season is 0.646 against 0.641; below normal for April to May is 0.433 against 0.418.
- **At Addis Ababa:** the preliminary March and April give 339 mm already measured, against 269 mm from final. That moves the chance of a wetter season from 0.56 to 0.94.

Screenshots of that scratch site: `site_home_{desktop,phone}_preliminary.png` and `site_map_{desktop,phone}_preliminary{,_panel}.png`.

### Part B: CCA benchmark for every issue

- **Runs:** 13, all exit 0, 97 to 752 s each. The whole season from January was rescored from the phase 4 cache in 4 s, as its fingerprint is unchanged. Log: `data/outputs/logs/phase6_cca.log`.
- **Code recorded:** the runs used the part B working tree, recorded as `6f70889` plus a dirty marker. The log holds the SHA-256 of the four model and validation files.
- **Rescore at `1d80ead`:** all 13 runs exit 0 with "46 years from the cache, 0 to run", 58 to 93 s each, mostly reading and writing. The country RPSS is identical to the table below to three decimals, and all 13 `skill.json` files record `code_commit 1d80ead…`. Log: `data/outputs/logs/phase6_cca_rescore.log`.

Country area averages, 1981 to 2026, EOF baseline against CCA:

| Target | Start | Observed | RPSS EOF | RPSS CCA | ACC EOF | ACC CCA | RMSESS EOF | RMSESS CCA | CCA RPSS 1993–2016 | CCA RPSS S/SE | CCA RPSS NE |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| season | 1 | – | 0.021 | 0.012 | −0.017 | 0.036 | 0.008 | −0.004 | 0.046 | 0.028 | −0.041 |
| season | 2 | – | 0.008 | 0.027 | −0.047 | 0.074 | −0.004 | 0.022 | 0.058 | 0.028 | 0.013 |
| season | 3 | Feb | 0.009 | 0.062 | −0.031 | 0.205 | 0.007 | 0.088 | 0.092 | 0.040 | 0.081 |
| season | 4 | Feb–Mar | 0.190 | 0.227 | 0.460 | 0.523 | 0.312 | 0.363 | 0.218 | 0.231 | 0.261 |
| season | 5 | Feb–Apr | 0.493 | 0.485 | 0.782 | 0.776 | 0.650 | 0.649 | 0.467 | 0.516 | 0.511 |
| FM | 1 | – | 0.000 | −0.013 | 0.006 | −0.045 | −0.006 | −0.015 | −0.027 | −0.033 | −0.012 |
| FM | 2 | – | 0.009 | −0.000 | 0.050 | 0.054 | 0.019 | 0.007 | −0.030 | −0.017 | −0.006 |
| FM | 3 | Feb | 0.098 | 0.083 | 0.310 | 0.303 | 0.177 | 0.141 | 0.059 | 0.030 | 0.120 |
| AM | 1 | – | −0.029 | −0.000 | −0.136 | 0.039 | −0.058 | −0.011 | 0.027 | 0.029 | −0.056 |
| AM | 2 | – | −0.035 | −0.009 | −0.331 | −0.028 | −0.070 | −0.024 | 0.013 | −0.004 | −0.005 |
| AM | 3 | – | −0.011 | 0.010 | −0.101 | 0.073 | −0.032 | 0.014 | 0.045 | 0.003 | 0.037 |
| AM | 4 | – | −0.042 | −0.003 | −0.162 | 0.014 | −0.081 | −0.012 | 0.017 | 0.005 | 0.019 |
| AM | 5 | Apr | 0.343 | 0.339 | 0.665 | 0.665 | 0.463 | 0.468 | 0.326 | 0.392 | 0.333 |

What this shows:
- **CCA scores above the EOF baseline in 7 of 13 cases on RPSS,** most clearly for the whole season issued in February to April, and for April to May before May. There the EOF baseline is negative and CCA is near zero, so CCA mostly loses less skill.
- **February to March:** the EOF baseline is slightly ahead.
- **Late issues:** with most of the target observed (whole season and April to May from May) the two are equal within 0.01.
- **Neither has useful skill before any month is observed:** country RPSS is 0.03 or less, except CCA's whole season from February.

### Answers implemented (2026-12-30, after the part B commit)

My answers to open questions 1 to 5 and 8, implemented at your request and awaiting your review; recorded in the methodology as proposals.

- **Question 1, skill against the months already measured.** Every hindcast with an observed part was rescored from its cache (46 of 46 years each, nothing refitted) and now has `rpss_added`. Country averages over 1981 to 2026, and cells with a reliable forecast out of the forecast area:

| Model | Target | Start | RPSS | RPSS added | Cells reliable before | After |
| --- | --- | --- | --- | --- | --- | --- |
| EOF baseline | season | 3 | 0.009 | −0.040 | 672 of 1474 | 241 |
| EOF baseline | season | 4 | 0.190 | −0.047 | 1283 of 1474 | 203 |
| EOF baseline | season | 5 | 0.493 | 0.022 | 1474 of 1474 | 1044 |
| EOF baseline | FM | 3 | 0.098 | −0.034 | 998 of 1157 | 219 |
| EOF baseline | AM | 5 | 0.343 | 0.013 | 1474 of 1475 | 943 |
| CCA | season | 3 | 0.062 | 0.016 | 1237 of 1474 | 946 |
| CCA | season | 4 | 0.227 | 0.001 | 1424 of 1474 | 765 |
| CCA | season | 5 | 0.485 | 0.007 | 1474 of 1474 | 782 |
| CCA | FM | 3 | 0.083 | −0.051 | 966 of 1157 | 172 |
| CCA | AM | 5 | 0.339 | 0.008 | 1474 of 1475 | 783 |

  Most of the skill these issues showed came from the months already measured. No cell had an undefined `rpss_added`. The five 2026 issues were republished: the five forecasts with an observed part now mask with `rpss_added` (`skill_mask.score` in their metadata), the eight others with `rpss` as before. The whole season from the April issue is now grey over 86% of the country; from the May issue over 29%. Script and log: `data/outputs/logs/phase6_added_skill.sh` and `.log`; one CCA run (season, start 4) failed at start-up with a MemoryError while other programs held the machine's memory, and passed when rerun from its cache with the same scores.
- **Questions 2 to 5 and 8:** see section 5. The built home page of the May issue reads: "The rainfall of February to April is already measured. In past years, the forecast for May did better than that measured rainfall plus the usual rainfall of May over 71% of the country."
- **Tests:** 5 new (reference by hand, the held-out year never in its own reference, a forecast equal to the reference scores zero, publish picks `rpss_added`, the monthly run reruns every forecast target's hindcast).

## 4. Deviations from the methodology

Checked section by section.

- **Objective and scope; Scope beyond Belg and Ethiopia:** none. Targets, start months and the issue plan come from `seasons.yaml`. The only fixed "ethiopia" and "belg" are the screenshot test's addresses, as in phase 5.
- **Domain and season split:** none. The three targets are fitted separately, each with its own dry mask; the whole-season category is never derived from the sub-seasons.
- **Data:** the preliminary CHIRPS rule is built in part B, as decided. One limit: nothing downloads the preliminary month automatically yet. The monthly run fails with the two commands to run, and the scheduled download belongs to phase 8. "Replaced at the next run" happens without further work: once the final month is ingested, it wins. The 2026 demonstration itself uses final CHIRPS for every month.
- **Predictors:** none. Each issue uses the predictors of the month before the start month.
- **Modelling approach, Stage 1:** none. Each start month is its own model with its own hindcast.
- **Monthly forecast updates:**
  - **Not yet in the methodology: the deterministic centre with an observed part.** I chose it; it needs your approval (Open question 2). With an observed part, the hindcast's deterministic centre for the ACC and RMSESS is √(target median) = √(known + clip(centre, 0)²). Without one it is the unclipped centre, as before.
  - **Not yet in the methodology: the observed target's normal and terciles.** They are the 1991 to 2020 median and terciles of the target, as for published forecasts. The methodology says "percent of normal" without naming the period.
  - "The pipeline runs on the 11th" belongs to the schedule of phase 8. `run_monthly` without dates runs the current month's issue on any day.
- **Validation:**
  - Skill maps for the three targets, area averages for the regimes and the 1993 to 2016 subset are produced.
  - Reliability diagrams are computed in `skill.json` for every hindcast, but drawn for none of the new ones.
  - The ENACTS check is not done (no access, an open decision).
  - The skill mask follows the rule as written, the RPSS of "the same model, target and issue", which includes the credit for the observed months (Open question 1).
- **Bias correction and calibration (C3S):** not in this phase.
- **Frontend, Landing page:** content comes from the metadata. Two sentences are now inaccurate at later issues (Open question 3). English only, as in phase 5.
- **System architecture:** none. The API still only reads stored files; `test_api_imports_no_pipeline_or_numerical_package` passes.
- **Build order and safeguards, Benchmarks:** in part B the CCA benchmark is run for every target and issue, with the same observed-part rule. That rule was decided for the EOF baseline; I applied it to CCA unchanged, and it was confirmed on 2026-12-30 (Open question 6), so it is no longer a deviation.
- **Archive rule:** unchanged. These are demonstrations, labelled as such and not archived as issued forecasts.

## 5. Open questions

1. **Skill when part of the target is already measured.** The RPSS of an issue with an observed part is scored against the climatology of the whole target, which knows nothing of the months already past. The model gets credit for knowing them:
   - the whole season from May scores 0.493, and the May map has no grey cell;
   - the home page then says the forecast "did better than the usual rainfall over 100% of the country".

   A fairer reference would be the observed part plus the climatology of the months remaining. The skill mask and the reliability text would then judge only what the model adds. Options:
   - (a) keep the rule as written;
   - (b) score against observed part + climatology, and grey where the model does not beat that;
   - (c) publish both scores, and mask with (b).

   **Answered 2026-12-30, my proposal, implemented at your request; awaiting review:** (c). Each hindcast with an observed part now also has `rpss_added`, the RPSS against the measured months plus the climatology of the months remaining (training years only). The mask, the skill layer and the reliability text use it; the plain RPSS stays in `skill.json`. See "Answers implemented" in section 3.
2. **Deterministic centre with an observed part:** √(known + clip(centre, 0)²), as in section 4. Approve, or name another. **Answered 2026-12-30, my proposal, implemented at your request; awaiting review:** kept as it is; written into the methodology under Validation.
3. **Home page wording at later issues.** Two sentences need a decision:
   - "How reliable it is" reports the whole-season skill, which for the April and May issues is mostly the observed part (see 1);
   - "About the outlook" speaks of "the coming rainy season" when most of it has fallen.

   Should these sentences change with the issue, for example "Includes the rainfall already measured…"?

   **Answered 2026-12-30, my proposal, implemented at your request; awaiting review:** yes. "How reliable it is" names the months measured and speaks of what the forecast of the months remaining adds; "About the outlook" speaks of "this year's rainy season" and says the later outlooks count the rainfall already measured. The skill legend and the point panel say the same for such an issue. English only, 4 new strings and 1 changed.
4. **Stale hindcasts.** `run_monthly` runs a hindcast only when its files are missing. A hindcast fitted on older code or configuration would be reused. Proposal: always call `run_skill`; when its cache fingerprint matches, it rescores in seconds, and when it doesn't, it refits. **Answered 2026-12-30, my proposal, implemented at your request; awaiting review:** done: `run_monthly` calls `run_skill` for every forecast target.
5. **Recording the commit:** done for part A (`6f70889`) and for part B (`1d80ead`, all 13 CCA hindcasts). Each is a rescore from the cache after a commit; should that step become part of the commit routine, or of the monthly run (see 4)? **Answered 2026-12-30, my proposal, implemented at your request; awaiting review:** the monthly run (see 4); every run records its own commit.
6. **The CCA observed-part rule:** the same as the EOF baseline's, applied to CCA unchanged. **Answered 2026-12-30: keep it;** recorded in the methodology under "Issues with an observed part".
7. **CCA ahead of the EOF baseline** in 7 of 13 cases on RPSS, notably April to May, where the EOF baseline is negative. Nothing changes now, since the published model stays the EOF baseline. It matters for phase 7, whose hybrid is built on the EOF baseline as "the" statistical model. Should phase 7 also try CCA as the statistical part? **Answered 2026-12-30: yes;** phase 7 builds the hybrid with each and scores both, recorded under "Stage 3: Hybrid". Which one is published is a new open decision in the methodology.
8. **The preliminary label's wording:** "The rainfall of {months} is a first estimate and may change." I chose "first estimate" over "preliminary" as plainer language. Change it if you prefer. **Answered 2026-12-30, my proposal, implemented at your request; awaiting review:** keep "first estimate"; the methodology's Label now says so.
9. **Still open from earlier phases:**
   - phase 5: the home wording in `en.json`, a keyboard way to choose a place on the map, the screenshot test in CI;
   - phase 4: Guji and the Oromia special zones, 64 against 74 ADM2 zones, approval of the ADM2 download.

## 6. Not done

- **The automatic download of preliminary CHIRPS** in the monthly run: phase 8, with the schedule.
- **CCA skill maps and reliability figures** for the new hindcasts; the numbers are in each `skill.json`.
- **Reliability diagram figures** for the 12 hindcasts; the numbers are in each `skill.json`.
- **Scheduling, R2 and deployment:** phase 8. Nothing is deployed.
- **Languages:** the 12 new strings (10 in part A, 2 in part B) exist in English only.
