# Download list for phase 3

Status: **awaiting approval. Nothing has been downloaded.** Date: 2026-12-22.

This replaces the list approved earlier today for 1992 to 2026. The statistical model is now trained on 1981 to 2026, so the observed records start earlier, and CHIRPS v3.0 for 1981 to 1992 has to be fetched too.

Every file goes into this project's own folder, `<SEASONAL_DATA_DIR>/raw/`, which git ignores. Each is read once and converted to Zarr. The read-only folders of other projects are not touched. The CHIRPS ingest reads the 1993 onwards files where they already are, and the new 1981 to 1992 files from `raw/`.

## Summary

| # | Dataset | Variables | Period | Files or requests | Size |
| --- | --- | --- | --- | --- | --- |
| 1 | CHIRPS v3.0 monthly, Africa, 0.05 degree GeoTIFF, final | Rainfall | 1981-01 to 1992-12 | 144 files | about 720 MB (three files checked: 4,961,858 to 5,359,126 bytes) |
| 2 | NOAA ERSST v5, monthly, 2 degree NetCDF | SST | 1980-12 to 2026-11 | 552 files | about 85 MB (1980-12: 134,832 bytes and 2026-11: 168,249 bytes, both checked) |
| 3a | ERA5 `reanalysis-era5-pressure-levels-monthly-means` | `u_component_of_wind` at 850 and 200 hPa | 1980-12 to 2026-11 | 47 requests | about 370 MB (estimate) |
| 3b | ERA5 `reanalysis-era5-single-levels-monthly-means` | `mean_sea_level_pressure` | 1980-12 to 2026-11 | 47 requests | about 185 MB (estimate) |
| 4 | geoBoundaries gbOpen, Ethiopia ADM0, GeoJSON | National border | Boundary year 2016, build of 2026-11-02 | 1 file | 125,115 bytes (checked) |
| 5 | geoBoundaries gbOpen, Ethiopia ADM2, GeoJSON | Zones (74 units) | Boundary year 2016, build of 2026-11-02 | 1 file | 1,188,724 bytes (checked); added 2026-12-24 for phase 4 |

The total is about 1.4 GB. "Checked" means the size was read from the server's response headers without downloading.

## 1. CHIRPS v3.0, 1981 to 1992

- **Source:** `https://data.chc.ucsb.edu/products/CHIRPS/v3.0/monthly/africa/tifs/chirps-v3.0.YYYY.MM.tif`, the same product and naming as the 1993 onwards files on the laptop.
- **Version:** the server's 1981 to 1992 files are dated 2024-11-28, the same processing date as the laptop's 1993-01 file. That file was compared with the server: same size, 4,853,850 bytes, and same date.
- **Purpose:** the 1981 to 1992 seasons of the statistical model.

## 2. ERSST v5, December 1980 to November 2026

- **Source:** NOAA NCEI, `https://www.ncei.noaa.gov/pub/data/cmb/ersst/v5/netcdf/ersst.v5.YYYYMM.nc`, one file per month, no account.
- **Why it starts in December 1980:** the January issue for the 1981 season uses December predictors.
- **Purpose:** Niño 3.4, the western Pacific gradient, the western and central Indian Ocean, the Indian Ocean Dipole and the Mediterranean, as defined under "Index definitions" in the methodology.

## 3. ERA5, December 1980 to November 2026

- **Source:** the Climate Data Store, with the existing login in `~/.cdsapirc`. The ERA5 licence must be accepted on the Climate Data Store site.
- **Settings:**
  - `product_type`: `monthly_averaged_reanalysis`;
  - area: 50 N, 20 W, 30 S, 110 E, which holds every ERA5 index box (equatorial Indian Ocean, the jet band over 20 to 60 E, Red Sea, north Arabian Sea) with a margin;
  - native 0.25 degree grid;
  - GRIB, read once with cfgrib and converted to Zarr.
- **Requests:** one per dataset and year. For 1980 only December is requested; for 1981 to 2026, every month (2026 to November). That makes 47 per dataset, 94 in all, so that a failure repeats one year only.
- **Size estimate, not checked:** 321 x 521 points per field, at about 2 bytes per value. That gives 1,104 wind fields and 552 pressure fields.
- **ERA5T:** the latest months are the preliminary ERA5T. The pipeline replaces them later.

## 4. geoBoundaries, Ethiopia ADM0

