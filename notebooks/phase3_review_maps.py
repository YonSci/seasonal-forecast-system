"""Review figures for phase 3 part A. Exploration only; nothing imports this.

Run: python notebooks/phase3_review_maps.py --domain ethiopia --season belg
Writes PNGs to docs/progress/figures/phase-3/.
"""

from __future__ import annotations

import argparse
import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import polars as pl
import xarray as xr
from matplotlib.colors import BoundaryNorm, LinearSegmentedColormap, ListedColormap

from seasonal import config
from seasonal.data import mask
from seasonal.data.targets import target_months
from seasonal.predictors.indices import output_paths

OUT = config.REPO_ROOT / "docs" / "progress" / "figures" / "phase-3"
TEXT = "#333333"
MUTED = "#8a8a8a"
FLAG = "#257de0"  # one hue for "flagged"
NOT_FLAGGED = "#e6e6e6"
GREENS = [
    "#e5f5e0",
    "#c7e9c0",
    "#a1d99b",
    "#74c476",
    "#41ab5d",
    "#238b45",
    "#006d2c",
    "#00441b",
]
BLUES = ["#cce3fd", "#9cc6f6", "#6aabf1", "#338ced", "#1b64be", "#12468a"]

plt.rcParams.update(
    {
        "font.size": 9,
        "axes.edgecolor": MUTED,
        "axes.labelcolor": TEXT,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "text.color": TEXT,
        "axes.titlesize": 10,
    }
)


def border_rings(domain: config.Domain) -> list[np.ndarray]:
    path = mask.boundary_file(domain)
    rings = []
    for feature in json.loads(path.read_text())["features"]:
        g = feature["geometry"]
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        rings.extend(np.asarray(ring) for p in polys for ring in p)  # holes too
    return rings


def _frame(ax, domain, rings):
    for r in rings:
        ax.plot(r[:, 0], r[:, 1], color="#1a1a1a", lw=0.8)
    ax.set_xlim(domain.west, domain.east)
    ax.set_ylim(domain.south, domain.north)
    ax.set_aspect("equal")
    ax.set_xlabel("Longitude (°E)")
    ax.set_ylabel("Latitude (°N)")


def country_figure(domain, country, rings):
    fig, ax = plt.subplots(1, 2, figsize=(10, 4.4), constrained_layout=True)
    frac = country["country_fraction"]
    bounds = [0.001, 0.25, 0.5, 0.75, 0.999, 1.0]
    cmap = ListedColormap(BLUES[1:6])
    m = ax[0].pcolormesh(
        frac["lon"],
        frac["lat"],
        frac.where(frac > 0),
        cmap=cmap,
        norm=BoundaryNorm(bounds, cmap.N),
        shading="nearest",
    )
    fig.colorbar(m, ax=ax[0], label="Share of cell inside the border", shrink=0.8)
    ax[0].set_title("Area fraction inside the geoBoundaries ADM0 border")
    _frame(ax[0], domain, rings)
    inside = country["inside_country"].astype(int)
    ax[1].pcolormesh(
        inside["lon"],
        inside["lat"],
        inside,
        cmap=ListedColormap(["#ffffff", FLAG]),
        vmin=0,
        vmax=1,
        shading="nearest",
    )
    n = int(inside.sum())
    ax[1].set_title(f"Modelled cells: fraction ≥ 0.5 ({n} of {inside.size})")
    _frame(ax[1], domain, rings)
    fig.suptitle(f"Country mask, {domain.name}, 0.25° grid")
    fig.text(
        0.01,
        0.005,
        "Boundaries: geoBoundaries gbOpen ADM0, ODbL 1.0",
        color=MUTED,
        fontsize=7,
    )
    fig.savefig(OUT / "country_mask.png", dpi=150)
    plt.close(fig)


