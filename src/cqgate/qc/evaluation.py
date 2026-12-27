"""What every QC check reads: the gate-checked wells of the run with their design, and the finding a check returns."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from typing import Any, NamedTuple

import pandas as pd

from ..layout.compile import compile_layout
from ..model.ids import RULES
from ..model.types import Experiment, Target

INTERNAL_CONTROL = "internal_control"
SAMPLE_ROLE = "sample"


class Well(NamedTuple):
    well: str
    role: str
    sample_id: str
    state: str
    cq: Decimal | None            # only an amplified well has one
    quantity: float | None
    vendor_stats: dict[str, float] | None = None     # exported curve statistics: information only

    @property
    def amplified(self) -> bool:
        return self.cq is not None


@dataclass
class Finding:
    """One verdict of one check, before it is given an id and a place in the table."""

    status: str
    on_fail: str
    reason_code: str = ""
    evidence: list[str] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)
    observed: dict[str, Any] = field(default_factory=dict)
    expected: dict[str, Any] = field(default_factory=dict)
    withholds: list[dict[str, str]] = field(default_factory=list)
    group: dict[str, str] | None = None
    role: str = ""


def decimal(value: Any) -> Decimal:
    """The stored text of a number, so that a boundary value is never decided by binary rounding."""
    return Decimal(str(value))


def exact(value: Any) -> Fraction:
    """The number as written (`str`), for arithmetic that divides: no boundary is decided by rounding."""
    return Fraction(str(value))


def position(well: str) -> tuple[int, str, int]:
    """Plate order: row letters (A..Z before AA), then column number."""
    letters = well.rstrip("0123456789")
    return len(letters), letters, int(well[len(letters):])


@dataclass
class Context:
    rules: dict[str, Any]
    targets: dict[str, Target]
    wells: dict[tuple[str, str], list[Well]]        # (plate, target) -> wells that count
    excluded: dict[tuple[str, str], list[Well]]     # (plate, target) -> omitted wells: listed, never evaluated
    plates: list[str]
    sample_attributes: dict[str, dict[str, Any]]    # normalised sample id -> its sample-list row
    id_rule: str = "exact"
    validation: list[str] = field(default_factory=list)     # plates of class validation
    composition: Any = None                                 # composition.csv as a frame, when declared

    def pairs(self) -> list[tuple[str, str]]:
        """Every plate x target pair the design declares, whether or not any of its wells still counts."""
        return sorted(set(self.wells) | set(self.excluded))

    def is_internal(self, target_id: str) -> bool:
        return self.targets[target_id].target_role == INTERNAL_CONTROL

    def of_role(self, plate: str, target: str, role: str) -> tuple[list[Well], list[str]]:
        """The counting wells of `role`, and the omitted ones by name."""
        mine = [w for w in self.wells.get((plate, target), []) if w.role == role]
        gone = [w.well for w in self.excluded.get((plate, target), []) if w.role == role]
        return mine, gone

    def omitted(self, plate: str) -> list[str]:
        """Every omitted well x target of a plate."""
        return [f"{w.well} {target}" for (p, target), wells in sorted(self.excluded.items()) if p == plate
                for w in sorted(wells, key=lambda w: position(w.well))]

    def attribute(self, sample_id: str, name: str) -> str:
        """The sample-list value of `name` for a sample; empty when the list has none."""
        value = self.sample_attributes.get(RULES[self.id_rule](sample_id), {}).get(name)
        return "" if value is None or pd.isna(value) else str(value).strip()


def context(validated: Any, rules: dict[str, Any], exp: Experiment) -> Context:
    """Join the gate-checked observations to the design of every plate."""
    internal = frozenset(t.target_id for t in exp.targets if t.target_role == INTERNAL_CONTROL)
    observed = {(r["plate_id"], r["well"], r["target_id"]): r for r in validated.frame.to_dict("records")}
    wells: dict[tuple[str, str], list[Well]] = {}
    excluded: dict[tuple[str, str], list[Well]] = {}
    for plate in exp.plates:
        design = compile_layout(exp.layouts[plate.layout], plate, exp.assignment, internal).frame
        for row in design.to_dict("records"):
            got = observed[plate.plate_id, row["well"], row["target_id"]]
            cq, quantity = got["cq"], row["quantity"]
            well = Well(row["well"], row["role"], row["sample_id"], got["state"],
                        None if got["state"] != "amplified" or pd.isna(cq) else decimal(float(cq)),
                        None if pd.isna(quantity) else float(quantity),
                        got.get("vendor_stats") if isinstance(got.get("vendor_stats"), dict) else None)
            table = excluded if well.state == "excluded" else wells
            table.setdefault((plate.plate_id, row["target_id"]), []).append(well)
    design_doc = exp.doc.get("design", {})
    id_rule = design_doc.get("id_rule", "exact")
    key = design_doc.get("join_key", "sample_id")
    attributes = {} if exp.samples is None else {
        RULES[id_rule](str(row[key])): row for row in exp.samples.to_dict("records")}
    return Context(rules, {t.target_id: t for t in exp.targets}, wells, excluded,
                   [p.plate_id for p in exp.plates], attributes, id_rule,
                   [p.plate_id for p in exp.plates if p.plate_class == "validation"], exp.composition)
