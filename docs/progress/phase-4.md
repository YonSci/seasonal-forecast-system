# Phase 4: cross-validation and skill maps for the whole season

Target: the whole season (`season`, February to May) of `belg` over `ethiopia`, January issue (December predictors). Two models are scored with the same leave-one-year-out hindcast design: the EOF baseline of phase 3 and the CCA benchmark added in this phase.

## 1. What was built

New files:

| File | What it does |
| --- | --- |
| `src/seasonal/validation/hindcast.py` | Runs a model's per-year function for every held-out year, in worker processes, and keeps each finished year in a cache folder tied to a fingerprint of the inputs and settings, so a stopped run resumes. Workers start with one BLAS thread each. `to_dataset` writes the (year, lat, lon) hindcast with the observed totals and categories beside it. |
| `src/seasonal/validation/skill.py` | The skill scores of the methodology: anomaly correlation and its p-value, RMSE skill score, RPSS, ROC areas for below and above normal, pooled reliability tables, area averages per the decision of 2026-12-24, and the leave-one-out climatology. |
| `src/seasonal/validation/run_skill.py` | Command line `python -m seasonal.validation.run_skill --domain --season --target --model eof_baseline\|cca [--start-month] [--workers]`. Assembles the data, runs the hindcast, scores it for the whole record and for the season's `hindcast_period`, and writes `hindcast.zarr`, `skill_all.zarr`, `skill_hindcast_period.zarr` and `skill.json` under `data/outputs/hindcast/<model>/<domain>/<season>/<target>/start<MM>/`. |
| `src/seasonal/models/cca.py` | CCA benchmark (methodology Stage 1, last paragraph): detrended SST EOFs and standardised square-root rainfall EOFs, the canonical pairs from the SVD of their cross-correlation, and the joint choice of SST modes, rainfall modes and canonical modes by the lowest inner leave-one-year-out error, fewest modes on a tie. `sst_field` takes the December SST at the sea cells of the configured box. |
| `notebooks/phase4_skill_maps.py` | Review figures: skill maps per model, reliability diagrams of both models, the regime map. |
| `tests/test_skill.py`, `tests/test_cca.py`, `tests/test_hindcast.py` | 17 tests, listed under Test results. |
| `tests/data/ersst_sample.zarr` | ERSST v5, the 12 Decembers before the 1993 to 2004 sample seasons, every second 2° cell of the CCA box (16 × 63 cells, 60 KB). |

Changed files:

| File | Change |
| --- | --- |
| `docs/methodology.md` | Decisions of 2026-12-24: the regime definition (ADM2 zones, half the cell area), the CCA paragraph, and the Validation bullets on the 1993 to 2016 subset, deterministic scores, area averages, and the "where skill is absent" rule being set after this review. |
| `config/domains.yaml`, `src/seasonal/config.py` | `regimes` entry for Ethiopia (`Regimes`, parsed when present); `cca` section of `models.yaml` (`CcaSettings`, checked so that canonical modes never exceed the fewest field modes). |
| `config/models.yaml` | `cca`: box 30° S to 30° N, 30° E to 80° W; 3 to 8 SST modes, 4 to 6 rainfall modes, 1 to 3 canonical modes. |
| `src/seasonal/data/download.py`, `docs/download_list.md` | `--adm` option; row and section 5: geoBoundaries ETH ADM2 (1,188,724 bytes, ODbL 1.0), downloaded with its receipt. |
| `src/seasonal/data/mask.py` | `geoboundaries_file` (checks the receipt), `regime_masks`, `regime_store`; the mask command writes `data/zarr/regimes_ethiopia.zarr`. |
| `src/seasonal/models/eof_baseline.py` | `hindcast_year` (one fold in the form the runner stores); the EOF fit asks xeofs for the thin SVD (`full_matrices=False`), see Evidence. |
| `src/seasonal/data/sample.py`, `tests/data/README.md` | ERSST sample builder; `--only chirps\|mask\|indices\|ersst` rebuilds one sample file. |
| `tests/test_mask.py`, `tests/test_config.py` | Regime masks and the new configuration. |

## 2. Test results

```
$ ruff check .
All checks passed!
$ ruff check notebooks
All checks passed!
$ ruff format --check src tests
42 files already formatted
$ pytest -q
........................................................................ [ 76%]
......................                                                   [100%]
94 passed in 21.82s
```

Phase 3 ended with 73 tests; phase 4 adds 21:

