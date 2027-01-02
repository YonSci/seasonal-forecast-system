# Belg seasonal rainfall forecast for Ethiopia: methodology

As of 2026-12-22. This file is the specification for the system. Follow it when implementing; items under "Open decisions" are not fixed yet and must be confirmed before they are hard-coded.

## Objective and scope

The forecast is a gridded map of Belg (February to May) rainfall over the whole of Ethiopia, not a single index time series. Ethiopia is modelled as one domain, for the whole season and for its two sub-seasons, which gives three forecast targets.

- **Output:** rainfall anomaly maps and tercile probability maps (below, near and above normal) on a 0.25 degree grid aligned with CHIRPS.
- **Approach:** an EOF-based statistical model first, then calibrated C3S dynamical forecasts, then a hybrid of the two.
- **Principle:** simple models first. The observed record holds about 46 seasons, so complex models overfit easily. Every later model has to beat the EOF baseline in cross-validation to be kept.
- **Users:** climate experts and extension workers. The map page carries the full probability and skill maps; the landing page and the summaries say the same in plain language.

## Scope beyond Belg and Ethiopia

Belg over Ethiopia is the first season and the first country, not the limit of the system. Kiremt, the June to September season, and other East African countries such as Kenya are planned.

| Country | Season | Months | Status |
| --- | --- | --- | --- |
| Ethiopia | Belg | February to May | First, being built |
| Ethiopia | Kiremt | June to September | Planned next; the main rainy season |
| Ethiopia | Bega | October to January | Planned; the second rainy season of the south and southeast, dry elsewhere |
| Kenya | Long rains | March to May | Planned |
| Kenya | Short rains | October to December | Planned |

- **A season is a configuration entry:** its months, sub-seasons, start months and predictor pool.
- **A country is a configuration entry:** its bounds, grid and mask.
- **Nothing is named after Belg or Ethiopia.** Code, file paths, API routes and stored outputs carry the season and the country as parameters.
- **The site is general.** Its name is not tied to one season or one country, and the reader chooses a country and a season.
- **Each addition is validated on its own.** A new season or country gets its own predictor selection and its own skill assessment; the Belg predictors are not reused for Kiremt.

## Domain and season split

Ethiopia is one model domain on a 0.25 degree grid aligned with CHIRPS. No regional boundaries are drawn. Only the grid cells inside the national border of Ethiopia are modelled (decision of 2026-12-22); cells of neighbouring countries in the bounding box are left out. The border is the geoBoundaries ADM0 boundary of Ethiopia (gbOpen), and a cell counts as inside when at least half of its area lies inside the border. Lake Tana, which the border polygon leaves out as a hole, stays outside (decision of 2026-12-22).

Two rainfall regimes sit inside the domain, and different systems drive them. The model is given the predictors of both and keeps enough EOF patterns for the data to separate them.

| Rainfall regime | Areas | Main rainfall control |
| --- | --- | --- |
| South and southeast | Borena, Somali region | Moves with the East African long rains; driven by the tropical Indo-Pacific and the Walker circulation |
| Northeast | Wollo, North Shewa, southern Tigray | Driven by mid-latitude systems: the subtropical jet, troughs and the Red Sea trough |

The regimes are used for reading the results and for reporting skill, not for fitting separate models. For reporting, a regime is the set of cells of the forecast area with at least half their area in its zones of the geoBoundaries gbOpen ADM2 boundaries (boundary year 2016), read from configuration (decision of 2026-12-24): the south and southeast are Borena and the nine zones of the Somali region, and the northeast is North Wollo, South Wollo, North Shewa and Southern Tigray. North Shewa is the Amhara zone, `North Shewa(R3)` in the file, not the Oromia zone of the same name, and the nine Somali-region zones include Siti (decision of 2026-12-25). A grid cell is masked and shown as outside the Belg season when its mean CHIRPS rainfall is below 50 millimetres for the whole season, or below 25 millimetres for a sub-season. It is also masked when its lower tercile boundary is zero, because terciles have no meaning where one year in three is dry. Each of the three targets has its own mask (decision of 2026-12-22): the whole season is masked where its mean is below 50 millimetres or its own lower tercile is zero, and each sub-season where its mean is below 25 millimetres or its own lower tercile is zero. A cell left out of one sub-season can still be forecast for the whole season and the other sub-season. The mask should fall mainly on the northwest and the western lowlands; if it cuts into the south or the northeast, the threshold is too high. The thresholds of 50 and 25 millimetres were reviewed on the first mask map and kept (decision of 2026-12-23), including for February to March, where 142 of the 318 masked cells lie in the southeast, which is dry in those two months. "Zero" means exactly zero: a small positive lower tercile is not masked (decision of 2026-12-23). The values are read from configuration. The dry-cell mask is computed once from the full record, 1981 to 2026, and is part of the forecast area: it is not refitted inside the cross-validation loop.

Three targets are forecast. The whole season, February to May, is the headline: it is what other centres issue, so it is the one that can be compared with ICPAC and the Ethiopian Meteorological Institute. The two sub-seasons, February to March and April to May, give the timing, because the predictors change within the season. The three are fitted separately. Tercile categories do not add up, so the whole-season forecast is never derived from the two sub-season categories, and the three may not agree exactly.

| Target | Period | Use |
| --- | --- | --- |
| 1 | Whole season, February to May | Headline; comparable with other centres |
| 2 | February to March | Timing: the early part of the season |
| 3 | April to May | Timing: the main part of the season |

## Data

CHIRPS is the observed rainfall and the C3S seasonal systems are the dynamical models. Observed predictors come from NOAA sea surface temperature and ERA5; forecast predictors come from the ECMWF hindcasts.

| Role | Dataset | Variables | Period used |
| --- | --- | --- | --- |
| Observed rainfall (predictand) | CHIRPS v3.0 | Monthly rainfall, summed to whole-season and sub-season totals | 1981 to 2026 |
| Dynamical forecasts | C3S multi-system seasonal forecasts, Climate Data Store | Rainfall, all ensemble members; SST from ECMWF only, the one system whose SST a stage uses (decision of 2026-12-30) | Hindcast 1993 to 2016 |
| Observed SST predictors | NOAA ERSST v5 | Monthly SST fields and indices | December 1980 to 2026 |
| Forecast SST predictors | ECMWF seasonal system, through C3S | Forecast SST for the target sub-season | Hindcast 1993 to 2016 |
| Atmospheric predictors | ERA5 | 850 hPa zonal wind, 200 hPa zonal wind for the jet, sea level pressure | December 1980 to 2026 |
| Independent validation | ENACTS, Ethiopian Meteorological Institute | Gridded station-blended rainfall | As available |

The rainfall fields are brought to one analysis grid of 0.25 degrees aligned with CHIRPS: CHIRPS is averaged up to it and the C3S rainfall is interpolated down to it. The SST and ERA5 predictor fields stay on their own grids; only area means are taken from them, as set out under Predictors.

Two training periods follow from these records.

- **Statistical model:** 1981 to 2026, the full CHIRPS v3.0 record, about 46 seasons. Its predictors start in December 1980, because the January issue for the 1981 season uses December predictors.
- **Dynamical calibration:** 1993 to 2016, the common C3S hindcast period, 24 seasons. This is short, so the calibration is kept simple.
- **Common period for the C3S comparison:** 1993 to 2016. The skill of the statistical model is reported for 1981 to 2026 and also for the 1993 to 2016 subset, so that it can be compared with the calibrated C3S forecasts and the hybrid.

Decision of 2026-12-22, replacing an earlier one of the same day that started every record in 1993: the statistical model is trained on 1981 to 2026. 1993 is only the start of the C3S hindcasts, and the statistical model does not use C3S.

Decision of 2026-12-22: the observed rainfall is CHIRPS v3.0, the monthly 0.05 degree Africa product, averaged up to the 0.25 degree analysis grid. CHIRPS v2.0 is not used.

Two data cautions apply.

- CHIRPS blends few Ethiopian stations in recent years and can be biased over the highlands. ENACTS is the check on this.
- A model trained on observed SST is never fed forecast SST. The ECMWF SST predictors are trained on the hindcast itself, so the model bias is learned rather than passed through.

## Predictors

All predictors go into one pool for the whole domain. Those of the western Pacific and the Walker circulation mainly inform the south and southeast; ENSO and the mid-latitude circulation mainly inform the northeast.

| Type | Predictor | Mainly informs | Role | Source |
| --- | --- | --- | --- | --- |
| Ocean | Western Pacific SST gradient (west minus central Pacific) | South and southeast | Main predictor there, strongest for drought | ERSST v5 |
| Ocean | Western Indian Ocean SST | South and southeast | Moderate signal | ERSST v5 |
| Ocean | Niño 3.4 | Northeast; weak in the south | Strongest in February to March | ERSST v5 |
| Ocean | Indian Ocean Dipole | South and southeast | Weak in this season; low priority | ERSST v5 |
| Ocean | Mediterranean SST | Northeast | Linked to mid-latitude systems | ERSST v5 |
| Atmosphere | 850 hPa zonal wind over the equatorial Indian Ocean | South and southeast | Strength of the Walker circulation | ERA5 |
| Atmosphere | Position of the subtropical westerly jet | Northeast | Steers mid-latitude troughs | ERA5 |
| Atmosphere | Red Sea trough | Northeast | Brings moisture into the northeast | ERA5 |
| Atmosphere | Strength of the Arabian High | Northeast | Sets the direction of moisture flow | ERA5 |
| Ocean | Central Indian Ocean SST | South and southeast | Added 2026-12-22 | ERSST v5 |

