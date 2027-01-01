# Phase 7: C3S screening, bias correction, calibration and the hybrid

Status: **built, for review.** Every case ran: 10 C3S systems × 3 methods × 13 target and start-month cases, then the multi-system mean and both hybrids for each case. The last run was 170 steps, all with exit code 0 (2026-12-31 22:29 UTC to 2027-01-01 01:11 UTC).

Committed so far:
- `3233974`: the start of phase 7;
- `6a7fdbb`: the multi-system mean, the hybrid and the screening rule (CI 185 passed);
- `a616120`: the merged download (CI run 53004083123, 189 passed).

- `5b61437`: the lagged-ensemble fix and the first version of this report (CI run 53160597575, success).

**Not yet committed:** the forecast SST model (`src/seasonal/predictors/forecast_sst.py`, the `eof_forecast_sst` model of `run_skill`, the `forecast_sst` pool entry and its check), its 5 tests, the decisions of 2027-01-01 in `docs/methodology.md`, and this update of the report and its figures.

Decisions of 2026-12-30 used here, recorded in `docs/methodology.md` under Stage 2, Stage 3 and Bias correction and probability calibration:
- **Systems:** the current system of each centre for each start month, ten in all. Rainfall comes from every system, SST from ECMWF only.
- **Screening:** a system is kept for a target and start month when its calibrated (ensemble regression) country RPSS over 1993 to 2016 is above 0. The choice is made for each held-out year from the other years only.
- **Pooling:** a 5 by 5 window of analysis cells.
- **ELR:** fitted everywhere beside the regression. Which cells use it is decided after the comparison.
- **Hybrid:** per cell, weights proportional to each part's positive RPSS over the 5 by 5 window, equal within 0.05. It is built with both the EOF baseline and CCA.

