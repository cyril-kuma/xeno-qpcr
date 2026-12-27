"""Standards completeness (design 4.3): every routine level amplifies, and enough levels remain for a curve."""

from __future__ import annotations

from ..model.registry import register_check
from .controls import NO_WELLS, applies, by_group, evaluate_control, with_fallback, withheld_scopes
from .evaluation import Context, Finding, position
from .rows import limits

CHECK = "standards_complete"
INCOMPLETE = "FAIL_standards_incomplete"


def missing_levels(routine: set[float], amplified: dict[float, int], min_replicates: int,
                   min_levels: int) -> tuple[list[float], bool]:
    """(routine levels short of `min_replicates` amplified wells, whether enough levels remain)."""
    complete = {level for level, n in amplified.items() if n >= min_replicates}
    return sorted(routine - complete), len(complete) >= min_levels


def evaluate_standards(ctx: Context, check_id: str, plate: str, target_id: str) -> list[Finding]:
    """An internal control sharing the standard wells has no series of its own: its row alone judges it."""
    if ctx.is_internal(target_id):
        return evaluate_control(ctx, check_id, plate, target_id)
    row = applies(ctx, check_id, target_id)
    on_fail = row.get("on_fail") or ctx.rules["checks"][check_id]["on_fail"]
    wells, excluded = ctx.of_role(plate, target_id, "standard")
    base = {"on_fail": on_fail, "withholds": withheld_scopes(ctx, check_id, row, on_fail), "excluded": excluded,
            "role": "standard"}
    if not wells:
        return [with_fallback(Finding("not_evaluable", reason_code=NO_WELLS, **base))]
    qc = ctx.rules["qc"]
    # every level the design declares, omitted wells included: a level omitted in full is a missing level
    declared = {w.quantity for w in [*wells, *ctx.excluded.get((plate, target_id), [])]
                if w.role == "standard" and w.quantity is not None}
    routine = set((ctx.targets[target_id].standards or {}).get("routine_levels") or declared)
    amplified: dict[float, int] = {}
    for well in wells:
        if well.amplified and well.quantity is not None:
            amplified[well.quantity] = amplified.get(well.quantity, 0) + 1
    min_replicates = qc["standards_complete"]["min_replicates_amplified"]
    min_levels = limits(ctx, target_id, "curve_fit").get("min_levels", 0)
    short, enough = missing_levels(routine, amplified, min_replicates, min_levels)
    failed = bool(short) or not enough
    silent = [w.well for w in wells if not w.amplified and w.quantity in short]
    finding = Finding("fail" if failed else "pass",
                      reason_code=(row.get("verdict_code") or INCOMPLETE) if failed else "",
                      evidence=sorted(silent, key=position),
                      observed={"levels_amplified": len(amplified), "levels_short": short},
                      expected={"min_replicates_amplified": min_replicates, "min_levels": min_levels}, **base)
    return by_group(ctx, finding, {w.well: w.sample_id for w in wells})


register_check(CHECK, "plate_target", evaluate_standards)
