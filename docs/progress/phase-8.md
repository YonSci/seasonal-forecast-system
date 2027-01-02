# Phase 8: scheduled pipeline on GitHub Actions with R2

Status: **built and rehearsed locally, for review. Not yet run on GitHub.**

The phase is done when "a scheduled run publishes a forecast without the laptop". That needs four things that only you can do with your own accounts:
- the R2 bucket and its keys;
- the GitHub secrets;
- the seed upload;
- your reading of the download list.

None of them is done. What is done:
- every part of the run is built;
- the tests cover it;
- a full run was rehearsed on this machine. A local folder stood in for R2, and an empty folder stood in for the runner. It reproduced the published January 2026 forecast file for file (section 3).

The decisions of 2027-01-02 are in `docs/methodology.md`, under "System architecture and deployment":
- the seed is uploaded once from the laptop;
- scheduled forecasts are published as "demonstration";
- the monthly downloads are written up first.

Committed so far:
- `0065677`: phase 8 and the first version of this report (CI run 53260393984, 223 passed);
- `cab3e81`: the workflow's data folder set in a step;
- `c0147a5`: the answers of 2027-01-02 (section 5);
- `7b86597`: a test fix for CI, which runs with `GITHUB_ACTIONS=true` (CI run of `7b86597`: 229 passed in 43.06 s).

Then, on 2027-01-02, you asked me to suggest answers to the open questions and implement them. Each answer is in section 5, marked as awaiting your review, and in `docs/methodology.md` with that mark. Nothing has been uploaded to R2 or deployed.

## 1. What was built

**The scheduled run**
- `src/seasonal/pipeline/scheduled.py` (new), run as `python -m seasonal.pipeline.scheduled --status demonstration [--domain --season] [--year --start-month] [--plan] [--no-push]`.
  - **Domains and seasons:** every season and country with a predictor pool in `config/predictors.yaml`.
  - **Issue:** today's month, when it is a start month of the season. Otherwise the run does nothing.
  - **Steps for each issue:**
    1. Pull the state and the published tree from R2.
    2. Fetch the C3S catalogue. Plan the requests, keeping only those the catalogue offers and dropping any year a store already holds.
    3. Download final CHIRPS months in order, stopping at the first month not yet published. Download the preliminary months still needed, then the C3S real-time files.
    4. Ingest. Then `run_monthly.run_issue`, which reruns the hindcast and publishes the three targets.
    5. Push the changed stores, the new files and receipts, the issue folders, the catalogue and the outline.
    6. Call the Vercel deploy hook, if it is set.
  - An issue that fails is recorded in `outputs/logs/scheduled_runs.json`; the other issues still run, and the job exits non-zero.
  - A note is logged when a system the catalogue doesn't offer is skipped, when a system is already held, and when a centre offers a system other than the configured one. Two configured systems of one centre, ECCC 4 and 5, are not reported.
- `src/seasonal/pipeline/remote.py` (new):
  - **R2 access:** `r2_settings` (the error names every missing variable) and `r2_filesystem`, which is s3fs on `https://<account>.r2.cloudflarestorage.com`.
  - **`Remote`:** works over any fsspec filesystem, so the tests use a local folder.
    - `pull` copies a remote file or folder to the local disk.
    - `push` sets the content type and Cache-Control on R2. With `replace`, it uploads every new file first and only then deletes the remote files the local folder no longer has. A run that fails part way therefore never leaves a folder with files missing.
  - **`state_paths`:** the 69 paths a published forecast needs (1.316 GB):
    - the CHIRPS and preliminary stores;
    - the country, dry-cell and regime masks;
    - the national boundary and its receipts;
    - the 50 C3S rainfall stores;
    - 13 receipt files.
    Nothing from another project's folder.
  - **`seed`:** the one-time upload. It never overwrites a path R2 already holds. CLI: `python -m seasonal.pipeline.remote seed --domain --season [--plan]`.
  - **`push_issue_folder`:** refuses to replace a forecast whose status on R2 is not "demonstration".

