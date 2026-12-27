"""Run identity, standard quantity and reporter of an export against what the configuration declares.

Phase 2 reads these values, so an export of the wrong run, with the wrong standard quantities or the wrong reporter
aborts before any observation is stored. Each check returns its problems as text; the caller decides when to stop.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pandas as pd

from ..model.types import PlateRow, Target


def run_identity(plate: PlateRow, raw: pd.DataFrame) -> tuple[dict[str, Any], list[str]]:
    """Audit fields and problems for the experiment name in the export preamble against the plates table."""
    found, declared = raw.attrs.get("experiment_name"), plate.experiment_name
    if declared is None:
        return {"experiment_name": found, "experiment_name_declared": None, "experiment_name_status": "undeclared"}, []
    fields = {"experiment_name": found, "experiment_name_declared": declared}
    if found == declared:
        return {**fields, "experiment_name_status": "match"}, []
    return {**fields, "experiment_name_status": "mismatch"}, [
        f"plate {plate.plate_id}: {plate.source_file} names experiment {found!r} but the plates table declares "
        f"{declared!r}; the wrong run's export may be filed under this plate"]


def _named(plate: PlateRow, what: str, wells: list[str]) -> str:
    shown = "; ".join(wells[:10]) + (f"; ... and {len(wells) - 10} more" if len(wells) > 10 else "")
    return f"plate {plate.plate_id}: {what} in {len(wells)} well x target rows: {shown}"


def standard_quantities(plate: PlateRow, raw: pd.DataFrame, design: pd.DataFrame,
                        targets: Mapping[str, Target]) -> tuple[bool, list[str]]:
    """The exported Quantity of every well whose layout declares one, within the assay's relative tolerance.

    The tolerance is `standards.quantity_rel_tolerance` of the well's target. The engine holds no value for it: a
    target whose layout declares a quantity but whose assay states no tolerance is a problem naming the key.
    """
    if not raw.attrs.get("has_quantity", False):
        return False, []
    declared = design[design["quantity"].notna()]
    # a duplicated well x target is the plate-map gate's finding (exit 6); here its first row stands in
    exported = raw.drop_duplicates(["well", "target_id"]).set_index(["well", "target_id"])["quantity"]
    undeclared = sorted({t for t in declared["target_id"]
                         if "quantity_rel_tolerance" not in ((targets[t].standards or {}) if t in targets else {})})
    if undeclared:
        return False, [f"plate {plate.plate_id}: the layout declares standard quantities for target(s) "
                       f"{', '.join(undeclared)} but the assay states no standards.quantity_rel_tolerance to compare "
                       "the export with"]
    bad, compared = [], False
    for row in declared.itertuples():
        if (row.well, row.target_id) not in exported.index:
            continue
        compared = True
        got = exported[row.well, row.target_id]
        tolerance = targets[row.target_id].standards["quantity_rel_tolerance"]
        if pd.isna(got) or abs(got - row.quantity) > tolerance * abs(row.quantity):
            bad.append(f"{row.well} {row.target_id}: layout {row.quantity:g}, export "
                       + ("empty" if pd.isna(got) else f"{got:g}"))
    return compared, [_named(plate, "exported quantity disagrees with the layout", bad)] if bad else []


def reporters(plate: PlateRow, raw: pd.DataFrame, targets: Mapping[str, Target]) -> tuple[bool, list[str]]:
    """The exported Reporter of every row against the reporter its target declares."""
    if not raw.attrs.get("has_reporter", False):
        return False, []
    bad = []
    for row in raw.itertuples():
        target = targets.get(row.target_id)
        got = None if pd.isna(row.reporter) else str(row.reporter)
        if target is not None and (got is None or got.casefold() != target.reporter.casefold()):
            bad.append(f"{row.well} {row.target_id}: assay {target.reporter}, export {got or 'empty'}")
    return True, [_named(plate, "exported reporter disagrees with the assay", bad)] if bad else []
