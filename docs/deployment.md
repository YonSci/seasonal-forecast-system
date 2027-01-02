# Deployment

How the system runs without the laptop (phase 8, decisions of 2027-01-02). Every step here uses the project owner's accounts and is done by hand, once. No key is ever written into the repository.

## What runs where

| Part | Where | Reads | Writes |
| --- | --- | --- | --- |
| Monthly forecast | GitHub Actions, `.github/workflows/monthly_forecast.yml`, on the 11th, 13th and 15th at 06:00 UTC | both buckets, the Climate Data Store, CHIRPS | both buckets |
| Site check | the same workflow, after a run that published | the public bucket | nothing; keeps the screenshots |
| API | Render, `render.yaml` | the public bucket (read-only key) | nothing |
| Site | Vercel, `frontend/` | the public bucket at build time, and the map files in the browser | nothing |

Two buckets, because R2 makes a whole bucket public or none of it (proposed by Claude and implemented at the user's request of 2027-01-02; awaiting review):

- **`R2_BUCKET`, private:** `state/` holds what the next run needs, under the same paths as under `SEASONAL_DATA_DIR`: the CHIRPS and preliminary stores, the C3S rainfall stores, the masks, the national boundary and the download receipts. From phase 9 also the analogue years' inputs: the ERSST store (about 19 MB), the predictor index table, and the EOF baseline's hindcasts with their caches of finished years (about 6 MB per target and start month), so that a run reruns them in seconds. The ERA5 stores stay on the laptop: a run reads only the months it downloads.
- **`R2_PUBLIC_BUCKET`, public:** the same tree as `data/outputs/published`, at the bucket's root: the catalogue, the outline and one folder per issue and target.

**When a system is late:**
- The run on the 11th waits for every configured system. Nothing is published, and the previous forecast stays.
- The runs on the 13th and 15th try again.
- The run on the 15th (`published.wait_for_systems_until_day`) publishes with the systems present and records the missing ones.
- An issue already published with every system is skipped.

**Predictor values (phase 9, download list section 9, approved 2027-01-02):** each run adds to the index table the months it lacks up to the issue's predictor month (one ERSST file from NOAA and two small ERA5 requests), so that the forecast has its analogue years. A month not yet published leaves the table as it is; the forecast is published without analogue years and the run page says so. A retry on the 13th or 15th does not add them afterwards when the issue was already complete.

**Run time:** the hindcasts run in as many processes as the runner has (`--workers`, four on GitHub's standard runner). With the EOF caches in the state, the analogue check adds about one to three minutes per target. When the record gains a year, each EOF hindcast is computed afresh once: about 15 minutes per target on six processes here, so expect most of an hour for the first issue of a year. The job's limit is six hours.

**The scorecard run after the season (decision of 2027-01-02):** `python -m seasonal.pipeline.scheduled --scorecard --status demonstration`, in the second month after a season's last month (July for Belg), fetches the final CHIRPS months still missing and scores. It runs on the 16th of every month (`"0 6 16 * *"` in the workflow; its downloads are section 10 of the download list, approved 2027-01-02) and does nothing in any other month; a manual run with `scorecard` (and `force`, outside its month) runs it too. A scorecard run publishes no forecast, so the site check does not follow it; the site is rebuilt through the deploy hook.

**The scorecard (phase 9):** every run then scores, from the published files only, each forecast whose season is complete in the final CHIRPS, and uploads the scorecards with the observed category maps. An issued forecast's entry, once written, is never rescored; demonstrations are scored apart.

Cache lifetimes set on upload:

| Files | Cache-Control |
| --- | --- |
| A demonstration forecast | one day |
| An issued forecast | a year, immutable |
| `catalog.json` and the outline | five minutes |
| The scorecards (`scorecard_issued.json`, `scorecard_demonstration.json`) and the observed category maps | five minutes |

## 1. Cloudflare R2

1. Create two buckets, for example `seasonal-forecast-state` (private) and `seasonal-forecast-published` (public).
2. Create two API tokens under R2, "Manage API tokens":
   - **Object Read & Write** on both buckets, for GitHub Actions and the seed;
   - **Object Read only** on the public bucket alone, for Render.
   Each gives an access key id and a secret. The account id is shown on the R2 overview page.
3. Give the **public** bucket a public address: a custom domain, or the `r2.dev` address for testing. The site needs it. Leave the state bucket private.
4. Set the public bucket's CORS policy so the map can read the files with range requests:

   ```json
   [
     {
       "AllowedOrigins": ["https://<site domain>", "http://localhost:3000"],
       "AllowedMethods": ["GET", "HEAD"],
       "AllowedHeaders": ["Range"],
       "ExposeHeaders": ["ETag", "Content-Length", "Content-Range"],
       "MaxAgeSeconds": 3600
     }
   ]
   ```

## 2. The seed (once, from the laptop)

Put the read-write key in the local `.env` (`R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`, `R2_PUBLIC_BUCKET`). Then:

```
python -m seasonal.pipeline.remote seed --domain ethiopia --season belg --plan
python -m seasonal.pipeline.remote seed --domain ethiopia --season belg
```

The first command lists what would be uploaded: about 1.3 GB of state to the private bucket, almost all of it the C3S rainfall stores, and the published tree (about 10 MB) to the public one. The second uploads it. A state path R2 already holds is never overwritten, so the seed can be rerun after an interruption. Nothing from another project's folder is uploaded: the state is this project's own stores and receipts.

## 3. GitHub Actions

Under Settings, "Secrets and variables", Actions, add these repository secrets:

| Secret | Value |
| --- | --- |
| `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` | the read-write token |
| `R2_BUCKET`, `R2_PUBLIC_BUCKET` | the names of the private and the public bucket |
| `CDSAPI_URL` | `https://cds.climate.copernicus.eu/api` |
| `CDSAPI_KEY` | the Climate Data Store key, as in `~/.cdsapirc` |
| `VERCEL_DEPLOY_HOOK_URL` | the hook of step 5; optional |

Under "Variables" on the same page, add `R2_PUBLIC_URL`, the public bucket's address, for example `https://<id>.r2.dev`. It is not a secret. Without it, the site check is skipped.

Then, under Actions, "monthly forecast", "Run workflow":

1. Run it with **plan** ticked. This pulls the state, reads the catalogue and lists the downloads, and publishes nothing. Check the list against section 8 of `docs/download_list.md`.
2. Run it again without **plan**, or wait for the 11th.

The other options of a manual run:
- **publish_incomplete:** publish now, without the systems that are late.
- **force:** rerun an issue already published with every system.

**Where to look after a run:**
- **The run page:** its summary shows a table of each issue, what was published and what needs attention. Attention means a centre offering another system version, a system not offered, an issue waiting, or a forecast published without a system. Each point is also a warning on the run.
- **Artifacts:** the run keeps its log (`scheduled_runs.json`) and the catalogue it used, and the site check keeps its screenshots, each for 90 days.
- **Email:** a failed run sends GitHub's failure email. GitHub disables scheduled workflows in a public repository after 60 days without a commit. If that happens, re-enable the workflow under Actions.

## 4. Render (the API)

1. New, Blueprint, pick this repository: `render.yaml` defines the service.
2. Enter the values marked `sync: false`:
   - `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY`, from the **read-only** token;
   - `R2_PUBLIC_BUCKET`, the public bucket's name;
   - `SEASONAL_API_CORS_ORIGINS`, the site's address.
3. `https://<service>.onrender.com/health` answers `{"status": "ok"}` once the catalogue is readable. If a variable is missing, it answers 503 and names the variable. The free plan sleeps when idle, so the first request after a pause is slow.

## 5. Vercel (the site)

1. Import the repository and set the root directory to `frontend`.
2. Set these environment variables:

   | Variable | Value |
   | --- | --- |
   | `SEASONAL_PUBLISHED_SOURCE` | the public bucket's address, read at build time |
   | `NEXT_PUBLIC_PUBLISHED_URL` | the same address, used by the map in the browser |
   | `NEXT_PUBLIC_API_URL` | the Render address |
   | `SITE_URL` | the site's own address |

3. Under Settings, Git, "Deploy Hooks", create a hook on `main`. Put its address in the GitHub secret `VERCEL_DEPLOY_HOOK_URL`: the scheduled run calls it after it publishes, and the static pages are rebuilt from the new catalogue.

## Issued forecasts

Scheduled forecasts are published as **demonstration** (decision of 2027-01-02). The **issued** status is built: an issued forecast on R2 is never replaced, and its files are cached as immutable. But `publish` refuses it while `published.issued_enabled` in `config/models.yaml` is `false`. Switching it on is a later decision.
