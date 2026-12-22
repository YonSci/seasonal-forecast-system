"""The analysis grid of a domain, and checks that a source grid nests inside it."""

from __future__ import annotations

import numpy as np

from seasonal.config import Domain

TOLERANCE = 1e-6


def _centres(start: float, stop: float, step: float) -> np.ndarray:
    n = round((stop - start) / step)
    return np.round(start + step * (np.arange(n) + 0.5), 6)


def analysis_grid(domain: Domain) -> tuple[np.ndarray, np.ndarray]:
    """Cell centres (lat, lon) of the domain's grid, both ascending."""
    return (
        _centres(domain.south, domain.north, domain.resolution),
        _centres(domain.west, domain.east, domain.resolution),
    )


def fine_grid(
    domain: Domain, source_resolution: float
) -> tuple[np.ndarray, np.ndarray]:
    """Cell centres (lat, lon) of a finer source grid over the same bounds."""
    return (
        _centres(domain.south, domain.north, source_resolution),
        _centres(domain.west, domain.east, source_resolution),
    )


def block_factor(source_resolution: float, domain: Domain) -> int:
    """How many source cells along each side make one analysis cell.

    Raises ValueError when the source cells do not nest exactly.
    """
    factor = domain.resolution / source_resolution
    if factor < 1 - TOLERANCE or abs(factor - round(factor)) > TOLERANCE:
        raise ValueError(
            f"A {source_resolution} degree grid does not nest in the "
            f"{domain.resolution} degree analysis grid."
        )
    return round(factor)
