"""Evidence-aware specificity verdict against a declared composition (design 4.3, AUDIT S-02).

`composition.csv` declares, for every analyte well of a validation plate, whether its probe set must (`present`) or
must not (`absent`) detect the sample. The rule is section 12 of `docs/phase2-rule-contracts.md`: an observed
off-target detection fails; without the required evidence the verdict is `not_evaluable`, never a pass. Every value
comes from the rules; only `state` and `cq` of a well are read.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

from ..layout.compile import compile_layout
from ..model.checks import schema_errors
from ..model.errors import ConfigError, SchemaViolation
from ..model.ids import verdict_id
from ..model.registry import register_check
from ..model.types import Experiment, Target
from .well_state import CENSORED

CHECK_ID = "specificity"
VALIDATION_CLASS = "validation"             # the plate class this check runs on
ALL_TARGETS = "*"                           # one verdict covers every target of the plate
UNDECLARED_SOURCE = "host"                  # source of a detection in a sample declared to hold no target
CROSS_REACTIVE, INSUFFICIENT = "cross_reactive", "insufficient_evidence"
# calling rules that rely on a specificity verdict: only with one enabled does `withholds: [dependents]` close a pair
RELYING_RULES = frozenset({"codetection_exclusion"})
_READ = ("amplified", *CENSORED)            # states that say something about detection


def _configured(rules: Mapping[str, Any]) -> bool:
    return CHECK_ID in rules["checks"] or CHECK_ID in rules["qc"]["required_checks"]


def check_composition(exp: Experiment) -> list[str]:
    """Cross-field violations of the evidence limits and the composition table (nothing in it is ignored)."""
    validation = {p.plate_id: p for p in exp.plates if p.plate_class == VALIDATION_CLASS}
    out = []
    if validation and _configured(exp.rules) and CHECK_ID not in exp.rules["qc"]:
        out.append("rules: check specificity needs qc.specificity.required_evidence")
    if CHECK_ID in exp.rules["qc"] and not _configured(exp.rules):
        out.append("rules.qc.specificity: no specificity check is configured, so it would be ignored")
    frame = exp.composition
    if frame is None or not {"plate_id", "well", "target_id", "sample_id", "expected"} <= set(frame.columns):
        return out                          # absent, or the loader has already named the missing columns
    if not _configured(exp.rules):
        out.append("composition.csv: no specificity check is configured, so it would be ignored")
    internal = frozenset(t.target_id for t in exp.targets if t.target_role == "internal_control")
    analytes = {t.target_id for t in exp.targets if t.target_role == "analyte"}
    rows = frame.to_dict("records")
    declared: set[tuple[str, str, str]] = set()
    holds: dict[tuple[str, str, str], set[str]] = {}
    wells: dict[str, dict[tuple[str, str], str]] = {}
    for plate_id in dict.fromkeys(r["plate_id"] for r in rows):
        plate = validation.get(plate_id)
        if plate is None:
            out.append(f"composition.csv: {plate_id} is not a plate of class {VALIDATION_CLASS}")
            continue
        if plate.layout not in exp.layouts:
            continue
        try:
            design = compile_layout(exp.layouts[plate.layout], plate, exp.assignment, internal).frame
        except ConfigError:
            continue                        # the layout and assignment validators report it
        wells[plate_id] = {(r.well, r.target_id): r.sample_id for r in design.itertuples()
                           if r.role == "sample" and r.target_id in analytes}
    for row in rows:
        plate_id, well, target = row["plate_id"], row["well"], row["target_id"]
        where = f"composition.csv: {plate_id} {well} {target}"
        if (plate_id, well, target) in declared:
            out.append(f"{where}: declared twice")
        declared.add((plate_id, well, target))
        holds.setdefault((plate_id, row["sample_id"], target), set()).add(row["expected"])
        if row.get("material") == "host_negative" and row["expected"] != "absent":
            out.append(f"{where}: a host_negative well can only be expected absent")
        if plate_id in wells and wells[plate_id].get((well, target)) != row["sample_id"]:
            out.append(f"{where}: the design has no analyte sample well of {row['sample_id']} here")
    out += [f"composition.csv: {p} sample {s} is declared both present and absent for target {t}"
            for (p, s, t), expected in holds.items() if len(expected) > 1]
    for plate_id, design_wells in wells.items():
        missing = [f"{w} {t}" for w, t in design_wells if (plate_id, w, t) not in declared]
        if missing:
            out.append(f"composition.csv: plate {plate_id} leaves {len(missing)} analyte sample well x target "
                       f"undeclared: {'; '.join(missing[:10])}")
    return out


def _well_order(well: str) -> tuple[int, str, int]:
    row = well.rstrip("0123456789")
    return len(row), row, int(well[len(row):])


def _cap(rules: Mapping[str, Any], target: Target) -> float:
    """Latest Cq that counts as a detection: the control cap, else the target's effective positive cut-off."""
    if "control_amplification_cq_max" in rules["qc"]:
        return rules["qc"]["control_amplification_cq_max"]
    return target.thresholds.get("positive_cq_max", rules["calling"]["positive_cq_max"])