- **Source:** the geoBoundaries API entry `https://www.geoboundaries.org/api/current/gbOpen/ETH/ADM0/`. It points to `geoBoundaries-ETH-ADM0.geojson`, the full geometry, not the simplified one.
- **Origin:** Open Africa and Code for Ethiopia data, boundary year 2016.
- **Licence:** Open Data Commons Open Database License 1.0. Credit is required, and a derived database that is published keeps the same licence. That applies to the 1 degree test mask committed in `tests/data/`.
- **Purpose:** the country mask. A 0.25 degree cell is inside when at least half its area lies inside the border.

## 5. geoBoundaries, Ethiopia ADM2 (added 2026-12-24)

- **Source:** the geoBoundaries API entry `https://www.geoboundaries.org/api/current/gbOpen/ETH/ADM2/`, pointing to `geoBoundaries-ETH-ADM2.geojson`, the full geometry.
- **Origin:** Open Africa and Code for Ethiopia, boundary year 2016, the same source and year as the ADM0 border; 74 zones.
- **Licence:** Open Data Commons Open Database License 1.0, as for ADM0.
- **Purpose:** the two rainfall regimes for reporting skill (decision of 2026-12-24): a cell belongs to a regime when at least half its area lies in the regime's zones.

## 6. C3S seasonal rainfall, every current system (approved 2026-12-30, phase 7)

