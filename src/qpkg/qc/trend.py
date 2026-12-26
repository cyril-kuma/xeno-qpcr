"""Cross-plate positive-control trend (contracts section 6): each plate's mean against the other plates of the run.

A plate is flagged when its mean positive-control Cq differs from the mean of the other plates' means by more than
`k_sd` sample standard deviations of those. Leaving the plate out of its own reference is what lets one drifting
plate be seen. The arithmetic is exact, so plates with equal means never differ by rounding.
"""

from __future__ import annotations

from typing import Any

from ..model.coverage import CHECK_NEEDS
from ..model.registry import register_check
from ..model.tables import FLOAT_DECIMALS
from .evaluation import Context, Finding, exact, position
from .rows import analyte_pairs

CHECK_ID = "positive_control_trend"
_ROLE = CHECK_NEEDS["positive_control"][0]
_ANY = "*"


def flagged_plates(means: dict[str, Any], k_sd: Any) -> list[str]:
    """The plates whose mean is farther than k SD from the other plates' means; needs three plates."""
    out = []
    for plate, mean in means.items():
        others = [m for p, m in means.items() if p != plate]
        centre = sum(others) / len(others)
        variance = sum((m - centre) ** 2 for m in others) / (len(others) - 1)
        if (mean - centre) ** 2 > exact(k_sd) ** 2 * variance:
            out.append(plate)
    return out


def _withheld(ctx: Context, plates: list[str], target_id: str) -> list[dict[str, str]]:
    """The pairs `this_target` and `plate` name on the flagged plates; other scopes are resolved by the gate.

    This check's declared scopes would reach every plate, so the flagged pairs are named. A withholding check that
    names no scope closes its own pair (design 4.5), here on the flagged plates only.
    """
    check = ctx.rules["checks"][CHECK_ID]
    if check["on_fail"] != "withhold":
        return []
    scopes = check["withholds"] or ["this_target"]
    if any(isinstance(s, dict) for s in scopes):     # a plate mean names no sample to group by (rule contract 3)
        scopes = [*scopes, "this_target"]
    return [{"plate_id": p, "target_id": t} for p, t in analyte_pairs(ctx)
            if p in plates and ("plate" in scopes or ("this_target" in scopes and t == target_id))]


def evaluate_trend(ctx: Context, check_id: str) -> list[tuple[str, str, Finding]]:
    """One run-level `positive_control_trend` finding per target on the layouts, internal controls aside."""
    k_sd = ctx.rules["qc"][check_id]["k_sd"]
    on_fail = ctx.rules["checks"][check_id]["on_fail"]
    out = []
    for target in sorted({t for _, t in analyte_pairs(ctx)}):
        means, evidence_of, silent, excluded = {}, {}, [], []
        for plate in ctx.plates:
            wells, gone = ctx.of_role(plate, target, _ROLE)
            excluded += [f"{plate}:{w}" for w in gone]
            amplified = [w for w in wells if w.amplified]
            if amplified:
                means[plate] = sum(exact(w.cq) for w in amplified) / len(amplified)
                evidence_of[plate] = sorted((w.well for w in amplified), key=position)
            elif wells:
                silent.append(plate)
        observed: dict[str, Any] = {"plate_means": {p: round(float(m), FLOAT_DECIMALS) for p, m in means.items()},
                                    "plates_without_amplified_control": silent}
        at = {"expected": {"k_sd": k_sd}, "excluded": excluded, "role": _ROLE}
        if len(means) - 2 < 1:
            # no plate can be singled out, so the target's pair on every plate is named
            found = Finding("not_evaluable", on_fail, "NOT_EVALUABLE_plates", observed=observed,
                            withholds=_withheld(ctx, ctx.plates, target), **at)
        else:
            plates = flagged_plates(means, k_sd)
            found = Finding("fail" if plates else "pass", on_fail,
                            "FAIL_positive_control_trend" if plates else "",
                            evidence=[f"{p}:{w}" for p in plates for w in evidence_of[p]],
                            observed={**observed, "flagged_plates": plates},
                            withholds=_withheld(ctx, plates, target), **at)
        out.append((_ANY, target, found))
    return out


register_check(CHECK_ID, "run", evaluate_trend)
