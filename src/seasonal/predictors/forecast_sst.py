"""SST indices from a C3S system's forecast SST (methodology, Stage 2; decisions
of 2027-01-01).

The indices are those of the observed pool, with the same boxes and rules as
``seasonal.predictors.indices`` (cosine-of-latitude weights, sea cells only),
computed from the forecast instead of ERSST. For one start month, each index is
the mean over the target's months still to come of the ensemble mean of all
members: February to May for the January issue of the whole season, May alone
for its May issue. Members padded as empty in a year with a smaller ensemble
are left out of that year's mean.

Nothing is fitted here: the trend removal and the standardisation happen inside
the cross-validation loop, as for the observed predictors.
"""

from __future__ import annotations

import numpy as np
import xarray as xr

from seasonal.predictors.indices import compute


def months_mean(sst: xr.DataArray, months: tuple[int, ...]) -> xr.DataArray:
    """(year, lat, lon) mean over the given calendar months of the ensemble mean.

    ``sst`` is a C3S store's (year, member, lead, lat, lon) field with a
    ``valid_month`` coordinate on ``lead``. Longitudes become signed
    (-180 to 180), as the predictor boxes are written.
    """
    valid = np.asarray(sst["valid_month"].values).astype(int)
    leads = [int(sst["lead"].values[i]) for i, m in enumerate(valid) if m in months]
    missing = sorted(set(months) - set(valid.tolist()))
    if missing:
        raise ValueError(f"the forecast SST lacks the months {missing}")
    members = sst.sel(lead=leads).mean("member", skipna=True)
    out = members.mean("lead", skipna=False)
    lon = ((out["lon"] + 180.0) % 360.0) - 180.0
    return out.assign_coords(lon=lon).sortby("lon")


def forecast_indices(
    sst: xr.DataArray,
    definitions: dict[str, dict],
    names: list[str],
    months: tuple[int, ...],
    years: np.ndarray,
) -> np.ndarray:
    """(year, predictor) forecast SST indices for the given years."""
    missing = sorted({int(y) for y in years} - set(sst["year"].values.tolist()))
    if missing:
        raise ValueError(f"the forecast SST lacks the years {missing}")
    field = months_mean(sst.sel(year=np.asarray(years, dtype=int)), months)
    field = field.rename(year="time").load()
    out = np.empty((len(years), len(names)))
    for j, name in enumerate(names):
        definition = definitions[name]
        if definition.get("field") != "ersst":
            raise ValueError(f"'{name}' is not an SST predictor")
        out[:, j] = compute(definition, field).values
    if not np.isfinite(out).all():
        raise ValueError("forecast SST indices have missing values")
    return out
