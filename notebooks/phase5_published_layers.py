"""Phase 5 review figure: the published layers as their map tiles draw them.

Run as ``python notebooks/phase5_published_layers.py <published forecast folder>``.
Stitches the zoom-6 tiles of every layer listed in metadata.json, crops them to
the grid bounds and adds the legend from the metadata. Writes
docs/progress/figures/phase-5/published_layers.png. Exploration only.
"""

from __future__ import annotations

import json
import math
import sys
import warnings
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import itertools

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch
from pmtiles.reader import MmapSource, all_tiles
from rasterio.errors import NotGeoreferencedWarning
from rasterio.io import MemoryFile

ZOOM = 6
SIZE = 256
OUT = Path(__file__).resolve().parents[1] / "docs/progress/figures/phase-5"
TITLES = {
    "outlook": "Rainfall outlook (% of 1991-2020 median)",
    "prob_below": "Chance of below normal",
    "prob_near": "Chance of near normal",
    "prob_above": "Chance of above normal",
    "skill": "Skill (cross-validated RPSS)",
}


def mercator_px(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    n = 2**zoom * SIZE
    r = math.radians(lat)
    y = (1 - math.log(math.tan(r) + 1 / math.cos(r)) / math.pi) / 2 * n
    return (lon + 180) / 360 * n, y


def mosaic(path: Path, bounds: dict) -> np.ndarray:
    with path.open("rb") as fh:
        found = {zxy: d for zxy, d in all_tiles(MmapSource(fh)) if zxy[0] == ZOOM}
    x0, y0 = mercator_px(bounds["north"], bounds["west"], ZOOM)
    x1, y1 = mercator_px(bounds["south"], bounds["east"], ZOOM)
    tx0, ty0 = int(x0 // SIZE), int(y0 // SIZE)
    tx1, ty1 = int(x1 // SIZE), int(y1 // SIZE)
    img = np.zeros(((ty1 - ty0 + 1) * SIZE, (tx1 - tx0 + 1) * SIZE, 4), np.uint8)
    for (_, x, y), data in found.items():
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", NotGeoreferencedWarning)
            with MemoryFile(data) as m, m.open() as d:
                a = d.read()
        if a.shape[0] == 3:
            a = np.concatenate([a, np.full((1, SIZE, SIZE), 255, np.uint8)])
        img[
            (y - ty0) * SIZE : (y - ty0 + 1) * SIZE,
            (x - tx0) * SIZE : (x - tx0 + 1) * SIZE,
        ] = np.moveaxis(a, 0, -1)
    ox, oy = tx0 * SIZE, ty0 * SIZE
    return img[int(y0 - oy) : int(y1 - oy), int(x0 - ox) : int(x1 - ox)]


def labels(breaks: list[float], units: str) -> list[str]:
    fmt = (
        (lambda v: f"{v * 100:.0f}%")
        if units == "probability"
        else (lambda v: f"{v:g}")
    )
    out = [f"< {fmt(breaks[0])}"]
    out += [f"{fmt(a)} to {fmt(b)}" for a, b in itertools.pairwise(breaks)]
    return [*out, f">= {fmt(breaks[-1])}"]


def legend_labels(layer: dict, meta: dict) -> list[str]:
    out = labels(layer["breaks"], layer["units"])
    if layer["variable"] == meta["skill_mask"]["score"]:  # at or below: grey
        out[0] = f"{meta['skill_mask']['greater_than']:g} to {layer['breaks'][0]:g}"
    return out


def main(folder: str) -> None:
    folder = Path(folder)
    meta = json.loads((folder / "metadata.json").read_text())
    bounds = meta["grid"]["bounds"]
    layers = meta["layers"]
    fig, axes = plt.subplots(1, len(layers), figsize=(4.2 * len(layers), 5.6))
    for ax, (key, layer) in zip(axes, layers.items()):
        img = mosaic(folder / layer["pmtiles"], bounds)
        ax.imshow(img, interpolation="nearest")
        ax.set_title(TITLES.get(key, key), fontsize=10)
        ax.set_axis_off()
        handles = [
            Patch(facecolor=c, edgecolor="#55635C", linewidth=0.4, label=t)
            for c, t in zip(layer["colours"], legend_labels(layer, meta))
        ]
        if layer["masked_by_skill"]:
            handles.append(
                Patch(
                    facecolor=layer["no_reliable_forecast_colour"],
                    edgecolor="#55635C",
                    linewidth=0.4,
                    label="No reliable forecast",
                )
            )
        ax.legend(
            handles=handles[::-1],
            loc="upper center",
            bbox_to_anchor=(0.5, -0.02),
            ncol=2,
            fontsize=7.5,
            frameon=False,
        )
    shares = meta["category_shares"]
    fig.suptitle(
        f"DEMONSTRATION, not an issued forecast: {meta['season']} {meta['season_year']} "
        f"whole season, issue {meta['issue']}, {meta['model']}; trained "
        f"{meta['training_years'][0]}-{meta['training_years'][1]}, terciles "
        f"{meta['tercile_reference_period'][0]}-{meta['tercile_reference_period'][1]}\n"
        f"Share of the country where the category is most likely: below "
        f"{shares['below']:.0%}, near {shares['near']:.0%}, above {shares['above']:.0%}; "
        f"no reliable forecast {shares['no_reliable_forecast']:.0%} (grey, skill score "
        f"<= {meta['skill_mask']['greater_than']:g})",
        fontsize=10,
    )
    fig.tight_layout()
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / "published_layers.png", dpi=110)
    print(f"wrote {OUT / 'published_layers.png'}")


if __name__ == "__main__":
    main(sys.argv[1])
