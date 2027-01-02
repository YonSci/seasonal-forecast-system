"""The published multi-system forecast of one issue (methodology, Stage 2 and
Bias correction and probability calibration; published model proposed by
Claude and implemented at the user's request of 2027-01-01, awaiting review).

For each C3S system of ``config/models.yaml`` with a forecast of the season
year:

1. the ensemble regression is fitted on every hindcast year of the system in
   the season's ``hindcast_period`` (1993 to 2016), against CHIRPS over the
   months forecast, as in each hindcast fold but with no year held out;
2. it is applied to the real-time ensemble, in random subsets the size of the
   hindcast ensemble, and the probabilities are averaged over the subsets
   (``c3s.realtime_members``);
3. the categories are those of the whole target in the fixed reference period
   (1991 to 2020), and an observed part is added as for every model.

A system is kept when its calibrated country RPSS over its whole hindcast is
above ``multi_system.keep_rpss_above``: the score against the observed part
(``rpss_added``) for an issue with one, as in the hindcast's screening. It is
read from the system's own hindcast ``skill.json``, which must be for the
same system version, months and forecast area. The forecast is the equal-
weight mean of the systems kept; its centre is the mean of their centres in
square-root rainfall, as in the multi-system hindcast.

Nothing here reads CHIRPS of the season year beyond its observed part, or any
CHIRPS year outside the hindcast period for the fit.
"""

from __future__ import annotations

import json
import zlib
from dataclasses import dataclass

import numpy as np
import xarray as xr

from seasonal import config
from seasonal.data.c3s import LAG, open_c3s, store_path
from seasonal.models import calibration as cal
from seasonal.models import combine
from seasonal.models import eof_baseline as eof
from seasonal.models.run_heldout import IssueTotals
from seasonal.validation.run_c3s import forecast_members, model_name
from seasonal.validation.run_skill import output_dir

MODEL = "c3s_multi_regression"
METHOD = "regression"


@dataclass(frozen=True)
class MultiIssue:
    """The multi-system forecast of one issue, as it is published."""

    year: int
    centre: (
        np.ndarray
    )  # (cell,) square-root rainfall: the mean of the kept systems' centres
    median_mm: np.ndarray  # (cell,) of the whole target
    reference_years: tuple[int, int]
    bounds_mm: np.ndarray  # (2, cell) tercile boundaries of the reference years
    normal_mm: np.ndarray  # (cell,) median total of the reference years
    probabilities: np.ndarray  # (3, cell)
    known_mm: np.ndarray | None
    kept: list[str]
    systems: dict[str, cal.Realtime]  # every system with a real-time forecast
    records: dict[str, dict]  # every configured system: what was used, or why not
    hindcast_years: tuple[int, int]  # first and last hindcast year of any system used


def system_centre(rt: cal.Realtime, known_new: np.ndarray | None) -> np.ndarray:
    """A system's centre as the multi-system hindcast averages it: the square-root
    centre of the months forecast, or with an observed part the square root of
    the whole target's median (run_c3s)."""
    return rt.centre if known_new is None else np.sqrt(rt.median_mm)


def multi_median(centre: np.ndarray) -> np.ndarray:
    """The published median of the whole target, the square of the mean centre:
    without an observed part the centre is that of the months forecast, which
    are then the whole target; with one it is already the whole target's."""
    return np.clip(centre, 0.0, None) ** 2


def draw_seed(seed: int, key: str, season_year: int, start_month: int) -> list[int]:
    """The seed of one system's draws: the same for every target of an issue."""
    return [int(seed), zlib.crc32(key.encode()), int(season_year), int(start_month)]