**Data changes**
- `src/seasonal/data/download.py`:
  - `c3s_realtime_jobs`: one request per configured system for the season year and start month, with that start month's own leads. It refuses a hindcast year and a start month the season lacks.
  - `download_c3s_realtime`: each file is checked message by message and gets a receipt, as in phase 7.
  - `chirps_try_final`: final months in order, stopping at the first HTTP 404 so that the store never has a gap.
- `src/seasonal/data/c3s.py`:
  - `add_year` (pure): refuses a file already in the store, overlapping years and different leads. It checks the member count against the receipt, pads the hindcast years with empty members, and updates `members_by_year` and `source_files`.
  - `append_realtime`: checks the file's size and SHA-256 against its receipt and refuses another system version. It writes the new store beside the old one, then swaps them.
- `src/seasonal/data/chirps.py`:
  - `source_folders(read_only=False)` for the runner, which has no other project's folder;
  - `ingest(absent_ok=True)`, which accepts that the files a store was built from are not on the runner, while still refusing a file that changed.
- `src/seasonal/data/mask.py`: `boundary_paths`, which gives the national boundary and its receipts without reading them.

**Publishing and the API**
- `src/seasonal/outputs/publish.py`: `STATUSES = ("demonstration", "issued")`. `publish` refuses "issued" while `published.issued_enabled` is false.
- `config/models.yaml`: `published.issued_enabled: false`. `src/seasonal/config.py`: `issued_enabled()`.
- `api/main.py`:
  - `SEASONAL_API_SOURCE=local|r2`.
  - In R2 mode the catalogue is re-read after 60 s, and forecast files are cached per catalogue version.
  - s3fs is imported only in R2 mode, and a missing R2 variable gives a 503 that names it.
  - Paths are checked for `..`.
- `api/requirements.txt`: s3fs added.

**Deployment files**
- `.github/workflows/monthly_forecast.yml` (new):
  - runs on the 11th of every month at 06:00 UTC, and can be started by hand with year, start month and plan;
  - never two runs at once;
  - `uv sync --locked`;
  - secrets for R2, the CDS and the deploy hook; the data folder in the runner's temp;
  - the log and the catalogue are kept as an artifact for 90 days.
- `render.yaml` (new): the API on Render with `SEASONAL_API_SOURCE=r2`. Keys and CORS origins are entered in the dashboard.
- `docs/deployment.md` (new): your steps, in order:
  1. the R2 bucket, the two tokens, public access and CORS;
  2. the seed;
  3. the GitHub secrets, a plan run, then a real run;
  4. Render;
  5. Vercel, with its variables and the deploy hook.
- `.env.example`: `SEASONAL_API_SOURCE` and `VERCEL_DEPLOY_HOOK_URL`.

**Documentation**
- `docs/download_list.md`, section 8: the monthly requests and their sizes, for you to read before anything is downloaded.
- `docs/methodology.md`: the three decisions of 2027-01-02.

**Second round: the answers of 2027-01-02** (section 5)
- **Two buckets:**
  - `remote.py`: `Buckets(state, published)` and `r2_buckets()`, with `R2_PUBLIC_BUCKET` beside `R2_BUCKET`; the two names must differ.
  - The published tree is at the root of the public bucket. The seed and the scheduled run write the state to the private bucket and the forecasts to the public one.
  - `api/main.py` reads `R2_PUBLIC_BUCKET` only, so Render needs a read-only key for that bucket alone.
  - Updated to match: `render.yaml`, `.env.example` and `docs/deployment.md`.
- **Late systems:** the schedule is now the 11th, 13th and 15th.
  - Before `published.wait_for_systems_until_day` (15, in `config/models.yaml`; `config.wait_until_day()`), an issue whose configured systems lack the year waits. Nothing is published, and the state is still pushed.
  - On that day, or with `--publish-incomplete`, it is published with the systems present.
  - `published_complete` skips an issue already published with every system, unless `--force` is given. The workflow has both options.
