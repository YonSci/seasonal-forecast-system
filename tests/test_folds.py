"""Leave-one-year-out folds."""

import numpy as np
import pytest

from seasonal.validation.folds import leave_one_year_out, training_mask


def test_each_year_is_held_out_once_and_never_trains_its_own_fold():
    years = np.array([2001, 2003, 2002])
    folds = list(leave_one_year_out(years))
    assert [y for y, _ in folds] == [2001, 2003, 2002]
    for year, train in folds:
        assert year not in years[train] and train.sum() == 2


def test_training_mask_refuses_absent_or_repeated_years():
    assert training_mask(np.array([1, 2, 3]), 2).tolist() == [True, False, True]
    with pytest.raises(ValueError, match="0 times"):
        training_mask(np.array([1, 2]), 5)
    with pytest.raises(ValueError, match="repeat"):
        list(leave_one_year_out(np.array([1, 1])))