def hindcast_score(
    key: str,
    domain: config.Domain,
    season: config.Season,
    target: str,
    start_month: int,
    system: str,
    parts: IssueTotals,
) -> tuple[float, dict]:
    """The system's calibrated country score over its whole hindcast, and where
    it came from, the score's name included. Refuses a hindcast of another
    system version or of other months."""
    model = model_name(key, METHOD)
    folder = output_dir(model, domain.key, season.key, target, start_month)
    path = folder / "skill.json"
    if not path.is_file():
        raise FileNotFoundError(
            f"no hindcast of {key} at {folder}: run python -m seasonal.validation.run_c3s "
            f"--domain {domain.key} --season {season.key} --target {target} "
            f"--start-month {start_month} --system {key} --method {METHOD}"
        )
    info = json.loads(path.read_text())
    if str(info["c3s"]["system"]) != system:
        raise ValueError(
            f"the {key} hindcast is of system {info['c3s']['system']}, "
            f"the configuration names {system}: rerun it"
        )
    if list(info["forecast_months"]) != list(parts.remaining_months) or list(
        info["observed_months"]
    ) != list(parts.observed_months):
        raise ValueError(f"the {key} hindcast is of other months: rerun it")
    country = info["periods"]["hindcast_period"]["areas"]["country"]
    name = "rpss_added" if parts.known is not None else "rpss"
    source = {
        "score": name,
        "value": float(country[name]),
        "hindcast_created_utc": info["created_utc"],
        "hindcast_code_commit": info["code_commit"],
        "path": path.relative_to(config.data_dir()).as_posix(),
    }
    return float(country[name]), source


def lag_window(
    store: xr.Dataset, hindcast_years: np.ndarray, season_year: int
) -> tuple[float, float, np.ndarray, int]:
    """The hindcast members' start lags, lowest and highest, and which real-time
    members start within them (proposed by Claude and implemented at the
    user's request of 2027-01-02; awaiting review). A lagged ensemble (JMA,
    NCEP, UK Met Office, BoM) starts its real-time members on more days than
    its hindcast members: the calibration was fitted on the hindcast's lags,
    so a member started earlier or later is left out. A burst ensemble has
    every lag 0 and keeps every member. Returns (lo, hi, inside, n_realtime)."""
    if LAG not in store:
        raise ValueError(
            "the store has no member start dates; rebuild it with "
            "python -m seasonal.data.c3s --variable rainfall"
        )
    hind = store[LAG].sel(year=hindcast_years).values
    hind = hind[np.isfinite(hind)]
    lo, hi = float(hind.min()), float(hind.max())
    new = store[LAG].sel(year=season_year).values
    present = np.isfinite(new)
    inside = present & (new >= lo) & (new <= hi)
    return lo, hi, inside, int(present.sum())


