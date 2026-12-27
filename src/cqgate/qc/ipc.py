"""Scope-aware internal-control flags (design 4.3): did the internal control work, per sample, well or plate.

The flags are inputs of the calling rules; they are not verdicts and close nothing by themselves.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..config.contracts import row_for
from ..model.types import Target
from .evaluation import SAMPLE_ROLE, Context, Well, decimal, position

# outcomes that expect the internal control to amplify in a control role's wells
_EXPECTS_SIGNAL = ("amplify", "amplify_le_max", "within_window", "shift_le")


def ipc_passes(wells: list[Well], cq_max: float) -> bool:
    """Every counting well amplified at or below the cap; with none left, nothing is protected."""
    return bool(wells) and all(w.amplified and w.cq <= decimal(cq_max) for w in wells)


def multiplexed(targets: Mapping[str, Target], target_id: str) -> set[str]:
    """The targets sharing a well with `target_id`, whichever of the two declares it."""
    return {t for t, other in targets.items()
            if other.multiplexed_with == target_id or targets[target_id].multiplexed_with == t}


def _flag(ctx: Context, plate: str, target: str, scope: str, wells: list[Well], excluded: list[Well],
          **key: str) -> dict[str, Any]:
    cqs = [w.cq for w in wells if w.amplified]
    return {"plate_id": plate, "target_id": target, "scope": scope, **key,
            "ipc_wells": sorted((w.well for w in wells), key=position),
            "ipc_cq": float(max(cqs)) if cqs else None,
            "ipc_pass": ipc_passes(wells, ctx.rules["ipc"]["ipc_cq_max"]),
            "excluded_wells": sorted((w.well for w in excluded), key=position)}


def evaluate_ipc(ctx: Context) -> list[dict[str, Any]]:
    """One row per declared (plate, internal control) and, by scope, per sample or per well; none for scope none.

    `per_sample` and `per_well` list the samples or sample wells of the control and the targets multiplexed with it,
    or of every target when none is: one without internal-control wells fails. `per_plate` pools the wells of samples
    and of the control roles whose row expects the internal control to amplify.
    """
    scope = ctx.rules["ipc"]["scope"]
    if scope == "none":
        return []
    rows = []
    for plate, target in ctx.pairs():
        if not ctx.is_internal(target):
            continue
        roles = {SAMPLE_ROLE}
        if scope == "per_plate":
            roles |= {w.role for w in [*ctx.wells.get((plate, target), []), *ctx.excluded.get((plate, target), [])]
                      if row_for(ctx.rules["expectations"], w.role, ctx.targets[target]).get("outcome")
                      in _EXPECTS_SIGNAL}
        mine, gone = ([w for w in table.get((plate, target), []) if w.role in roles]
                      for table in (ctx.wells, ctx.excluded))
        if scope == "per_plate":
            rows.append(_flag(ctx, plate, target, scope, mine, gone, sample_id="", well=""))
            continue
        name = "sample_id" if scope == "per_sample" else "well"
        linked = multiplexed(ctx.targets, target)
        read = {target, *linked} if linked else set(ctx.targets)
        units = {getattr(w, name): w.sample_id for table in (ctx.wells, ctx.excluded)
                 for (p, t), wells in table.items() if p == plate and t in read
                 for w in wells if w.role == SAMPLE_ROLE}
        for value, sample in sorted(units.items()):
            key = {"sample_id": sample, "well": "" if scope == "per_sample" else value}
            rows.append(_flag(ctx, plate, target, scope, [w for w in mine if getattr(w, name) == value],
                              [w for w in gone if getattr(w, name) == value], **key))
    return rows
