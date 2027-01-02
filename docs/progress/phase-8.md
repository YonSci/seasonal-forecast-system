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

Committed together with this report; nothing has been uploaded to R2 or deployed.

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

**Tests**
- `tests/test_scheduled.py` (new, 15 tests):
  - the request planning and the catalogue filter;
  - the CHIRPS month plan and the stop at the first 404;
  - adding a real-time year to a store;
  - the push and pull round trip, with stale files removed;
  - an issued forecast is never replaced, and a push that fails part way leaves every old file;
  - the seed never overwrites, and the state holds this project's files only;
  - the missing R2 variables are named;
  - "issued" is refused;
  - the API in R2 mode, and the API importing nothing heavy in R2 mode.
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

### Size of the state and of the monthly downloads

- **Seed:** 69 state paths, 1.316 GB, plus the published tree (9.8 MB).
- **Pulled per run:** about 270 MB (the CHIRPS store and the ten C3S stores of one start month).
- **Monthly downloads:** at most 10 C3S requests of 0.6 to 2.3 MB in all (estimated from the 2026 receipts, table in `docs/download_list.md` section 8), a few final CHIRPS files of about 5 MB and at most three preliminary files of about 22 MB.

## 4. Deviations from the methodology

Checked section by section against "Monthly forecast updates", "System architecture and deployment", "Packages, file formats and caching" and "Build order and safeguards". The other sections describe the models and the site, which phase 8 does not change.

1. **The workflow runs every month, not only January to May.** The start months come from `config/seasons.yaml`, so a workflow fixed to January to May would hard-code Belg. In any other month the run finds no issue and stops after installing. The forecasts are the same.
2. **The hindcast cache does not persist on the runner.** The methodology says unchanged folds "come from the cache in seconds". On the runner every fold is refitted, because `outputs/hindcast` (536 MB) is not in the state. The results are the same (section 3). On this laptop one issue took 178 s; the runner's time is not yet measured.
3. **Stores are rewritten and uploaded whole.** The methodology says "only the new month is appended". The new data downloaded is only the new month. But the changed stores are rewritten and pushed whole: a C3S store is about 26 MB, so about 260 MB per issue.
4. **Each run downloads the state from R2.** "Nothing is downloaded twice" holds for the sources. The runner starts empty, so it pulls about 270 MB from R2 each run. R2 doesn't charge for data leaving it.
5. **The email alert on failure is GitHub's.** The methodology asks for "an email alert on failure". A failed run exits non-zero, and GitHub emails the person who last changed the workflow's schedule. No email code of our own was written.
6. **"The previous forecast stays published until the new one is complete":**
   - a new issue appears only when `catalog.json` is pushed, after its folders;
   - a republished demonstration is overwritten file by file, with stale files removed last;
   - for a forecast made without one of the systems, see question 2.

## 5. Open questions

1. **One bucket or two.**
   - Public access on R2 applies to a whole bucket. With one bucket, `state/` (1.3 GB of derived stores and receipts) is as public as `published/`. It holds no secret, but anyone could download it repeatedly.
   - My suggestion: a second, public bucket for `published/` only, with the state bucket kept private. That means one more variable (`R2_PUBLIC_BUCKET`) and a small code change.
   - I did not make the change, because it changes your setup steps.
2. **A system late on the 11th.**
   - Now: the multi-system mean is published from the systems that have the year. Each missing system is recorded as "no forecast for 2027" in the metadata.
   - The alternatives:
     - publish only when every screened system is in;
     - publish now and rerun a few days later.
3. **A centre changing system.** A new version needs its own hindcast download and refit. Now the run uses the configured version while the catalogue still offers it, and logs a note. If that version is no longer offered, the system is skipped.
4. **Still open from phase 7:**
   - the JMA lag (question 10): whether its 155 real-time members start over a longer lag than the hindcast's 10;
   - the approval of the ADM2 download.
   - The screenshot test in CI was to move here once a scheduled run publishes; it waits for the first real run.

## 6. Not done

- **Accounts and setup:** the R2 bucket, the tokens, the GitHub secrets, the Render service and the Vercel project. They need your accounts; the steps are in `docs/deployment.md`.
- **The seed upload.**
- **A real run:** the workflow has not run on GitHub, so the phase's done-criterion is not yet met.
- **Downloads:** nothing of section 8 has been downloaded; it waits for your reading.
- **Not tested:** `render.yaml` has not been tried on Render, including whether Render accepts `PYTHON_VERSION: "3.12"` without a patch number. The runner's run time and memory are not measured.
- **Catalogue fetch:** the run still fetches the public CDS catalogue: a metadata GET, not a queued request.
- **"Issued":** the status stays switched off.
