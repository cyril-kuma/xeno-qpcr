"""S0-S2 chained: the glue the `validate` and `ingest` commands share. Only `cli` may import every layer."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from ..config.loader import load_experiment
from ..io.adapters import base as adapters
from ..layout.compile import assigned_wells, compile_layout
from ..layout.generate import expand, validate
from ..model.errors import ConfigError
from ..model.tables import Observations, WellDesign, columns_of
from ..model.types import Experiment
from ..provenance.hashing import sha256_file
from ..qc.ingest_guard import guard
from ..qc.plate_map_gate import ReconcilePolicy, ValidatedObservations, reconcile, reconcile_specimens
from ..qc.well_state import assign_states


def _internal_controls(exp: Experiment) -> frozenset[str]:
    return frozenset(t.target_id for t in exp.targets if t.target_role == "internal_control")


def _assigned_wells(exp: Experiment) -> list[str]:
    """Every assignment row lands on sample wells of its plate, one sample per well."""
    frame = exp.assignment
    if frame is None or not {"sample", "plate"} <= set(frame.columns):
        return []
    if "slot" in frame.columns:
        frame = frame[~frame["slot"].map(lambda s: isinstance(s, str)).astype(bool)]     # the row schema reports these
    out = []
    for plate in exp.plates:
        layout = exp.layouts.get(plate.layout)
        if layout is None or validate(layout, _internal_controls(exp)):
            continue
        try:
            assigned_wells(layout, frame, plate.plate_id)
        except ConfigError as exc:
            out += exc.violations
    return out


def _adapters(exp: Experiment) -> list[str]:
    out = []
    for plate in exp.plates:
        try:
            adapters.get_adapter(plate.adapter).dialect(plate.adapter_options)
        except ConfigError as exc:
            out += [f"plate {plate.plate_id}: {v}" for v in exc.violations]
    return out


def load(path: Path) -> Experiment:
    return load_experiment(path, expand_layout=expand, check_layout=validate,
                           validators=(_assigned_wells, _adapters))


@dataclass
class Ingested:
    validated: ValidatedObservations
    design: WellDesign
    audit: list[dict]
    specimens: list[dict]


def ingest(exp: Experiment) -> Ingested:
    designs, observed, audit = [], [], []
    for plate in exp.plates:
        adapter = adapters.get_adapter(plate.adapter)
        path = exp.source_path(plate)
        digest = sha256_file(path) if path.is_file() else None
        raw = adapter.read(path, plate.adapter_options)
        checked = guard(raw, path, adapter.dialect(plate.adapter_options))
        audit.append({"plate_id": plate.plate_id, "source_file": plate.source_file, "adapter": plate.adapter,
                      "sha256": digest, "n_rows": len(raw), "coerced_values": raw.attrs.get("coerced_values", 0),
                      **checked})
        states = assign_states(raw.assign(plate_id=plate.plate_id), adapter.vocabulary(plate.adapter_options),
                               exp.instrument.n_cycles)
        observed.append(states.frame)
        designs.append(compile_layout(exp.layouts[plate.layout], plate, exp.assignment,
                                      _internal_controls(exp)).frame)
    design = WellDesign(pd.concat(designs, ignore_index=True) if designs
                        else pd.DataFrame(columns=columns_of("well")))
    observations = Observations(pd.concat(observed, ignore_index=True))
    id_rule = exp.doc.get("design", {}).get("id_rule", "exact")
    policy = ReconcilePolicy({r["role"]: r["task_hint"] for r in exp.rules["control_roles"]}, id_rule)
    validated = reconcile(observations, design, policy)
    specimens: list[dict] = []
    if exp.assignment is not None:
        key = exp.doc.get("design", {}).get("join_key", "sample_id")
        samples = exp.samples
        listed = list(exp.assignment["sample"] if samples is None else samples[key])
        others: set[str] = set()
        if samples is not None and "sample_kind" in samples.columns:
            others = set(samples[key][~samples["sample_kind"].isin(["", "specimen"])])
        specimens = reconcile_specimens(listed, exp.assignment, design.frame, id_rule, others)
    return Ingested(validated, design, audit, specimens)
