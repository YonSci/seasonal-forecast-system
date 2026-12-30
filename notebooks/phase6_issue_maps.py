"""Review figures for phase 6. Exploration only; nothing imports this.

Run: python notebooks/phase6_issue_maps.py --domain ethiopia --season belg --year 2026
Reads the hindcast skill of every target and start month, and the published
outlook of every issue of one season year, and writes PNGs to
docs/progress/figures/phase-6/:

- skill_rpss_by_issue.png: the cross-validated RPSS (whole record) of each
  target (rows) and start month (columns); a complete target has no hindcast.
- outlook_by_issue.png: the published outlook map of each target and issue, as
  the site draws it (percent of normal in the outlook colours, grey where there
  is no reliable forecast); a complete target shows the rainfall that fell.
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
import rioxarray  # noqa: F401  (registers the .rio accessor and the rasterio engine)
import xarray as xr
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.patches import Patch

from seasonal import config
from seasonal.data.targets import target_months
from seasonal.pipeline.run_monthly import plan
from seasonal.validation.run_skill import output_dir

sys.path.insert(0, str(Path(__file__).parent))
from phase3_review_maps import MUTED, _frame, border_rings
from phase4_skill_maps import DIVERGING, SKILL_BOUNDS

OUT = config.REPO_ROOT / "docs" / "progress" / "figures" / "phase-6"
MODEL = "eof_baseline"
MONTH = "JFMAMJJASOND"


def _name(months: tuple[int, ...]) -> str:
    return "".join(MONTH[m - 1] for m in months)


def _blank(ax, domain, rings, text):
    _frame(ax, domain, rings)
    ax.text(
        (domain.west + domain.east) / 2,
        (domain.south + domain.north) / 2,
        text,
        ha="center",
        va="center",
        fontsize=9,
        color=MUTED,
    )


def skill_figure(domain, season, rings):
    targets = target_months(season)
    starts = season.start_months
    fig, axes = plt.subplots(
        len(targets),
        len(starts),
        figsize=(3.4 * len(starts), 3.5 * len(targets) + 0.8),
        constrained_layout=True,
        squeeze=False,
    )
    cmap = ListedColormap(DIVERGING)
    norm = BoundaryNorm(SKILL_BOUNDS, cmap.N)
    mesh = None
    for row, (key, months) in enumerate(targets.items()):
        for col, start in enumerate(starts):
            ax = axes[row, col]
            title = f"{_name(months)}, issued month {start}"
            if plan(season, start)[key] == "observed":
                _blank(ax, domain, rings, "complete: observed,\nno hindcast")
                ax.set_title(title, fontsize=9)
                continue
            folder = output_dir(MODEL, domain.key, season.key, key, start)
            grid = xr.open_zarr(folder / "skill_all.zarr", consolidated=False)["rpss"]
            summary = json.loads((folder / "skill.json").read_text())
            country = summary["periods"]["all"]["areas"]["country"]["rpss"]
            mesh = ax.pcolormesh(
                grid["lon"], grid["lat"], grid, cmap=cmap, norm=norm, shading="nearest"
            )
            _frame(ax, domain, rings)
            ax.set_title(f"{title}\ncountry RPSS {country:.3f}", fontsize=9)
    cb = fig.colorbar(mesh, ax=axes, shrink=0.5, orientation="horizontal", pad=0.02)
    cb.set_ticks(SKILL_BOUNDS[1:-1])
    cb.set_label("RPSS against climatology, leave-one-year-out, whole record")
    fig.suptitle(
        f"EOF baseline, {season.name}: skill of each target and start month",
        fontsize=12,
    )
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / "skill_rpss_by_issue.png", dpi=130)
    plt.close(fig)


def outlook_figure(domain, season, year, rings):
    maps = config.map_settings()
    layer = maps.layers["outlook"]
    cmap = ListedColormap(layer.colours)
    bounds = [0.0, *layer.breaks, 1e6]
    norm = BoundaryNorm(bounds, cmap.N)
    grey = ListedColormap([maps.no_reliable_forecast])
    root = config.data_dir() / "outputs" / "published" / domain.key / season.key
    targets = target_months(season)
    starts = season.start_months
    fig, axes = plt.subplots(
        len(targets),
        len(starts),
        figsize=(3.4 * len(starts), 3.5 * len(targets) + 1.0),
        constrained_layout=True,
        squeeze=False,
    )
    for row, (key, months) in enumerate(targets.items()):
        for col, start in enumerate(starts):
            ax = axes[row, col]
            folder = root / f"{year}-{start:02d}" / key
            meta = json.loads((folder / "metadata.json").read_text())
            value = xr.open_dataarray(
                folder / "outlook.tif", engine="rasterio"
            ).squeeze()
            status = xr.open_dataarray(
                folder / "status.tif", engine="rasterio"
            ).squeeze()
            codes = meta["status_codes"]
            no_rel = status == codes["no_reliable_forecast"]
            ax.pcolormesh(
                value["x"],
                value["y"],
                value.where(value.notnull()),
                cmap=cmap,
                norm=norm,
                shading="nearest",
            )
            ax.pcolormesh(
                status["x"],
                status["y"],
                xr.where(no_rel, 1.0, np.nan),
                cmap=grey,
                shading="nearest",
            )
            _frame(ax, domain, rings)
            kind = meta.get("kind", "forecast")
            shares = meta["category_shares"]
            share_text = " / ".join(
                f"{100 * shares[c]:.0f}" for c in ("below", "near", "above")
            )
            known = meta.get("observed_months") or []
            head = f"{_name(months)}, issue {year}-{start:02d}"
            if kind == "observed":
                line = "observed; % below/near/above " + share_text
            else:
                line = (f"incl. observed {_name(tuple(known))}; " if known else "") + (
                    "% below/near/above " + share_text
                )
            ax.set_title(f"{head}\n{line}", fontsize=8)
    handles = [
        Patch(color=c, label=lab)
        for c, lab in zip(
            layer.colours,
            [f"< {layer.breaks[0]:.0f}"]
            + [f"{a:.0f}-{b:.0f}" for a, b in zip(layer.breaks[:-1], layer.breaks[1:])]
            + [f">= {layer.breaks[-1]:.0f}"],
            strict=True,
        )
    ] + [Patch(color=maps.no_reliable_forecast, label="No reliable forecast")]
    fig.legend(
        handles=handles,
        loc="outside lower center",
        ncol=len(handles),
        fontsize=8,
        title="Median rainfall, % of the 1991-2020 median (observed rainfall for a complete target)",
        title_fontsize=9,
        frameon=False,
    )
    fig.suptitle(
        f"{season.name} {year} demonstration: the published outlook of every issue and target\n"
        "Shares of the country's cells most likely (forecast) or measured (observed) below, near "
        "and above normal; the rest is grey or outside the season",
        fontsize=11,
    )
    fig.savefig(OUT / "outlook_by_issue.png", dpi=130)
    plt.close(fig)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--domain", required=True)
    p.add_argument("--season", required=True)
    p.add_argument("--year", type=int, required=True)
    a = p.parse_args()
    config.load_env()
    domain = config.domain(a.domain)
    season = config.seasons()[a.season]
    rings = border_rings(domain)
    skill_figure(domain, season, rings)
    outlook_figure(domain, season, a.year, rings)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
