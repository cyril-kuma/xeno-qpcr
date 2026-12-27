"""Shared pieces of the curve checks: the pairs, the effective limits of a target and the finding of a check."""

from __future__ import annotations

from typing import Any

from .controls import by_group, withheld_scopes
from .evaluation import Context, Finding, Well


def analyte_pairs(ctx: Context) -> list[tuple[str, str]]:
    """Every (plate, target) the design declares, internal controls aside."""
    return [(p, t) for p, t in ctx.pairs() if not ctx.is_internal(t)]


def limits(ctx: Context, target_id: str, check_id: str) -> dict[str, Any]:
    """`rules.qc.<check>` with the target's `thresholds.<check>` over it, key by key."""
    return {**ctx.rules["qc"].get(check_id, {}), **ctx.targets[target_id].thresholds.get(check_id, {})}


def findings(ctx: Context, check_id: str, status: str, wells: list[Well], **extra: Any) -> list[Finding]:
    """A finding with the consequence and scopes `rules.checks` declares, grouped as rule contract 3 says.

    A standard well names no sample to take a group from, so under `group_by` a failure is `not_evaluable`.
    """
    on_fail = ctx.rules["checks"][check_id]["on_fail"]
    withholds = withheld_scopes(ctx, check_id, {}, on_fail)
    return by_group(ctx, Finding(status, on_fail, withholds=withholds, **extra), {w.well: w.sample_id for w in wells})