- **System versions and other points to look at:** `scheduled.attention` and `report_to_github`. On GitHub Actions each point becomes a warning, with a table on the run's summary page, and the output `published` is set for the next job.
- **JMA and the other lagged ensembles:**
  - `c3s.member_starts` reads each message's true and nominal start with ecCodes (cfgrib keeps only the nominal one). `lag_table` and `lag_array` turn them into each member's start lag.
  - Each rainfall store now holds `start_lag_days` (year, member), checked against the members that have rainfall. `add_year` carries it over.
  - `ingest --variable rainfall` rebuilt the 50 stores.
  - `multi_issue.lag_window`: only real-time members started within the hindcast members' lags are drawn from. The range and the members kept are recorded with the forecast. A store without lags is refused.
- **Site check:** a `site-check` job in `monthly_forecast.yml`, after a run that published. It builds the site from the public bucket, starts the API on R2 and serves the pages, then runs the Playwright checks and keeps the screenshots. It needs the repository variable `R2_PUBLIC_URL`.

**Tests**
- `tests/test_scheduled.py` (new, 19 tests after the second round):
  - the request planning and the catalogue filter;
  - the CHIRPS month plan and the stop at the first 404;
  - adding a real-time year to a store;
  - the push and pull round trip, with stale files removed;
  - an issued forecast is never replaced, and a push that fails part way leaves every old file;
  - the seed never overwrites, and the state holds this project's files only;
  - the missing R2 variables are named;
  - "issued" is refused;
  - the API in R2 mode, and the API importing nothing heavy in R2 mode;
  - second round: the published tree only in the public bucket; the two bucket names must differ; member start lags read from the true start dates; an issue complete only with every configured system; the waiting day; the points of attention on the GitHub run page.
- `tests/test_multi_issue.py`: two tests. Real-time members outside the hindcast's lags are left out, while a burst ensemble keeps all of them; a store without start dates is refused.
- `tests/test_chirps.py`: one test that a store is extended on a runner without its earlier source files, and that a changed file is still refused.

## 2. Test results

```
.venv/Scripts/ruff check .
All checks passed!

.venv/Scripts/ruff format --check .
84 files already formatted

.venv/Scripts/pytest -q -p no:cacheprovider
223 passed in 74.13s (0:01:14)
```

The phase 8 tests, one by one (`pytest -p no:cacheprovider -v tests/test_scheduled.py tests/test_chirps.py::test_the_scheduled_run_extends_a_store_without_its_earlier_files`):

```
tests/test_scheduled.py::test_realtime_requests_are_the_season_year_and_start_month_only PASSED
tests/test_scheduled.py::test_only_what_the_catalogue_offers_is_requested PASSED
tests/test_scheduled.py::test_chirps_months_to_fetch PASSED
tests/test_scheduled.py::test_final_chirps_stops_at_the_first_month_not_published PASSED
tests/test_scheduled.py::test_forecast_pairs_come_from_the_predictor_pools PASSED
tests/test_scheduled.py::test_a_real_time_year_is_added_and_recorded PASSED
tests/test_scheduled.py::test_push_and_pull_round_trip_and_replace_leaves_no_old_file PASSED
tests/test_scheduled.py::test_an_issued_forecast_on_r2_is_never_replaced PASSED
tests/test_scheduled.py::test_the_seed_uploads_the_state_once_and_keeps_what_is_there PASSED
tests/test_scheduled.py::test_the_state_is_this_projects_own_files PASSED
tests/test_scheduled.py::test_missing_r2_variables_are_named PASSED
tests/test_scheduled.py::test_issued_forecasts_are_refused_until_enabled PASSED
tests/test_scheduled.py::test_the_api_reads_the_published_tree_from_r2 PASSED
tests/test_scheduled.py::test_the_api_still_imports_no_heavy_package_when_reading_from_r2 PASSED
tests/test_scheduled.py::test_a_push_that_fails_half_way_leaves_the_old_files PASSED
tests/test_chirps.py::test_the_scheduled_run_extends_a_store_without_its_earlier_files PASSED
============================= 16 passed in 8.22s ==============================
```