- **Source:** Climate Data Store dataset `seasonal-monthly-single-levels`, product `monthly_mean`, variable `total_precipitation`, GRIB.
- **Systems:** the system that issued the 2026 forecast for each start month, from the catalogue of 2026-12-30; listed in `config/models.yaml` under `c3s.systems`. ECMWF 51, Météo-France 9, UK Met Office (604 for January and February, 605 for March, 610 for April and May), DWD 22, CMCC 4, NCEP 2, JMA (3 for January, 4 for February to May), ECCC 4 and ECCC 5, BoM 2.
- **Start months:** January to May. **Leads:** the season months still to come: February to May from a January start, and from a later start the start month and the rest.
- **Years:** the hindcast years 1993 to 2016 and the real-time years from 2017, as the catalogue offers them. The UK Met Office January hindcast starts in 1994. Several systems have no real-time years before their own introduction.
- **Members:** all.
- **Area:** the domain with a 2 degree margin, 1 to 17 N and 31 to 50 E, on the systems' 1 degree grid.
- **Requests:** 16 (merged on 2026-12-31, at the user's request; first planned as 100). The Climate Data Store queued the first request of the 100 for about 22 hours, whatever its size, so one request now holds a system version's hindcast and real-time years and every start month that version is used for. Start months whose catalogue offers different years keep their own request, so that every requested (year, start month) exists. A merged request asks for the leads any of its start months needs, lead 1 to 5 at most; the reader keeps each start month's own leads. The data used are unchanged; the extra leads add some download. **Size estimate, not checked:** about 450 MB.
- **Checks:** every requested (year, start month, lead) is present in the file, with the same number of members at every lead of a start; a file that fails is kept aside as `.rejected` and not used. Each receipt records the request, the member counts and the SHA-256. The catalogue used is saved as `data/raw/c3s/catalogue_<date>.json`.

## 7. ECMWF forecast SST (approved 2026-12-30, phase 7)

- **Source:** the same dataset, variable `sea_surface_temperature`, ECMWF system 51 only (`c3s.sst_systems`). The other systems' SST is not used by any stage.
- **Start months, leads, years, members:** as section 6, but with each start month's own leads only.
- **Area:** 30 S to 45 N, 0 to 80 W across the date line: every SST predictor box and the CCA field.
- **Requests:** 5, one per start month with the hindcast and real-time years together (merged on 2026-12-31; first planned as 10). One request for all start months would be a file of about 3 GB, more than this machine can read safely. **Size estimate, not checked:** about 1.5 GB.

## 8. The monthly downloads of the scheduled run (decision of 2027-01-02, phase 8)

Approved "written up first": nothing in this section is downloaded until this section has been read. The scheduled run (`python -m seasonal.pipeline.scheduled`, run by `.github/workflows/monthly_forecast.yml` on the 11th of each month, with retries on the 13th and 15th for a system that is late) makes these requests for each issue, and nothing else. It starts from an empty runner, so a file is fetched again only when the run itself needs it. A year a store already holds is never requested again, so a retry requests only the systems still missing, and an issue already complete requests nothing.

**C3S real-time rainfall**
- **Source, variable, product, format, area and members:** as section 6.
- **Requests:** one per configured system that has the issue's start month, for the season year only and that start month only. With `config/models.yaml` as it stands, that is 10 requests per issue: ECMWF 51, Météo-France 9, UK Met Office 604/605/610 by start month, DWD 22, CMCC 4, NCEP 2, JMA 3 or 4, ECCC 4, ECCC 5 and BoM 2.
- **Leads:** the season months still to come, with no merged extra leads: 2 to 5 from January, 1 to 4 from February, 1 to 3 from March, 1 to 2 from April, 1 from May.
- **Catalogue check:** the run first fetches the public catalogue (a GET, no request to the queue) and keeps it with the run log. A system whose catalogue entry does not yet offer the season year and start month is not requested, and the log says so. A newer system version at a centre is reported and not used: changing a version needs its hindcast, so it is a decision.
- **Size:** estimated from the 2026 files' bytes per field and the 2026 member counts; not checked.

| Start | Requests | Estimate |
| --- | --- | --- |
| January | 10 | 2.3 MB |
| February | 10 | 2.0 MB |
| March | 10 | 1.6 MB |
| April | 10 | 1.1 MB |
| May | 10 | 0.6 MB |

**CHIRPS v3.0 final monthly**
- **Source:** the Africa monthly GeoTIFFs of section 1, `chirps-v3.0.YYYY.MM.tif`, about 5 MB each.
- **Months:** from the month after the last month in the store to the month before the issue. They are fetched in order, and the run stops at the first month not yet published (HTTP 404), so the store never has a gap. The first run, for January 2027, tries December 2026.

**CHIRPS v3.0 preliminary monthly**
- **Source:** the global preliminary GeoTIFFs already used in phase 6, about 22 MB each.
- **Months:** only the season's months already past at the issue that have no final file yet: at most February from the March issue, February and March from the April issue, and February to April from the May issue. The preliminary store is rebuilt from the files of that run.

**Per issue, at most:** 10 C3S requests of about 2 MB in all, a few final CHIRPS files of about 5 MB each and at most three preliminary files of about 22 MB each.

## 9. Predictor values for the scheduled run and ERSST for 1980 (approved 2027-01-02, phase 9)

**Why:** the analogue years (methodology, Analogue years) need the predictor values of the issue's predictor month, and the scheduled run holds no predictor data of its own. The ENSO direction of 1981 needs Nino 3.4 for September to November 1980, before the ERSST download of section 2.

**Monthly, for each issue** (`python -m seasonal.pipeline.scheduled`, step 2b):
- **Months:** those the index table (`predictors/indices_monthly.parquet`, kept in the private state bucket) lacks, from its last month to the issue's predictor month (the month before the issue). Normally one month.
- **ERSST v5:** the file of each such month, as section 2, from NOAA NCEI, no account: about 170 kB each. ERSST for a month is published in the first days of the next month, before the 11th. The ERSST store (about 19 MB) is kept in the state bucket and extended by these files.
- **ERA5 monthly means:** `u_component_of_wind` at 200 and 850 hPa and `mean_sea_level_pressure`, over the area of section 3, for those months only: two Climate Data Store requests of about 1 to 2 MB, named `era5_pl_YYYYMM.grib` and `era5_sl_YYYYMM.grib` (with `-YYYYMM` for more than one month). The first ERA5T monthly means of a month appear about five days after it ends. ERA5T may later be revised by a little; the table keeps the values as first downloaded.
- The table gains a row per month, computed with the definitions of `config/predictors.yaml`. Its earlier rows are never changed: they are the values the hindcasts used.
- **A month not yet published** (an HTTP 404 from NOAA, or ERA5 not yet offering it): the table is not extended, and the forecast is published without analogue years, as before.

**Once:** ERSST v5 for 1980-09, 1980-10 and 1980-11: three files of about 170 kB each, fetched on the laptop with `python -m seasonal.data.download ersst --first 1980-09 --last 1980-11`; the ERSST store and the index table are then rebuilt, and the analogue checks of the January to March issues rerun.

## 10. Final CHIRPS for the scorecard run after the season (approved 2027-01-02, phase 9)

**Why:** with the downloads of section 8 alone, the final CHIRPS of a season's last months arrives only at the next season's first issue: a Belg season would be scored about seven months after it ends (methodology, Public scorecard).

**What:** one run a year per season, on the 16th of the second month after the season's last month (16 July for Belg), by `.github/workflows/monthly_forecast.yml` with `python -m seasonal.pipeline.scheduled --scorecard`:
- **CHIRPS v3.0 final monthly:** the Africa monthly GeoTIFFs of section 1, about 5 MB each, from the month after the store's last month to the month before the run, stopping at the first month not yet published. For Belg that is normally April, May and June: three files, about 15 MB.
- Nothing else: no C3S, ERSST or ERA5 request, and no forecast.

## Not in this list

- C3S SST from systems other than ECMWF.
- Any variable not named in the methodology.
