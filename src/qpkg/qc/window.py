"""The `run_mean_sd` window centre (contracts section 5), used by control expectations and the plate trend.

Pool the amplified wells of one role on one target across every plate of the run. Each well is tested against the
mean and sample standard deviation of the others: it passes when |Cq - mean| <= k SD.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import NamedTuple

from .evaluation import exact


class Window(NamedTuple):
    status: str                  # pass | fail | not_evaluable (fewer than two other pooled wells)
    low: float | None = None
    high: float | None = None


def run_mean_sd(pooled_cq: Sequence[float], k_sd: float) -> list[Window]:
    """One result per pooled Cq, in order; a well that did not amplify is not part of the pool."""
    values = [exact(v) for v in pooled_cq]
    total, squares = sum(values), sum(v * v for v in values)
    out = []
    for value in values:
        n = len(values) - 1
        if n < 2:
            out.append(Window("not_evaluable"))
            continue
        mean = (total - value) / n
        variance = (squares - value * value - n * mean * mean) / (n - 1)
        reach = exact(k_sd) ** 2 * variance
        half = math.sqrt(reach)
        status = "pass" if (value - mean) ** 2 <= reach else "fail"
        out.append(Window(status, float(mean) - half, float(mean) + half))
    return out
