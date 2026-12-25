"""Review figures for phase 4. Exploration only; nothing imports this.

Run: python notebooks/phase4_skill_maps.py --domain ethiopia --season belg \\
         --target season --start-month 1
Reads the outputs of seasonal.validation.run_skill for the models that have
them and writes PNGs to docs/progress/figures/phase-4/.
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
from seasonal.data import mask
from seasonal.validation.run_skill import MODELS, output_dir

sys.path.insert(0, str(Path(__file__).parent))
from phase3_review_maps import MUTED, TEXT, _frame, border_rings

OUT = config.REPO_ROOT / "docs" / "progress" / "figures" / "phase-4"
NAMES = {"eof_baseline": "EOF baseline", "cca": "CCA benchmark"}
SERIES = {"eof_baseline": "#257de0", "cca": "#f47230"}  # categorical slots 1 and 2
# Diverging: brown below zero, grey around it, teal above (validated poles).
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
SKILL_BOUNDS = [-1.0, -0.3, -0.2, -0.1, -0.03, 0.03, 0.1, 0.2, 0.3, 1.0]
ACC_BOUNDS = [-1.0, -0.6, -0.4, -0.2, -0.05, 0.05, 0.2, 0.4, 0.6, 1.0]
ROC_BOUNDS = [0.0, 0.3, 0.4, 0.45, 0.48, 0.52, 0.55, 0.6, 0.7, 1.0]
MIN_CASES = 100  # hollow markers below this many cases
REGIME = {"south_southeast": "#257de0", "northeast": "#f47230"}


def _mesh(ax, da, bounds):
    cmap = ListedColormap(DIVERGING)
    return ax.pcolormesh(
        da["lon"],
        da["lat"],
        da,
        cmap=cmap,
        norm=BoundaryNorm(bounds, cmap.N),
        shading="nearest",
    )


def skill_figure(model, grids, summary, domain, rings):
    periods = list(grids)
    panels = [
        ("rpss", "RPSS", SKILL_BOUNDS),
        ("acc", "Anomaly correlation", ACC_BOUNDS),
        ("rmsess", "RMSE skill score", SKILL_BOUNDS),
        ("roc_below", "ROC area, below normal", ROC_BOUNDS),
        ("roc_above", "ROC area, above normal", ROC_BOUNDS),
    ]
    fig, axes = plt.subplots(
        len(periods),
        len(panels),
        figsize=(4.0 * len(panels), 4.1 * len(periods)),
        constrained_layout=True,
        squeeze=False,
    )
    for row, period in enumerate(periods):
        g, s = grids[period], summary["periods"][period]
        country = s["areas"]["country"]
        for col, (var, name, bounds) in enumerate(panels):
            ax = axes[row, col]
            m = _mesh(ax, g[var], bounds)
            if var == "acc":
                sig = (g["acc_p_value_one_sided"] < 0.05).values
                lat2, lon2 = xr.broadcast(g["lat"], g["lon"])
                ax.scatter(
                    lon2.transpose("lat", "lon").values[sig],
                    lat2.transpose("lat", "lon").values[sig],
                    s=0.6,
                    color="#1a1a1a",
                    linewidths=0,
                )
            _frame(ax, domain, rings)
            value = country["acc_mean" if var == "acc" else var]
            ax.set_title(
                f"{name}\n{s['years'][0]}-{s['years'][1]}; country {value:.3f}",
                fontsize=9,
            )
            cb = fig.colorbar(m, ax=ax, shrink=0.75, orientation="horizontal", pad=0.02)
            cb.set_ticks(bounds[1:-1])
            cb.ax.tick_params(labelsize=6.5, rotation=45)
    fig.suptitle(
        f"{NAMES[model]}, {summary['season']} {summary['target']}, issued in month "
        f"{summary['start_month']}: leave-one-year-out hindcast\n"
        "Dots on the correlation maps: significant at 5 %, one-sided",
        fontsize=11,
    )
    fig.savefig(OUT / f"skill_maps_{model}.png", dpi=150)
    plt.close(fig)


def reliability_figure(summaries, area="country", period="all"):
    fig, axes = plt.subplots(
        2,
        2,
        figsize=(10, 8),
        constrained_layout=True,
        gridspec_kw={"height_ratios": [3, 1.2]},
    )
    for col, cat in enumerate(("below", "above")):
        ax, hist = axes[0, col], axes[1, col]
        ax.plot([0, 1], [0, 1], color=MUTED, lw=1, ls="--")
        ax.axhline(1 / 3, color=MUTED, lw=0.6, ls=":")
        width = 0.035
        for i, (model, s) in enumerate(summaries.items()):
            rows = s["periods"][period]["reliability"][area][cat]
            used = [r for r in rows if r["count"]]
            x = [r["mean_probability"] for r in used]
            y = [r["observed_frequency"] for r in used]
            ax.plot(x, y, color=SERIES[model], lw=2, label=NAMES[model])
            few = np.array([r["count"] < MIN_CASES for r in used])
            xa, ya = np.array(x), np.array(y)
            ax.scatter(xa[~few], ya[~few], s=30, color=SERIES[model], zorder=3)
            ax.scatter(
                xa[few],
                ya[few],
                s=30,
                facecolor="white",
                edgecolor=SERIES[model],
                linewidths=1.5,
                zorder=3,
            )
            ax.annotate(
                NAMES[model],
                (x[-1], y[-1]),
                xytext=(6, 0),
                textcoords="offset points",
                fontsize=8,
                color=TEXT,
                va="center",
            )
            centres = [np.mean(r["bin"]) for r in rows]
            hist.bar(
                np.array(centres) + (i - 0.5) * width,
                [r["count"] for r in rows],
                width=width * 0.9,
                color=SERIES[model],
                label=NAMES[model],
            )
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.set_aspect("equal")
        ax.set_xlabel(f"Forecast probability of {cat} normal")
        ax.set_ylabel("Observed frequency")
        ax.set_title(f"Reliability, {cat} normal, {area}, pooled cells and years")
        ax.legend(loc="upper left", frameon=False, fontsize=8)
        hist.set_yscale("log")
        hist.set_xlim(0, 1)
        hist.set_xlabel("Forecast probability bin")
        hist.set_ylabel("Cases (log)")
        hist.legend(loc="upper right", frameon=False, fontsize=8)
    years = next(iter(summaries.values()))["periods"][period]["years"]
    fig.suptitle(
        f"Reliability of the tercile probabilities, {years[0]}-{years[1]}; "
        "dashed: perfect reliability, dotted: climatological frequency;\n"
        f"hollow markers: bins with fewer than {MIN_CASES} cases"
    )
    fig.savefig(OUT / f"reliability_{area}_{period}.png", dpi=150)
    plt.close(fig)


def regime_figure(domain, rings, area):
    regimes = xr.open_zarr(mask.regime_store(domain), consolidated=False).load()
    fig, ax = plt.subplots(figsize=(6, 5), constrained_layout=True)
    inside = area.transpose("lat", "lon").values.astype(bool)
    index = np.where(inside, 0.0, np.nan)
    handles = [Patch(color="#e6e6e6", label="Rest of the forecast area")]
    for i, (key, (name, _)) in enumerate(domain.regimes.units.items(), start=1):
        member = regimes[f"in_{key}"].transpose("lat", "lon").values.astype(bool)
        index = np.where(member & inside, float(i), index)
        handles.append(
            Patch(
                color=REGIME[key], label=f"{name}: {int((member & inside).sum())} cells"
            )
        )
    cmap = ListedColormap(["#e6e6e6", *REGIME.values()])
    ax.pcolormesh(
        area["lon"],
        area["lat"],
        index,
        cmap=cmap,
        norm=BoundaryNorm(np.arange(-0.5, len(REGIME) + 0.6), cmap.N),
        shading="nearest",
    )
    _frame(ax, domain, rings)
    ax.set_title("Regimes for reporting skill (ADM2 zones, half the cell area)")
    ax.legend(
        handles=handles,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.12),
        ncol=1,
        fontsize=8,
        frameon=False,
    )
    fig.savefig(OUT / "regimes.png", dpi=150)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--start-month", type=int, default=1)
    args = parser.parse_args()
    config.load_env()
    OUT.mkdir(parents=True, exist_ok=True)
    domain = config.domain(args.domain)
    season = config.seasons()[args.season]
    rings = border_rings(domain)
    summaries = {}
    for model in MODELS:
        out = output_dir(model, domain.key, season.key, args.target, args.start_month)
        if not (out / "skill.json").exists():
            print(f"no outputs for {model}, skipped")
            continue
        summary = json.loads((out / "skill.json").read_text())
        grids = {
            p: xr.open_zarr(out / f"skill_{p}.zarr", consolidated=False).load()
            for p in summary["periods"]
        }
        skill_figure(model, grids, summary, domain, rings)
        summaries[model] = summary
    for period in ("all", "hindcast_period"):
        reliability_figure(summaries, "country", period)
    country = xr.open_zarr(mask.country_store(domain), consolidated=False)
    flags = xr.open_zarr(mask.dry_store(season, domain), consolidated=False)
    regime_figure(
        domain, rings, mask.forecast_area(country, flags, args.target).compute()
    )
    print(f"wrote figures to {OUT}")


if __name__ == "__main__":
    main()
