from __future__ import annotations

from typing import TypeVar

T = TypeVar("T")


def subsample_evenly(items: list[T], max_count: int) -> list[T]:
    """Return up to *max_count* evenly spaced elements of *items*, order preserved.

    The list is returned unchanged when it already fits. The first and last
    elements are always kept when ``max_count >= 2``.

    Raises:
        ValueError: if *max_count* is less than 1.
    """
    if max_count < 1:
        raise ValueError("max_count must be at least 1")
    n = len(items)
    if n <= max_count:
        return items
    if max_count == 1:
        return [items[0]]
    indices = [round(i * (n - 1) / (max_count - 1)) for i in range(max_count)]
    return [items[i] for i in indices]
