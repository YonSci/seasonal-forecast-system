# Deployment

How the system runs without the laptop (phase 8, decisions of 2027-01-02). Every step here uses the project owner's accounts and is done by hand, once. No key is ever written into the repository.

## What runs where

| Part | Where | Reads | Writes |
| --- | --- | --- | --- |
| Monthly forecast | GitHub Actions, `.github/workflows/monthly_forecast.yml`, on the 11th at 06:00 UTC | R2 `state/` and `published/`, the Climate Data Store, CHIRPS | R2 `state/` and `published/` |
| API | Render, `render.yaml` | R2 `published/` (read-only key) | nothing |
| Site | Vercel, `frontend/` | R2 `published/` at build time, and the map files in the browser | nothing |

One bucket (`R2_BUCKET`) holds two trees:

- `state/` holds what the next run needs, under the same paths as under `SEASONAL_DATA_DIR`: the CHIRPS and preliminary stores, the C3S rainfall stores, the masks, the boundary files and the download receipts.
- `published/` holds the same tree as `data/outputs/published`: the catalogue, the outline and one folder per issue and target.

Cache lifetimes set on upload:

| Files | Cache-Control |
| --- | --- |
| A demonstration forecast | one day |
| An issued forecast | a year, immutable |
| `catalog.json` and the outline | five minutes |

## 1. Cloudflare R2

1. Create a bucket, for example `seasonal-forecast`.
2. Create two API tokens under R2, "Manage API tokens", each limited to that bucket:
   - **Object Read & Write**, for GitHub Actions and the seed;
   - **Object Read only**, for Render.
   Each gives an access key id and a secret. The account id is shown on the R2 overview page.
3. Give `published/` a public address: a custom domain on the bucket, or the `r2.dev` address for testing. The site needs it. See the open question in `docs/progress/phase-8.md`: public access opens the whole bucket, `state/` included.
4. Set the bucket's CORS policy so the map can read the files with range requests:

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

Put the read-write key in the local `.env` (`R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`). Then:

```
python -m seasonal.pipeline.remote seed --domain ethiopia --season belg --plan
python -m seasonal.pipeline.remote seed --domain ethiopia --season belg
```

The first command lists what would be uploaded, about 1.3 GB, almost all of it the C3S rainfall stores. The second uploads it. A path R2 already holds is never overwritten, so the seed can be rerun after an interruption. Nothing from another project's folder is uploaded: the state is this project's own stores and receipts.

## 3. GitHub Actions

Under Settings, "Secrets and variables", Actions, add these repository secrets:

| Secret | Value |
| --- | --- |
| `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET` | the read-write token |
| `CDSAPI_URL` | `https://cds.climate.copernicus.eu/api` |
| `CDSAPI_KEY` | the Climate Data Store key, as in `~/.cdsapirc` |
| `VERCEL_DEPLOY_HOOK_URL` | the hook of step 5; optional |

Then, under Actions, "monthly forecast", "Run workflow":

1. Run it with **plan** ticked. This pulls the state, reads the catalogue and lists the downloads, and publishes nothing. Check the list against section 8 of `docs/download_list.md`.
2. Run it again without **plan**, or wait for the 11th.

Each run keeps its log (`scheduled_runs.json`) and the catalogue it used as an artifact for 90 days. GitHub disables scheduled workflows in a public repository after 60 days without a commit. If that happens, re-enable the workflow under Actions.

## 4. Render (the API)

1. New, Blueprint, pick this repository: `render.yaml` defines the service.
2. Enter the values marked `sync: false`:
   - `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` and `R2_BUCKET`, from the **read-only** token;
   - `SEASONAL_API_CORS_ORIGINS`, the site's address.
3. `https://<service>.onrender.com/health` answers `{"status": "ok"}` once the catalogue is readable. If a variable is missing, it answers 503 and names the variable. The free plan sleeps when idle, so the first request after a pause is slow.

## 5. Vercel (the site)

1. Import the repository and set the root directory to `frontend`.
2. Set these environment variables:

   | Variable | Value |
   | --- | --- |
   | `SEASONAL_PUBLISHED_SOURCE` | `https://<public R2 address>/published`, read at build time |
   | `NEXT_PUBLIC_PUBLISHED_URL` | the same address, used by the map in the browser |
   | `NEXT_PUBLIC_API_URL` | the Render address |
   | `SITE_URL` | the site's own address |

3. Under Settings, Git, "Deploy Hooks", create a hook on `main`. Put its address in the GitHub secret `VERCEL_DEPLOY_HOOK_URL`: the scheduled run calls it after it publishes, and the static pages are rebuilt from the new catalogue.

## Issued forecasts

Scheduled forecasts are published as **demonstration** (decision of 2027-01-02). The **issued** status is built: an issued forecast on R2 is never replaced, and its files are cached as immutable. But `publish` refuses it while `published.issued_enabled` in `config/models.yaml` is `false`. Switching it on is a later decision.
