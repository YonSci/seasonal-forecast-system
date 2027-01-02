"""The analogue years of a published forecast (methodology, Analogue years;
decisions of 2027-01-02).

For a forecast (not a target already observed), whatever the published model:

- the EOF baseline is fitted for the same target and issue on every season
  before the season year, as its published forecast would be, and gives the
  predictor weights and standardisation (``seasonal.models.analogues``);
- the candidates are those years whose Nino 3.4 changed in the same
  direction as this year's; the five closest are kept and the three closest
  shown, each with its observed CHIRPS map (the whole target as a percent of
  the reference median, in the colours of the outlook layer) and how it ended
  over the country: below, near or above normal against the terciles of the
  reference years' country totals;
- codes say whether the three agree with each other and with the forecast,
  whose country category is the most likely one of the area-weighted mean
  probabilities over the cells with a reliable forecast;
- the label is ``illustration_only`` where the cross-validated check
  (``seasonal.validation.run_analogues``) has no country skill.

Without predictor values for the issue's predictor month (the scheduled run
holds none yet), the forecast is published without analogues, and the
metadata says why with a code.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import numpy as np
import polars as pl
import xarray as xr

from seasonal import config
from seasonal.models import analogues as an
from seasonal.models import eof_baseline as eof
from seasonal.models.run_heldout import (
    IssueTotals,
    assemble,
    known_cells,
    observed_part,
    predictor_month,
    predictor_rows,
)
from seasonal.outputs import rasters, tiles
from seasonal.predictors import indices
from seasonal.validation.run_skill import output_dir

CATEGORIES = ("below", "near", "above")
LAYER = "outlook"  # the analogue maps take the outlook layer's classes and colours


def skill_record(domain: str, season: str, target: str, start: int) -> dict:
    path = output_dir("analogues", domain, season, target, start) / "skill.json"
    if not path.is_file():
        raise FileNotFoundError(
            f"no analogue check at {path}: run python -m seasonal.validation.run_analogues "
            f"--domain {domain} --season {season} --target {target} --start-month {start}"
        )
    return json.loads(path.read_text())


def unavailable(why: str) -> dict:
    return {"available": False, "why": why}


def forecast_category(fields: xr.Dataset, status_forecast: int) -> str | None:
    """The most likely category of the area-weighted mean probabilities over the
    cells with a reliable forecast; None without one."""
    shown = fields["status"].values == status_forecast
    if not shown.any():
        return None
    w = np.broadcast_to(np.cos(np.deg2rad(fields["lat"].values))[:, None], shown.shape)
    means = [
        float(np.sum(w[shown] * fields[f"prob_{c}"].values[shown]) / w[shown].sum())
        for c in CATEGORIES
    ]
    return CATEGORIES[int(np.argmax(means))]


def agreement(categories: list[str], forecast: str | None) -> dict:
    counts = Counter(categories)
    majority, n = counts.most_common(1)[0]
    with_forecast = (
        "no_reliable_forecast"
        if forecast is None
        else ("agree" if n >= 2 and majority == forecast else "differ")
    )
    return {
        "among_analogues": "agree" if n == len(categories) else "differ",
        "majority": majority if n >= 2 else None,
        "with_forecast": with_forecast,
    }


def _issue_fit(
    domain: config.Domain,
    season: config.Season,
    target: str,
    season_year: int,
    start_month: int,
    parts: IssueTotals,
    cells: eof.Cells,
    chirps: xr.Dataset,
    preliminary: xr.Dataset | None,
    inputs: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
    names: list[str],
) -> tuple[an.FoldFit, np.ndarray]:
    """The EOF baseline's fit for the issue, on every season before season_year.

    When season_year is the last year of the record (a demonstration of a past
    season), the EOF baseline hindcast's fold of that year was trained on the
    same years, so its number of components is read from the hindcast and only
    the fit is made again (seasonal.validation.run_analogues). Otherwise the
    issue is fitted in full, as the EOF baseline's published forecast is."""
    from seasonal.validation import run_analogues

    years, mm, x, x_new = inputs
    definitions = config.predictor_settings()["predictors"]
    detrend = np.array([definitions[n].get("detrend") == "linear" for n in names])
    settings = config.eof_settings()
    folder = output_dir("eof_baseline", domain.key, season.key, target, start_month)
    info = folder / "cache" / f"{season_year}.json"
    if season_year == int(years.max()) and info.is_file():
        record = json.loads(info.read_text())
        fold = run_analogues._fold(
            season_year, years, mm, x, detrend, cells, settings, record
        )
        return fold, years[years != season_year]
    known = known_cells(parts, cells)
    known_new = None
    if known is not None:
        part = observed_part(chirps, parts.observed_months, season_year, preliminary)
        known_new = cells.take(part.total).astype(float)
    issue = eof.forecast_issue(
        years,
        mm,
        x,
        x_new,
        season_year,
        detrend,
        cells,
        season.tercile_reference_period,
        settings,
        known_mm=known,
        known_new=known_new,
    )
    return an.FoldFit.of(issue.fit, issue.k), issue.fit.years