### Index definitions

These definitions are fixed (decision of 2026-12-22). No box is adjusted after seeing skill. Each is marked in `config/predictors.yaml` as published, with its reference, or as a project definition.

| Predictor | Definition | Status |
| --- | --- | --- |
| Niño 3.4 | Area-mean SST, 5°S to 5°N, 170°W to 120°W | Published: the standard Niño 3.4 region of NOAA |
| Western Pacific SST gradient | Difference of area-mean SST, in degrees Celsius and not standardised (decision of 2026-12-23): the Niño 4 region (5°S to 5°N, 160°E to 150°W) minus the west Pacific box (0° to 10°N, 130°E to 150°E). Positive when the west Pacific is cooler than the central Pacific, which is El Niño-like | Published: Funk and Hoell (2013), Journal of Climate 26, 9545-9562 |
| Western Indian Ocean SST | Area-mean SST, 10°S to 10°N, 50°E to 70°E | Project definition (the western box of the dipole mode index) |
| Indian Ocean Dipole | Area-mean SST of 10°S to 10°N, 50°E to 70°E minus that of 10°S to 0°, 90°E to 110°E | Published: the dipole mode index of Saji et al. (1999) |
| Central Indian Ocean SST | Area-mean SST, 0° to 15°S, 60°E to 90°E | Published: Funk et al. (2014) |
| Mediterranean SST | Area-mean SST, 30°N to 45°N, 0° to 35°E. The box takes in 5 Black Sea cells of ERSST (42°N to 44°N, 30°E to 34°E); they stay in (decision of 2026-12-23) | Project definition |
| 850 hPa zonal wind over the equatorial Indian Ocean | Area-mean 850 hPa zonal wind, 5°S to 5°N, 60°E to 90°E | Project definition |
| Position of the subtropical westerly jet | The 200 hPa zonal wind is averaged over 20°E to 60°E first; the index is the latitude of its maximum between 15°N and 45°N | Project definition |
| Red Sea trough | Area-mean sea level pressure, 15°N to 25°N, 35°E to 45°E | Project definition |
| Strength of the Arabian High | Area-mean sea level pressure over the north Arabian Sea, 15°N to 25°N, 55°E to 70°E. A box over the high ground of Arabia is not used, because sea level pressure there is an extrapolation | Project definition |

- Area means are weighted by the cosine of latitude. SST means use sea cells only.
- The predictors are standardised inside the cross-validation loop, from the training years only.
- The long-term trend is removed inside the cross-validation loop (decision of 2026-12-24): it is fitted on the training years only and removed from the training years and the held-out year alike, so the held-out year never shapes its own trend. The trend is a straight line in time, fitted by least squares, and it is removed from the six SST predictors only: Niño 3.4, the western Pacific gradient, the western and central Indian Ocean, the Indian Ocean Dipole and the Mediterranean (decision of 2026-12-24). The wind and pressure predictors and the rainfall are not detrended.

The Madden-Julian Oscillation matters a great deal within the Belg season, mostly in the south. It is not predictable at seasonal lead, so it is used for sub-seasonal updates and not as a predictor in the seasonal model.

## Modelling approach

The models are built in four stages, and each stage is kept only if it beats the one before in cross-validation.

### Stage 1: EOF statistical baseline

The rainfall field is reduced to a few spatial patterns, the patterns are predicted, and the map is rebuilt. This keeps the forecast spatially coherent.

1. Compute whole-season and sub-season rainfall totals from CHIRPS, take the square root of each total, and standardise the anomalies of the square-root totals at each grid cell. Mask cells outside the country and cells with negligible Belg rainfall. The model is fitted on square-root rainfall throughout (decision of 2026-12-22), because a normal distribution on raw millimetres puts probability on negative rainfall in dry cells.
2. Run an EOF analysis of the rainfall field over the whole domain, separately for each of the three targets. Each cell is weighted by the square root of the cosine of its latitude, so that it counts in proportion to its area (decision of 2026-12-24).
3. Keep the four to six leading principal components, enough to hold the patterns of both rainfall regimes. The number is chosen inside the cross-validation loop: it is the number with the lowest leave-one-year-out error of the rebuilt standardised field over the training years, as an area-weighted mean over the forecast area (decision of 2026-12-24). On a tie, the fewest components are kept (decision of 2026-12-24).
4. Predict each principal component from the predictors of the month before each forecast issue, using lasso regression (decision of 2026-12-22). Lasso drops the predictors that do not help a given component, so each pattern keeps the predictors of its own regime. The predictors are detrended and standardised, and the lasso strength is chosen, inside the leave-one-year-out loop. How often each predictor is selected across the folds is reported for each principal component.
5. Rebuild the rainfall anomaly map from the predicted components and the EOF patterns, then convert back to square-root rainfall and to millimetres. The map in millimetres shows the square of the forecast centre, which is the median of the forecast distribution (decision of 2026-12-24).
6. Derive tercile probabilities from a normal distribution in square-root rainfall at each grid cell. Its centre is the forecast, and its width is the cross-validated error spread of the training years only: for a held-out year, that year's own error never enters the width. The width at each cell is the root mean square of the leave-one-year-out errors of the training years, in square-root rainfall (decision of 2026-12-24). The tercile boundaries are transformed by the same square root. Inside cross-validation the boundaries come from all training years, the held-out year excluded. The published forecast uses a fixed reference period, 1991 to 2020, read from configuration, so that its categories are comparable with those of other centres.

Canonical correlation analysis between the SST field and the rainfall field is run alongside as a second spatial benchmark. It is built with the other benchmarks in the cross-validation phase (decision of 2026-12-24). The SST field is the December ERSST over the tropical Indo-Pacific, 30°S to 30°N and 30°E to 80°W, with a straight-line trend removed at each cell inside the loop and each cell weighted by the square root of the cosine of its latitude; the rainfall field is the standardised square-root field of the EOF baseline. Both are reduced to their leading EOFs first, 3 to 8 for SST and 4 to 6 for rainfall, and 1 to 3 canonical modes are kept. The three numbers are chosen together by the lowest leave-one-year-out error within the training years, the fewest modes on a tie, and the forecast width is the root mean square of those errors, as for the EOF baseline (decision of 2026-12-24).

### Stage 2: Calibrated C3S forecasts