def flags_figure(domain, season, country, flags, rings):
    keys = list(target_months(season))
    inside = country["inside_country"]
    fig, axes = plt.subplots(
        3, len(keys), figsize=(4.2 * len(keys), 12), constrained_layout=True
    )
    cmap = ListedColormap(["#ffffff", NOT_FLAGGED, FLAG])
    period = "{}–{}".format(*flags.attrs["period"])
    for j, key in enumerate(keys):
        limit = (
            flags.attrs["season_min_mm"] if j == 0 else flags.attrs["sub_season_min_mm"]
        )
        for i, (flag, title) in enumerate(
            [
                (f"below_minimum_{key}", f"{key}: mean below {limit:g} mm"),
                (f"zero_lower_tercile_{key}", f"{key}: lower tercile is zero"),
                (f"masked_{key}", f"{key}: its mask (either condition)"),
            ]
        ):
            code = xr.where(inside, 1 + flags[flag].astype(int), 0)
            ax = axes[i, j]
            ax.pcolormesh(
                code["lon"],
                code["lat"],
                code,
                cmap=cmap,
                vmin=-0.5,
                vmax=2.5,
                shading="nearest",
            )
            n = int((flags[flag] & inside).sum())
            word = "cell" if n == 1 else "cells"
            ax.set_title(f"{title}\n{n} {word} flagged inside the country")
            _frame(ax, domain, rings)
    fig.suptitle(
        f"Dry masks, one per target, {season.name}, CHIRPS v3.0 {period} "
        "(blue = flagged, grey = not flagged, white = outside the country)"
    )
    fig.savefig(OUT / "dry_mask_flags.png", dpi=150)
    plt.close(fig)


def means_figure(domain, season, country, flags, rings):
    keys = list(target_months(season))
    inside = country["inside_country"]
    fig, axes = plt.subplots(
        1, len(keys), figsize=(4.4 * len(keys), 4.4), constrained_layout=True
    )
    for ax, key in zip(axes, keys, strict=True):
        mean = flags[f"mean_{key}"].where(inside)
        top = float(mean.max())
        step = next(st for st in (25, 50, 100, 150, 200, 250) if np.ceil(top / st) <= 9)
        bounds = np.arange(0, step * (np.ceil(top / step) + 1), step)
        cmap = LinearSegmentedColormap.from_list("greens", GREENS, N=len(bounds) - 1)
        m = ax.pcolormesh(
            mean["lon"],
            mean["lat"],
            mean,
            cmap=cmap,
            norm=BoundaryNorm(bounds, cmap.N),
            shading="nearest",
        )
        fig.colorbar(m, ax=ax, label="Mean total (mm)", shrink=0.8)
        months = target_months(season)[key]
        ax.set_title(
            f"{key} (months {months[0]}–{months[-1]}): {float(mean.min()):.0f} to {top:.0f} mm"
        )
        _frame(ax, domain, rings)
    period = "{}–{}".format(*flags.attrs["period"])
    fig.suptitle(
        f"Mean rainfall totals, {season.name}, CHIRPS v3.0 {period}, cells inside the country"
    )
    fig.savefig(OUT / "mean_totals.png", dpi=150)
    plt.close(fig)


def indices_figure():
    parquet, _ = output_paths()
    if not parquet.exists():
        print(f"no indices at {parquet}; skipped")
        return
    table = pl.read_parquet(parquet)
    defs = config.predictor_settings()["predictors"]
    keys = [k for k in defs if k in table.columns]
    dec = table.filter(pl.col("month").dt.month() == 12)
    fig, axes = plt.subplots(
        5, 2, figsize=(10, 11), sharex=True, constrained_layout=True
    )
    for ax, key in zip(axes.T.ravel(), keys, strict=False):
        d = defs[key]
        ax.plot(table["month"], table[key], color="#b8b8b8", lw=0.6)
        ax.plot(dec["month"], dec[key], color=FLAG, lw=2, marker="o", ms=3)
        ax.set_title(f"{d['name']} ({d['units']})", loc="left")
        ax.grid(axis="y", color="#eeeeee", lw=0.6)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    fig.suptitle(
        "Predictor indices: every month (grey) and December, the January-issue predictor month (blue)"
    )
    fig.savefig(OUT / "indices_monthly.png", dpi=150)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    args = parser.parse_args()
    config.load_env()
    domain, season = config.domain(args.domain), config.seasons()[args.season]
    OUT.mkdir(parents=True, exist_ok=True)
    country = xr.open_zarr(mask.country_store(domain), consolidated=False).load()
    flags = xr.open_zarr(mask.dry_store(season, domain), consolidated=False).load()
    rings = border_rings(domain)
    country_figure(domain, country, rings)
    flags_figure(domain, season, country, flags, rings)
    means_figure(domain, season, country, flags, rings)
    indices_figure()
    print(f"figures in {OUT}")


if __name__ == "__main__":
    main()
