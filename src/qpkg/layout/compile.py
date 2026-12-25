"""Layout + sample assignment -> wells table (design 3.3)."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

import pandas as pd

from ..model.errors import ConfigError
from ..model.tables import WellDesign, columns_of
from .generate import expand, slot_wells, validate
from .grids import position
from .registry import get_layout


def assigned_wells(layout: dict[str, Any], assignment: pd.DataFrame, plate_id: str) -> dict[str, str]:
    """well -> sample id for the assignment rows of one plate. Out-of-range slots are errors, never ignored."""
    slots = slot_wells(layout)
    mine = assignment[assignment["plate"] == plate_id]
    out: dict[str, str] = {}
    problems = []
    for row in mine.to_dict("records"):
        sample, slot, listed = row["sample"], row.get("slot"), row.get("wells")
        if isinstance(listed, str) and listed.strip():
            wells = [w.strip() for w in listed.replace(",", ";").split(";") if w.strip()]
        elif slot is not None and not pd.isna(slot):
            if int(slot) not in slots:
                problems.append(f"plate {plate_id}: slot {int(slot)} of sample {sample} is out of range for layout "
                                f"{layout['layout_id']} ({len(slots)} sample slots)")
                continue
            wells = sorted(slots[int(slot)], key=position)
        else:
            problems.append(f"plate {plate_id}: sample {sample} has neither a slot nor wells")
            continue
        for well in wells:
            if out.setdefault(well, sample) != sample:
                problems.append(f"plate {plate_id}: well {well} is assigned to {out[well]} and {sample}")
    known = {e["well"] for e in layout["wells"] if e["role"] == "sample"}
    problems += [f"plate {plate_id}: assigned well {w} is not a sample well" for w in sorted(set(out) - known)]
    if problems:
        raise ConfigError(problems)
    return out


def compile_layout(layout: Any, plate: Any, assignment: pd.DataFrame | None = None,
                   internal_controls: Collection[str] = ()) -> WellDesign:
    """The design rows of one plate. `layout` is a preset id or a layout document; `plate` a plate id or row.

    Without an assignment a sample well is named after its slot; with one, unassigned sample wells are left out.
    """
    doc = expand(get_layout(layout) if isinstance(layout, str) else layout, internal_controls)
    problems = validate(doc, internal_controls)
    if problems:
        raise ConfigError(problems)
    plate_id = plate if isinstance(plate, str) else plate.plate_id
    samples = None if assignment is None else assigned_wells(doc, assignment, plate_id)
    rows = []
    for entry in doc["wells"]:
        row = {"plate_id": plate_id, **entry}
        if entry["role"] == "sample" and not entry["sample_id"]:
            if samples is None:
                row["sample_id"] = f"slot{entry.get('slot', 0)}"
            elif entry["well"] in samples:
                row["sample_id"] = samples[entry["well"]]
            else:
                continue
        row.setdefault("replicate_group", f"{row['sample_id']}:{row['target_id']}")
        rows.append(row)
    return WellDesign.validate(pd.DataFrame(rows, columns=columns_of("well"), dtype=object))
