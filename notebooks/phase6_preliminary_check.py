"""Preliminary against final CHIRPS v3.0, phase 6. Exploration only.

Run: python notebooks/phase6_preliminary_check.py --domain ethiopia --season belg
Compares the preliminary store with the final store, month by month, over
the cells of the country, and asks how the published 2026 April and May
issues would have changed had their observed months been preliminary:
- the complete February to March target (April issue): its observed category;
- the whole season (April issue, February to March observed) and April to
  May (May issue, April observed): the most likely category, recomputed from
  the archived forecast distribution with the preliminary observed part.
Writes docs/progress/figures/phase-6/preliminary_vs_final.png and prints the
tables of the phase report.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import polars as pl
import xarray as xr
from matplotlib.colors import BoundaryNorm, ListedColormap

from seasonal import config
from seasonal.data import mask
from seasonal.data.chirps import open_chirps, open_preliminary
from seasonal.models import eof_baseline as eof

sys.path.insert(0, str(Path(__file__).parent))
from phase3_review_maps import _frame, border_rings
from phase4_skill_maps import DIVERGING

OUT = config.REPO_ROOT / "docs" / "progress" / "figures" / "phase-6"
YEAR = 2026
DIFF_BOUNDS = [-1e6, -40, -20, -10, -3, 3, 10, 20, 40, 1e6]  # percent of final
CATEGORIES = np.array(["below", "near", "above"])


def month_table(final, prelim, inside):
    rows = []
    for t in prelim["time"].values:
        f = final["precip"].sel(time=t).where(inside)
        p = prelim["precip"].sel(time=t).where(inside)
        ok = (f.notnull() & p.notnull()).values
        fv, pv = f.values[ok], p.values[ok]
        rel = np.abs(pv - fv) / np.maximum(fv, 1.0)
        rows.append(
            {
                "month": str(t)[:7],
                "cells": int(ok.sum()),
                "final_mean_mm": float(fv.mean()),
                "prelim_mean_mm": float(pv.mean()),
                "mean_diff_mm": float((pv - fv).mean()),
                "mean_abs_diff_mm": float(np.abs(pv - fv).mean()),
                "correlation": float(np.corrcoef(fv, pv)[0, 1]),
                "share_off_by_over_20pct": float((rel > 0.2).mean()),
            }
        )
    return pl.DataFrame(rows)


def _pick(da, lat, lon):
    """Values of a (lat, lon) array at the given cell centres, all at once."""
    da = da.load()
    return da.sel(
        lat=xr.DataArray(lat, dims="cell"), lon=xr.DataArray(lon, dims="cell")
    ).values.astype(float)


def _published(root, issue, target):
    folder = root / issue / target
    points = pl.read_parquet(folder / "points.parquet")
    return folder, points


def _sum(store, months):
    return sum(store["precip"].sel(time=f"{YEAR}-{m:02d}-01") for m in months)


def observed_change(root, final, prelim):
    """The complete FM target of the April issue, from preliminary Feb and Mar."""
    _, pts = _published(root, f"{YEAR}-04", "FM")
    pts = pts.filter(pl.col("status") == "observed")
    vals = _pick(_sum(prelim, (2, 3)), pts["lat"].to_numpy(), pts["lon"].to_numpy())
    bounds = np.vstack([pts["tercile_lower_mm"], pts["tercile_upper_mm"]])
    cat = CATEGORIES[eof.category(vals, bounds)]
    same = cat == pts["observed_category"].to_numpy()
    return {
        "target": "FM, April issue (observed)",
        "cells": len(pts),
        "same_category": float(same.mean()),
    }


def forecast_change(root, final, prelim, issue, target, months):
    """Most likely category with the observed part from preliminary months."""
    folder, pts = _published(root, issue, target)
    arch = xr.open_zarr(folder / "archive" / "forecast.zarr", consolidated=False)
    pts = pts.filter(pl.col("observed_part_mm").is_not_null())
    lat, lon = pts["lat"].to_numpy(), pts["lon"].to_numpy()

    def at(da):
        return _pick(da, lat, lon)

    centre, width = at(arch["centre_sqrt"]), at(arch["width_sqrt"])
    bounds = np.vstack([at(arch["tercile_lower_mm"]), at(arch["tercile_upper_mm"])])
    known_final = pts["observed_part_mm"].to_numpy()
    known_prelim = at(_sum(prelim, months))
    p_final = eof.combined_probabilities(centre, width, known_final, bounds)
    p_prelim = eof.combined_probabilities(centre, width, known_prelim, bounds)
    shown = pts["status"].to_numpy() == "forecast"
    same = p_final.argmax(axis=0) == p_prelim.argmax(axis=0)
    return {
        "target": f"{target}, issue {issue} (months {list(months)} observed)",
        "cells": len(pts),
        "same_category": float(same.mean()),
        "same_category_reliable_cells": float(same[shown].mean()),
        "max_abs_prob_change": float(np.abs(p_final - p_prelim).max()),
        "mean_abs_prob_change": float(np.abs(p_final - p_prelim).mean()),
    }


def figure(final, prelim, inside, domain, rings):
    months = [str(t)[:7] for t in prelim["time"].values]
    fig, axes = plt.subplots(
        1, len(months), figsize=(3.6 * len(months), 4.2), constrained_layout=True
    )
    cmap = ListedColormap(DIVERGING)
    norm = BoundaryNorm(DIFF_BOUNDS, cmap.N)
    for ax, t, label in zip(axes, prelim["time"].values, months, strict=True):
        f = final["precip"].sel(time=t)
        p = prelim["precip"].sel(time=t)
        rel = (100 * (p - f) / np.maximum(f, 1.0)).where(inside)
        mesh = ax.pcolormesh(
            rel["lon"], rel["lat"], rel, cmap=cmap, norm=norm, shading="nearest"
        )
        _frame(ax, domain, rings)
        ax.set_title(f"{label}: preliminary − final, % of final", fontsize=9)
    cb = fig.colorbar(mesh, ax=axes, shrink=0.6, orientation="horizontal", pad=0.03)
    cb.set_ticks(DIFF_BOUNDS[1:-1])
    cb.set_label("Brown: preliminary drier than final; teal: wetter")
    fig.suptitle("CHIRPS v3.0 preliminary against final, Ethiopia cells", fontsize=11)
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / "preliminary_vs_final.png", dpi=130)
    plt.close(fig)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--domain", required=True)
    p.add_argument("--season", required=True)
    a = p.parse_args()
    config.load_env()
    domain = config.domain(a.domain)
    final, prelim = open_chirps(domain).load(), open_preliminary(domain).load()
    inside = xr.open_zarr(mask.country_store(domain), consolidated=False)[
        "inside_country"
    ].load()
    root = config.data_dir() / "outputs" / "published" / domain.key / a.season
    pl.Config.set_tbl_cols(20)
    pl.Config.set_tbl_width_chars(200)
    pl.Config.set_ascii_tables(True)
    print(month_table(final, prelim, inside))
    rows = [
        observed_change(root, final, prelim),
        forecast_change(root, final, prelim, f"{YEAR}-04", "season", (2, 3)),
        forecast_change(root, final, prelim, f"{YEAR}-05", "AM", (4,)),
        forecast_change(root, final, prelim, f"{YEAR}-05", "season", (2, 3, 4)),
    ]
    print(pl.DataFrame(rows, strict=False))
    figure(final, prelim, inside, domain, border_rings(domain))
    print(f"wrote {OUT / 'preliminary_vs_final.png'}")


if __name__ == "__main__":
    main()
