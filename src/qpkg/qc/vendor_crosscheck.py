"""The exported curve statistics against the package's own fit: information only, never an input or a gate.

A statistic is compared when `qc.vendor_crosscheck` states a tolerance for it; without one its difference is only
recorded. An export without statistics passes with `vendor: null`.
"""

from __future__ import annotations

from typing import Any

from ..model.registry import register_check
from ..model.tables import FLOAT_DECIMALS
from .controls import NO_WELLS
from .evaluation import Context, Finding
from .standard_curve import fit_pair, standard_wells

CHECK_ID = "vendor_crosscheck"
STATISTICS = ("slope", "intercept", "r2", "efficiency_pct")


def evaluate_vendor_crosscheck(ctx: Context, check_id: str, plate: str, target_id: str) -> list[Finding]:
    """The `vendor_crosscheck` finding of a plate x target with standard wells or a required curve."""
    if ctx.is_internal(target_id):
        return []
    wells, excluded = standard_wells(ctx, plate, target_id)
    if not (wells or excluded) and "curve_fit" not in ctx.rules["qc"]["required_checks"]:
        return []
    tolerance = ctx.rules["qc"].get(check_id, {})
    on_fail = ctx.rules["checks"].get(check_id, {}).get("on_fail", "review")
    at = {"expected": tolerance, "excluded": excluded, "role": "standard"}
    found = fit_pair(ctx, plate, target_id)
    if found is None:
        reason = "NOT_EVALUABLE_curve" if wells else NO_WELLS
        return [Finding("not_evaluable", on_fail, reason, **at)]
    exported = [w.vendor_stats for w in wells if w.vendor_stats]
    differences = {}
    for name in STATISTICS:
        gaps = [abs(s[name] - found[name]) for s in exported if name in s and found[name] is not None]
        if gaps:
            differences[name] = max(gaps)
    over = [name for name, gap in differences.items() if name in tolerance and gap > tolerance[name]]
    observed: dict[str, Any] = {"vendor": None}
    if differences:
        observed = {"differences": {k: round(v, FLOAT_DECIMALS) for k, v in differences.items()},
                    "not_compared": sorted(set(differences) - set(tolerance))}
    return [Finding("fail" if over else "pass", on_fail, "INFO_vendor_mismatch" if over else "", observed=observed,
                    **at)]


register_check(CHECK_ID, "plate_target", evaluate_vendor_crosscheck)
