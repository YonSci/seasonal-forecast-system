"""Review figures for phase 3 part B. Exploration only; nothing imports this.

Run: python notebooks/phase3_forecast_maps.py --domain ethiopia --season belg \\
         --target season --start-month 1 --years 2017 2026
Reads the held-out outputs of seasonal.models.run_heldout and writes PNGs to
docs/progress/figures/phase-3/.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import xarray as xr
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.patches import Patch

from seasonal import config
from seasonal.models.run_heldout import output_dir

sys.path.insert(0, str(Path(__file__).parent))
from phase3_review_maps import GREENS, OUT, _frame, border_rings

# Diverging poles validated with the dataviz palette check (both pass); grey midpoint.
BROWNS = ["#f3e0c2", "#dfb57a", "#c48a40", "#a6611a"]
GREYS = ["#ececec", "#d0d0d0", "#b0b0b0", "#8c8c8c"]
TEALS = ["#c9ebe4", "#80cdc1", "#35a092", "#018571"]
DIVERGING = [
    "#7a4510",
    "#a6611a",
    "#cf9a52",
    "#efd7ae",
    "#f2f2f2",
    "#b8e2d9",
    "#5fb8a8",
    "#018571",
    "#015f51",
]
CATEGORY = ["#a6611a", "#bdbdbd", "#018571"]
LABELS = ["Below normal", "Near normal", "Above normal"]
PROB_BOUNDS = [1 / 3, 0.4, 0.5, 0.6, 1.0]


def _mesh(ax, da, cmap, bounds, extend="neither"):
    return ax.pcolormesh(
        da["lon"],
        da["lat"],
        da,
        cmap=cmap,
        norm=BoundaryNorm(bounds, cmap.N, extend=extend),
        shading="nearest",
    )


def _category_legend(ax):
    ax.legend(
        handles=[
            Patch(color=c, label=n) for c, n in zip(CATEGORY, LABELS, strict=True)
        ],
        loc="upper center",
        bbox_to_anchor=(0.5, -0.13),
        ncol=3,
        fontsize=7,
        frameon=False,
    )


def most_likely(ax, ds, domain, rings, title):
    """Category hue, darker with a higher probability of that category."""
    probs = np.stack([ds["prob_below"], ds["prob_near"], ds["prob_above"]])
    cat = ds["most_likely_category"].values
    top = np.nanmax(probs, axis=0)
    level = np.clip(np.digitize(top, PROB_BOUNDS[1:-1]), 0, 3)
    index = np.where(np.isfinite(cat), np.nan_to_num(cat) * 4 + level, np.nan)
    cmap = ListedColormap(BROWNS + GREYS + TEALS)
    ax.pcolormesh(
        ds["lon"],
        ds["lat"],
        index,
        cmap=cmap,
        norm=BoundaryNorm(np.arange(-0.5, 12.5), cmap.N),
        shading="nearest",
    )
    _frame(ax, domain, rings)
    ax.set_title(title)
    handles = []
    for ramp, name in zip((BROWNS, GREYS, TEALS), LABELS, strict=True):
        handles.append(Patch(color=ramp[3], label=f"{name}: darker = more likely"))
    ax.legend(
        handles=handles,
        title="shades: 33-40, 40-50, 50-60, >60 %",
        title_fontsize=6.5,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.13),
        ncol=1,
        fontsize=6.5,
        frameon=False,
    )


def forecast_figure(ds, rec, domain, rings):
    year = rec["held_out_year"]
    fig, axes = plt.subplots(2, 3, figsize=(14, 9), constrained_layout=True)
    inside = np.isfinite(ds["median_mm"])

    top = float(np.nanmax([ds["median_mm"].max(), ds["observed_mm"].max()]))
    step = next(st for st in (25, 50, 100, 150, 200) if np.ceil(top / st) <= 9)
    bounds = np.arange(0, step * (np.ceil(top / step) + 1), step)
    greens = ListedColormap(
        [GREENS[int(i)] for i in np.linspace(0, len(GREENS) - 1, len(bounds) - 1)]
    )
    m = _mesh(axes[0, 0], ds["median_mm"], greens, bounds)
    fig.colorbar(m, ax=axes[0, 0], label="mm", shrink=0.8)
    axes[0, 0].set_title(f"Forecast median, {year}")

    share_bounds = [
        0.0,
        0.6,
        0.7,
        0.8,
        0.9,
        1.1,
        1.2,
        1.3,
        1.4,
        10.0,
    ]  # outer bins open-ended
    div = ListedColormap(DIVERGING)
    m = _mesh(axes[0, 1], ds["share_of_normal"], div, share_bounds)
    cb = fig.colorbar(
        m, ax=axes[0, 1], label="share of training-year median", shrink=0.8
    )
    cb.set_ticks(share_bounds[1:-1])
    axes[0, 1].set_title("Forecast as a share of normal")

    most_likely(axes[0, 2], ds, domain, rings, "Most likely category")

    observed_share = (ds["observed_mm"] / ds["training_median_mm"]).where(inside)
    m = _mesh(axes[1, 0], observed_share, div, share_bounds)
    cb = fig.colorbar(
        m, ax=axes[1, 0], label="share of training-year median", shrink=0.8
    )
    cb.set_ticks(share_bounds[1:-1])
    axes[1, 0].set_title(f"Observed {year} as a share of normal")

    _mesh(
        axes[1, 1],
        ds["observed_category"],
        ListedColormap(CATEGORY),
        [-0.5, 0.5, 1.5, 2.5],
    )
    _category_legend(axes[1, 1])
    axes[1, 1].set_title(f"Observed category, {year} (CHIRPS)")

    wb = [1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 5.0, 6.0]
    blues = ListedColormap(
        ["#e3eefb", "#c3dbf7", "#9cc6f6", "#6aabf1", "#338ced", "#1b64be", "#12468a"]
    )
    m = _mesh(axes[1, 2], ds["width_sqrt"], blues, wb)
    fig.colorbar(m, ax=axes[1, 2], label="square-root mm", shrink=0.8)
    axes[1, 2].set_title("Forecast width (RMS inner-loop error)")

    for ax in axes.ravel():
        if ax is not axes[0, 2]:
            _frame(ax, domain, rings)
    fig.suptitle(
        f"EOF baseline, {rec['season']} {rec['target']}, issued in month {rec['start_month']} "
        f"from {rec['predictor_month_of_held_out_year'][:7]} predictors; held-out {year}, "
        f"trained on {rec['training_years'][0]}-{rec['training_years'][-1]} without it; "
        f"{rec['components_kept']} components"
    )
    fig.savefig(OUT / f"forecast_{year}.png", dpi=150)
    plt.close(fig)


def probability_figure(items, domain, rings):
    fig, axes = plt.subplots(
        len(items),
        3,
        figsize=(13, 4.3 * len(items)),
        constrained_layout=True,
        squeeze=False,
    )
    for row, (ds, rec) in enumerate(items):
        for col, (var, ramp, name) in enumerate(
            zip(
                ("prob_below", "prob_near", "prob_above"),
                (BROWNS, GREYS, TEALS),
                LABELS,
                strict=True,
            )
        ):
            cmap = ListedColormap(["#ffffff", *ramp])
            m = _mesh(axes[row, col], ds[var], cmap, [0.0, 1 / 3, 0.4, 0.5, 0.6, 1.0])
            cb = fig.colorbar(m, ax=axes[row, col], shrink=0.8)
            cb.set_ticks([0.0, 1 / 3, 0.4, 0.5, 0.6, 1.0])
            cb.set_ticklabels(["0", "33", "40", "50", "60", "100 %"])
            axes[row, col].set_title(
                f"{rec['held_out_year']}: probability of {name.lower()}"
            )
            _frame(axes[row, col], domain, rings)
    fig.suptitle(
        "Tercile probabilities; terciles of the training years (33 % = climatology)"
    )
    fig.savefig(OUT / "tercile_probabilities.png", dpi=150)
    plt.close(fig)


def eof_figure(ds, rec, domain, rings):
    comps = ds["components"]
    lat_w = np.sqrt(np.cos(np.deg2rad(ds["lat"])))
    loadings = comps / lat_w  # back from the weighted space
    n = comps.sizes["mode"]
    fig, axes = plt.subplots(2, 3, figsize=(13, 8.6), constrained_layout=True)
    lim = float(np.nanmax(np.abs(loadings)))
    bounds = np.linspace(-lim, lim, 10)
    for i, ax in enumerate(axes.ravel()[:n]):
        m = _mesh(ax, loadings.isel(mode=i), ListedColormap(DIVERGING), bounds)
        mode = rec["modes"][i]
        used = "kept" if mode["used"] else "not kept"
        sel = ", ".join(mode["selected"]) or "none"
        ax.set_title(
            f"Mode {i + 1}: {100 * mode['explained_variance_ratio']:.1f} % ({used})\n"
            f"lasso keeps: {sel}",
            fontsize=8.5,
        )
        _frame(ax, domain, rings)
    fig.colorbar(
        m, ax=axes, label="pattern loading (sign arbitrary)", shrink=0.6, format="%.2f"
    )
    fig.suptitle(
        f"EOF patterns of standardised square-root totals, training years "
        f"{rec['training_years'][0]}-{rec['training_years'][-1]} (held-out {rec['held_out_year']})"
    )
    fig.savefig(OUT / "eof_patterns.png", dpi=150)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--start-month", type=int, required=True)
    parser.add_argument("--years", type=int, nargs="+", required=True)
    args = parser.parse_args()
    config.load_env()
    domain = config.domain(args.domain)
    rings = border_rings(domain)
    folder = output_dir(domain.key, args.season, args.target, args.start_month)
    items = []
    for year in args.years:
        ds = xr.open_zarr(folder / f"heldout_{year}.zarr", consolidated=False).load()
        rec = json.loads((folder / f"heldout_{year}.json").read_text())
        forecast_figure(ds, rec, domain, rings)
        items.append((ds, rec))
    probability_figure(items, domain, rings)
    eof_figure(*items[-1], domain, rings)
    print(f"figures in {OUT}")


if __name__ == "__main__":
    main()