- Test each C3S system against CHIRPS over 1993 to 2016, per target and start month, with skill maps and area averages for the two rainfall regimes. Drop the systems with no skill; do not use all of them by default. A system has skill for a target and start month when its calibrated (ensemble regression) country-average RPSS over 1993 to 2016 is above zero (decision of 2026-12-30). Inside cross-validation the choice is made for each held-out year from the other years' scores, so the held-out year never decides which systems forecast it.
- Bias-correct and calibrate the retained systems against CHIRPS, as set out under Bias correction and probability calibration.
- **Systems** (decision of 2026-12-30): for each centre and start month, the system that issued the forecast of the latest season year, with all of its hindcast years from 1993 to 2016, all members; listed in `config/models.yaml` (`c3s.systems`) with the catalogue date. Ten systems from nine centres: ECMWF, Météo-France, UK Met Office, DWD, CMCC, NCEP, JMA, BoM and the two ECCC models. A new system needs its own hindcast and calibration.
- Add ECMWF forecast SST as a second predictor set, trained on the hindcast. It captures change within the season, such as a decaying El Niño, that lagged observed SST misses.
- **Forecast SST model** (decisions of 2027-01-01): its own EOF model, built as the EOF baseline (same rainfall field, EOF analysis, lasso and forecast distribution) but with a pool of the six SST indices of the observed pool, the same boxes, computed from the ECMWF forecast SST. Each index is the mean over the months of the target still to come (February to May for the January issue of the whole season, May alone for its May issue) of the ensemble mean of all members. Its straight-line trend is removed inside the loop, as for the observed SST. It is trained and scored leave-one-year-out on the ECMWF hindcast years 1993 to 2016 only, and scored beside the EOF baseline, CCA and the calibrated C3S forecasts as its own model; with an observed part it follows the same rule as the EOF baseline: fitted on the months still to come, with the measured total added. It stays a recorded comparison: it is not part of a hybrid or of the published forecast, because it is behind CCA in 11 of 13 target and start-month cases and behind the multi-system mean in all 13 (proposed by Claude and implemented at the user's request of 2027-01-01; awaiting review).

### Stage 3: Hybrid

The statistical map and the calibrated dynamical map are combined. Weights come from cross-validated skill over the common 1993 to 2016 period; equal weights are used where the skill difference is small.

Weights (decision of 2026-12-30): at each cell, the tercile probabilities of the two parts are averaged with weights proportional to each part's positive RPSS, the RPSS taken over the same 5 by 5 window as the calibration for stability. The weights are equal where the two RPSS differ by less than 0.05, or where both are zero or below. For each held-out year the RPSS comes from the other years only. For an issue with an observed part, the RPSS is the one against the observed part (`rpss_added`).

The hybrid is built twice, once with the EOF baseline and once with CCA as its statistical part, and both are scored per target and start month against the baseline and each calibrated system. CCA was ahead of the EOF baseline in 7 of 13 target and start-month cases on RPSS in phase 6 (decision of 2026-12-30). Decision of 2027-01-01, after both hybrids were scored: the published forecast is the hybrid with CCA as its statistical part, for every target and start month. Revised the same day (proposed by Claude and implemented at the user's request of 2027-01-01; awaiting review): the CCA hybrid is behind the multi-system mean in 8 of the 13 cases (country RPSS 0.082 against 0.089 on average), and the EOF hybrid in all 13, so by the rule that a stage is kept only if it beats the one before, the hybrid stage is not kept. The published forecast is the multi-system mean of the calibrated C3S systems, for every target and start month. Both hybrids stay as recorded comparisons.

### Stage 4: Machine-learning comparison (optional)

- A U-Net is trained on the C3S hindcast ensemble members, not on observations alone. Several systems, many members and 24 years give thousands of samples; 46 observed seasons do not.
- The network learns to correct the dynamical forecast field towards the CHIRPS map.
- Random forest or XGBoost can be tested on the principal components.
- None of these is adopted unless it beats the published forecast, the multi-system mean since the revision of 2027-01-01 (proposed by Claude and implemented at the user's request of 2027-01-01; awaiting review).

## Bias correction and probability calibration

Probability calibration is where the gain is; bias correction only fixes the rainfall amounts. Both are fitted on the 1993 to 2016 hindcast against CHIRPS.

| Step | What it corrects | Effect |
| --- | --- | --- |
| Bias correction | Mean and spread of model rainfall relative to CHIRPS, for example too much rain over the highlands | Amounts in millimetres become comparable with CHIRPS. Skill does not improve, and tercile forecasts taken from the model's own climatology barely change |
| Probability calibration | Overconfidence of the raw ensemble, whose spread is smaller than its real error | Reliable probabilities. The ranked probability skill score rises from negative towards zero or above, and the forecast returns to climatology where the model has no skill |

The calibration is done as follows.

1. Apply a square-root transform to rainfall before fitting. Rainfall is not normally distributed, least of all in dry areas. The ensemble mean is the mean of the members' square-root totals, not the square root of the mean total (proposed by Claude and implemented at the user's request of 2027-01-01; awaiting review).
2. **Ensemble regression, the default:** regress CHIRPS rainfall on the ensemble mean. The slope shrinks towards zero where the model has no skill, which pulls the forecast back to climatology.
3. Take the forecast distribution from the regression: its centre from the fitted value and its width from the residual error. Compare it with the CHIRPS tercile boundaries to get the three probabilities.
4. **Extended logistic regression, for dry areas such as the southeast:** predict the probability of rainfall falling below a threshold directly from the ensemble mean. The threshold is itself a predictor, so one model serves every threshold and the probabilities stay consistent. No normal distribution is assumed. It is fitted on seven thresholds, the training-year quantiles 0.1, 0.2, one third, 0.5, two thirds, 0.8 and 0.9, with a small ridge of 0.001 against perfect separation (proposed by Claude and implemented at the user's request of 2027-01-01; awaiting review). Which cells count as dry is decided after both methods are fitted everywhere inside cross-validation and their skill maps compared (decision of 2026-12-30). Decision of 2027-01-01, after that comparison: ELR replaces the regression nowhere. Its hindcasts stay recorded for comparison but it is not used in the multi-system mean, the hybrid or the published forecast.
5. Pool neighbouring grid cells, or zones with the same climate, into one regression. A single grid cell has only 24 points, which is too few for a stable fit. The pool is the neighbouring cells: a square window of 5 by 5 cells of the analysis grid (1.25 degrees, about the systems' own resolution) centred on each cell, its size in configuration (decision of 2026-12-30). Only the slope and the residual width are pooled; each cell keeps its own CHIRPS and ensemble means, so that no neighbour's climate enters a cell (proposed by Claude and implemented at the user's request of 2027-01-01; awaiting review).
6. With several systems, calibrate each one separately and average the probabilities with equal weights. Estimated weights are unreliable on a record this short.
7. **Real-time forecasts** (proposed by Claude and implemented at the user's request of 2027-01-01; awaiting review): the regression of each system is fitted on all of its hindcast years from 1993 to 2016 and applied to the real-time ensemble. A real-time ensemble is often larger than the hindcast one (51 members against 25 for ECMWF, up to 155 against 10 for JMA), and its mean is less noisy than the means the slope and width were fitted on. The real-time members are therefore drawn at random, without replacement, in subsets the size of the smallest hindcast year; each subset is calibrated with the same fit, and the probabilities are the mean over 100 subsets. The number of subsets and the seed are in configuration (`c3s.realtime_members`), and the seed, the members and the subsets of each system are recorded with the forecast. The systems kept are those whose calibrated country RPSS over the whole hindcast is above zero, against the observed part for an issue with one; the centre of the forecast is the mean of the kept systems' centres in square-root rainfall, as in the hindcast.
8. **Real-time members started as the hindcast members were** (proposed by Claude and implemented at the user's request of 2027-01-02; awaiting review): a lagged ensemble starts its members on several days before the nominal start. JMA's hindcast members start on two days only (5 and 20 days before the nominal start in January, 5 members each), its real-time members on every one of the 30 days before it. The UK Met Office, NCEP and BoM also start their real-time members on more days than their hindcast members. Since the slope and width were fitted on the hindcast's start dates, only the real-time members that start within the hindcast members' lowest and highest lag, over 1993 to 2016, are drawn from; the others are left out. A burst ensemble (ECMWF, Météo-France, DWD, CMCC, ECCC) starts every member on the nominal date and keeps all of them. Each member's start lag is read from the GRIB files and kept in the rainfall store (`start_lag_days`); the lag range and the number of members kept are recorded with the forecast.

- The fit is separate for each start month and target, and sits inside the cross-validation loop.
- Calibration improves the reliability diagram and the ranked probability skill score but leaves the ROC area almost unchanged. A weak ROC area means the model itself lacks skill there.

## Monthly forecast updates

The forecast is issued five times a season, with start months from January to May, and each issue replaces the one before.

| Start month | Observed part, from CHIRPS | Forecast part |
| --- | --- | --- |
| January | None | February to May |
| February | None | February to May |
| March | February | March to May |
| April | February to March | April to May |
| May | February to April | May |

- Each start month is treated as its own model. It has its own hindcast, and bias and skill change with lead time, so bias correction and calibration are fitted per start month.
- The statistical model is refitted for each issue with the predictors of the month before.
- Each monthly run reruns the hindcast of every forecast target before publishing it. Folds whose inputs and settings are unchanged come from the cache in seconds and the rest are refitted, so no hindcast is stale and each records the code of the run (proposed by Claude and implemented at the user's request of 2026-12-30; awaiting review).
- On the site, an issue with an observed part says which months are already measured, and its reliability text speaks of what the forecast of the months remaining adds to them (proposed by Claude and implemented at the user's request of 2026-12-30; awaiting review).
- For the whole-season target, the observed CHIRPS rainfall of the months already past is added to the forecast distribution of the months remaining, and the total is judged against the whole-season tercile boundaries. A sub-season that is complete is shown as observed.
- C3S releases ECMWF data on the 6th of the month at 12 UTC and the other systems on the 10th at 12 UTC ([C3S release schedule](https://cds.climate.copernicus.eu/datasets/seasonal-monthly-single-levels)). The pipeline runs on the 11th.
- Where final CHIRPS for the latest month is not yet published, the preliminary product is used and replaced at the next run.

Issues with an observed part (decisions of 2026-12-30):

- **The months remaining are their own model.** When some months of a target are already observed, the EOF baseline is fitted on the total of the months remaining (March to May for the March issue of the whole season, May alone for its May issue), with its own leave-one-year-out hindcast. Its forecast distribution in square-root rainfall is added to the observed total of the months past, in millimetres, and the sum is judged against the tercile boundaries of the whole target. The forecast median of the target is the observed part plus the median of the months remaining.
- **The sub-seasons follow the same rule.** A sub-season with part of it observed (February to March in the March issue, April to May in the May issue) is the observed months plus the forecast of the months remaining, judged against that sub-season's own tercile boundaries. Each sub-season keeps its own dry mask.
- **A complete sub-season is published as observed.** It is shown as a map of the observed rainfall as a percent of normal, in the colours of the outlook map, with the observed category (below, near or above normal) of each cell. It has no chances or skill layers, because nothing is forecast.
- **The calibrated C3S forecasts follow the same rule** (proposed by Claude and implemented at the user's request of 2027-01-01; awaiting review): the regression is fitted on the months remaining, the measured total is added, and the sum is judged against the tercile boundaries of the whole target; so do the multi-system mean and the hybrids built on them. The raw ensemble, the screening score before calibration, is scored on the months it forecasts only, without the measured part: it judges the system, not the months already measured.
- **The CCA benchmark follows the same rule.** For an issue with an observed part, CCA is fitted on the total of the months remaining, its forecast distribution is added to the observed total of the months past, and the sum is judged against the tercile boundaries of the whole target, exactly as for the EOF baseline (decision of 2026-12-30).
- **The site shows the latest issue.** Every issue of a season year is published; the site shows only the latest one, as each issue replaces the one before, with a menu for the whole season and the two sub-seasons.

Preliminary CHIRPS (decisions of 2026-12-30):

- **Source.** The preliminary product is the CHIRPS v3.0 global preliminary monthly GeoTIFF (`products/CHIRPS/v3.0/prelim/monthly/global/tifs/chirps-v3.0.YYYY.MM.tif` at data.chc.ucsb.edu, out on the 2nd of the following month; there is no Africa preliminary monthly file). It is cut to the domain and block-averaged to the analysis grid exactly as the final file, and kept in its own store, never mixed into the final store.
- **Where it is used.** Only for the observed months of the season year being issued, and only for a month whose final file is not yet ingested. The training years and the hindcasts use final CHIRPS only. When the final month arrives it replaces the preliminary one at the next run; an issued forecast is never recomputed.
- **Label.** A forecast or observed map that uses preliminary rainfall lists those months in its metadata (`preliminary_months`), and the site says that the rainfall of those months is a first estimate and may change; "first estimate" is the plain-language word for preliminary (proposed by Claude and implemented at the user's request of 2026-12-30; awaiting review).

## Decision-support features

Three features go beyond the standard tercile maps: a threshold chosen by the reader, analogue years, and a public scorecard. All three are built from what the pipeline already produces.

### Threshold chosen by the reader

The reader picks a rainfall threshold, and the site gives the chance that the season total falls below it or above it. This answers the question a decision is made on, which a tercile category does not.

- **Presets:** a dry season of the kind seen once in five years and once in ten years, and a wet season of the kind seen once in five years. These are the 20th, 10th and 80th percentiles of the CHIRPS record at each grid cell.
- **Custom:** any amount in millimetres, for a point or an area.
- **Source:** the calibrated forecast distribution. Ensemble regression gives its centre and width at every grid cell, so the chance for any threshold is read from it; extended logistic regression gives it directly.
- **Storage and serving:** the pipeline stores the two distribution parameters per grid cell. Preset maps are pre-rendered as tiles. A custom threshold is answered by the API for a point or an area, which is arithmetic on stored parameters, not model computation.
- **Verification:** the preset probabilities are scored in cross-validation with the Brier skill score and a reliability diagram, and are masked where there is no skill.
- **Limit:** thresholds rarer than once in ten years are not offered. The record is too short to calibrate them.
- **Use:** the probability can serve as a trigger for anticipatory action. The site shows the probability; the trigger level is the user's decision.
- **Triggers from configuration:** the presets and any trigger level are read from configuration. No organisation's trigger is built in; a partner's trigger is added under its name when it is agreed.
- **Source for the multi-system mean** (decision of 2027-01-02): the published forecast is the average of the kept systems' probabilities, so it is not one normal distribution. The pipeline stores, per cell, the centre and width in square-root rainfall of each kept system (the centre being the mean over its real-time subsets), and the chance for a threshold is the average over the kept systems of each system's normal chance. For an issue with an observed part, the measured total is stored too, and the chance is that the measured total plus the months remaining falls below the threshold.
- **Percentile years** (decision of 2027-01-02): the presets are the percentiles of 1991 to 2020, the reference period of the published tercile categories. Inside cross-validation they come from the training years only, as the tercile boundaries do.
- **Areas** (decision of 2027-01-02): custom thresholds are answered for a point (a grid cell) in this phase. Areas wait for the administrative boundary dataset (Open decisions), and then get a distribution of their own, calibrated on the area average: an area's chance cannot be taken from its cells' chances, because neighbouring cells vary together.
- **Skill** (decision of 2027-01-02): a preset map is masked where the cell's Brier skill score over the 1993 to 2016 hindcast, against climatology, is not above zero: the rule of the tercile maps.
- **Custom amount where the forecast is withheld** (proposed by Claude; decision of 2027-01-02): the API answers a custom amount only at a cell whose tercile forecast is shown. A custom amount has no skill score of its own; the tercile score judges the whole distribution the chance is read from. The answer is withheld elsewhere, with a code, and amounts outside the cell's 10th to 90th percentiles of 1991 to 2020 are refused with a code.
- **Check of the stored parameters** (proposed by Claude; decision of 2027-01-02): inside cross-validation the stored centres and widths must give back the multi-system hindcast's tercile probabilities (to 1e-5, the rounding of the float32 stores; each system against its own fold boundaries). For a published forecast the largest difference at the tercile boundaries is recorded: each system's published probabilities are the mean over its real-time subsets, while the stored centre is the mean centre, as decided, so the two differ a little (0.2 to 0.8 percentage points for the 2026 demonstrations).
- **Reliability above one half** (decision of 2027-01-02): in the hindcast the preset chances above 0.5 were too cautious: such events happened more often than the chance said. About 1% of the cases lie there, and 24 hindcast years are too few to fit a recalibration without overfitting, so the chances are not recalibrated for now; their reliability is published. This is revisited once the scorecard holds a few issued seasons: if high chances keep coming true more often than stated, a recalibration fitted inside cross-validation is added then.

### Analogue years

Each issue lists the past years whose ocean and atmosphere looked most like this year, and shows what the Belg rains did in those years. A reader who does not think in probabilities often remembers a year.

- **Similarity:** the distance between this year's standardised predictor values and those of each past year, with each predictor weighted by its weight in the fitted model, so the analogues agree with what drives the forecast.
- **Trend removed:** the long-term warming trend is taken out of the SST predictors first. Otherwise the method would always pick recent years.
- **Direction of ENSO:** whether ENSO is strengthening or weakening is part of the comparison, because two years with the same Niño 3.4 value can give different seasons.
- **Shown:** the five closest years are computed and the three closest are shown, with the observed CHIRPS map of each and how they ended: dry, normal or wet.
- **Framing:** analogues illustrate the forecast and do not replace it. Where they disagree with the forecast or with each other, the page says so plainly; disagreement is a sign that the forecast is uncertain.
- **Check:** a forecast built from the analogue years alone is scored in cross-validation, with the target year left out. If it has no skill, the feature is labelled as illustration only.
- **Weights** (decision of 2027-01-02): the published forecast has no predictors, so the weights are those of the EOF baseline fitted for the same target and issue. A predictor's weight is the size of its effect on the forecast map, the root of the sum of its squared lasso coefficients over the principal components kept; a predictor the lasso dropped counts for nothing.
- **Direction of ENSO** (decision of 2027-01-02): the change in Niño 3.4 over the three months before the predictor month. Only years whose Niño 3.4 changed in the same direction are candidates, and the closest of them by weighted distance are the analogues. It always counts, even where the lasso dropped Niño 3.4.
- **Analogue forecast for the check** (decision of 2027-01-02): at each cell, one is added to each category's count among the five analogues, (n + 1) / 8, so that no category gets a zero chance.
- **Skill** (decision of 2027-01-02): the analogues are labelled illustration only for a target and issue where the analogue forecast's country RPSS, leave-one-year-out over 1981 to 2026, is not above zero.
- **Shown without skill** (decision of 2027-01-02): analogues labelled illustration only are still shown, after the forecast, with the label and the plain sentences on agreement. Readers remember years, and the label says how far to rely on them.
- **Predictor values in the scheduled run** (decision of 2027-01-02): each scheduled run downloads the ERSST and ERA5 values of the months the index table lacks up to the predictor month (download list, section 9) and adds them to the table, so that every scheduled forecast has its analogue years. The table's earlier months are kept as they were: they are the values the hindcasts used.
- **Distance** (proposed by Claude; decision of 2027-01-02): the length of the weighted difference of the standardised predictors, the square root of the sum over predictors of (weight times difference) squared: the size of the difference the two years' predictors make to the forecast map. Ties go to the earlier year.
- **How an analogue year ended** (proposed by Claude; decision of 2027-01-02): the area-weighted mean of the whole target's total over the forecast area, against the terciles of the same mean over the tercile reference period (1991 to 2020). Its map is the whole target's total as a percent of the reference median, in the colours of the outlook map. For an issue with months already measured, the analogue years show the whole target, and the check scores the analogue forecast of the whole target, without the measured part.
- **Agreement** (proposed by Claude; decision of 2027-01-02): the three years shown agree when all three ended the same way. They agree with the forecast when at least two of them ended in the category that is most likely in the forecast's area-weighted mean probabilities over the cells with a reliable forecast.
- **Years with no known ENSO direction** (proposed by Claude; decision of 2027-01-02): the ERSST record here starts in December 1980, so the change in Nino 3.4 before 1981 is not known for the January to March issues. Such a year is neither a candidate nor checked; the check then covers 1982 to 2026 for those issues. ERSST for September to November 1980 (three files, NOAA, no account, download list section 9) was fetched on 2027-01-02, so the January to March issues now know the direction of 1981 too.
- **Folds of the check** (proposed by Claude; decision of 2027-01-02): each fold's EOF baseline fit is made again on the training years, with the number of components its hindcast's inner loop chose, which is read from the hindcast; the fit must keep the same predictors as the hindcast's. A demonstration of the last year of the record uses its hindcast fold the same way, since it was trained on the same years.

### Public scorecard

After each season ends, every forecast that was issued is compared with what was observed, and the result is published, misses included.

- **Archive:** each forecast is stored unchanged at the moment it is issued, with its issue date and model version. It is never recomputed, and the scorecard reads only this archive.
- **When:** a scheduled run after the season, once final CHIRPS for the last month is available.
- **Shown per issue and target:** the forecast map beside the observed category map, and the share of the area where the most likely category occurred.
- **Running record:** the ranked probability skill score and the reliability of the issued forecasts, accumulated over the seasons, kept separate from the hindcast skill.
- **Plain summary:** one sentence per season, such as how often the outcome called most likely was the one that occurred.
- **Demonstrations** (decision of 2027-01-02): while "issued" is switched off there is no issued forecast to score. The scorecard is built for issued forecasts, and the demonstrations are scored in a separate record, always labelled "demonstration, not issued", and never mixed with the issued record or its running totals.
- **What is scored** (proposed by Claude; decision of 2027-01-02): the cells where the forecast was shown (a reader was told nothing at a grey cell), against the whole target's final CHIRPS total and the tercile boundaries the forecast was published with; preliminary CHIRPS is never used. Scores: the area-weighted share where the most likely category occurred, the RPSS against a third each, and the reliability of the below and above probabilities in ten bins. An issued entry, once written, is kept as it is; the demonstration record is scored afresh each run.
- **When, with the approved downloads** (proposed by Claude; decision of 2027-01-02): the scheduled run scores at every issue whatever the final CHIRPS can score. With the monthly downloads of section 8 of the download list alone, the final CHIRPS reaches May only at the next January issue.
- **A scorecard run after the season** (decision of 2027-01-02): a scheduled run on the 16th of the second month after a season's last month (July for Belg) downloads the final CHIRPS months still missing, adds them to the store and scores. The month follows from the season's configuration. Its downloads are section 10 of the download list (approved 2027-01-02).
- **The maps side by side** (proposed by Claude; decision of 2027-01-02): the scorecard page shows one scored forecast at a time, chosen from a menu: its outlook map (expected rainfall as a percent of normal, with its grey cells), read from the archived forecast's files, beside the map of the category that happened. One pair at a time, because a page can hold only a few live maps.

## Validation

Every step that looks at the data sits inside the cross-validation loop. Skill is inflated if predictor selection is done once on the full record.

- **Design:** leave-one-year-out cross-validation. For each held-out year the trend removal, the standardisation, the EOF analysis, the predictor selection and the regularisation strength are recomputed from the remaining years.
- **Benchmarks:** climatology first, then the EOF baseline for every later stage.
- **Reporting:** skill maps for the three targets, with area averages for the whole country and for each rainfall regime. The statistical model is scored over 1981 to 2026 and also over the 1993 to 2016 subset, the common period with C3S. The subset scores use the same leave-one-year-out hindcast, scored on those 24 years only; the model is not refitted on the subset (decision of 2026-12-24).
- **Deterministic scores:** computed in square-root rainfall, from the forecast centre and the observed square-root total; the climatology of the RMSE skill score is the training-year mean (decision of 2026-12-24).
- **Area averages:** for the ranked probability and RMSE skill scores, the errors of all cells are summed, weighted by the cosine of latitude, before the score is formed; the anomaly correlation is the weighted mean of the cell values; ROC areas and reliability diagrams pool all cells and years (decision of 2026-12-24).
- **Where skill is absent:** a cell has no reliable forecast where the cross-validated ranked probability skill score of the same model, target and issue, over the whole record, is zero or below. Such a cell is drawn grey, as "No reliable forecast", in every forecast map, and its forecast values are withheld from the published files and the point queries; its skill score is still shown (decision of 2026-12-25). The mask of the published forecast is the skill of the published model: for the multi-system mean, its leave-one-year-out RPSS over its whole hindcast, 1993 to 2016, and for an issue with an observed part its `rpss_added` (proposed by Claude and implemented at the user's request of 2027-01-01; awaiting review).
- **Skill when part of the target is measured** (proposed by Claude and implemented at the user's request of 2026-12-30; awaiting review): an issue with an observed part is also scored against a reference that knows the months already measured: for each held-out year, the measured months of that year plus the months remaining of each training year, judged against that year's tercile boundaries. The RPSS against it, `rpss_added`, measures what the forecast adds. It is the score of the skill mask and of the reliability text for such an issue; the RPSS against plain climatology is still reported, for comparison with other centres. A cell where the reference is right with certainty in every year has no `rpss_added` and is grey.
- **Deterministic centre with an observed part** (proposed by Claude and implemented at the user's request of 2026-12-30; awaiting review): the square root of the measured part plus the square of the forecast centre of the months remaining, clipped at zero: √(known + max(centre, 0)²).
- **Independent check:** repeat the scores against ENACTS where it is available.

| Forecast type | Metric | What it shows |
| --- | --- | --- |
| Deterministic | Anomaly correlation at each grid cell | Whether year-to-year variation is captured |
| Deterministic | Root mean square error skill score against climatology | Size of the error relative to no forecast |
| Probabilistic | Ranked probability skill score | Overall quality of the tercile probabilities |
| Probabilistic | ROC area for below and above normal | Ability to separate dry and wet seasons |
| Probabilistic | Reliability diagram | Whether forecast probabilities match observed frequencies |

## Workflow

The statistical baseline is finished and scored before any dynamical data is brought in.

1. Define the domain and the dry-cell mask on the 0.25 degree grid, and build the CHIRPS whole-season, February to March and April to May rainfall fields for 1981 to 2026.
2. Build the predictor indices and fields from NOAA SST and ERA5 for the same years.
3. Fit and cross-validate the EOF baseline for the three targets. Record the skill maps.
4. Download the C3S hindcasts for 1993 to 2016. Screen each system and calibrate the ones retained.
5. Add the ECMWF forecast SST predictor set, trained on the hindcast.
6. Build the hybrid and compare it with the baseline and with each calibrated system.
7. Optionally train the U-Net on the hindcast members and compare it with the published forecast.
8. Produce the forecast maps for the coming Belg season, with the skill maps beside them.

## System architecture and deployment

All heavy computation runs in a scheduled monthly pipeline, and the API only serves results that are already computed. The forecast changes once a month, so nothing is calculated on request.

| Component | Platform | Responsibility |
| --- | --- | --- |
| Pipeline | GitHub Actions, scheduled monthly | Download new data, update the analysis stores, run the models, write the forecast and skill maps |
| Storage | Cloudflare R2, S3-compatible object storage | Hold the analysis data as Zarr, the final maps as COG and the map tiles as PMTiles |
| API | FastAPI on Render | Serve metadata and point queries from the stored outputs; no model computation |
| Frontend | Vercel | Next.js app that displays the forecast and skill maps |

The split exists because the Render instance has little memory and short request timeouts. Opening CHIRPS and C3S files with xarray and computing EOFs inside a request would exhaust both.

1. The pipeline runs on the 11th of each month from January to May, after the C3S release, and appends the new month to the stores.
2. It fits the models, produces the maps for the three targets and their skill maps, and writes them to R2.
3. The frontend reads the map tiles straight from R2 and asks the API only for metadata and point values.
4. The frontend pages are static and are rebuilt only when a new forecast is published.

- The Climate Data Store key and the R2 credentials are kept as GitHub Actions secrets and Render environment variables, never in the repository.
- **Seed of the stores** (decision of 2027-01-02): this project's own derived stores that the published forecast needs are uploaded once from the laptop to R2: the C3S rainfall stores, the CHIRPS store and its preliminary store, the country, dry-cell and regime masks and the national boundary file. Each monthly run downloads them from R2, adds the new month and writes them back. The read-only folders of other projects are never copied.
- **Status of scheduled forecasts** (decision of 2027-01-02): the scheduled run publishes with the status "demonstration", and the site keeps its "Demonstration only" banner. The "issued" status, with its archive written once and never recomputed, is built but switched on only by a later decision.
- **Monthly downloads** (decision of 2027-01-02): for the season year and the start month of the issue only, the C3S rainfall of each configured system and the CHIRPS months of the season year already past (final where published, otherwise preliminary). The list is written in `docs/download_list.md`, with the requests and sizes, and read before the first scheduled run.
- **Two buckets** (proposed by Claude and implemented at the user's request of 2027-01-02; awaiting review): R2 makes a whole bucket public or none of it, so the state (`R2_BUCKET`) stays in a private bucket and the published forecasts are at the root of a public one (`R2_PUBLIC_BUCKET`), read by the site and, with a read-only key for that bucket alone, by the API.
- **A system that is late** (proposed by Claude and implemented at the user's request of 2027-01-02; awaiting review): the run on the 11th publishes an issue only when every configured system has its forecast of the year; otherwise the issue waits, the previous forecast stays published, and the runs on the 13th and the 15th try again. On the 15th (`published.wait_for_systems_until_day`) the issue is published with the systems present, and each missing one is recorded in the forecast's metadata. An issue already published with every system is not run again.
- **A change of system version** (proposed by Claude and implemented at the user's request of 2027-01-02; awaiting review): the run keeps the configured version, whose hindcast the calibration was fitted on, while the Climate Data Store offers it, and reports on the run's page any other version a centre offers. A new version needs its own hindcast download and refit, so it is changed only by a decision; a centre that no longer offers the configured version is left out of the issue, and the run says so.
- **Site check** (proposed by Claude and implemented at the user's request of 2027-01-02; awaiting review): after a run that published, the workflow builds the site from the public bucket, as Vercel does, starts the API on R2, and runs the Playwright checks and screenshots of the site; the screenshots are kept with the run.
- U-Net training does not run in the pipeline. It is run offline and only its trained weights are used.

## Packages, file formats and caching

xarray stays as the core data library; speed comes from chunked reads, cloud-native formats and caching at three levels.

| Layer | Tool | Use |
| --- | --- | --- |
| Data handling | xarray with dask | Lazy, chunked reads so memory does not fill |
| C3S download | cdsapi | Retrieve hindcasts and forecasts from the Climate Data Store |
| EOF analysis | xeofs | EOF and related decompositions, works with dask |
| Regression | scikit-learn | Ridge, lasso and the cross-validation loop |
| Verification | xskillscore | Correlation, ranked probability and ROC scores |
| Map tiles | TiTiler | Optional: on-demand tiles for layers that are not pre-rendered |
| API | FastAPI | Endpoints over the stored outputs |
| Frontend data fetching | React Query | Client-side caching of API responses |

Two file formats are used.

- **Zarr** for the analysis stores: CHIRPS, the C3S hindcasts and the predictor fields are converted once from NetCDF and GRIB.
- **COG** for the final forecast and skill maps, as the master raster that tiles and point values are taken from.

Caching works at three levels.

- **Pipeline:** the Zarr stores persist between runs and only the new month is appended. Nothing is downloaded twice.
- **Delivery:** the Cloudflare CDN sits in front of R2 with a long cache lifetime. Output paths include the forecast issue month, so a new forecast is a new path.
- **Frontend:** React Query keeps responses in the browser.

### Performance packages and installation

NumPy and xarray stay as the base; speed comes from the packages around them and from vectorised code. No GPU is needed, because the data is small.

| Area | Package | Why it is faster |
| --- | --- | --- |
| Array reductions | bottleneck | Faster means and NaN-aware statistics; xarray uses it automatically once installed |
| Grouped statistics | flox | Faster groupby, for example monthly climatologies |
| Custom loops | numba | Compiles a loop that cannot be vectorised |
| NetCDF reading | h5netcdf | Faster engine for `xarray.open_dataset` |
| GRIB reading | cfgrib | Slow, so each GRIB file is read once and converted to Zarr |
| Object storage | obstore, with s3fs | Fast reads and writes to R2 |
| Tables | polars | Faster than pandas for tabular data |
| Point queries | duckdb over Parquet | Optional: point values pre-extracted to Parquet, if reading them from the COG proves slow |
| API responses | orjson | Faster JSON serialisation in FastAPI |
| Environment and linting | uv, ruff | Fast installs and fast lint checks |

The environment is created with uv, with Python 3.12.

```
pip install uv
uv venv --python 3.12
uv add xarray dask zarr netcdf4 h5netcdf numpy pandas bottleneck flox numba
uv add cfgrib eccodes cdsapi
uv add xeofs scikit-learn xskillscore
uv add rioxarray rasterio obstore s3fs
uv add polars duckdb pyarrow pyyaml python-dotenv
uv add --dev pytest ruff
uv sync
```

- The API installs separately and stays slim: fastapi, uvicorn, orjson, s3fs, and duckdb only if the Parquet point queries are used.
- **Vectorised regression:** the ridge fit is not looped over grid cells with scikit-learn. Ridge has a closed-form solution, so it is solved for all grid cells at once in NumPy. scikit-learn is used for lasso and logistic regression on the principal components and the pooled zones.
- **Regridding:** xarray `coarsen` and `interp` are enough for this grid. xESMF is a fallback only, and it needs a conda-forge install.
- Versions are not pinned by hand. uv records the resolved versions in `uv.lock`, which is committed.

## Frontend

The frontend is a Next.js app on Vercel with static pages and a map that reads its tiles directly from R2. The map therefore never waits on the API.

| Concern | Tool | Use |
| --- | --- | --- |
| Framework | Next.js, on React | Static pages, rebuilt when a new forecast is published |
| Map | MapLibre GL | WebGL map rendering that stays smooth with several raster layers |
| Map tiles | PMTiles on R2 | Raster tiles pre-rendered by the pipeline into one file per layer, read by MapLibre through range requests |
| Data fetching | TanStack Query | Caches API responses in the browser |
| Styling | Tailwind CSS | Layout and components |
| Charts | Recharts or ECharts | Probability and time series charts |

- The map component is lazy-loaded, so the page content appears first and the map follows.
- The R2 bucket needs a CORS rule that allows the frontend origin, or the browser cannot read the tiles.
- The Render instance can be slow to wake. Pages and map tiles do not depend on it; only point queries do.
- **Where the pages get the forecast** (decision of 2026-12-25): the static pages are built from the catalog and the forecast metadata read straight from the published store, the same place as the tiles. The browser asks the API only for point values.

### Choosing country, season and language

The reader chooses a country, then a season, then a language, from menus in the header. Each choice is kept in the page address, so a link opens the same view.

1. **Country.** Ethiopia at launch; other East African countries appear as they are added.
2. **Season.** The seasons available for that country. For Ethiopia: Belg at launch, then Kiremt and Bega. For Kenya: the long rains and the short rains.
3. **Language.** The languages listed under Languages.

- The country and season lists come from the configuration and the published forecasts, so a new country or season appears without a change to the frontend code.
- A country or season with no published forecast is not offered.
- The site opens on the season currently being forecast for the country the reader chose last.

### Landing page

The site opens on a landing page that states the current Belg outlook in one screen and leads into the map. It is a static page, and its content comes from the same forecast metadata as the map, so it updates itself with every monthly issue.

| Section | Content |
| --- | --- |
| Hero | One headline that says what the site is, the issue month of the current forecast, a preview of the latest forecast map, and one button that opens the full map |
| Latest outlook | One headline card for the whole season and two smaller cards for its parts: the share of the country where each category is most likely |
| About the system | Two or three sentences: what is forecast, for which areas, and that it is updated every month from January to May |
| What the maps show | A short list of the map features, each with one line of explanation |
| Data sources | One line per source that says what is taken from it |
| Method in brief | Three plain steps, with a link to the full methodology |
| How reliable it is | A plain statement of where the forecast has skill and where it does not, with a link to the skill maps |
| Footer | Link to the methodology, the issue date and the date of the next update |

The explanatory sections are written for a reader who is not a climate scientist: short sentences, no jargon, and no more than about 60 words per section. Technical terms such as EOF, tercile or calibration are not used on the landing page; the full methodology is one link away.

**What the maps show**

- **Rainfall outlook:** whether the season is expected to be drier or wetter than usual, and by how much.
- **Chances map:** the chance of a drier, a normal or a wetter season at each place.
- **Reliability map:** how well the forecast has done in past years. Places where it cannot be trusted are greyed out.
- **Season so far:** rain already observed this season, joined to the forecast for the months still to come.
- **Your location:** tap any place to read its values.
- **Choices:** switch between the whole season, its two parts, and the monthly updates.
- **Your threshold:** the chance that the season brings less, or more, rain than an amount you choose.
- **Similar past years:** the years that looked most like this one, and what the rains did then.
- **Scorecard:** how past forecasts compared with what happened, misses included.

**Data sources**

| Source | What is used |
| --- | --- |
| CHIRPS | Observed rainfall since 1981 |
| C3S, the Copernicus Climate Change Service | Seasonal forecasts of rainfall and ocean temperature from international climate models |
| NOAA | Observed ocean surface temperatures |
| ERA5 | Observed winds and air pressure |

**Method in brief, draft text**

1. We learn from the past. More than 40 years of rainfall records are compared with ocean temperatures and winds in the month before each forecast.
2. We add forecasts from international climate models and correct them against the rainfall that was actually observed.
3. We combine the two and give the result as the chance of a drier, normal or wetter season, and we show where the forecast should not be relied on.

The look is modern and restrained.

- Large, clear type, generous white space, and a neutral palette with one accent colour.
- Light and dark themes.
- Rainfall colours follow the climate convention, brown for dry through green for wet, in a palette that is safe for colour-blind readers.
- Built for phones first. Many readers are on a phone and a slow connection, so the page stays light: no video, no large hero image, images sized and compressed.
- Motion is limited to small transitions and is switched off when the reader's device asks for reduced motion.
- Text contrast meets accessibility guidelines, and every map image has a text description.

### Landing page design requirements

These values are the default design. They are defined once as theme tokens in the Tailwind configuration and never typed into components.

| Token | Light theme | Dark theme | Use |
| --- | --- | --- | --- |
| Background | `#FAFAF7` | `#0E1512` | Page background |
| Surface | `#FFFFFF` | `#16201C` | Cards, header |
| Text | `#14201B` | `#E8EFEA` | Headings and body |
| Muted text | `#55635C` | `#9DB0A6` | Captions, secondary text |
| Border | `#E2E6E0` | `#26332D` | Card and section lines |
| Accent | `#0F766E` | `#2DD4BF` | Buttons, links, active states |
| Wetter | `#0F766E` | `#2DD4BF` | "Wetter than usual" label |
| Normal | `#6B7280` | `#9CA3AF` | "Near normal" label |
| Drier | `#B45309` | `#F59E0B` | "Drier than usual" label |
| No reliable forecast | `#C9CFCB` | `#3A4741` | Greyed-out areas |

- **Map colours:** the rainfall outlook uses the ColorBrewer BrBG brown-to-green scale. It shows the forecast median as a percent of the median of the tercile reference period, 1991 to 2020 (decision of 2026-12-25). Each chances map uses a single-colour scale from light to dark. Every map has a legend with units.
- **Map classes and colours** (decision of 2026-12-25), set in `config/maps.yaml`:
  - outlook: breaks at 50, 70, 85, 95, 105, 115, 130 and 150 % of normal, in the nine BrBG classes;
  - chances maps: breaks at 0.35, 0.40, 0.45, 0.50 and 0.60; browns for below normal, purples for near normal (grey already means "No reliable forecast"), blue-greens for above normal;
  - skill: breaks at 0.05, 0.10, 0.20 and 0.30, in ColorBrewer Blues.
- **Map signals besides colour** (decision of 2026-12-25):
  - "No reliable forecast" cells keep the grey fill and carry a hatch on top, because the grey is too close to the light classes of every scale to stand on colour alone;
  - cells outside the season (too dry) are transparent, with a thin outline and the legend entry "Outside the season (too dry)";
  - the map layers keep the same colours in both themes, with the light-theme grey; the page around the map follows the theme.
- **Map base** (decision of 2026-12-25): no basemap. The map shows the page background, the forecast layers and the national border, taken from the same geoBoundaries ADM0 polygon as the model's country mask and credited on the map (ODbL).
- **Colour is never the only signal.** A category always carries its word, and an icon where space allows.

| Element | Requirement |
| --- | --- |
| Typeface | Inter for Latin text and Noto Sans Ethiopic for Amharic and Tigrinya, self-hosted through the Next.js font loader |
| Type sizes | Hero headline 32 px on phones and 52 px on desktop; section headings 24 to 32 px; body 16 to 18 px with line height 1.6 |
| Numbers | Tabular figures for probabilities and dates |
| Layout | Content width up to 1120 px, centred; one column on phones, up to four cards across on desktop |
| Spacing | 8 px base unit; 56 px between sections on phones and 96 px on desktop |
| Cards | 12 px corner radius, 1 px border, no heavy shadow |
| Header | Site name, links to Outlook, Maps, Method and Data, theme switch, language switch; stays at the top while scrolling |
| Buttons | One filled primary button per screen; secondary actions are text links |
| Outlook card | Part of season, the categories in words with their colours, and a bar showing the share of the country in each |
| Icons | One line-icon set throughout, Lucide |
| Breakpoints | 640 px and 1024 px |

| Quality target | Requirement |
| --- | --- |
| Speed | Lighthouse mobile performance score of 90 or more; largest content visible within 2.5 seconds on a mid-range phone |
| Page weight | First load under about 500 KB, not counting the interactive map |
| Accessibility | WCAG AA: text contrast of at least 4.5 to 1, checked with a contrast tool for both themes; visible keyboard focus; full keyboard use |
| Sharing | Page title, description and a preview image made from the latest forecast map |
| States | A clear message when the forecast is not yet published or the data cannot be loaded |

### Languages

The whole site works in five languages: English, Amharic, Afaan Oromo, Tigrinya and Somali. This covers the landing page, the map page, the legends and the messages.

- **Switching:** a language menu sits in the header. The choice is remembered on the device, and each language has its own address, so a link opens in the language it was shared in.
- **No text in components:** every piece of interface text lives in a translation file per language. Nothing readable is typed into a component.
- **Codes from the API:** the API returns codes for sub-seasons and categories, never display text. The frontend turns a code into words in the reader's language.
- **Review before a language goes live:** the climate terms of each language are reviewed by a native speaker with a meteorology background. A machine translation is only a draft and is marked as one, and a language that has not been reviewed is not offered in the menu.
- **Order:** English and Amharic come first. Afaan Oromo, Tigrinya and Somali are switched on as their translations pass review.
- **Scripts and type:** Amharic and Tigrinya are set in Noto Sans Ethiopic with slightly more line height. Afaan Oromo and Somali use the Latin script and Inter. Every screen is checked in each language, because line lengths differ.
- **Calendar:** the Amharic version shows dates in the Ethiopian calendar. The English version uses the Gregorian calendar.
- **Numbers:** percentages and rainfall amounts use the same numerals in every language.
- **Library:** a Next.js internationalisation library, proposed before it is added.

## Sub-seasonal MJO module (phase 2)

A within-season outlook for the next one to three weeks is added after the seasonal system works. It is a separate module and is never mixed into the seasonal regression.

- **Method:** composites. For February to May, build CHIRPS rainfall anomaly maps for each of the eight MJO phases of the RMM index, by pentad or dekad.
- **Each week:** take the current MJO phase and its forecast for the next two weeks, and show the matching composite map.
- **Weak MJO:** when the amplitude is weak, the module reports no signal.
- **Schedule:** its own pipeline, run weekly. Lead time stops at three weeks.
- **Order:** work on this module does not start until the seasonal forecast is running end to end.

## Pasture outlook for pastoral areas (later phase)

A later phase turns the rainfall forecast into a pasture outlook for the pastoral and agro-pastoral rangelands, where the question people ask is whether there will be grazing.

- **Area:** every rangeland area in the country, taken from a land-cover mask and not from a list of named zones: Borena, the Somali region, Afar, South Omo and the lowlands of Guji and Bale. The outlook is shown only where the rainfall and pasture relation holds for the season. For Belg that is mainly the south and southeast, where it brings the main rains; Afar depends mostly on the Kiremt rains and is served better when that season is added.
- **Method:** at each grid cell, the past relation between season rainfall from CHIRPS and vegetation greenness from satellite NDVI, with vegetation following rainfall by about one month. The rainfall forecast distribution is passed through that relation.
- **Output:** a map of the chance that pasture is below normal.
- **Verification:** the pasture outlook is cross-validated on its own, because two uncertain steps are stacked. It is masked where it has no skill.
- **Limit:** the system shows the pasture outlook only. Advice on when to sell or move animals is written by livestock specialists, not generated by the system.
- **Order:** it follows the decision-support features and the MJO module, and does not start until the seasonal system is running end to end.

## Further outlooks for pastoral areas (later phase)

Three more outlooks serve the rangeland areas, alongside the pasture outlook. Each one is shown relative to the normal of its own place. The site never ranks places against each other or shows where conditions are better, because that can draw herds to one area and feed conflict.

### Risk of consecutive poor seasons

One poor season rarely breaks pastoral livelihoods; a run of them does. This outlook gives the chance that the coming season is the second, third or later poor rainy season in a row.

- **Method:** the rainy seasons already past are classed from observed CHIRPS, and the current forecast gives the chance that this season is poor too. Where the last seasons were poor, that chance is the chance of the run continuing.
- **Seasons counted:** every rainy season of the place, so in the south and southeast both the March to May and the October to December rains count.
- **Definition of poor:** the below-normal category by default, read from configuration.
- **Cost:** no new model. The observed part is fact, and the forecast part carries the skill and the mask of the seasonal forecast.
- **Order:** this is built first of the pastoral outlooks, because it needs only what already exists.

### Water availability

This outlook gives the chance that surface water for livestock, ponds and water points, recharges less than normal.

- **Method:** a simple seasonal water balance, forecast rainfall minus potential evapotranspiration. Evapotranspiration comes from the C3S temperature forecast through a temperature-based formula.
- **Data added:** C3S temperature forecasts and hindcasts, calibrated against ERA5.
- **Verification:** against the satellite-based record of water point levels kept by USGS and FEWS NET in the Water Point Viewer, which has a version set up for Ethiopia, and cross-validated on its own.
- **Limit:** it is an index of recharge, not a volume, and says nothing about boreholes or deep wells.

### Heat stress for livestock

This outlook gives the chance of more heat stress than normal for livestock during the season.

- **Method:** a temperature and humidity index from the C3S forecasts of temperature and dew point, calibrated against the same index from ERA5.
- **Classes:** the stress thresholds for each kind of animal are read from configuration and set with livestock specialists.
- **Limit:** a seasonal forecast gives monthly means, so this shows whether the season leans hotter and more humid than normal, not the timing of single hot spells.

## Explanation panel and automatic bulletin (later phase)

A later phase explains each forecast and drafts a short bulletin from it. Both use only the numbers the forecast already holds.

### Why the forecast says what it says

- **Content:** for each issue, the predictors that pushed the forecast towards drier or wetter, and by how much, for the whole country and for each rainfall regime.
- **Source:** the terms of the fitted regression, each predictor's weight times its current value, carried through the EOF patterns to the map.
- **Wording:** one plain sentence per main driver, for example that the western Pacific is pushing the south towards a drier season.
- **Check:** the contributions shown add up to the forecast anomaly. A predictor the model dropped is never named as a cause.

### Automatic bulletin

- **Content:** a short bulletin per zone, in the five languages, covering the outlook, its reliability there, and the main driver.
- **Method:** a language model drafts the text from a structured table of the forecast numbers for that zone and from nothing else.
- **Guardrails:** every number in the text is checked automatically against the table, and a bulletin that fails the check is not published. The bulletin states no fact that is not in the table and gives no advice on planting, selling or moving animals.
- **Review:** a person approves each bulletin before it is published, and the non-English versions are reviewed by native speakers until the wording is trusted.
- **Label:** each bulletin is marked as drafted automatically from the forecast.
- **Order:** this is the last phase, after the pasture outlook.

## Development plan

The system is built with Claude Code in phases. Each phase has tests and ends with a written report in a fixed format: what was built, the test results with real numbers, the evidence, every deviation from this methodology, open questions, and what was not done. The report is reviewed against this plan before the next phase starts. The repository layout and the Python environment are set out in the CLAUDE.md file that sits beside this methodology in the repository.

1. Inventory the data already on the laptop. No downloads in this phase.
2. Ingest the data and convert it to Zarr on the analysis grid.
3. Build the EOF baseline for one target: the whole season, February to May.
4. Cross-validate that target and produce its skill maps.
5. Complete one end-to-end slice for that target: COG output, API endpoint, map on the frontend.
6. Extend to the two sub-seasons and to the five monthly issues.
7. Add C3S screening, bias correction, calibration and the hybrid.
8. Move the run to the scheduled pipeline on GitHub Actions with R2 storage, archiving every issued forecast unchanged.
9. Add the decision-support features: threshold probabilities, analogue years and the scorecard.
10. Build the MJO module.
11. Build the pastoral outlooks: consecutive poor seasons first, then pasture, water and heat stress.
12. Build the explanation panel and the automatic bulletin.

Most prerequisites are already in place.

| Item | Status |
| --- | --- |
| Climate Data Store account and API key | In place. The licences of the seasonal datasets must be accepted on the Climate Data Store site, or downloads fail |
| CHIRPS data | Already downloaded on the laptop, in another project's folder |
| C3S data | Already downloaded on the laptop, in another project's folder; coverage to be checked |
| R2 bucket and access keys | To set up |

The existing data is used where it is.

- It is not copied into the repository. Its folders are given through environment variables and are treated as read-only.
- The inventory checks that CHIRPS is complete from 1981, and lists which C3S systems, start months, hindcast years and ensemble members are present. Start months January to May over 1993 to 2016 are required.
- The laptop data serves development and the hindcast. The scheduled pipeline cannot see the laptop, so the prepared Zarr stores are uploaded to R2 once, and after that only the new month is downloaded.
- A small test dataset, a few years on a coarsened grid, is kept in the repository so the tests run quickly.

## Build order and safeguards

The system is built end to end for one target first, and it shows its skill honestly.

- **Start small:** one target, the whole season, and one model, working from data download to the map on the frontend. The sub-seasons and further models are added only after that works.
- **Show skill honestly:** Belg skill is low in many areas. Where cross-validated skill is absent, the map is masked or shows climatology.
- **Benchmark against official forecasts:** compare with the seasonal forecasts of ICPAC and the Ethiopian Meteorological Institute, not only with climatology. The comparison uses the whole-season target, which is what those centres issue.
- **Track model versions:** C3S systems change version, and the hindcast changes with them. Record which system version and hindcast each calibration was fitted on, and refit when the version changes.
- **Handle failures:** Climate Data Store downloads can be late or fail. The pipeline sends an email alert on failure, and the previous forecast stays published until the new one is complete.

## Open decisions

These points are not yet fixed and change the details above.

- [x] Observed SST product: ERSST v5 (decided 2026-12-22).
- [x] Level of the upper-level jet wind: 200 hPa (decided 2026-12-22).
- [x] C3S systems for the screening: the current system of each centre per start month, ten in all; rainfall from every system, SST from ECMWF only (decided 2026-12-30).
- [x] Statistical part of the published hybrid: CCA, for every target and start month (decided 2027-01-01).
- [ ] Published forecast: the multi-system mean, not a hybrid, for every target and start month (proposed by Claude and implemented at the user's request of 2027-01-01; awaiting review).
- [ ] Real-time ensembles larger than the hindcast: subsets of the hindcast size, probabilities averaged over 100 subsets (proposed by Claude and implemented at the user's request of 2027-01-01; awaiting review).
- [x] Threshold details: a custom amount only where the tercile forecast is shown; the parameter check and the recorded difference at the tercile boundaries; no recalibration above one half for now (decided 2027-01-02).
- [x] Analogue details: the distance, how an analogue year ended, the agreement codes, the years with no known ENSO direction, the refitted folds; shown with the label where they have no skill (decided 2027-01-02).
- [x] Scorecard details: only the cells where a forecast was shown; one pair of maps at a time, the outlook map beside the observed category; a scorecard run in the second month after the season (decided 2027-01-02).
- [x] Monthly predictor downloads for the scheduled run (ERSST and ERA5 of the predictor month), and ERSST for September to November 1980 for the ENSO direction of 1981: section 9 of docs/download_list.md (approved 2027-01-02).
- [x] Final CHIRPS for the scorecard run after the season: section 10 of docs/download_list.md (approved 2027-01-02).
- [ ] Real-time members of a lagged ensemble: only those started within the hindcast members' lags (proposed by Claude and implemented at the user's request of 2027-01-02; awaiting review).
- [ ] Storage: a private state bucket and a public bucket for the published forecasts (proposed by Claude and implemented at the user's request of 2027-01-02; awaiting review).
- [ ] A system late for the issue: wait until the 15th, with retries on the 13th and 15th, then publish with the systems present (proposed by Claude and implemented at the user's request of 2027-01-02; awaiting review).
- [ ] A change of system version: reported, never followed automatically (proposed by Claude and implemented at the user's request of 2027-01-02; awaiting review).
- [ ] Calibration details not in the text before: square root before the ensemble mean, only slope and width pooled, seven ELR thresholds, the observed-part rule for the calibrated forecasts (proposed by Claude and implemented at the user's request of 2027-01-01; awaiting review).
- [x] Reference period for the tercile categories: all training years inside cross-validation; a fixed 1991 to 2020 for the published forecast (decided 2026-12-22).
- [ ] Access to ENACTS from the Ethiopian Meteorological Institute.
- [ ] Whether to run the U-Net stage at all.
- [x] Pooling units for the calibration: neighbouring cells, a 5 by 5 window (decided 2026-12-30).
- [x] Where extended logistic regression replaces the ensemble regression: nowhere (decided 2027-01-01).
- [x] ECMWF forecast SST predictor set: its own EOF model of the six SST indices, means of the months still to come, detrended, on 1993 to 2016 (decided 2027-01-01).
- [ ] Forecast SST model: a recorded comparison only, not part of a hybrid (proposed by Claude and implemented at the user's request of 2027-01-01; awaiting review).
- [x] Mask thresholds: 50 and 25 millimetres kept after review of the first mask map, including the February to March cells in the southeast; a zero lower tercile means exactly zero (decided 2026-12-23).
- [x] National boundary for the country mask of the model: geoBoundaries ADM0 (gbOpen), a cell inside when at least half its area is (decided 2026-12-22). Lake Tana stays outside, as the polygon has it (decided 2026-12-22).
- [x] Dry-cell mask: one mask per target, each from its own mean and lower tercile (decided 2026-12-22).
- [x] Western Pacific SST gradient: the plain difference of the two box means, not standardised; Mediterranean SST box: the Black Sea cells stay in (decided 2026-12-23).
- [x] Trend in the statistical model: removed inside the cross-validation loop, fitted on the training years only (decided 2026-12-24).
- [x] Trend details: a straight line in time, removed from the six SST predictors only; not from the wind and pressure predictors or the rainfall (decided 2026-12-24).
- [ ] Administrative boundary dataset for the zone-level bulletins, and the land-cover product for the rangeland mask.
- [ ] Satellite NDVI product for the pasture outlook.
- [ ] Access to the water point level records for verification.
- [ ] Heat stress thresholds per kind of animal, from livestock specialists.
- [ ] Source of the MJO phase forecast for the phase 2 module.
- [ ] Final site name and logo. The working name is East Africa Seasonal Outlook; it is general, not tied to Belg or to Ethiopia. The colours under Landing page design requirements stand until changed.
- [ ] Calendar for the Tigrinya, Afaan Oromo and Somali versions: Ethiopian or Gregorian.