Earlier runs of the full suite on this laptop took 109 to 184 s while other work was running. The suite of phase 7 took 33.5 s on CI (run 53198754404).

After the second round (2027-01-02):

```
.venv/Scripts/ruff check .
All checks passed!

.venv/Scripts/ruff format --check .
85 files already formatted

.venv/Scripts/pytest -q -p no:cacheprovider
229 passed in 139.78s (0:02:19)
```

The new tests of the second round (`pytest -p no:cacheprovider -v tests/test_scheduled.py tests/test_multi_issue.py`, lines of these tests only):

```
tests/test_scheduled.py::test_member_start_lags_are_read_from_the_true_start_dates PASSED
tests/test_scheduled.py::test_the_seed_uploads_the_state_once_and_keeps_what_is_there PASSED
tests/test_scheduled.py::test_missing_r2_variables_are_named PASSED
tests/test_scheduled.py::test_an_issue_is_complete_only_with_every_configured_system PASSED
tests/test_scheduled.py::test_the_waiting_day_comes_from_configuration PASSED
tests/test_scheduled.py::test_points_of_attention_reach_the_github_run_page PASSED
tests/test_multi_issue.py::test_real_time_members_outside_the_hindcast_start_lags_are_left_out PASSED
tests/test_multi_issue.py::test_a_store_without_member_start_dates_is_refused PASSED
```

## 3. Evidence

### The rehearsal: a run without the laptop's data folder

Script: `rehearse.py` in the session scratchpad (not committed).
- A local folder stood in for R2. It was seeded from `data/` with `remote.seed`.
- A new, empty folder was the runner's `SEASONAL_DATA_DIR`, with `SEASONAL_CHIRPS_DIR` and `SEASONAL_C3S_DIR` unset.
- No network: the catalogue was the saved copy of 2026-12-30, and any CDS or CHIRPS download raised an error.
- It ran `scheduled.run_one` for the January 2026 issue, status demonstration.

| Step | Result |
| --- | --- |
| Seed | 71 paths, 3,118 files, 17.9 s. This was before the regime boundary file was removed from the state; it is 70 paths now |
| Pull | 1,301 files: the state of the January start and the published tree |
| Downloads | none; all ten systems already hold 2026, and nothing was requested again |
| Hindcast and forecast | 177.6 s, all three targets published |
| Push | 179 files |
| Published files against the laptop's | **150 of 156 byte-identical.** The other 6 (`metadata.json` and `archive/fit.json` of each target) differ only in `code_commit`, the `created_utc` times and `run_seconds` |

So the state on R2 is enough to rerun the hindcast and reproduce the published forecast.

### The plan for 2027, offline

With the saved catalogue of 2026-12-30:
- **C3S:** no system offers 2027 yet, so every request is skipped with a note, as it should be; the real run fetches the catalogue of the day.
- **CHIRPS, January 2027 issue:** final December 2026 to try; no preliminary months.
- **CHIRPS, March 2027 issue:** final December 2026 to February 2027 to try, and preliminary February if its final file is not out.

### Start lags of the members (question 4)

Read with ecCodes from this project's GRIB files (`dataDate` against `indexingDate`). The lags are in days before the nominal start.

| System | Start | Hindcast members: lags, mean | 2026 real-time members: lags, mean |
| --- | --- | --- | --- |
| JMA | January | 5 and 20 only, 5 members each; mean 12.5 | every day 0 to 30, 155 members; mean 15.0 |
| JMA | March | 4 to 20 (4 distinct); mean 11.8 | 0 to 27, 140 members; mean 13.5 |
| NCEP | March | 4 to 25 (10 distinct); mean 14.2 | 0 to 28, 112 members; mean 13.5 |
| UK Met Office | January | 0 to 23 (4 distinct); mean 11.2 | 0 to 30, 62 members; mean 15.0 |
| BoM | January | 0 to 8; mean 4.0 | 0 to 10, 121 members; mean 5.0 |
| ECMWF, Météo-France, DWD, CMCC, ECCC 4 and 5 | all | 0 | 0 |

