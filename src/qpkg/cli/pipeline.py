"""S0-S2 chained: the glue the `validate` and `ingest` commands share. Only `cli` may import every layer."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from ..config.loader import load_experiment
from ..io.adapters import base as adapters
from ..layout.compile import compile_layout
from ..layout.generate import expand, validate
from ..model.tables import Observations, WellDesign, columns_of
from ..model.types import Experiment
from ..provenance.hashing import sha256_file
from ..qc.ingest_guard import guard
from ..qc.plate_map_gate import ReconcilePolicy, ValidatedObservations, reconcile, reconcile_specimens
from ..qc.well_state import assign_states


def load(path: Path) -> Experiment:
    return load_experiment(path, expand_layout=expand, check_layout=validate)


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
        designs.append(compile_layout(exp.layouts[plate.layout], plate, exp.assignment).frame)
    design = WellDesign(pd.concat(designs, ignore_index=True) if designs
                        else pd.DataFrame(columns=columns_of("well")))
    observations = Observations(pd.concat(observed, ignore_index=True))
    id_rule = exp.doc.get("design", {}).get("id_rule", "exact")
    policy = ReconcilePolicy({r["role"]: r["task_hint"] for r in exp.rules["control_roles"]}, id_rule)
    validated = reconcile(observations, design, policy)
    specimens: list[dict] = []
    if exp.assignment is not None and exp.samples is not None:
        key = exp.doc.get("design", {}).get("join_key", "sample_id")
        listed = exp.samples
        if "sample_kind" in listed.columns:
            listed = listed[listed["sample_kind"].isin(["", "specimen"])]
        specimens = reconcile_specimens(list(listed[key]), exp.assignment, design.frame, id_rule)
    return Ingested(validated, design, audit, specimens)