def forecast_issue(
    domain: config.Domain,
    season: config.Season,
    target: str,
    season_year: int,
    start_month: int,
    parts: IssueTotals,
    cells: eof.Cells,
    bounds_mm: np.ndarray,
    normal_mm: np.ndarray,
    known_new: np.ndarray | None,
) -> MultiIssue:
    """The multi-system forecast of season_year at start_month."""
    settings = config.c3s_settings()
    multi = config.multi_system_settings()
    if multi.method != METHOD:
        raise ValueError(
            f"the published multi-system mean is of the {METHOD} calibration"
        )
    h0, h1 = season.hindcast_period
    if season_year <= h1:
        raise ValueError(
            f"{season_year} is a hindcast year: its forecast is the hindcast's"
        )
    nb = cal.window_neighbours(cells, settings.pool_half_width, domain.resolution)
    chirps_years = parts.forecast["year"].values.astype(int)

    probs, centres, scores, systems, records = {}, {}, {}, {}, {}
    used_years: list[int] = []
    for key, sys_ in settings.systems.items():
        if start_month not in sys_.systems:
            records[key] = {"used": False, "why": "no system for this start month"}
            continue
        if not store_path(key, "rainfall", start_month, domain).exists():
            records[key] = {"used": False, "why": "no rainfall store"}
            continue
        store = open_c3s(key, "rainfall", start_month, domain)
        if season_year not in store["year"].values.astype(int):
            records[key] = {"used": False, "why": f"no forecast for {season_year}"}
            continue
        score, source = hindcast_score(
            key, domain, season, target, start_month, sys_.systems[start_month], parts
        )
        years = np.array(
            [
                int(y)
                for y in store["year"].values
                if h0 <= int(y) <= h1 and int(y) in chirps_years
            ]
        )
        members = forecast_members(store, parts.remaining_months, cells, years)
        mm = cells.take(
            parts.forecast.sel(year=years).transpose("year", "lat", "lon").compute()
        ).astype(float)
        new = forecast_members(
            store, parts.remaining_months, cells, np.array([season_year])
        )[0]
        lo, hi, inside, n_all = lag_window(store, years, season_year)
        if not inside.any():
            records[key] = {
                "used": False,
                "why": f"no real-time member starts {lo:g} to {hi:g} days before "
                "the nominal start, as the hindcast members do",
            }
            continue
        new = np.where(inside[:, None], new, np.nan)
        rng = np.random.default_rng(
            draw_seed(settings.realtime_seed, key, season_year, start_month)
        )
        rt = cal.calibrate_realtime(
            members,
            mm,
            new,
            nb,
            bounds_mm,
            settings.realtime_draws,
            rng,
            known_new,
        )
        probs[key], centres[key] = rt.probabilities, system_centre(rt, known_new)
        scores[key], systems[key] = score, rt
        used_years += [int(years[0]), int(years[-1])]
        records[key] = {
            "used": True,
            "originating_centre": store.attrs["originating_centre"],
            "system": store.attrs["system"],
            "hindcast_years": [int(years[0]), int(years[-1])],
            "n_hindcast_years": len(years),
            "members_hindcast": rt.n_hindcast_members,
            "members_realtime": rt.n_realtime_members,
            "members_realtime_all": n_all,
            "start_lags_days": [lo, hi],
            "draws": rt.n_draws,
            "members_per_draw": rt.n_members_per_draw,
            "seed": draw_seed(settings.realtime_seed, key, season_year, start_month),
            "median_slope": float(np.nanmedian(rt.slope)),
            "catalogue": store.attrs["catalogue"],
            "screening": source,
        }
    if not probs:
        raise ValueError(f"no C3S system has a forecast for {season_year}")
    p, centre, kept = combine.realtime_multi_system(
        probs, centres, scores, multi.keep_rpss_above
    )
    for key in probs:
        records[key]["kept"] = key in kept
    return MultiIssue(
        year=int(season_year),
        centre=centre,
        median_mm=multi_median(centre),
        reference_years=tuple(int(v) for v in season.tercile_reference_period),
        bounds_mm=bounds_mm,
        normal_mm=normal_mm,
        probabilities=p,
        known_mm=known_new,
        kept=kept,
        systems=systems,
        records=records,
        hindcast_years=(min(used_years), max(used_years)),
    )


def archive_dataset(issue: MultiIssue, cells: eof.Cells) -> xr.Dataset:
    """The forecast before the skill mask, and each system's calibrated forecast."""
    lead: dict[str, np.ndarray] = {}
    keys = list(issue.systems)
    sys_lead = {"system": np.array(keys)}
    ds = xr.Dataset(
        {
            "centre_sqrt": cells.grid(issue.centre, lead),
            "median_mm": cells.grid(issue.median_mm, lead),
            "normal_mm": cells.grid(issue.normal_mm, lead),
            "tercile_lower_mm": cells.grid(issue.bounds_mm[0], lead),
            "tercile_upper_mm": cells.grid(issue.bounds_mm[1], lead),
            "prob_below": cells.grid(issue.probabilities[0], lead),
            "prob_near": cells.grid(issue.probabilities[1], lead),
            "prob_above": cells.grid(issue.probabilities[2], lead),
            "system_centre_sqrt": cells.grid(
                np.stack([issue.systems[k].centre for k in keys]), sys_lead
            ),
            "system_width_sqrt": cells.grid(
                np.stack([issue.systems[k].width for k in keys]), sys_lead
            ),
            "system_slope": cells.grid(
                np.stack([issue.systems[k].slope for k in keys]), sys_lead
            ),
        }
    )
    for i, name in enumerate(("below", "near", "above")):
        ds[f"system_prob_{name}"] = cells.grid(
            np.stack([issue.systems[k].probabilities[i] for k in keys]), sys_lead
        )
    if issue.known_mm is not None:
        ds["known_mm"] = cells.grid(issue.known_mm, lead)
    ds = ds.astype("float32")
    ds["kept"] = ("system", np.array([k in issue.kept for k in keys]))
    return ds