Real-time members kept by the window, of the 2026 members:

| System | January | February | March | April | May |
| --- | --- | --- | --- | --- | --- |
| JMA | 80 of 155 (5 to 20) | 50 of 55 (1 to 16) | 85 of 140 (4 to 20) | 80 of 155 | 80 of 150 |
| NCEP | 124 of 124 (0 to 30) | 104 of 124 (1 to 26) | 88 of 112 (4 to 25) | 124 of 124 | 104 of 120 |
| UK Met Office | 48 of 62 (0 to 23) | 48 of 62 | 44 of 56 (0 to 21) | 48 of 60 | 46 of 60 |
| BoM | 99 of 121 (0 to 8) | 99 of 121 | 110 of 121 (0 to 9) | 88 of 110 | 99 of 121 |

Mean lag of the kept members against the hindcast's:
- January: JMA 12.5 (hindcast 12.5), NCEP 15.0 (15.0), UK Met Office 11.5 (11.2), BoM 4.0 (4.0).
- March: JMA 12.0 (11.8), NCEP 14.5 (14.2), UK Met Office 10.5 (9.2), BoM 4.5 (4.2).

**The rebuilt stores:**
- `python -m seasonal.data.c3s --domain ethiopia --season belg --variable rainfall`: `{'written': 50, 'no files': 0}`.
- The rainfall, the shapes and the member counts of all 50 stores are identical to before: the SHA-256 of each store's rainfall was compared before and after.

### The 2026 demonstrations republished with the lag rule

- **Command:** `python -m seasonal.pipeline.run_monthly --domain ethiopia --season belg --status demonstration --all-issues --year 2026`.
- **Result:** 15 targets in 493.0 s, exit 0 (`data/outputs/logs/publish_multi_2026_lags.log`).
- **Comparison:** against a copy of the tree taken before the change. "Change in probability" is the absolute change of the three tercile probabilities over the cells of the country.

| Issue | Target | Kept before | Kept after | Multi-system: mean / max change in probability | Lagged systems: mean change | Cells changing most likely category |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-01 | season | 10 | 10 (same) | 0.003 / 0.014 | jma 0.015; ncep 0.000; ukmo 0.012; bom 0.007 | 25 of 1474 |
| 2026-01 | FM | 5 | 5 (same) | 0.005 / 0.018 | jma 0.010; ncep 0.000; ukmo 0.011; bom 0.017 | 37 of 1157 |
| 2026-01 | AM | 5 | 5 (same) | 0.003 / 0.015 | jma 0.015; ncep 0.000; ukmo 0.014; bom 0.006 | 38 of 1475 |
| 2026-02 | season | 10 | 10 (same) | 0.002 / 0.010 | jma 0.003; ncep 0.007; ukmo 0.009; bom 0.005 | 20 of 1474 |
| 2026-02 | FM | 8 | 8 (same) | 0.002 / 0.013 | jma 0.004; ncep 0.006; ukmo 0.023; bom 0.005 | 29 of 1157 |
| 2026-02 | AM | 6 | 6 (same) | 0.002 / 0.013 | jma 0.002; ncep 0.005; ukmo 0.012; bom 0.004 | 30 of 1475 |
| 2026-03 | season | 10 | 10 (same) | 0.003 / 0.009 | jma 0.018; ncep 0.004; ukmo 0.015; bom 0.008 | 18 of 1474 |
| 2026-03 | FM | 10 | 10 (same) | 0.003 / 0.021 | jma 0.011; ncep 0.004; ukmo 0.017; bom 0.009 | 19 of 1157 |
| 2026-03 | AM | 8 | 8 (same) | 0.002 / 0.013 | jma 0.014; ncep 0.002; ukmo 0.011; bom 0.009 | 23 of 1475 |
| 2026-04 | season | 10 | 10 (same) | 0.002 / 0.012 | jma 0.017; ncep 0.000; ukmo 0.009; bom 0.008 | 13 of 1474 |
| 2026-04 | AM | 10 | 10 (same) | 0.003 / 0.012 | jma 0.022; ncep 0.000; ukmo 0.011; bom 0.011 | 31 of 1475 |
| 2026-05 | season | 10 | 10 (same) | 0.004 / 0.023 | jma 0.013; ncep 0.007; ukmo 0.017; bom 0.009 | 14 of 1474 |
| 2026-05 | AM | 10 | 10 (same) | 0.006 / 0.021 | jma 0.016; ncep 0.010; ukmo 0.025; bom 0.011 | 29 of 1475 |

