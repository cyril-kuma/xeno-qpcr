"""The verdict table: every required check for every plate x target pair (design 2.8, 4.3).

Checks come from the registry. A required check that has no registered behaviour, or that lacks its evidence, is
`not_evaluable`, never absent and never passed, so the gate can only close on it. `ingest_integrity` and
`plate_map_gate` record that the run reached S3 at all: their failures abort earlier.
"""

from __future__ import annotations

import hashlib
from typing import Any

import pandas as pd

from ..model.ids import verdict_id
from ..model.registry import check_spec, register_check
from ..model.tables import Verdicts, columns_of
from ..model.types import Experiment
from . import (  # noqa: F401 - importing them registers their checks
    controls,
    dispersion,
    specificity,
    standard_curve,
    standards,
    trend,
    vendor_crosscheck,
)
from .evaluation import Context, Finding, context

NOT_IMPLEMENTED = "NOT_EVALUABLE_not_implemented"
ANY = "*"


def _ingest_integrity(ctx: Context, check_id: str) -> list[tuple[str, str, Finding]]:
    return [(ANY, ANY, _passed(ctx, check_id))]


def _plate_map_gate(ctx: Context, check_id: str, plate: str) -> list[Finding]:
    """The plate's row also lists every omitted well x target, whatever role it had."""
    return [_passed(ctx, check_id, excluded=ctx.omitted(plate))]


def _passed(ctx: Context, check_id: str, **extra: Any) -> Finding:
    on_fail = ctx.rules["checks"].get(check_id, {}).get("on_fail", "withhold")
    return Finding("pass", on_fail, **extra)


register_check("ingest_integrity", "run", _ingest_integrity)
register_check("plate_map_gate", "plate", _plate_map_gate)


def _missing(ctx: Context, check_id: str) -> Finding:
    """A required check nothing evaluates yet."""
    on_fail = ctx.rules["checks"][check_id]["on_fail"]
    withholds = controls.withheld_scopes(ctx, check_id, {}, on_fail)
    return controls.with_fallback(Finding("not_evaluable", on_fail, NOT_IMPLEMENTED, withholds=withholds))


def _findings(ctx: Context, check_id: str) -> list[tuple[str, str, Finding]]:
    """(plate, target, finding) of one check, dispatched by the scope it is registered at."""
    spec = check_spec(check_id)
    if spec.scope == "run":
        if spec.fn is None:     # one verdict per analyte-like target of the run
            targets = sorted({t for _, t in ctx.pairs() if not ctx.is_internal(t)})
            return [(ANY, t, _missing(ctx, check_id)) for t in targets]
        return spec.fn(ctx, check_id)
    if spec.scope == "plate":
        return [(plate, ANY, f) for plate in ctx.plates
                for f in ([_missing(ctx, check_id)] if spec.fn is None else spec.fn(ctx, check_id, plate))]
    out = []
    for plate, target in ctx.pairs():
        if spec.fn is None:
            found = [] if ctx.is_internal(target) else [_missing(ctx, check_id)]
        else:
            found = spec.fn(ctx, check_id, plate, target)
        out += [(plate, target, f) for f in found]
    return out


def _row(check_id: str, plate: str, target: str, finding: Finding, rules_hash: str) -> dict[str, Any]:
    scope: dict[str, Any] = {"level": check_spec(check_id).scope}
    if plate != ANY:
        scope["plate_id"] = plate
    if target != ANY:
        scope["target_id"] = target
    if finding.role:
        scope["role"] = finding.role
    if finding.group:
        scope["group"] = finding.group
    message = f"omitted wells not evaluated: {', '.join(finding.excluded)}" if finding.excluded else ""
    return {"verdict_id": verdict_id(scope, check_id, rules_hash), "plate_id": plate, "target_id": target,
            "check_id": check_id, "status": finding.status, "on_fail": finding.on_fail,
            "reason_code": finding.reason_code, "evidence_wells": finding.evidence,
            "excluded_wells": finding.excluded, "scope": scope, "withholds": finding.withholds,
            "observed": finding.observed, "expected": finding.expected, "message": message, "rules_hash": rules_hash}


def evaluate(validated: Any, rules: dict[str, Any], exp: Experiment) -> Verdicts:
    """Run every check the rules require or configure, the vendor cross-check and the two ingest records, over the run."""
    ctx = context(validated, rules, exp)
    rules_hash = hashlib.sha256(exp.rules_path.read_bytes()).hexdigest()
    configured = [c for c in ("specificity",) if c in rules["checks"]]
    # the vendor cross-check is information, so it runs whether or not a rule requires it
    checks = dict.fromkeys(
        ["ingest_integrity", "plate_map_gate", *rules["qc"]["required_checks"], *configured, "vendor_crosscheck"]
    )
    rows = [_row(check, plate, target, finding, rules_hash)
            for check in checks for plate, target, finding in _findings(ctx, check)]
    rows.sort(key=lambda r: (r["plate_id"], r["target_id"], r["check_id"], str(r["scope"].get("group", ""))))
    return Verdicts.validate(pd.DataFrame(rows, columns=columns_of("verdict"), dtype=object))
