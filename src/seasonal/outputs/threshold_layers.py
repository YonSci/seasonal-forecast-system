"""The threshold presets and the custom-threshold parameters of a published
multi-system forecast (methodology, Threshold chosen by the reader; decisions
of 2027-01-02).

For each preset of ``models.yaml thresholds``:

- the threshold at each cell is the preset's percentile of the whole target's
  CHIRPS totals over the season's tercile reference period (1991 to 2020 for
  Belg), the years of the published categories;
- the chance is the mean over the kept systems of each system's normal chance
  in square-root rainfall, from its centre (the mean over its real-time
  subsets) and width, with the measured total added for an issue with an
  observed part (``seasonal.models.thresholds``);
- it is withheld where the preset's cross-validated Brier skill score of the
  1993 to 2016 hindcast (``run_thresholds``) is not above
  ``thresholds.mask_bss_above``: the rule of the tercile maps.

For a custom threshold, answered by the API for a point, the grids hold the
parameters: each kept system's centre and width, the measured part, and the
percentiles that bound the amounts offered (``thresholds.rarest_percentile``).

The real-time probabilities of each system are the mean over its subsets of
members, each subset with its own centre, while the threshold chance uses the
mean centre (the decision of 2027-01-02). The two differ a little; the largest
difference, at the tercile boundaries against the published probabilities, is
recorded with every forecast.
"""

from __future__ import annotations

import json

import numpy as np
import xarray as xr

from seasonal import config
from seasonal.models import eof_baseline as eof
from seasonal.models import multi_issue
from seasonal.models import thresholds as th
from seasonal.validation.run_skill import output_dir

SKILL_STORE = "skill_thresholds.zarr"
SUMMARY = "thresholds.json"
CENTRE = "centre_sqrt_"  # + system key: a kept system's centre, square-root mm
WIDTH = "width_sqrt_"  # + system key: its width
PREFIXES = ("chance_", "threshold_", "bss_", "percentile_", CENTRE, WIDTH)


def chance_name(key: str) -> str:
    return f"chance_{key}"


def threshold_name(key: str) -> str:
    return f"threshold_{key}_mm"


def bss_name(key: str) -> str:
    return f"bss_{key}"


def percentile_name(p: float) -> str:
    return f"percentile_{p:g}_mm"


def is_threshold_column(name: str) -> bool:
    return name.startswith(PREFIXES)


def load_skill(
    domain: str, season: str, target: str, start_month: int
) -> tuple[xr.Dataset, dict]:
    """The Brier skill score grids of the presets, and where they came from."""
    model = multi_issue.MODEL
    folder = output_dir(model, domain, season, target, start_month)
    store, summary = folder / SKILL_STORE, folder / SUMMARY
    if not store.exists() or not summary.is_file():
        raise FileNotFoundError(
            f"no threshold skill at {folder}: run python -m "
            f"seasonal.validation.run_thresholds --domain {domain} --season {season} "
            f"--target {target} --start-month {start_month}"
        )
    info = json.loads(summary.read_text())
    if info["model"] != model:
        raise ValueError(
            f"{summary} is the threshold skill of {info['model']}, not {model}"
        )
    source = {
        "model": model,
        "score": "brier_skill_score",
        "years": info["years"],
        "greater_than": info["mask_bss_above"],
        "hindcast_created_utc": info["created_utc"],
        "hindcast_code_commit": info["code_commit"],
        "path": store.relative_to(config.data_dir()).as_posix(),
    }
    return xr.open_zarr(store, consolidated=False).load(), source


def kept_parameters(issue: multi_issue.MultiIssue) -> tuple[np.ndarray, np.ndarray]:
    """(system, cell) centres and widths of the kept systems, in issue.kept order."""
    centres = np.stack([issue.systems[k].centre for k in issue.kept])
    widths = np.stack([issue.systems[k].width for k in issue.kept])
    return centres, widths


def tercile_difference(issue: multi_issue.MultiIssue) -> float:
    """The largest difference between the chance read from the stored parameters
    at the tercile boundaries and the published tercile probabilities."""
    c, w = kept_parameters(issue)
    below = th.mixture_below(c, w, issue.bounds_mm[0], issue.known_mm)
    above = 1.0 - th.mixture_below(c, w, issue.bounds_mm[1], issue.known_mm)
    return float(
        max(
            np.max(np.abs(below - issue.probabilities[0])),
            np.max(np.abs(above - issue.probabilities[2])),
        )
    )


def build(
    issue: multi_issue.MultiIssue,
    cells: eof.Cells,
    reference_mm: np.ndarray,
    skill: xr.Dataset,
    settings: config.ThresholdSettings,
) -> tuple[xr.Dataset, dict]:
    """The threshold grids of one forecast, and their record for the metadata.

    reference_mm (year, cell): the whole target's CHIRPS totals of the tercile
    reference period, the years of the published categories.
    """
    lead: dict[str, np.ndarray] = {}
    centres, widths = kept_parameters(issue)
    grids: dict[str, xr.DataArray] = {}
    presets: dict[str, dict] = {}
    for preset in settings.presets:
        name = bss_name(preset.key)
        if name not in skill:
            raise ValueError(
                f"the threshold skill has no score for {preset.key}: rerun it"
            )
        bss = cells.take(skill[name]).astype(float)
        if not np.isfinite(bss).all():
            raise ValueError(
                f"the threshold skill of {preset.key} is missing at cells of the "
                "forecast area: rerun the hindcast for the current mask"
            )
        threshold = th.percentiles_mm(reference_mm, [preset.percentile])[0]
        chance = th.event_chance(
            preset.event, centres, widths, threshold, issue.known_mm
        )
        shown = bss > settings.mask_bss_above
        grids[chance_name(preset.key)] = cells.grid(
            np.where(shown, chance, np.nan), lead
        )
        grids[threshold_name(preset.key)] = cells.grid(threshold, lead)
        grids[name] = cells.grid(bss, lead)
        presets[preset.key] = {
            "percentile": preset.percentile,
            "event": preset.event,
            "climatological_chance": th.climatological_chance(
                preset.event, preset.percentile
            ),
            "chance": chance_name(preset.key),
            "threshold_mm": threshold_name(preset.key),
            "bss": name,
            "cells_shown": int(shown.sum()),
            "cells": int(shown.size),
        }
    rare = settings.rarest_percentile
    low, high = th.percentiles_mm(reference_mm, [rare, 100 - rare])
    grids[percentile_name(rare)] = cells.grid(low, lead)
    grids[percentile_name(100 - rare)] = cells.grid(high, lead)
    for k, c, w in zip(issue.kept, centres, widths, strict=True):
        grids[f"{CENTRE}{k}"] = cells.grid(c, lead)
        grids[f"{WIDTH}{k}"] = cells.grid(w, lead)
    record = {
        "percentiles_of": list(issue.reference_years),
        "presets": presets,
        "custom": {
            "lowest_mm": percentile_name(rare),
            "highest_mm": percentile_name(100 - rare),
            "lowest_percentile": rare,
            "highest_percentile": 100 - rare,
            "systems": list(issue.kept),
            "centre_prefix": CENTRE,
            "width_prefix": WIDTH,
            "observed_part": issue.known_mm is not None,
        },
        "mask_bss_above": settings.mask_bss_above,
        "tercile_difference_max": tercile_difference(issue),
    }
    return xr.Dataset(grids), record