- **No system changed screening.** The systems kept are the same in all 13 forecast targets; the 2 targets not listed (the FM of the April and May issues) are observed, not forecast.
- **Size of the changes:**
  - the multi-system probabilities move by 0.002 to 0.006 on average and by 0.023 at most;
  - the lagged systems' own probabilities move by up to 0.025 on average;
  - the most likely category changes in 13 to 38 of about 1,500 cells, where the probabilities were almost tied.
- **NCEP in January and April changes by exactly 0.000.** Its window keeps every member, and the same seed draws the same subsets.

### Size of the state and of the monthly downloads

- **Seed:** 69 state paths, 1.316 GB, plus the published tree (9.8 MB).
- **Pulled per run:** about 270 MB (the CHIRPS store and the ten C3S stores of one start month).
- **Monthly downloads:** at most 10 C3S requests of 0.6 to 2.3 MB in all (estimated from the 2026 receipts, table in `docs/download_list.md` section 8), a few final CHIRPS files of about 5 MB and at most three preliminary files of about 22 MB.

## 4. Deviations from the methodology

Checked section by section against "Monthly forecast updates", "System architecture and deployment", "Packages, file formats and caching" and "Build order and safeguards". The other sections describe the models and the site, which phase 8 does not change.

1. **The workflow runs every month, not only January to May, and on the 11th, 13th and 15th.** The start months come from `config/seasons.yaml`, so a workflow fixed to January to May would hard-code Belg. In any other month the run finds no issue and stops after installing. The 13th and the 15th retry an issue that waited for a late system (question 2); an issue already complete is skipped. The methodology now says so, with the mark of awaiting review.
2. **The hindcast cache does not persist on the runner.** The methodology says unchanged folds "come from the cache in seconds". On the runner every fold is refitted, because `outputs/hindcast` (536 MB) is not in the state. The results are the same (section 3). On this laptop one issue took 178 s; the runner's time is not yet measured.
3. **Stores are rewritten and uploaded whole.** The methodology says "only the new month is appended". The new data downloaded is only the new month. But the changed stores are rewritten and pushed whole: a C3S store is about 26 MB, so about 260 MB per issue.
4. **Each run downloads the state from R2.** "Nothing is downloaded twice" holds for the sources. The runner starts empty, so it pulls about 270 MB from R2 each run. R2 doesn't charge for data leaving it.
5. **The email alert on failure is GitHub's.** The methodology asks for "an email alert on failure". A failed run exits non-zero, and GitHub emails the person who last changed the workflow's schedule. No email code of our own was written.
6. **"The previous forecast stays published until the new one is complete":**
   - a new issue appears only when `catalog.json` is pushed, after its folders;
   - a republished demonstration is overwritten file by file, with stale files removed last;
   - until the 15th, an issue missing a system is not published. On the 15th it is published without that system, which is a narrower reading of "complete" (question 2).

## 5. Open questions