- `test_skill.py` (8): RPS worked by hand; climatology scores RPSS and RMSESS 0, a perfect forecast scores 1 and ROC 1; cell scores equal NumPy formulas; area scores sum the cos(lat)-weighted errors before the ratio, and one cell alone equals its cell score; reliability bin counts and frequencies; leave-one-out climatology equals the mean of the other years; one-sided p-value; the rank-based ROC area equals xskillscore's `roc(bin_edges="continuous")`, ties included.
- `test_cca.py` (5): combination order (fewest first); the projection of the training years equals their xeofs scores; a coupled synthetic pattern is recovered out of sample (correlation with the noise-free anomaly > 0.95, one canonical mode chosen); **leakage**: the held-out year's rainfall multiplied by 5 plus 100 mm leaves every output and choice unchanged, while its own SST does change the forecast; `sst_field` on the sample crosses the date line and keeps no cell between 80° W and 30° E.
- `test_hindcast.py` (4): finished years come from the cache and only the missing one reruns; a new fingerprint clears the cache; two worker processes give the same years as one and the parent's thread variables are restored; an end-to-end run on the sample through `evaluate`, where a climatology stand-in model scores RMSESS 0 at every cell and the 1995 to 2000 subset RPSS equals a hand computation on those years of the same hindcast.
- `test_mask.py` (+2), `test_config.py` (+2): regime cells need half their area in the zones; missing zone names, overlapping regimes and a file changed after download stop the run; the regime and CCA settings match the methodology; too many canonical modes are refused.

While the hindcasts ran on 3 cores, with other projects' jobs on the same machine, the same suite took 66.73 s.

The first CI run of the phase 4 commit (`e83e970`, run 51772020923) failed at collection, before any test ran. On a fresh runner properscoring, which xskillscore imports, is compiled for the first time and raises `SyntaxWarning: invalid escape sequence '\i'` in a docstring. The `"error"` filter turned that into a `SyntaxError` in `test_skill.py` and `test_hindcast.py`. Locally the compiled files already existed, so the warning never showed. It was reproduced by deleting properscoring's `.pyc` files, and fixed by adding `"ignore:invalid escape sequence:SyntaxWarning"` to the pytest filters in `pyproject.toml`. Rerun from a fresh compile:

```
> python -m pytest -q
94 passed in 28.57s
> ruff check .
All checks passed!
```

## 3. Evidence

### Runs

```
python -m seasonal.validation.run_skill --domain ethiopia --season belg --target season --model eof_baseline --workers 3
python -m seasonal.validation.run_skill --domain ethiopia --season belg --target season --model cca --workers 3
```

- 46 folds each (1981 to 2026), 1,474 cells, every fold fitted on the other 45 years.
- EOF baseline:
  - The folds ran over three attempts: two stopped when OpenBLAS ran out of memory, see "Run problems" below.
  - The final command took 3.6 s: it read all 46 years from the cache, then scored them.
  - One fold timed alone took 330 s while the machine was busy with other projects' jobs; it took 55 s in phase 3.
- CCA: 46 folds and the scoring in 104.8 s.
- Outputs: `data/outputs/hindcast/<model>/ethiopia/belg/season/start01/`, not committed.

### Area scores

RPSS and RMSESS: cos(lat)-weighted errors summed over cells and years, then the ratio. ACC: the weighted mean of the cell correlations. ROC: pooled over cells and years. Climatology for each year is the mean of the other 45 years (the training mean of that fold).

| Model | Period | Area | Cells | RPSS | RMSESS | ACC | ROC below | ROC above |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| EOF | 1981-2026 | country | 1474 | 0.021 | 0.008 | -0.017 | 0.622 | 0.608 |
| EOF | 1981-2026 | south and southeast | 476 | -0.006 | -0.044 | -0.080 | 0.593 | 0.567 |
| EOF | 1981-2026 | northeast | 73 | 0.109 | 0.157 | 0.336 | 0.727 | 0.692 |
| EOF | 1993-2016 | country | 1474 | 0.023 | 0.043 | 0.011 | 0.610 | 0.589 |
| EOF | 1993-2016 | south and southeast | 476 | -0.005 | -0.011 | -0.057 | 0.570 | 0.533 |
| EOF | 1993-2016 | northeast | 73 | 0.126 | 0.238 | 0.474 | 0.749 | 0.755 |
| CCA | 1981-2026 | country | 1474 | 0.012 | -0.004 | 0.036 | 0.583 | 0.582 |
| CCA | 1981-2026 | south and southeast | 476 | 0.028 | 0.023 | 0.111 | 0.599 | 0.599 |
| CCA | 1981-2026 | northeast | 73 | -0.041 | -0.070 | -0.092 | 0.508 | 0.516 |
| CCA | 1993-2016 | country | 1474 | 0.046 | 0.070 | 0.196 | 0.647 | 0.644 |
| CCA | 1993-2016 | south and southeast | 476 | 0.090 | 0.150 | 0.321 | 0.701 | 0.707 |
| CCA | 1993-2016 | northeast | 73 | -0.032 | -0.054 | 0.033 | 0.566 | 0.596 |

