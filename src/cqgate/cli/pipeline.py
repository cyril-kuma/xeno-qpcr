"""S0-S2 chained: the glue the `validate` and `ingest` commands share. Only `cli` may import every layer."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from ..config.loader import load_experiment
from ..io.adapters import base as adapters
from ..layout.compile import assigned_wells, compile_layout
from ..layout.generate import expand, validate
from ..model.errors import ConfigError, IngestIntegrityError
from ..model.tables import Observations, WellDesign
from ..model.types import Experiment
from ..provenance.hashing import sha256_file
from ..qc.export_checks import reporters, run_identity, standard_quantities
from ..qc.ingest_guard import guard
from ..qc.plate_map_gate import ReconcilePolicy, ValidatedObservations, reconcile, reconcile_specimens
from ..qc.specificity import check_composition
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


def _primary_once(exp: Experiment) -> list[str]:
    """A sample is primary on one plate per target, counting the targets in its wells but no internal control."""
    frame = exp.assignment
    if frame is None or not {"sample", "plate", "role"} <= set(frame.columns):
        return []
    frame = frame[frame["role"] == "primary"]
    if "slot" in frame.columns:
        frame = frame[~frame["slot"].map(lambda s: isinstance(s, str)).astype(bool)]
    internal = _internal_controls(exp)
    holders: dict[tuple[str, str], set[str]] = {}
    for plate in exp.plates:
        layout = exp.layouts.get(plate.layout)
        if layout is None or validate(layout, internal):
            continue
        try:
            held = assigned_wells(layout, frame, plate.plate_id)
        except ConfigError:
            continue
        for entry in layout["wells"]:
            if entry["role"] == "sample" and entry["target_id"] not in internal and entry["well"] in held:
                holders.setdefault((held[entry["well"]], entry["target_id"]), set()).add(plate.plate_id)
    return [f"assignment: sample {sample} is primary on plates {', '.join(sorted(plates))} for target {target}"
            for (sample, target), plates in sorted(holders.items()) if len(plates) > 1]


def _adapters(exp: Experiment) -> list[str]:
    out = []
    for plate in exp.plates:
        try:
            adapters.get_adapter(plate.adapter).dialect(plate.adapter_options)
        except ConfigError as exc:
            out += [f"plate {plate.plate_id}: {v}" for v in exc.violations]
    return out


def compile_design(exp: Experiment) -> WellDesign:
    """The design rows of every plate of the run."""
    return WellDesign(pd.concat([compile_layout(exp.layouts[p.layout], p, exp.assignment, _internal_controls(exp)).frame
                                 for p in exp.plates], ignore_index=True))


def load(path: Path) -> Experiment:
    return load_experiment(path, expand_layout=expand, check_layout=validate,
                           validators=(_assigned_wells, _primary_once, _adapters, check_composition))


def reconcile_policy(exp: Experiment) -> ReconcilePolicy:
    hints = {r["role"]: r["task_hint"] for r in exp.rules["control_roles"] if "task_hint" in r}
    return ReconcilePolicy(hints, exp.doc.get("design", {}).get("id_rule", "exact"))


@dataclass
class Ingested:
    validated: ValidatedObservations
    design: WellDesign
    audit: list[dict]
    specimens: list[dict]


def ingest(exp: Experiment, warn: Callable[[str], None] = lambda _: None) -> Ingested:
    designs, observed, audit, problems = [], [], [], []
    digests: dict[str, list[str]] = {}
    unchecked: dict[str, list[str]] = {}
    targets = {t.target_id: t for t in exp.targets}
    for plate in exp.plates:
        adapter = adapters.get_adapter(plate.adapter)
        path = exp.source_path(plate)
        digest = sha256_file(path) if path.is_file() else None
        dialect = adapter.dialect(plate.adapter_options)
        digests.setdefault(digest, []).append(plate.plate_id)
        try:
            raw = adapter.read(path, plate.adapter_options)
            checked = guard(raw, path, dialect)
            if plate.experiment_name is None:
                unchecked.setdefault("no experiment_name is declared, so the export's run identity was not compared",
                                     []).append(plate.plate_id)
            for field in ("quantity", "reporter"):
                if not raw.attrs.get(f"has_{field}", False):
                    unchecked.setdefault(f"the export has no {dialect['columns'][field]} column, so the {field} was "
                                         "not checked", []).append(plate.plate_id)
            design = compile_layout(exp.layouts[plate.layout], plate, exp.assignment, _internal_controls(exp)).frame
            identity, found = run_identity(plate, raw)
            quantity_done, found_quantity = standard_quantities(plate, raw, design, targets)
            reporter_done, found_reporter = reporters(plate, raw, targets)
            problems += [*found, *found_quantity, *found_reporter]
            empty = raw.attrs.get("empty_wells", [])
            audit.append({"plate_id": plate.plate_id, "source_file": plate.source_file, "adapter": plate.adapter,
                          "sha256": digest, "n_rows": len(raw), "coerced_values": raw.attrs.get("coerced_values", 0),
                          **checked, **identity, "quantity_checked": quantity_done, "reporter_checked": reporter_done,
                          "n_empty_wells": len(empty), "empty_wells": ";".join(empty)})
            states = assign_states(raw.assign(plate_id=plate.plate_id), adapter.vocabulary(plate.adapter_options),
                                   exp.instrument.n_cycles)
        except IngestIntegrityError as exc:
            problems.append(f"plate {plate.plate_id}: {exc}")
            continue
        observed.append(states.frame)
        designs.append(design)
    for what, plates in unchecked.items():
        warn(f"plate(s) {', '.join(plates)}: {what}")
    problems += [f"plates {', '.join(plates)}: the export files are identical (sha256 {digest}), so one run would "
                 "count as several plates" for digest, plates in digests.items() if len(plates) > 1]
    if problems:
        error = IngestIntegrityError("the exports do not agree with the configuration:\n  - " + "\n  - ".join(problems))
        error.audit = audit
        raise error
    design = WellDesign(pd.concat(designs, ignore_index=True))
    observations = Observations(pd.concat(observed, ignore_index=True))
    id_rule = exp.doc.get("design", {}).get("id_rule", "exact")
    validated = reconcile(observations, design, reconcile_policy(exp))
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
