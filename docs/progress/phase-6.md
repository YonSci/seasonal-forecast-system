# Phase 6: the two sub-seasons and the five monthly issues

Status: **built, for review; not committed.** All three targets and all five start months run from configuration with one command, and the 2026 demonstration of every issue is published and shown on the site (latest issue). The EOF baseline was run for every target and start month that has a forecast part: 12 leave-one-year-out hindcasts.

Decisions of 2026-12-30 used here, recorded in `docs/methodology.md` under "Monthly forecast updates":
- **The months remaining are their own model:** when some months of a target are observed at the issue, the EOF baseline is fitted on the total of the months remaining, with its own leave-one-year-out hindcast. The observed total is added to its forecast, and the sum is judged against the whole target's terciles.
- **The sub-seasons follow the same rule,** each against its own terciles and with its own dry mask.
- **A complete sub-season is published as observed:** a percent-of-normal map in the outlook colours and the observed category; no chances or skill layers.
- **The site shows the latest issue:** all issues are published, only the latest is shown, with a menu for the three targets.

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

CI has not run: nothing is committed yet.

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

## 4. Deviations from the methodology

Checked section by section.

- **Objective and scope; Scope beyond Belg and Ethiopia:** none. Targets, start months and the issue plan come from `seasons.yaml`. The only fixed "ethiopia" and "belg" are the screenshot test's addresses, as in phase 5.
- **Domain and season split:** none. The three targets are fitted separately, each with its own dry mask; the whole-season category is never derived from the sub-seasons.
- **Data:** the preliminary CHIRPS rule ("where final CHIRPS for the latest month is not yet published, the preliminary product is used and replaced at the next run") is **not built**. The demonstration uses final CHIRPS v3 for February to April 2026, which is on disk. `observed_part` fails with a message if a month is missing; it does not fall back to preliminary data.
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
- **Build order and safeguards, Benchmarks:** the CCA benchmark is not run for the sub-seasons or for issues with an observed part; it refuses the latter. The methodology's benchmarks are climatology and the EOF baseline, so this is not a deviation from it, but phase 4 compared against CCA.
- **Archive rule:** unchanged. These are demonstrations, labelled as such and not archived as issued forecasts.

## 5. Open questions

1. **Skill when part of the target is already measured.** The RPSS of an issue with an observed part is scored against the climatology of the whole target, which knows nothing of the months already past. The model gets credit for knowing them:
   - the whole season from May scores 0.493, and the May map has no grey cell;
   - the home page then says the forecast "did better than the usual rainfall over 100% of the country".

   A fairer reference would be the observed part plus the climatology of the months remaining. The skill mask and the reliability text would then judge only what the model adds. Options:
   - (a) keep the rule as written;
   - (b) score against observed part + climatology, and grey where the model does not beat that;
   - (c) publish both scores, and mask with (b).
2. **Deterministic centre with an observed part:** √(known + clip(centre, 0)²), as in section 4. Approve, or name another.
3. **Home page wording at later issues.** Two sentences need a decision:
   - "How reliable it is" reports the whole-season skill, which for the April and May issues is mostly the observed part (see 1);
   - "About the outlook" speaks of "the coming rainy season" when most of it has fallen.

   Should these sentences change with the issue, for example "Includes the rainfall already measured…"?
4. **Stale hindcasts.** `run_monthly` runs a hindcast only when its files are missing. A hindcast fitted on older code or configuration would be reused. Proposal: always call `run_skill`; when its cache fingerprint matches, it rescores in seconds, and when it doesn't, it refits.
5. **Recording the commit of the five snapshot hindcasts.** After the commit, `run_skill` rescores them from the cache so their `skill.json` records it. Then the publish runs again, so every `metadata.json` names the committed code. This needs the commit first.
6. **Still open from earlier phases:**
   - phase 5: the home wording in `en.json`, a keyboard way to choose a place on the map, the screenshot test in CI;
   - phase 4: Guji and the Oromia special zones, 64 against 74 ADM2 zones, approval of the ADM2 download.

## 6. Not done

- **The preliminary CHIRPS** use and replacement (section 4, Data).
- **The CCA benchmark** for the sub-seasons and for the issues with an observed part.
- **Reliability diagram figures** for the 12 hindcasts; the numbers are in each `skill.json`.
- **The commit, CI on Linux, and the rescore and republish that would record the commit** (Open question 5).
- **Scheduling, R2 and deployment:** phase 8. Nothing is deployed.
- **Languages:** the 10 new strings exist in English only.
