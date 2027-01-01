"""Review tables and figures for phase 7. Exploration only; nothing imports this.

Run: python notebooks/phase7_skill.py --domain ethiopia --season belg
Reads skill.json of every model, target and start month over the hindcast
period 1993 to 2016 and writes to docs/progress/figures/phase-7/:

- screening_rpss.png: each C3S system (rows) for each target and start month
  (columns): the country RPSS of its calibrated (ensemble regression)
  hindcast; a system is kept where it is above zero (decision of 2026-12-30).
- comparison_rpss.png: the statistical models (the EOF baseline, CCA and the
  EOF model on ECMWF forecast SST), the multi-system mean and the two hybrids
  for each target and start month. The published forecast is the CCA hybrid
  (decision of 2027-01-01).

For an issue with an observed part the score is ``rpss_added``, the RPSS
against the observed part plus the climatology of the months remaining, so
every model is judged on what it forecasts. Markdown tables of the same
numbers go to stdout, with the raw and extended-logistic scores as well.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import BoundaryNorm, ListedColormap

ROOT = Path(__file__).resolve().parents[1]
FIGURES = ROOT / "docs" / "progress" / "figures" / "phase-7"
CASES = (
    [("season", m) for m in range(1, 6)]
    + [("FM", m) for m in range(1, 4)]
    + [("AM", m) for m in range(1, 6)]
)
SYSTEMS = [
    "ecmwf",
    "meteo_france",
    "ukmo",
    "dwd",
    "cmcc",
    "ncep",
    "jma",
    "eccc_4",
    "eccc_5",
    "bom",
]
COMPARE = [
    "eof_baseline",
    "cca",
    "eof_forecast_sst",
    "c3s_multi_regression",
    "hybrid_eof_baseline",
    "hybrid_cca",
]
LABELS = {
    "eof_baseline": "EOF baseline",
    "cca": "CCA",
    "eof_forecast_sst": "EOF, forecast SST",
    "c3s_multi_regression": "C3S multi-system",
    "hybrid_eof_baseline": "Hybrid, EOF",
    "hybrid_cca": "Hybrid, CCA",
}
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
BOUNDS = [-1.0, -0.3, -0.2, -0.1, -0.03, 0.03, 0.1, 0.2, 0.3, 1.0]


def score(
    data: Path, domain: str, season: str, model: str, target: str, start: int
) -> float:
    path = (
        data
        / "outputs"
        / "hindcast"
        / model
        / domain
        / season
        / target
        / f"start{start:02d}"
        / "skill.json"
    )
    if not path.is_file():
        return np.nan
    area = json.loads(path.read_text())["periods"]["hindcast_period"]["areas"][
        "country"
    ]
    return area.get("rpss_added", area["rpss"])


def heatmap(values: np.ndarray, rows: list[str], title: str, path: Path) -> None:
    cols = [f"{t} {m}" for t, m in CASES]
    fig, ax = plt.subplots(figsize=(1.0 + 0.62 * len(cols), 0.9 + 0.42 * len(rows)))
    cmap = ListedColormap(DIVERGING)
    cmap.set_bad("#ffffff")
    ax.imshow(
        np.ma.masked_invalid(values),
        cmap=cmap,
        norm=BoundaryNorm(BOUNDS, cmap.N),
        aspect="auto",
    )
    for i in range(len(rows)):
        for j in range(len(cols)):
            v = values[i, j]
            text = "–" if np.isnan(v) else f"{v:.2f}"
            dark = not np.isnan(v) and abs(v) >= 0.2
            ax.text(
                j,
                i,
                text,
                ha="center",
                va="center",
                fontsize=8,
                color="#ffffff" if dark else "#1a1a1a",
            )
    ax.set_xticks(range(len(cols)), cols, rotation=45, ha="right", fontsize=8)
    ax.set_yticks(range(len(rows)), rows, fontsize=9)
    ax.set_xticks(np.arange(len(cols) + 1) - 0.5, minor=True)
    ax.set_yticks(np.arange(len(rows) + 1) - 0.5, minor=True)
    ax.grid(which="minor", color="#ffffff", linewidth=2)
    ax.tick_params(which="minor", length=0)
    for side in ax.spines.values():
        side.set_visible(False)
    ax.set_title(title, fontsize=10, loc="left")
    fig.text(
        0.01,
        0.01,
        "Target and start month. Country RPSS over 1993 to 2016; against the measured months plus usual rainfall where months are already measured. – : not run.",
        fontsize=7,
        color="#555555",
    )
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(path, dpi=150)
    plt.close(fig)


def table(values: np.ndarray, rows: list[str]) -> str:
    head = "| | " + " | ".join(f"{t} {m}" for t, m in CASES) + " |"
    sep = "|---" * (len(CASES) + 1) + "|"
    lines = [head, sep]
    for name, row in zip(rows, values, strict=True):
        lines.append(
            f"| {name} | "
            + " | ".join("–" if np.isnan(v) else f"{v:.3f}" for v in row)
            + " |"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument("--data", default=str(ROOT / "data"))
    args = parser.parse_args()
    data = Path(args.data)
    FIGURES.mkdir(parents=True, exist_ok=True)
    for method in ("raw", "regression", "elr"):
        v = np.array(
            [
                [
                    score(data, args.domain, args.season, f"c3s_{s}_{method}", t, m)
                    for t, m in CASES
                ]
                for s in SYSTEMS
            ]
        )
        print(f"\n### C3S {method}\n\n{table(v, SYSTEMS)}")
        if method == "regression":
            heatmap(
                v,
                SYSTEMS,
                "Calibrated C3S systems (ensemble regression): kept where above 0",
                FIGURES / "screening_rpss.png",
            )
            kept = (v > 0).sum(0)
            print(
                "\nsystems kept: "
                + ", ".join(
                    f"{t} {m}: {k}" for (t, m), k in zip(CASES, kept, strict=True)
                )
            )
    v = np.array(
        [
            [score(data, args.domain, args.season, model, t, m) for t, m in CASES]
            for model in COMPARE
        ]
    )
    rows = [LABELS[m] for m in COMPARE]
    print(f"\n### Comparison\n\n{table(v, rows)}")
    heatmap(
        v,
        rows,
        "Statistical, dynamical and hybrid forecasts",
        FIGURES / "comparison_rpss.png",
    )


if __name__ == "__main__":
    main()
