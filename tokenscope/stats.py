"""Small statistics helpers.

Deliberately hand-written: tokenscope ships with no runtime dependencies, and a
benchmark that pulls a numerics stack to compute a median is a benchmark whose
install can fail.
"""

from __future__ import annotations

import math


def percentile(values, p):
    """Linear-interpolated percentile. p is 0..100. Raises on empty input."""
    if not values:
        raise ValueError("percentile of no values")
    if not 0.0 <= p <= 100.0:
        raise ValueError("percentile out of range: %r" % (p,))
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (len(ordered) - 1) * (p / 100.0)
    low = int(math.floor(rank))
    high = int(math.ceil(rank))
    if low == high:
        return float(ordered[low])
    frac = rank - low
    return float(ordered[low]) * (1.0 - frac) + float(ordered[high]) * frac


def median(values):
    return percentile(values, 50.0)


def stdev(values):
    """Sample standard deviation; 0.0 for fewer than two values."""
    n = len(values)
    if n < 2:
        return 0.0
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / (n - 1)
    return math.sqrt(var)


def minimum(values):
    if not values:
        raise ValueError("minimum of no values")
    return float(min(values))


def maximum(values):
    if not values:
        raise ValueError("maximum of no values")
    return float(max(values))


def summarise(values):
    """The four numbers a reader wants about a set of samples."""
    if not values:
        raise ValueError("summarise of no values")
    return {
        "n": len(values),
        "median": median(values),
        "min": minimum(values),
        "max": maximum(values),
        "stdev": stdev(values),
    }
