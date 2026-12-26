"""Two-sided Student t critical value for whole degrees of freedom (numpy only; scipy is not a dependency).

For integer degrees of freedom P(|T| <= t) is a finite trigonometric series (Abramowitz and Stegun 26.7.3-4), so
the critical value is found by bisection down to the resolution of a float.
"""

from __future__ import annotations

import math


def central_probability(t: float, df: int) -> float:
    """P(|T| <= t) for Student's t with `df` degrees of freedom, `t` >= 0."""
    theta = math.atan(t / math.sqrt(df))
    sin, cos = math.sin(theta), math.cos(theta)
    odd = df % 2
    term, total = (cos if odd else 1.0), 0.0
    for k in range(df // 2):
        total += term
        step = 2 * k + 1 + odd
        term *= cos * cos * step / (step + 1)
    if odd:
        return 2 * (theta + sin * total) / math.pi
    return sin * total


def critical_value(level: float, df: int) -> float:
    """The `t` with P(|T| <= t) = `level`, for 0 < `level` < 1 and `df` >= 1."""
    low, high = 0.0, 1.0
    while central_probability(high, df) < level:
        low, high = high, 2 * high
    while True:
        middle = (low + high) / 2
        if middle in (low, high):
            return middle
        if central_probability(middle, df) < level:
            low = middle
        else:
            high = middle