Decision of 2026-12-31 (the user's): the C3S download is packed into 21 merged requests instead of 110 (`docs/download_list.md`, sections 6 and 7).

Decisions of 2027-01-01, after the first version of this report, recorded in `docs/methodology.md` (Stage 2, Stage 3, Bias correction step 4, Open decisions):
- **Forecast SST model:** its own EOF model, with the six SST indices of the observed pool (same boxes) computed from the ECMWF forecast SST. Each index is the mean over the target's months still to come of the ensemble mean of all members, with its trend removed inside the loop. It is trained and scored on 1993 to 2016.
- **ELR:** replaces the regression nowhere. Its hindcasts stay recorded.
- **Published forecast:** the CCA hybrid, for every target and start month.

A correction to the question I put for the last decision: it said the CCA hybrid was behind the multi-system mean only for season 5 and AM 5, by at most 0.02. In fact it is behind in 8 of 13 cases: season 3 to 5, FM 1 to 3, AM 4 and AM 5. The largest gap is 0.023 (FM 1 and FM 2). The numbers are in the comparison table below.

## 1. What was built

| File | What it does |
| --- | --- |
| `src/seasonal/data/download.py` | Plans and runs the C3S download from the saved CDS catalogue. Rainfall is one request per system version: hindcast and real-time years, and every start month that has the same years. SST is one request per start month. After each download, every requested (year, start month, lead) is counted with ecCodes. Member counts per year go into `receipts.json`, and a file that fails the count is kept aside. |
| `src/seasonal/data/c3s.py` | Reads each GRIB file once with cfgrib and writes one Zarr store per system, variable and start month. Stores are (year, member, lead, lat, lon), rainfall in mm per month on the 0.25° grid, lazily chunked by year. Files are found through their receipts, and each receipt's size and SHA-256 are checked. **Uncommitted fix:** lagged ensembles are read by their nominal start (`indexingDate`). A new `check_members` stops the ingest when the stored members per year differ from what the download counted. |
| `src/seasonal/models/calibration.py` | **Ensemble regression:** square-root CHIRPS on the ensemble mean of the square-root members. Each cell has its own means; the slope and the residual width are pooled over the 5 by 5 window. **Extended logistic regression (ELR):** P(z ≤ q) = logistic(a + b·x + c·q), pooled over the same window, fitted on seven thresholds. Both are solved for all cells at once in NumPy (vectorised IRLS for ELR, in chunks of 200 cells). |
| `src/seasonal/validation/run_c3s.py` | Leave-one-year-out hindcast of one system, target and start month, with the method `raw`, `regression` or `elr`. It writes the same `skill.json` and skill maps as `run_skill`. The system version, the hindcast years, the members per year and the source receipts are recorded next to the fitted results (CLAUDE.md rule 10). |
| `src/seasonal/predictors/forecast_sst.py` (new, 2027-01-01) | `months_mean`: the mean of a C3S SST store over the target's months still to come, of the ensemble mean of the members present (members padded as empty are left out), on signed longitudes. `forecast_indices`: the SST predictors of the pool from that field, with the same boxes, weights and sea-cell rule as the observed indices. |
| `src/seasonal/validation/run_skill.py` (2027-01-01) | New model `eof_forecast_sst`: the EOF baseline with the pool's `forecast_sst` set. Its record is the ECMWF hindcast years in 1993 to 2016. The system version, years, months and members per year go into `skill.json` under `forecast_sst`. |
| `config/predictors.yaml`, `src/seasonal/config.py` (2027-01-01) | `pools.<season>.<country>.forecast_sst`: the system and the predictors. The config check refuses a set that names anything but SST predictors. |
| `src/seasonal/models/combine.py` | The screening for each held-out year from the other years' country RPSS. The equal-weight multi-system mean. The hybrid weights from the other years' 5 by 5 window RPSS (`rpss_added` where part of the target is already measured). |
| `src/seasonal/validation/run_combined.py` | Builds and scores `c3s_multi_regression`, `hybrid_eof_baseline` and `hybrid_cca` from the stored hindcasts. The statistical part's probabilities are recomputed against the tercile boundaries of the C3S folds, so both parts forecast the same categories. |
| `src/seasonal/config.py`, `config/models.yaml` | `c3s.systems` (ten systems with the catalogue date), `pool_half_width: 2`, `multi_system` and `hybrid` settings. |
| `tests/test_c3s.py`, `tests/test_calibration.py`, `tests/test_combine.py`, `tests/test_issues.py` | 12 C3S tests (2 new for the lagged fix), plus calibration and combine tests. These include held-out-year leak tests for the regression, ELR, the screening and the hybrid weights. |
| `tests/test_forecast_sst.py` (new, 2027-01-01) | 5 tests: the months and members of the mean, refused months and years, the boxes and sea cells, the config check, and that the held-out year's rainfall and forecast SST never reach the fit. |
| `notebooks/phase7_skill.py` | Writes the two heatmaps and the markdown tables below. Run: `python notebooks/phase7_skill.py --domain ethiopia --season belg`. |
| `docs/download_list.md` | Sections 6 and 7 describe the merged requests. |

## 2. Test results

```
$ PYTHONIOENCODING=utf-8 PYTHONWARNINGS=ignore .venv/Scripts/pytest -q -p no:cacheprovider
........................................................................ [ 37%]
........................................................................ [ 75%]
...............................................                          [100%]
191 passed in 72.97s (0:01:12)

$ .venv/Scripts/ruff check .
All checks passed!

$ .venv/Scripts/ruff format --check .
74 files already formatted
```

After the forecast SST model was added (2027-01-01), the same three commands gave:

```
196 passed in 128.32s (0:02:08)
All checks passed!
78 files already formatted
```

The first run, with 191 tests, was with the lagged-ensemble fix in place. The machine was loaded by other projects at the time, and CI on Linux took about 37 s for the 189 tests at `a616120`.

The computation itself is `bash data/outputs/logs/phase7_run.sh > data/outputs/logs/phase7_run.log`:

```
commit a616120 dirty=1 2026-12-31T22:29:09Z
=== ingest            ... c3s: {'written': 55, 'no files': 0}
... 130 run_c3s steps, 13 multi, 26 hybrid ...
=== done 2027-01-01T01:11:42Z
ok: 170   non-zero exits: 0   lines with Traceback or Error: 0
```

## 3. Evidence

All scores below are country RPSS over 1993 to 2016, leave-one-year-out.

Where part of the target is already measured (season starts 3 to 5, FM start 3, AM start 5), the score is `rpss_added`. It is the RPSS against the measured months plus the usual rainfall of the months remaining, so each model is judged on what its forecast adds.

The `raw` ensemble is scored on the months it forecasts only. This is why its season start 4 and 5 scores equal its AM start 4 and 5 scores.

Full tables, including the raw and ELR tables: `docs/progress/figures/phase-7/tables.md`.

### Screening: calibrated systems

![screening](figures/phase-7/screening_rpss.png)

`docs/progress/figures/phase-7/screening_rpss.png`, ensemble regression:

| | season 1 | season 2 | season 3 | season 4 | season 5 | FM 1 | FM 2 | FM 3 | AM 1 | AM 2 | AM 3 | AM 4 | AM 5 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ecmwf | 0.020 | 0.008 | 0.039 | 0.065 | 0.180 | 0.044 | 0.029 | 0.168 | -0.014 | -0.015 | 0.005 | 0.072 | 0.178 |
| meteo_france | 0.073 | 0.032 | 0.035 | 0.064 | 0.140 | -0.004 | 0.025 | 0.051 | 0.014 | -0.003 | 0.011 | 0.059 | 0.116 |
| ukmo | 0.037 | 0.082 | 0.078 | 0.094 | 0.197 | -0.006 | 0.019 | 0.072 | -0.002 | 0.031 | 0.053 | 0.074 | 0.175 |
| dwd | 0.056 | 0.035 | 0.021 | 0.054 | 0.038 | -0.011 | -0.043 | 0.082 | 0.000 | 0.054 | -0.004 | 0.044 | 0.037 |
| cmcc | 0.047 | 0.058 | 0.055 | 0.022 | 0.100 | 0.047 | 0.004 | 0.114 | -0.004 | 0.022 | 0.031 | 0.025 | 0.086 |
| ncep | 0.005 | 0.021 | 0.019 | 0.031 | 0.091 | -0.023 | 0.059 | 0.004 | -0.001 | -0.014 | -0.016 | 0.028 | 0.071 |
| jma | 0.055 | 0.034 | 0.109 | 0.055 | 0.084 | 0.051 | 0.012 | 0.037 | 0.019 | 0.014 | 0.080 | 0.061 | 0.067 |
| eccc_4 | 0.090 | 0.064 | 0.063 | 0.052 | 0.036 | 0.045 | -0.009 | 0.046 | 0.041 | 0.028 | 0.038 | 0.049 | 0.027 |
| eccc_5 | 0.008 | 0.023 | 0.085 | 0.052 | 0.165 | -0.014 | 0.003 | 0.125 | -0.033 | -0.021 | 0.020 | 0.054 | 0.157 |
| bom | 0.017 | 0.040 | 0.068 | 0.068 | 0.112 | 0.076 | 0.018 | 0.096 | 0.005 | 0.015 | 0.030 | 0.067 | 0.099 |

Systems kept on the full 24 years: every case keeps all 10 except FM 1 (5), FM 2 (8), AM 1 (5), AM 2 (6) and AM 3 (8).

Kept for each held-out year from the other years, as the multi-system mean uses them (mean, min–max):

| Case | Kept |
| --- | --- |
| season 1 | 9.6 (8–10) |
| season 2 | 9.9 (9–10) |
| seasons 3–5 | 10 |
| FM 1 | 5.6 (5–10) |
| FM 2 | 7.3 (5–9) |
| FM 3 | 9.6 (9–10) |
| AM 1 | 4.9 (3–8) |
| AM 2 | 6.2 (6–7) |
| AM 3 | 8.0 (7–9) |
| AM 4–5 | 10 |

Where the skill is, all systems agree:
- it is highest at the May start (May alone forecast) and for FM at the March start (March alone forecast);
- it is lowest for April to May forecast from January to March, where half the systems have none.

### Calibration against the raw ensemble, and ELR against regression

- **Regression against raw:** regression beats the raw ensemble in 102 of 130 system and case pairs.
  - The largest gains are where the raw ensemble is worst, for example DWD season 5: −0.197 raw, 0.038 regression.
  - The raw and regression tables are in `tables.md`.
- **ELR against regression:** ELR beats regression on the country score in 24 of 130 pairs.
  - The median difference is −0.005 (range −0.016 to +0.009).
  - By region, ELR is ahead in 43 of 130 pairs in the south and southeast and in 25 of 130 in the northeast.
  - Per cell, ELR beats regression in a median 32% of cells (range 24% to 52% across the 130 pairs).
  - On these numbers, ELR is nowhere clearly better over a whole area. Where it should replace regression is still open (see section 5).

**LOO artefact in the anomaly correlation of calibrated forecasts.** For ECMWF season start 1 the median ACC over cells is:

| | Median ACC |
| --- | --- |
| Raw | 0.262 |
| Regression | −0.015 |

Why:
- The calibrated centre is ȳ₋ᵢ + b(xᵢ − x̄₋ᵢ). The leave-one-out mean ȳ₋ᵢ alone correlates −1 with the observations.
- The slope b also changes from fold to fold (median 1.15, quartiles 0.62 to 1.47).
- The slope term alone has median ACC 0.125.
- The RPSS is hardly affected: 0.022 raw, 0.020 regression.
- So the calibrated ACC in the table below is biased low when the signal is weak. The RPSS is the score that decides screening and weights.

### ECMWF forecast SST model

Forecast indices against the observed ERSST means of the same months, 1993 to 2016, correlation r:

| Start | Months | Niño 3.4 | W Pacific gradient | W Indian Ocean | IOD | C Indian Ocean | Mediterranean |
| --- | --- | --- | --- | --- | --- | --- | --- |
| January | Feb–May | 0.95 | 0.91 | 0.93 | 0.07 | 0.91 | 0.82 |
| March | Mar–May | 0.95 | 0.95 | 0.92 | 0.55 | 0.94 | 0.69 |
| May | May | 0.97 | 0.95 | 0.85 | 0.58 | 0.90 | 0.76 |

The forecast follows the observed SST closely, except the Indian Ocean Dipole from January (r = 0.07).

Mean biases are small:

| Start | Range of the mean bias |
| --- | --- |
| January | −0.69 to +0.39 °C |
| May | −0.22 to +0.27 °C |

Country RPSS of the forecast SST model, with its two rainfall regimes (the country row is also in the comparison table below):

| | season 1 | season 2 | season 3 | season 4 | season 5 | FM 1 | FM 2 | FM 3 | AM 1 | AM 2 | AM 3 | AM 4 | AM 5 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Country | 0.034 | 0.044 | -0.005 | 0.017 | -0.029 | -0.108 | -0.038 | -0.004 | -0.020 | 0.018 | 0.014 | 0.011 | -0.030 |
| South and southeast | 0.093 | 0.154 | 0.078 | 0.154 | 0.067 | -0.150 | -0.107 | -0.097 | 0.036 | 0.141 | 0.112 | 0.154 | 0.055 |
| Northeast | 0.027 | -0.015 | -0.036 | -0.152 | -0.182 | -0.150 | -0.088 | -0.098 | -0.129 | -0.082 | -0.040 | -0.140 | -0.115 |
| Cells below 0 | 43% | 44% | 55% | 57% | 60% | 90% | 60% | 47% | 60% | 54% | 49% | 54% | 61% |

How it compares with the other models over the 13 cases:

| Other model | Cases where the forecast SST model is ahead |
| --- | --- |
| EOF baseline | 8 |
| CCA | 2 |
| C3S multi-system mean | 0 |
| CCA hybrid | 0 |

Where the skill is:
- It has skill in the south and southeast for the whole season and for April to May, where the western Pacific gradient is the main predictor.
- It has none for February to March, and none in the northeast except the whole season from January.

In the whole season from January, the lasso picks the western Pacific gradient for the first pattern in 23 of 24 folds, and keeps 4 components in all 24.

The run is `data/outputs/logs/phase7_fsst.log`: 13 runs, all exit code 0. 12 cases took 85 to 262 s each, with 4 workers; season 1 was read from the cache of the first trial run (4 s). AM 2 took 8,803 s. I did not find the cause: its result looks ordinary, and the machine was shared with other projects at the time.

### Comparison: statistical, dynamical and hybrid

![comparison](figures/phase-7/comparison_rpss.png)

`docs/progress/figures/phase-7/comparison_rpss.png`:

| | season 1 | season 2 | season 3 | season 4 | season 5 | FM 1 | FM 2 | FM 3 | AM 1 | AM 2 | AM 3 | AM 4 | AM 5 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| EOF baseline | 0.023 | 0.030 | -0.038 | -0.028 | 0.017 | -0.025 | 0.012 | -0.076 | -0.013 | -0.028 | -0.001 | -0.029 | 0.010 |
| CCA | 0.046 | 0.058 | 0.038 | 0.021 | 0.023 | -0.027 | -0.030 | -0.091 | 0.027 | 0.013 | 0.045 | 0.017 | 0.017 |
| EOF, forecast SST | 0.034 | 0.044 | -0.005 | 0.017 | -0.029 | -0.108 | -0.038 | -0.004 | -0.020 | 0.018 | 0.014 | 0.011 | -0.030 |
| C3S multi-system | 0.078 | 0.070 | 0.095 | 0.096 | 0.176 | 0.072 | 0.039 | 0.121 | 0.034 | 0.055 | 0.065 | 0.095 | 0.162 |
| Hybrid, EOF | 0.070 | 0.065 | 0.091 | 0.089 | 0.157 | 0.039 | 0.030 | 0.108 | 0.027 | 0.046 | 0.056 | 0.081 | 0.143 |
| Hybrid, CCA | 0.081 | 0.086 | 0.081 | 0.077 | 0.157 | 0.049 | 0.016 | 0.109 | 0.055 | 0.060 | 0.072 | 0.075 | 0.147 |

The EOF and CCA rows are the 1993 to 2016 subset of their 1981 to 2026 hindcasts, with their own tercile boundaries. Inside the hybrids, their probabilities are recomputed against the boundaries of the C3S folds.

Counts over the 13 cases:

| Model | Beats EOF baseline | Beats CCA | Beats multi-system | At or above the best single calibrated system |
| --- | --- | --- | --- | --- |
| C3S multi-system | 13 | 13 | – | 3 |
| Hybrid, EOF | 13 | 13 | 0 | 1 |
| Hybrid, CCA | 13 | 13 | 5 (season 1, season 2, AM 1, AM 2, AM 3) | 4 |

The CCA hybrid beats the EOF hybrid in 8 of 13 cases.

Mean statistical weight over cells and years:

| Hybrid | Range over cases | Lowest | Highest |
| --- | --- | --- | --- |
| EOF | 0.06–0.45 | FM 3 | FM 2 |
| CCA | 0.09–0.52 | FM 3 | AM 1 |

Share of cells with RPSS below 0 (`rpss_added` where part is measured). These cells would be grey, "No reliable forecast":

| | season 1 | season 2 | season 3 | season 4 | season 5 | FM 1 | FM 2 | FM 3 | AM 1 | AM 2 | AM 3 | AM 4 | AM 5 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| EOF baseline | 51% | 31% | 76% | 64% | 37% | 49% | 42% | 82% | 62% | 68% | 48% | 65% | 41% |
| CCA | 29% | 26% | 26% | 35% | 39% | 59% | 58% | 86% | 41% | 44% | 24% | 38% | 46% |
| ECMWF raw | 38% | 51% | 40% | 35% | 16% | 17% | 41% | 17% | 64% | 71% | 62% | 35% | 16% |
| ECMWF regression | 48% | 51% | 37% | 27% | 16% | 40% | 41% | 11% | 64% | 65% | 55% | 24% | 12% |
| C3S multi-system | 23% | 22% | 13% | 8% | 6% | 25% | 32% | 13% | 29% | 23% | 19% | 9% | 5% |
| Hybrid, EOF | 26% | 22% | 15% | 12% | 6% | 33% | 35% | 15% | 35% | 26% | 21% | 15% | 5% |
| Hybrid, CCA | 19% | 15% | 14% | 13% | 7% | 32% | 41% | 17% | 23% | 19% | 14% | 15% | 6% |

Whole season, start 1, by rainfall regime:

| Model | Country | South and southeast | Northeast |
| --- | --- | --- | --- |
| CCA | 0.046 | 0.090 | −0.032 |
| C3S multi-system | 0.078 | 0.090 | 0.193 |
| Hybrid, CCA | 0.081 | 0.094 | 0.184 |

What this shows:
- The calibrated multi-system mean is ahead of both statistical models in every case.
- The hybrid with CCA gains on the multi-system mean only where CCA is comparatively strong: the whole season from January and February, and April to May from January to March.
- The hybrid with the EOF baseline never beats the multi-system mean.

Reliability diagrams of every model, target and start month are in each `skill.json` (`periods.hindcast_period.reliability`). There are no figures of them yet (section 6).

### The download and the stores

- **Requests:** 21 requests (16 rainfall, 5 ECMWF SST), all received: `c3s: {'downloaded': 19, 'kept': 2, 'failed': 0, 'planned': 21}`.
  - Every file passed the per (year, start month, lead) count.
  - The merged ECMWF January rainfall equals the earlier single request exactly: largest difference 0.0, mean 33.834 mm in both.
  - The single file is kept aside under `data/raw/c3s/superseded/`.
- **Stores:** 55 Zarr stores (50 rainfall, 5 SST); every one passed the member check against the receipts.

Members (hindcast / real time) and years present, per system:

| System | Hindcast members | Real-time members | Years |
| --- | --- | --- | --- |
| ECMWF 51 | 25 | 51 | 34 |
| Météo-France 9 | 31 | 31 or 51 | 34 |
| UK Met Office 604/605/610 | 28 | 56–62 (2026 only) | Jan start 1994–2026, other starts 1993–2016 + 2026 |
| DWD 22 | 30 | 30 or 50 | 32–33 |
| CMCC 4 | 30 | 30 or 50 | 33 |
| NCEP 2 | 20–28 by start | 112–124 | 31 |
| JMA 3/4 | 10 | 10–155 | 32 / 29 |
| ECCC 4, ECCC 5 | 20 | 20 | 34 |
| BoM 2 | 27 | 27–121 | 27–28 |

**The lagged-ensemble fault, found and fixed before these results.**
- The first ingest stopped with "a year is in more than one file" on UK Met Office s610 April and May.
- The cause: UK Met Office, JMA, NCEP and BoM start their members on many days, up to a month before the nominal start. As many as 31 data dates share one `indexingDate`.
- Read by data date, the UK Met Office January to March stores had kept only the members started inside the start month: 7 of 28.
- They are now read by `indexingDate`, and the ingest refuses stores whose members differ from the download counts.
- The earlier run's log is kept as `data/outputs/logs/phase7_run_lagged_bug.log`. None of its results are used.

**ECMWF against CHIRPS, a sanity check.** 1993 to 2016, January start, mean over valid cells:

| Month | CHIRPS (mm) | ECMWF (mm) | Pattern r |
| --- | --- | --- | --- |
| February | 11.2 | 5.5 | 0.83 |
| March | 36.4 | 18.5 | 0.91 |
| April | 75.7 | 52.7 | 0.88 |
| May | 84.5 | 65.5 | 0.92 |

The patterns are right, but ECMWF is 20% to 50% too dry. Calibration removes this.

**ECMWF SST, January start.**
- 34 years × 51 members × 4 leads × 75 lat × 280 lon.
- Niño 3.4 climatology 299.8 to 300.3 K.
- Land share 0.29.
- These stores are written, but no model uses them yet (section 6).

## 4. Deviations from the methodology

Checked section by section: Data, Stage 2, Stage 3, Bias correction and probability calibration, Monthly forecast updates, Validation, Workflow and Build order.

1. **Stage 2: the forecast SST model follows the EOF baseline's rule for issues with an observed part.** It is fitted on the months still to come, and the measured total is added. The decision of 2027-01-01 names the months of the SST mean but not this rule; it follows from them.
2. **Bias correction step 5: only the slope and the width are pooled, not the whole regression.**
   - Each cell keeps its own CHIRPS and ensemble means; the slope and the residual width are pooled over the 5 by 5 window.
   - Pooling the means too would put a neighbour's climate into each cell. The methodology says "pool neighbouring grid cells into one regression" without saying which terms.
3. **Bias correction step 2: the ensemble mean is the mean of the members' square roots, not the square root of the mean.**
   - The methodology says to apply the square root before fitting, but not in which order.
4. **Bias correction step 4: ELR is fitted on seven thresholds.**
   - They are the training-year quantiles 0.1, 0.2, ⅓, 0.5, ⅔, 0.8 and 0.9, with a small ridge of 10⁻³ against perfect separation.
   - The number of thresholds is not in the methodology.
5. **Monthly forecast updates: calibrated C3S issues with an observed part follow the EOF and CCA rule.**
   - The rule: fit on the months remaining, add the measured total, judge against the whole target's terciles.
   - The methodology states this rule for the EOF baseline and CCA only. The raw ensemble is scored on the months it forecasts, without the measured part.
6. **Lagged ensembles: every member belonging to a nominal start is one ensemble.** This applies to UK Met Office, JMA, NCEP and BoM.
   - This includes members started in the month before.
   - This is how C3S defines the start (`indexingDate`). The methodology says only "all members".
7. **UK Met Office January is system 604, with hindcasts from 1994.**
   - Its screening and calibration use 23 years (1994 to 2016), not 24.
   - In the multi-system mean it is missing for 1993.
   - The tercile boundaries of the multi-system folds come from ECMWF, a system with every year (`boundaries_from` in `skill.json`).
8. **Extra leads in the rainfall files.** A merged request asks for the union of its start months' leads, so the files hold some leads that a start month does not need. The ingest keeps only each start month's own leads, so no result changes.

## 5. Open questions

1. **Answered 2027-01-01:** ELR replaces the regression nowhere.
2. **Answered 2027-01-01:** the published forecast is the CCA hybrid everywhere. Given the correction at the top of this report (behind the multi-system mean in 8 cases, by up to 0.023), do you keep this choice?
3. **Hindcast and real-time ensembles differ in size.**
   - Calibration is fitted on hindcasts of 10 to 31 members.
   - The real-time forecasts have up to 155 members (JMA) and 112 to 124 (NCEP).
   - The ensemble mean of a larger ensemble is less noisy, so the fitted slope may be too low for the real-time forecast. Options:
     - use the real-time members as they are;
     - use a random subset the size of the hindcast;
     - use a documented correction.
4. **Skill deciding the map.** The grey "No reliable forecast" mask is defined per model. Is the mask of the published forecast that of whichever model is published?
5. **The forecast SST model beats CCA in only 2 of 13 cases and the multi-system mean in none.** Should it become the statistical part of a third hybrid, or stay a recorded comparison? The methodology keeps a stage only if it beats the one before.
6. **Deviations 1 to 5 above** are details I chose where the methodology is silent. Each needs your confirmation or a different choice.
7. **Still open from earlier phases** (phase 6, question 9):
   - phase 5: the home wording in `en.json`, a keyboard way to choose a place on the map, the screenshot test in CI;
   - phase 4: Guji and the Oromia special zones, 64 against 74 ADM2 zones, approval of the ADM2 download.
8. **Another program on your CDS account** submits an invalid `sis-agrometeorological-indicators` request about every 5 minutes. The CDS protection measures can disable an account for repeated invalid requests. It is not this project's, and I have not touched it.

## 6. Not done

- **ERA5 for December 2026:** the download is not approved, so the 2027 January issue cannot yet be run with ERA5 predictors.
- **Skill maps and reliability figures** for the C3S, multi-system and hybrid hindcasts. The numbers are in each `skill.json` and `skill_hindcast_period.zarr`. Only the two heatmaps above were drawn.
- **Publishing the CCA hybrid** for 2026 or for the site. The real-time path does not exist yet: calibrating the real-time C3S forecasts, the multi-system mean and the hybrid of one issue. The site still shows the EOF baseline. Open question 3 (ensemble size) bears on it.
- **Stage 4 (the U-Net and other machine learning):** optional, and not started.
- **Commit:** the forecast SST model, its tests, the methodology decisions and this update are not yet committed.