def _consequence(rules: Mapping[str, Any]) -> tuple[str, list[str]]:
    """The check's `on_fail` and scopes. A withhold that reaches only dependents, with none enabled, is a review."""
    entry = rules["checks"][CHECK_ID]
    on_fail, scopes = entry["on_fail"], list(entry.get("withholds", ["this_target"]))
    if on_fail != "withhold":
        return on_fail, []
    if scopes and all(s == "dependents" for s in scopes) and not RELYING_RULES & set(rules["calling"]["rules"]):
        return "review", []
    return on_fail, scopes


def _plate_verdict(exp: Experiment, rules: Mapping[str, Any], plate_id: str, frame: Any,
                   design: dict[tuple[str, str], tuple[str, str]]) -> dict[str, Any]:
    analytes = {t.target_id: t for t in exp.targets if t.target_role == "analyte"}
    groups = sorted({t.shared_oligo_group for t in analytes.values() if t.shared_oligo_group})
    declared_relation = f"declared_relation={'|'.join(groups)}" if groups else ""
    wells = {(r.well, r.target_id): (r.state, r.cq) for r in frame.itertuples()}
    limits = rules["qc"][CHECK_ID]["required_evidence"]
    expected: dict[str, Any] = {"required_evidence": dict(limits), "cq_max": {t: _cap(rules, analytes[t])
                                                                            for t in analytes}}
    rows: list[dict] = []
    if exp.composition is not None:
        rows = [r for r in exp.composition.to_dict("records") if r["plate_id"] == plate_id]

    holds: dict[str, set[str]] = {}
    for row in rows:
        if row["expected"] == "present":
            holds.setdefault(row["sample_id"], set()).add(row["target_id"])
    positives: dict[str, set[str]] = {t: set() for t in analytes}
    negatives: dict[str, set[str]] = {t: set() for t in analytes}
    relations: dict[tuple[str, str], dict[str, float]] = {}
    missed, unread, tested = [], [], 0
    for row in rows:
        well, target = row["well"], row["target_id"]
        if design.get((well, target)) != ("sample", row["sample_id"]):
            raise ConfigError(f"composition.csv: {plate_id} {well} {target}: not a sample well of {row['sample_id']}")
        state, cq = wells[well, target]
        if state not in _READ:
            unread.append(f"{well}:{target}")
            continue
        detected = state == "amplified" and cq <= _cap(rules, analytes[target])
        if row["expected"] == "present":
            if detected:
                positives[target].add(well)
            else:
                missed.append(f"{well}:{target}")
            continue
        tested += 1
        if row.get("material") == "host_negative":
            negatives[target].add(well)
        if detected:
            for source in sorted(holds.get(row["sample_id"], {UNDECLARED_SOURCE})):
                relations.setdefault((source, target), {})[well] = float(cq)

    short = []
    if exp.composition is None:
        short = ["composition"]
    else:
        short = [f"{t}:own_positive={len(positives[t])}<{limits['own_positive_wells']}" for t in analytes
                 if len(positives[t]) < limits["own_positive_wells"]]
        fewest = min((len(w) for w in negatives.values()), default=0)    # every probe set meets host material
        if fewest < limits["host_negative_wells"]:
            short.append(f"host_negative={fewest}<{limits['host_negative_wells']}")

    found = [{"from": a, "to": b, "wells": sorted(cqs, key=_well_order),
              "cq": [cqs[w] for w in sorted(cqs, key=_well_order)]} for (a, b), cqs in sorted(relations.items())]
    observed: dict[str, Any] = {
        "relations": found,
        "evidence": {t: {"own_positive_wells": len(positives[t]), "host_negative_wells": len(negatives[t])}
                     for t in analytes},
        "missing": short, "not_detected": missed, "not_read": unread,
    }
    if relations:
        status, reason, evidence = "fail", CROSS_REACTIVE, sorted({w for f in found for w in f["wells"]},
                                                                  key=_well_order)
        message = "off-target detection " + "; ".join(f"{f['from']} -> {f['to']} at {', '.join(f['wells'])}"
                                                      for f in found)
    elif short:
        status, reason, evidence = "not_evaluable", INSUFFICIENT, []
        message = "insufficient evidence: " + "; ".join(short)
    else:
        status, reason, evidence = "pass", "", []
        message = f"no off-target detection in {tested} wells declared absent"
    return {"status": status, "reason_code": reason, "evidence_wells": evidence, "observed": observed,
            "expected": expected, "message": "; ".join(filter(None, (message, declared_relation)))}


