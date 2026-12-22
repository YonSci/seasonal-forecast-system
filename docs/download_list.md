# Download list: observed predictors (draft for approval)

Status: **draft, not approved. Nothing has been downloaded.** Date: 2026-12-22.

The statistical baseline of phase 3 predicts from observed SST and ERA5 (methodology, Predictors and Data). Neither is on the laptop. This list says what would be fetched, from where, and how large it is. Approve it, change it or reject it, line by line.

Everything goes into this project's own folder, `data/raw/` under `SEASONAL_DATA_DIR`, which git ignores. Each file is read once and converted to Zarr. The read-only folders of other projects are not touched.

## Period

**January 1992 to November 2026, every month.** The methodology's records start in 1993. The January 1993 forecast uses the predictors of December 1992, and the analogue years compare whether ENSO is strengthening or weakening, which needs the months before. A whole year of 1992 covers both. November 2026 is the latest month published.

## 1. Observed SST: one of two products (open decision)

| | A. ERSST v5 (recommended) | B. OISST v2.1 |
| --- | --- | --- |
| Grid | 2 degrees, monthly | 0.25 degrees, monthly means of daily analyses |
| Source | NOAA NCEI, one file per month: `https://www.ncei.noaa.gov/pub/data/cmb/ersst/v5/netcdf/ersst.v5.YYYYMM.nc` | NOAA PSL, one file for the whole record: `https://downloads.psl.noaa.gov/Datasets/noaa.oisst.v2.highres/sst.mon.mean.nc` |
| Size | 168,249 bytes for 2026-11 (checked); about 70 MB for the 419 months | 2,252,003,653 bytes, about 2.25 GB (checked) |
| Latest update | 2026-12-03 (checked) | 2026-12-15 (checked) |
| Monthly update | Download one new 168 KB file | Download the whole 2.25 GB file again, or build the month from daily files |
| For the predictors | The standard grid for Niño 3.4 and for the western Pacific gradient in the literature. Coarse for the Mediterranean and for small boxes | Resolves the Mediterranean and coastal boxes better |
| Network | NOAA, no account needed | NOAA, no account needed |

The 1 degree OISST v2 product was also checked. It was last updated on 2023-02-07, so it does not reach 2026 and is not offered.

**Recommended: A, ERSST v5.** It is small, it updates one file a month, and it is the usual basis for the ENSO and western Pacific indices that carry most of the expected skill. Its 2 degree grid is still enough for a Mediterranean box mean. Choosing it closes the open decision "ERSST or OISST" in the methodology.

## 2. ERA5, from the Climate Data Store

This needs the Climate Data Store login, which exists in `~/.cdsapirc` on this machine; the key itself was not read. It also needs the ERA5 licence accepted on the Climate Data Store site.

| # | Dataset | Variables | Levels | Purpose (methodology, Predictors) |
| --- | --- | --- | --- | --- |
| 2a | `reanalysis-era5-pressure-levels-monthly-means` | `u_component_of_wind` | 850 and 200 hPa | 850 hPa: zonal wind over the equatorial Indian Ocean (Walker circulation). 200 hPa: position of the subtropical westerly jet |
| 2b | `reanalysis-era5-single-levels-monthly-means` | `mean_sea_level_pressure` | surface | Red Sea trough, strength of the Arabian High |

Common settings for 2a and 2b:

- `product_type`: `monthly_averaged_reanalysis`
- Years 1992 to 2026, months January to December. Months not yet published are skipped by the server, so the last month is 2026-11.
- Area: 50 N, 20 W, 30 S, 110 E. This covers the equatorial Indian Ocean, the Red Sea, Arabia, the Mediterranean and North Africa with a margin. The exact index boxes are set in `config/predictors.yaml` in phase 3, inside this area.
- Grid: native 0.25 degrees, no interpolation by the server.
- Format: GRIB, read once with cfgrib and converted to Zarr (CLAUDE.md).
- Requests: one per dataset and year, 35 years x 2 datasets = 70 requests, so that a failure repeats one year only.
- Size: about 0.4 GB in all. This is an estimate, not checked: 321 x 521 points per field, 1,257 fields, about 2 bytes per value.
- The latest months of ERA5 are the preliminary ERA5T. The file records which; the pipeline replaces them later.

**Choice inside 2a:** the methodology says "upper-level wind for the jet" without a level. 200 hPa is proposed because the subtropical jet core sits near it. 250 hPa is the common alternative. Both could be fetched for about 0.1 GB more.

**Not in this list.** These are not named in the methodology and would need your decision:

- the meridional wind;
- geopotential height;
- humidity or moisture transport for the Red Sea trough.

## Not covered here

The C3S downloads are a separate list, for phase 7:

- the ECMWF March and April starts;
- the ECMWF SST with ensemble members;
- other systems for the skill screening.

## What approval means

Once approved, phase 3 starts with:

1. writing the download scripts;
2. fetching exactly the files above;
3. checking each file, by size, period and variables;
4. converting each to Zarr;
5. reporting all of it in the phase 3 report.
