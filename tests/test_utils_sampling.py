from __future__ import annotations

import pytest

from scanner.utils.sampling import subsample_evenly


def test_returns_input_when_it_fits():
    items = ["a", "b", "c"]
    assert subsample_evenly(items, 3) == items
    assert subsample_evenly(items, 10) == items


def test_empty_input():
    assert subsample_evenly([], 5) == []


def test_keeps_first_and_last_and_spacing():
    assert subsample_evenly(list(range(10)), 4) == [0, 3, 6, 9]


def test_max_count_one_returns_first():
    assert subsample_evenly([7, 8, 9], 1) == [7]


def test_result_length_never_exceeds_max():
    assert len(subsample_evenly(list(range(101)), 7)) == 7


def test_rejects_non_positive_max():
    with pytest.raises(ValueError):
        subsample_evenly([1], 0)