def evaluate_specificity(validated: Any, rules: Any, exp: Experiment) -> list[dict[str, Any]]:
    """One `qpkg.verdict` row per validation plate; none when the rules configure no specificity check."""
    if CHECK_ID not in rules["checks"]:
        return []
    plates = [p for p in exp.plates if p.plate_class == VALIDATION_CLASS]
    if plates and CHECK_ID not in rules["qc"]:
        raise ConfigError("rules: check specificity needs qc.specificity.required_evidence")
    on_fail, scopes = _consequence(rules)
    rules_hash = hashlib.sha256(exp.rules_path.read_bytes()).hexdigest()
    out = []
    for plate in plates:
        design = {(r["well"], r["target_id"]): (r["expected_role"], r["expected_sample_id"])
                  for r in validated.validation if r["plate_id"] == plate.plate_id}
        frame = validated.frame[validated.frame["plate_id"] == plate.plate_id]
        found = _plate_verdict(exp, rules, plate.plate_id, frame, design)
        closed = sorted({t for _, t in design} if "plate" in scopes else
                        {t.target_id for t in exp.targets if t.target_role == "analyte"}) if scopes else []
        verdict = {
            "verdict_id": verdict_id("plate_target", plate.plate_id, ALL_TARGETS, CHECK_ID, rules_hash),
            "scope": {"level": "plate_target", "plate_id": plate.plate_id, "target_id": ALL_TARGETS},
            "check_id": CHECK_ID,
            "on_fail": on_fail,
            "withholds": [] if found["status"] == "pass" else
                         [{"plate_id": plate.plate_id, "target_id": t} for t in closed],
            "waived_by": None,
            "rules_hash": rules_hash,
            **found,
        }
        problems = schema_errors("verdict", verdict, f"specificity {plate.plate_id}")
        if problems:
            raise SchemaViolation("\n".join(problems))
        out.append(verdict)
    return out


register_check(CHECK_ID, "plate_target", evaluate_specificity)