### Cells without skill (of 1,474)

| Model | Period | RPSS < 0 | RMSESS < 0 | ACC significant, 5 % one-sided |
| --- | --- | ---: | ---: | ---: |
| EOF | 1981-2026 (46 years) | 749 | 932 | 329 |
| EOF | 1993-2016 (24 years) | 755 | 794 | 311 |
| CCA | 1981-2026 | 573 | 792 | 57 |
| CCA | 1993-2016 | 422 | 459 | 397 |

Significance uses the two-sided p-value of xskillscore's `pearson_r_p_value`, halved for a positive correlation (r ≈ 0.25 with 46 years, ≈ 0.34 with 24).

What the maps show (`docs/progress/figures/phase-4/skill_maps_eof_baseline.png`, `skill_maps_cca.png`):

- The EOF baseline has skill in a band over the central and northeastern highlands, from about 38° E to 43° E and 8° N to 14° N.
- The EOF baseline is negative over the western lowlands, the far southwest and most of the southeast.
- CCA has skill mainly in the south and southeast, and only in 1993 to 2016; its 1981 to 2026 scores are close to zero.
- The two models are skilful in different regimes.
- Negative cross-validated correlations where there is no real skill are expected from leave-one-out regression: Barnston and van den Dool (1993), Journal of Climate 6, 963-977. They are not a sign of leakage: the leakage tests pass, and the climatology stand-in model scores exactly 0.

### Reliability (pooled over the country, cells × years)

Figures: `reliability_country_all.png` and `reliability_country_hindcast_period.png`. The tables are in `skill.json` under `periods.<period>.reliability`.

EOF baseline:

- Below normal, 1981 to 2026: close to the diagonal up to 0.45.
  - Observed 0.12 at forecast 0.1-0.2; 0.22 at 0.2-0.3; 0.41 at 0.3-0.4.
  - Above 0.5 the observed frequency falls: 0.35 at 0.5-0.6 (2,847 cases), 0.13 at 0.6-0.7 (663 cases).
  - So its highest below-normal probabilities are overconfident.
- Above normal: close to the diagonal from 0.2 to 0.7.

CCA:

- Below normal, 1993 to 2016: reliable up to 0.8 (0.78 observed at 0.7-0.8, 374 cases).
- Above normal: overconfident above 0.6 (0.11 observed at 0.6-0.7, 502 cases).

### What the models chose

EOF baseline:

- Components kept: 4 in 43 folds, 5 in 2 folds, 6 in 1.
- Mode 1 explains 38.5 % to 41.0 % of the variance across folds.
- Folds (of 46) in which lasso kept each predictor:

| Mode | Predictors kept (folds) |
| --- | --- |
| 1 | Mediterranean 46, u850 Indian Ocean 46, jet latitude 46, WPG 27, WIO 1, CIO 1, Red Sea trough 1 |
| 2 | CIO 3, WIO 2 |
| 3 | jet latitude 46, u850 Indian Ocean 44, Niño 3.4 34, Arabian high 9, Red Sea trough 1 |
| 4 | WPG 4, jet latitude 4, Arabian high 4, Mediterranean 3, IOD 2, WIO 1, Red Sea trough 1 |
| 5, 6 | none |

CCA:

- Chosen (SST modes, rainfall modes, canonical modes) and the number of folds:

| Choice | Folds |
| --- | ---: |
| (3, 5, 3) | 26 |
| (3, 4, 3) | 7 |
| (4, 5, 3) | 6 |
| (3, 4, 2) | 3 |
| (3, 5, 2) | 2 |
| (3, 4, 1) | 1 |
| (8, 6, 2) | 1 |

- First canonical correlation (training years): 0.447 to 0.711.
- Lowest inner error: 0.962 to 1.015, against 1.0227 (45/44) for the leave-one-out climatology of 45 years.

### Regimes

`regimes.png`:

- South and southeast: 476 cells.
- Northeast: 73 cells.
- All of them are inside the country and the season's forecast area, and no cell is in both.

### Speed fixes found while running

