"""Review figures for phase 9. Exploration only; nothing imports this.

Run as ``python notebooks/phase9_review.py`` with SEASONAL_DATA_DIR set. Writes
under docs/progress/figures/phase-9/:

- reliability_thresholds.png: the reliability of the three threshold presets
  of the whole season, from the January and the March issues, pooled over the
  cells and the years of the 1993 to 2016 hindcast;
- preset_maps_2026-01.png: the three preset maps of the January 2026
  demonstration of the whole season, as published (grey: withheld).
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import rasterio  # noqa: E402
from matplotlib.colors import BoundaryNorm, ListedColormap  # noqa: E402

from seasonal import config  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "docs" / "progress" / "figures" / "phase-9"
SERIES = {1: "#257de0", 3: "#f47230"}  # categorical slots 1 and 2, as in phases 4 and 7
MONTH = {1: "January issue", 3: "March issue"}
TEXT, MUTED = "#1a1a1a", "#8a8a8a"
MIN_CASES = 100
PRESETS = {
    "dry_1_in_5": "Dry, 1 year in 5 (below the 20th percentile)",
    "dry_1_in_10": "Dry, 1 year in 10 (below the 10th percentile)",
    "wet_1_in_5": "Wet, 1 year in 5 (at or above the 80th percentile)",
}


def hindcast_dir(target: str, start: int) -> Path:
    return (
        config.data_dir()
        / "outputs/hindcast/c3s_multi_regression/ethiopia/belg"
        / target
        / f"start{start:02d}"
    )


def reliability_figure() -> None:
    summaries = {
        s: json.loads((hindcast_dir("season", s) / "thresholds.json").read_text())
        for s in SERIES
    }
    fig, axes = plt.subplots(
        2, 3, figsize=(13, 6.5), constrained_layout=True, gridspec_kw={"height_ratios": [3, 1.1]}
    )
    for col, (key, name) in enumerate(PRESETS.items()):
        ax, hist = axes[0, col], axes[1, col]
        ax.plot([0, 1], [0, 1], color=MUTED, lw=1, ls="--")
        clim = next(iter(summaries.values()))["presets"][key]["climatological_chance"]
        ax.axhline(clim, color=MUTED, lw=0.6, ls=":")
        width = 0.035
        for i, (start, s) in enumerate(summaries.items()):
            p = s["presets"][key]
            rows = p["reliability"]
            used = [r for r in rows if r["n"]]
            x = np.array([r["mean_chance"] for r in used])
            y = np.array([r["observed_frequency"] for r in used])
            few = np.array([r["n"] < MIN_CASES for r in used])
            bss = p["areas"]["country"]["bss"]
            label = f"{MONTH[start]} (BSS {bss:+.2f})"
            ax.plot(x, y, color=SERIES[start], lw=2, label=label)
            ax.scatter(x[~few], y[~few], s=30, color=SERIES[start], zorder=3)
            ax.scatter(
                x[few], y[few], s=30, facecolor="white", edgecolor=SERIES[start],
                linewidths=1.5, zorder=3,
            )
            centres = [(r["low"] + r["high"]) / 2 for r in rows]
            hist.bar(
                np.array(centres) + (i - 0.5) * width,
                [r["n"] for r in rows],
                width=width * 0.9,
                color=SERIES[start],
                label=MONTH[start],
            )
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.set_aspect("equal")
        ax.set_xlabel("Forecast chance")
        ax.set_ylabel("Observed frequency")
        ax.set_title(name, fontsize=10, color=TEXT)
        ax.legend(loc="upper left", frameon=False, fontsize=8)
        hist.set_yscale("log")
        hist.set_xlim(0, 1)
        hist.set_xlabel("Forecast chance bin")
        hist.set_ylabel("Cell-years (log)")
    years = next(iter(summaries.values()))["years"]
    fig.suptitle(
        "Threshold presets of the whole season (February to May), multi-system mean, "
        f"leave-one-year-out {years[0]}-{years[1]}, all cells pooled (area-weighted);\n"
        "dashed: perfect reliability; dotted: climatological chance; "
        f"hollow markers: bins with fewer than {MIN_CASES} cell-years",
        fontsize=10,
    )
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / "reliability_thresholds.png", dpi=150)
    plt.close(fig)


def preset_maps(issue: str = "2026-01", target: str = "season") -> None:
    folder = config.data_dir() / "outputs/published/ethiopia/belg" / issue / target
    meta = json.loads((folder / "metadata.json").read_text())
    keys = [k for k in meta["layers"] if k.startswith("threshold_")]
    fig, axes = plt.subplots(1, len(keys), figsize=(5 * len(keys), 4.6), constrained_layout=True)
    for ax, key in zip(axes, keys, strict=True):
        layer = meta["layers"][key]
        with rasterio.open(folder / layer["cog"]) as d:
            values = d.read(1)
            b = d.bounds
        with rasterio.open(folder / "status.tif") as d:
            status = d.read(1)
        in_area = np.isin(status, [3, 2])  # forecast, no reliable forecast
        grey = in_area & ~np.isfinite(values)
        ax.imshow(
            np.where(grey, 1.0, np.nan),
            extent=(b.left, b.right, b.bottom, b.top),
            cmap=ListedColormap([layer["no_reliable_forecast_colour"]]),
            interpolation="nearest",
        )
        cmap = ListedColormap(layer["colours"])
        norm = BoundaryNorm([0.0, *layer["breaks"], 1.0], cmap.N)
        im = ax.imshow(
            values, extent=(b.left, b.right, b.bottom, b.top), cmap=cmap, norm=norm,
            interpolation="nearest",
        )
        preset = meta["thresholds"]["presets"][key.removeprefix("threshold_")]
        shown = preset["cells_shown"] / preset["cells"]
        ax.set_title(
            f"{PRESETS[key.removeprefix('threshold_')]}\nshown at {shown:.0%} of the cells; "
            f"usual chance {preset['climatological_chance']:.0%}",
            fontsize=9,
        )
        ax.set_xlabel("Longitude (°E)")
        ax.set_ylabel("Latitude (°N)")
        bar = fig.colorbar(im, ax=ax, shrink=0.8, ticks=layer["breaks"])
        bar.ax.set_yticklabels([f"{v:.0%}" for v in layer["breaks"]])
        bar.set_label("Chance of the event")
    fig.suptitle(
        f"Threshold presets, {issue} demonstration of the whole season, as published "
        "(grey: withheld where the preset's hindcast BSS is not above 0)",
        fontsize=10,
    )
    fig.savefig(OUT / f"preset_maps_{issue}.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    config.load_env()
    reliability_figure()
    preset_maps()