def build(
    domain: config.Domain,
    season: config.Season,
    target: str,
    season_year: int,
    start_month: int,
    parts: IssueTotals,
    area: xr.DataArray,
    cells: eof.Cells,
    chirps: xr.Dataset,
    preliminary: xr.Dataset | None,
    fields: xr.Dataset,
    status_forecast: int,
    out: Path,
    maps: config.MapSettings,
    eof_issue: eof.Issue | None = None,
) -> dict:
    """Write the analogue maps into out; returns the record for the metadata."""
    pool = config.predictor_pool(season.key, domain.key)
    names, lag = list(pool["predictors"]), int(pool["lag_months"])
    parquet, _ = indices.output_paths()
    if not parquet.is_file():
        return unavailable("no_predictor_values")
    table = pl.read_parquet(parquet)
    month = predictor_month(season_year, start_month, lag)
    try:
        x_new = predictor_rows(table, names, np.array([season_year]), start_month, lag)[
            0
        ]
        an.enso_change(table, np.array([season_year]), start_month, lag)
    except ValueError:
        return unavailable("no_predictor_values")
    skill = skill_record(domain.key, season.key, target, start_month)

    years, e_cells, mm, x = assemble(
        parts.forecast, area, table, names, start_month, lag
    )
    if not (
        np.array_equal(e_cells.lat, cells.lat)
        and np.array_equal(e_cells.lon, cells.lon)
    ):
        raise ValueError("the analogue cells differ from the forecast cells")
    if eof_issue is not None:
        fold = an.FoldFit.of(eof_issue.fit, eof_issue.k)
        fit_years = eof_issue.fit.years
    else:
        fold, fit_years = _issue_fit(
            domain,
            season,
            target,
            season_year,
            start_month,
            parts,
            cells,
            chirps,
            preliminary,
            (years, mm, x, x_new),
            names,
        )
    past = years < season_year
    all_years = np.append(years[past], season_year)
    all_x = np.vstack([x[past], x_new])
    change = an.enso_change(table, all_years, start_month, lag)
    choice = an.choose(
        season_year, all_years, all_x, change, fold, all_years < season_year
    )

    totals = cells.take(
        parts.target.sel(year=choice.years).transpose("year", "lat", "lon").compute()
    ).astype(float)
    r0, r1 = season.tercile_reference_period
    ref = cells.take(
        parts.target.sel(year=slice(r0, r1)).transpose("year", "lat", "lon").compute()
    ).astype(float)
    normal = np.median(ref, axis=0)
    w = cells.area_weights()
    country = an.area_category(totals, ref, w)

    layer = maps.layers[LAYER]
    lat, lon = fields["lat"].values, fields["lon"].values
    shown = []
    for i, year in enumerate(choice.years[: an.N_SHOWN]):
        da = cells.grid(100.0 * totals[i] / normal, {}).reindex_like(fields["status"])
        name = f"analogue_{int(year)}"
        rasters.write_cog(
            da, out / f"{name}.tif", tags={"layer": name, "units": layer.units}
        )
        rgba = rasters.colourise(da.values, layer.breaks, layer.colours)
        written = tiles.write_pmtiles(
            rgba, lat, lon, out / f"{name}.pmtiles", maps.max_zoom, name
        )
        shown.append(
            {
                "year": int(year),
                "distance": round(float(choice.distance[i]), 4),
                "country_category": CATEGORIES[int(country[i])],
                "variable": "percent_of_normal",
                "cog": f"{name}.tif",
                "pmtiles": f"{name}.pmtiles",
                "min_zoom": written["min_zoom"],
                "max_zoom": written["max_zoom"],
            }
        )
    forecast = forecast_category(fields, status_forecast)
    country_rpss = skill["rpss"]["country"]
    return {
        "available": True,
        "predictor_month": str(month),
        "enso_direction": choice.direction,
        "candidates": choice.candidates,
        "computed": [
            {
                "year": int(y),
                "distance": round(float(d), 4),
                "country_category": CATEGORIES[int(c)],
            }
            for y, d, c in zip(choice.years, choice.distance, country, strict=True)
        ],
        "shown": shown,
        "breaks": list(layer.breaks),
        "colours": list(layer.colours),
        "weights": {
            n: round(float(v), 4) for n, v in zip(names, choice.weights, strict=True)
        },
        "weights_from": {
            "model": "eof_baseline",
            "training_years": [int(fit_years.min()), int(fit_years.max())],
            "components_kept": int(fold.k),
        },
        "forecast_country_category": forecast,
        "agreement": agreement([s["country_category"] for s in shown], forecast),
        "label": "shown"
        if country_rpss > skill["skill_above"]
        else "illustration_only",
        "check": {
            "country_rpss": country_rpss,
            "years": skill["years"],
            "created_utc": skill["created_utc"],
            "code_commit": skill["code_commit"],
        },
    }