- **Thin SVD.** xeofs's "full" solver called `numpy.linalg.svd` with its default `full_matrices=True`, which builds the square factor for all 3,277 SST cells. The phase 3 results are unchanged:

  | | Full SVD | Thin SVD |
  | --- | ---: | ---: |
  | One SST EOF fit | 1.494 s | 0.141 s |
  | Largest difference in components | | 4.2e-17 |
  | Difference in scores and explained variance | | 0 |

  - The EOF folds were computed before this change.
  - The CCA folds were all recomputed after it, from an emptied cache.
- **ROC area.** xskillscore's continuous ROC builds one contingency table per distinct forecast value: 8,253 tables, 185 s on the 12-year sample. The full hindcast has about 68,000 pooled values. The same area is now computed from ranks (the Mann-Whitney statistic, ties counting one half); the test checks it against xskillscore.

### Run problems

- The first parallel runs, 6 workers per model for both models at once, stopped with "OpenBLAS error: Memory allocation still failed".
- Each worker imported NumPy with a full set of OpenBLAS threads before `threadpool_limits` could act, while the machine had 1 GB of RAM and 4 GB of commit free.
- `hindcast.run` now sets the BLAS thread variables to 1 before starting the pool, and restores them afterwards. The runs then used 3 workers, one model at a time.
- Finished folds were kept in the cache throughout, so no fold was lost to the crashes.

## 4. Deviations from the methodology

I checked each section: Domain and season split, Data, Predictors, Stage 1 (with the CCA paragraph), Validation, Workflow, Packages and file formats, Development plan, Build order and safeguards, and CLAUDE.md.

1. **Independent check against ENACTS is not done.** Validation says to repeat the scores against ENACTS where available. No ENACTS data are available to the project: access is still an open item in the methodology.
2. **ROC areas are not computed with xskillscore.** CLAUDE.md lists xskillscore for the skill metrics. The ROC area uses the rank formula, because xskillscore's continuous ROC would take hours on the full hindcast. The test shows the two agree exactly; every other score still comes from xskillscore.
3. **The benchmark against ICPAC and the Ethiopian Meteorological Institute is not done** (Build order and safeguards). It needs their issued forecasts, which the project does not have.

Not deviations, but choices made where the text did not say:

- ROC areas and reliability are pooled unweighted over cells and years; the methodology says "pool" without a weight.
- The climatology benchmark is the reference of every skill score (RPSS against 1/3 per category, RMSESS against the training mean). No separate climatology hindcast is stored.
- Correlation significance is one-sided at 5 %, from xskillscore's two-sided p-value.
- The CCA sea cells are those with SST in every month of the store (December 1980 to November 2026), as for the SST indices. 3,277 cells.
- CCA inner errors use the same area-weighted standardised measure as the EOF baseline (`component_errors`), so the two are chosen on one scale.
- The regime membership rule is applied to the forecast area of the target, so regime averages never include masked cells.
- The ERSST test sample takes every second cell unchanged, rather than averaging blocks as the CHIRPS sample does: averaging sea cells with land gaps would change the values.

## 5. Open questions

1. **Where skill is absent.** The methodology leaves this rule to be set after these maps. Cells with negative RPSS: 749 (EOF) and 573 (CCA) of 1,474 over 1981 to 2026. The rule could mask a cell or show climatology, could go by RPSS, ACC significance or both, and could be per model or per target. It is not decided.
2. **Regime zones, as read from the ADM2 file.**
   - Confirmed on 2026-12-25 and recorded in the methodology: "North Shewa" is `North Shewa(R3)`, the Amhara zone (38.7° E to 40.1° E), not `North Shewa(R4)` in Oromia; and "the nine zones of the Somali region" are Afder, Doolo, Fafan, Jarar, Korahe, Liben, Nogob, Shabelle and Siti.
   - Still to confirm: Guji and the Oromia special zones are not in the south and southeast.
   - The geoBoundaries metadata says 74 units, but the file holds 64 features. The zone names used are all present.
3. **The ADM2 download.** Your choice of "ADM2 zones" was taken as approval of this 1.19 MB public download. It is recorded in `docs/download_list.md`, row 5. Please confirm.

## 6. Not done

- The ENACTS check and the ICPAC/EMI comparison (see Deviations).
- The skill mask (open question 1). No map or score is masked by skill yet.
- The sub-seasons and the other start months: phase 6.
- All outputs record `b4c4803... (uncommitted changes)` as their code. After a commit, the scoring can be rerun from the cache in a few seconds for a clean record. The cache fingerprint covers inputs and settings, not code, so a full rerun needs the cache folders deleted:
  - CCA: about 2 minutes.
  - EOF: about 15 minutes on an idle machine.
- The xeofs FutureWarning still prints on the command line; the runs used `PYTHONWARNINGS=ignore`.
- The skill maps are review figures only; nothing is published.
