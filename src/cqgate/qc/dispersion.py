"""Replicate dispersion of the standards (design 4.3): the Cq range of each level against its limit.

The evidence well of a level that exceeds the limit is its replicate farthest from the fitted line; no well is
dropped. Without a fitted line, or without a level holding two amplified wells, there is nothing to judge.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from ..model.registry import register_check
from .controls import NO_WELLS
from .evaluation import Context, Finding, exact, position
from .rows import findings, limits
from .standard_curve import fit_pair, standard_wells, used_wells

CHECK_ID = "replicate_dispersion"


def evaluate_dispersion(ctx: Context, check_id: str, plate: str, target_id: str) -> list[Finding]:
    """The `replicate_dispersion` finding of one plate x target; none for an internal control."""
    if ctx.is_internal(target_id):
        return []
    limit = limits(ctx, target_id, check_id)
    wells, excluded = standard_wells(ctx, plate, target_id)
    at = {"expected": limit, "excluded": excluded, "role": "standard"}
    levels: dict[float, list] = {}
    for well in used_wells(wells):
        levels.setdefault(well.quantity, []).append(well)
    replicated = {level: group for level, group in levels.items() if len(group) >= 2}
    line = fit_pair(ctx, plate, target_id)
    if line is None or not replicated:
        reason = "NOT_EVALUABLE_replicates" if wells else NO_WELLS
        return findings(ctx, check_id, "not_evaluable", wells, reason_code=reason, **at)

    def distance(well) -> float:
        return abs(float(well.cq) - (line["slope"] * float(np.log10(well.quantity)) + line["intercept"]))

    most = exact(limit["max_std_replicate_range_cq"])
    ranges, over, evidence = [], {}, []
    for level, group in sorted(replicated.items()):
        values = [exact(w.cq) for w in group]
        spread = max(values) - min(values)
        ranges.append(spread)
        if spread > most:
            over[f"{level:g}"] = float(spread)
            evidence.append(max(group, key=lambda w: (distance(w), position(w.well))).well)
    observed: dict[str, Any] = {"max_range_cq": float(max(ranges)), "levels_over_limit": over}
    return findings(ctx, check_id, "fail" if evidence else "pass", wells,
                    reason_code="FAIL_replicate_dispersion" if evidence else "",
                    evidence=sorted(evidence, key=position), observed=observed, **at)


register_check(CHECK_ID, "plate_target", evaluate_dispersion)
