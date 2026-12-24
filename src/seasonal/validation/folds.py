"""Leave-one-year-out folds (methodology, Validation).

Every step that looks at the data is refitted inside each fold from the
training years only; these helpers only say which years those are.
"""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np


def training_mask(years: np.ndarray, held_out: int) -> np.ndarray:
    """True for every year except the held-out one, which must be present once."""
    years = np.asarray(years)
    held = years == held_out
    if held.sum() != 1:
        raise ValueError(
            f"held-out year {held_out} is in the years {int(held.sum())} times"
        )
    return ~held


def leave_one_year_out(years: np.ndarray) -> Iterator[tuple[int, np.ndarray]]:
    """(held-out year, boolean mask of its training years), in the order given."""
    years = np.asarray(years)
    if len(np.unique(years)) != len(years):
        raise ValueError("years repeat")
    for year in years:
        yield int(year), years != year