You asked me on 2027-01-02 to suggest answers to the open questions and to implement them. Each answer below is my proposal, implemented at your request and **awaiting your review**. Each is in `docs/methodology.md` with that mark, and under Open decisions as an unchecked item until you confirm it.

1. **Two buckets.**
   - The state is in a private bucket (`R2_BUCKET`) and the published forecasts are at the root of a public one (`R2_PUBLIC_BUCKET`).
   - Render's key reads the public bucket only, so the API can't see the state.
   - Cost: one more bucket and one more secret. The setup steps in `docs/deployment.md` are rewritten.
2. **A system late on the 11th: wait until the 15th, then publish with the systems present.**
   - The run on the 11th publishes an issue only if every configured system has the year. Otherwise the previous forecast stays, and the 13th and 15th try again.
   - The 15th publishes with the systems present, and the missing ones are listed in the forecast's metadata and on the run page.
   - Why: on a normal month every system is out by the 10th, so the 11th publishes. Waiting a few days keeps the forecast that was screened and scored. A centre that stops altogether doesn't block the issue for good.
   - A manual run can still publish at once (`publish_incomplete`).
3. **A centre changing system: report, never follow automatically.**
   - The configured version is used while the catalogue offers it. Any other version a centre offers is a warning on the run page, along with a system not offered.
   - Why: a new version needs its own hindcast download (which needs your approval) and its own calibration, so it is a decision.
   - Until then, a centre that no longer offers the configured version is left out, as in question 2.
4. **JMA, and every lagged ensemble: draw only from real-time members started within the hindcast's lags.**
   - I checked the start dates in the GRIB files (section 3). JMA's hindcast members start on two days, 5 and 20 days before the nominal start in January, with 5 members each. Its real-time members start on every one of the 30 days before it, 155 in all. So a random subset mixed start dates the hindcast never had, the freshest included.
   - The UK Met Office, NCEP and BoM differ in the same way, less.
   - Now only real-time members whose lag lies within the hindcast members' lowest and highest lag are drawn from, for example 80 of JMA's 155 in January. A burst ensemble keeps every member.
   - In January, JMA's kept members have a mean lag of 12.5 days, the same as its hindcast, against 15.0 for all 155. Across the lagged systems the kept members' mean lag is within 1.3 days of the hindcast's; before, it was up to 4.3 days off (section 3).
   - I did not try to match the exact two-day pattern. For the February start the real-time members only go back 10 days while the hindcast goes back 16, so an exact match isn't possible there.
5. **ADM2 approval.** Only you can give it. My suggestion is to approve it:
   - the file is already downloaded and used only to build the regime mask for reporting skill;
   - its licence is ODbL, like ADM0;
   - the scheduled run doesn't read it.
   Nothing changed.
6. **Site check: after every run that publishes.** A second job builds the site from the public bucket, as Vercel does, starts the API on R2, and runs the Playwright checks. The screenshots are kept with the run. It waits for the repository variable `R2_PUBLIC_URL`, so it first runs after your setup.

## 6. Not done

- **Accounts and setup:** the R2 bucket, the tokens, the GitHub secrets, the Render service and the Vercel project. They need your accounts; the steps are in `docs/deployment.md`.
- **The seed upload.**
- **A real run:** the workflow has not run on GitHub, so the phase's done-criterion is not yet met.
- **Downloads:** nothing of section 8 has been downloaded; it waits for your reading.
- **Not tested:** `render.yaml` has not been tried on Render, including whether Render accepts `PYTHON_VERSION: "3.12"` without a patch number. The runner's run time and memory are not measured.
- **Catalogue fetch:** the run still fetches the public CDS catalogue: a metadata GET, not a queued request.
- **"Issued":** the status stays switched off.
- **Not run on GitHub:** the waiting rule, the GitHub run summary and the site-check job. The pure parts are tested; each job needs your setup to run for real.
- **The seed's published tree:** it now holds the 2026 demonstrations republished with the lag rule.
