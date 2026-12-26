"""The control expectation matrix (design 4.4; rule contracts 3, 4 and 7).

For each plate x target a control check takes the wells of its role, resolves the most specific expectation row,
judges every well against the row's outcome, combines the wells by the row's aggregation and returns one finding.
A custom control role is judged by the same code under its `control:<role>` id. Every limit comes from the rules.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..config.contracts import check_role, judges, row_for
from ..model.registry import CONTROL_CHECK_TEMPLATE, control_check_role, register_check
from .evaluation import Context, Finding, Well, decimal, position
from .window import run_mean_sd

CONTROL_CHECKS = ("ntc_clean", "extraction_blank_clean", "positive_control", "matrix_negative", "ipc_matrix_control")
NO_WELLS = "NOT_EVALUABLE_no_wells"


def applies(ctx: Context, check_id: str, target_id: str) -> dict[str, Any] | None:
    """The expectation row `check_id` judges `target_id` by; {} when it applies without one, None when it does not.

    A built-in check applies to every target of its kind, so that missing evidence is reported. It reads an
    internal-control target only where a row says what is expected of it, and so does `control:<role>` any target.
    """
    internal = ctx.is_internal(target_id)
    if check_id in CONTROL_CHECKS and not judges(check_id, internal):
        return None
    row = row_for(ctx.rules["expectations"], check_role(check_id), ctx.targets[target_id])
    if not row and (internal or control_check_role(check_id)):
        return None
    return row


def control_cap(ctx: Context, target_id: str) -> Decimal:
    """The Cq at or below which amplification contaminates a control (design 2.6)."""
    stated = ctx.rules["qc"].get("control_amplification_cq_max")
    if stated is None:
        stated = ctx.targets[target_id].thresholds.get("positive_cq_max", ctx.rules["calling"]["positive_cq_max"])
    return decimal(stated)


def median(values: list[Decimal]) -> Decimal:
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


def shift_exceeded(cq: Decimal, reference: list[Decimal], max_shift: Decimal) -> bool:
    """cq - mean(reference) > max_shift, without dividing: a shift exactly at the limit passes."""
    return len(reference) * cq - sum(reference) > len(reference) * max_shift


def aggregate_fails(n_wells: int, n_bad: int, row: dict[str, Any]) -> bool:
    how = row.get("aggregation", "all_wells")
    if how == "any_well":
        return n_bad == n_wells
    if how == "min_fraction":
        return n_wells - n_bad < decimal(row["min_fraction"]) * n_wells
    return n_bad > 0


def _outside_run(ctx: Context, plate: str, target_id: str, role: str, k_sd: float, wells: list[Well],
                 code: str) -> tuple[dict[str, str], str]:
    """run_mean_sd (rule contract 5): each well against the other amplified wells of its role on every plate."""
    pool = [(p, w) for p in ctx.plates for w in ctx.of_role(p, target_id, role)[0] if w.amplified]
    results = run_mean_sd([w.cq for _, w in pool], k_sd)
    mine = {w.well: result.status for (p, w), result in zip(pool, results, strict=True) if p == plate}
    if "not_evaluable" in mine.values():
        return {}, "NOT_EVALUABLE_pool"
    bad = {w.well: code for w in wells if not w.amplified}
    bad.update({well: f"FAIL_{role}_drift" for well, status in mine.items() if status == "fail"})
    return bad, ""


def judge(ctx: Context, plate: str, target_id: str, role: str, row: dict[str, Any],
          wells: list[Well]) -> tuple[dict[str, str], str, dict[str, Any]]:
    """(violating well -> reason code, why the row cannot be judged, what was expected)."""
    outcome, code = row["outcome"], row["verdict_code"]
    bad: dict[str, str] = {}
    expected: dict[str, Any] = {"outcome": outcome}
    if outcome == "any":
        pass
    elif outcome == "undetermined":
        cap = control_cap(ctx, target_id)
        expected["control_amplification_cq_max"] = float(cap)
        bad = {w.well: code for w in wells if w.amplified and w.cq <= cap}
    elif outcome == "amplify":
        bad = {w.well: code for w in wells if not w.amplified}
    elif outcome == "amplify_le_max":
        limit = decimal(row["max_cq"])
        expected["max_cq"] = row["max_cq"]
        bad = {w.well: code for w in wells if not w.amplified or w.cq > limit}
    elif outcome == "within_window":
        window = row["window"]
        expected["window"] = window
        if window["center"] == "run_mean_sd":
            bad, unjudged = _outside_run(ctx, plate, target_id, role, window["k_sd"], wells, code)
            return bad, unjudged, expected
        if window["center"] not in ("plate_median", "run_median"):
            return bad, f"NOT_EVALUABLE_window_{window['center']}", expected
        plates = [plate] if window["center"] == "plate_median" else ctx.plates
        pool = [w.cq for p in plates for w in ctx.of_role(p, target_id, role)[0] if w.amplified]
        half = decimal(window["half_width_cq"])
        centre = median(pool) if pool else None
        for w in wells:
            if not w.amplified:
                bad[w.well] = code
            elif abs(w.cq - centre) > half:
                bad[w.well] = f"FAIL_{role}_drift"
    elif outcome == "shift_le":
        shift = row["shift"]
        expected["shift"] = shift
        reference = [w.cq for w in ctx.of_role(plate, target_id, shift["reference_role"])[0] if w.amplified]
        if not reference:
            return bad, "NOT_EVALUABLE_no_reference", expected
        limit = decimal(shift["max_shift_cq"])
        bad = {w.well: code for w in wells if not w.amplified or shift_exceeded(w.cq, reference, limit)}
    else:
        return bad, f"NOT_EVALUABLE_outcome_{outcome}", expected
    return bad, "", expected


def withheld_scopes(ctx: Context, check_id: str, row: dict[str, Any], on_fail: str) -> list[dict[str, str]]:
    """The scopes the check and its row name, as declared; the gate resolves them to plate x target pairs.

    A withholding verdict that names none closes its own pair (design 4.5).
    """
    if on_fail != "withhold":
        return []
    named = [*ctx.rules["checks"].get(check_id, {}).get("withholds", []), *row.get("withholds", [])]
    scopes = [w if isinstance(w, dict) else {"scope": w} for w in named]
    return [s for i, s in enumerate(scopes) if s not in scopes[:i]] or [{"scope": "this_target"}]


def with_fallback(finding: Finding) -> Finding:
    """A verdict that must withhold by group but has no group still closes its own pair: never a silent pass."""
    if finding.status == "not_evaluable" and any("group_by" in w for w in finding.withholds):
        if {"scope": "this_target"} not in finding.withholds:
            finding.withholds = [*finding.withholds, {"scope": "this_target"}]
    return finding


def by_group(ctx: Context, finding: Finding, bad_samples: dict[str, str]) -> list[Finding]:
    """One finding per group of the failing wells' samples (rule contract 3).

    `bad_samples` maps a violating well to its sample. A well whose sample has no value for the grouping attribute
    makes its own `not_evaluable` finding, and so does a failure with no well to take a group from.
    """
    attributes = [w["group_by"] for w in finding.withholds if "group_by" in w]
    if finding.status != "fail" or not attributes:
        return [with_fallback(finding)]
    if not finding.evidence:
        return [with_fallback(Finding(**{**vars(finding), "status": "not_evaluable",
                                         "reason_code": "NOT_EVALUABLE_no_group"}))]
    scopes = [w for w in finding.withholds if "scope" in w]
    out, ungrouped = [], set()
    for attribute in attributes:
        groups: dict[str, list[str]] = {}
        for well in finding.evidence:
            value = ctx.attribute(bad_samples[well], attribute)
            if value:
                groups.setdefault(value, []).append(well)
            else:
                ungrouped.add(well)
        for value, wells in sorted(groups.items()):
            out.append(Finding(**{**vars(finding), "evidence": wells, "group": {"attribute": attribute, "value": value},
                                  "withholds": [*scopes, {"group_by": attribute}]}))
    if ungrouped:
        out.append(with_fallback(Finding(**{**vars(finding), "status": "not_evaluable",
                                            "reason_code": "NOT_EVALUABLE_no_group",
                                            "evidence": sorted(ungrouped, key=position)})))
    return out


def evaluate_control(ctx: Context, check_id: str, plate: str, target_id: str) -> list[Finding]:
    """The findings of one control check on one plate x target; empty when the check does not apply to the target."""
    row = applies(ctx, check_id, target_id)
    if row is None:
        return []
    role = check_role(check_id)
    on_fail = row.get("on_fail") or ctx.rules["checks"][check_id]["on_fail"]
    wells, excluded = ctx.of_role(plate, target_id, role)
    base = {"on_fail": on_fail, "withholds": withheld_scopes(ctx, check_id, row, on_fail), "excluded": excluded,
            "role": role}
    if not wells or not row:
        return [with_fallback(Finding("not_evaluable", reason_code=NO_WELLS, **base))]
    bad, unjudged, expected = judge(ctx, plate, target_id, role, row, wells)
    if unjudged:
        return [with_fallback(Finding("not_evaluable", reason_code=unjudged, expected=expected, **base))]
    failed = aggregate_fails(len(wells), len(bad), row)
    evidence = sorted(bad, key=position) if failed else []
    observed = {w.well: {"state": w.state, "cq": None if w.cq is None else float(w.cq)}
                for w in wells if w.well in bad}
    finding = Finding("fail" if failed else "pass", evidence=evidence, expected=expected, observed=observed,
                      reason_code="|".join(sorted(set(bad.values()), key=lambda c: c.endswith("_drift")))
                      if failed else "", **base)
    return by_group(ctx, finding, {w.well: w.sample_id for w in wells})


for _check in (*CONTROL_CHECKS, CONTROL_CHECK_TEMPLATE):
    register_check(_check, "plate_target", evaluate_control)
