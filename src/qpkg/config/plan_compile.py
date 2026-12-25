"""Neutral plan -> config set (`plan compile`, design 5.3)."""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from ..model.checks import schema_errors
from ..model.errors import ConfigError, UnreadableInput
from ..model.schema_defs import sid

DEFAULTS_FILE = Path(__file__).resolve().parent / "plan_defaults.yaml"
ASSIGNMENT_COLUMNS = ["sample", "plate", "slot", "role", "replicate_of"]
PLATE_COLUMNS = ["plate_id", "plate_class", "layout", "source_file", "adapter"]
_PLAN_CONTROLS = {"NTC": "ntc"}


class _Values:
    """Each compiled setting with where it came from."""

    def __init__(self, defaults: dict):
        self.defaults, self.seen = defaults, []

    def record(self, key: str, value: Any, source: str) -> Any:
        entry = {"key": key, "value": value, "source": source}
        if entry not in self.seen:
            self.seen.append(entry)
        return value

    def default(self, key: str) -> Any:
        """A value no plan key decides."""
        return self.record(key, self.defaults[key], "default")

    def get(self, key: str, section: dict) -> Any:
        """A value the plan may decide."""
        return self.record(key, section[key], "plan") if key in section else self.default(key)

    def control_cap(self, given: dict) -> float:
        source = "plan" if "control_amplification_cq_max" in given else "default"
        cap = given.get("control_amplification_cq_max", given["positive_cq_max"])   # design 2.6
        return self.record("control_amplification_cq_max", cap, source)


def _dialect_adapter(dialect: str) -> str:
    return dialect.rsplit("_v", 1)[0]


def _expectations(plan: dict, defaults: dict, values: _Values, roles: set[str]) -> list[dict]:
    rows = []
    for plan_role, per_kind in plan["control_expectations"].items():
        role = _PLAN_CONTROLS.get(plan_role, plan_role)
        for kind, outcome in per_kind.items():
            if kind not in roles:
                continue
            meta = defaults["expectation_rows"].get(role, {}).get(kind)
            if meta is None:
                raise ConfigError(f"plan control_expectations: no rule for role {plan_role!r} x {kind!r}")
            values.record(f"expectation_rows.{role}.{kind}", meta, "default")
            row: dict[str, Any] = {"role": role, "target_role": kind, "outcome": outcome, **meta}
            if outcome == "amplify_le_max_else_invalid_if_analyte_negative":
                if (role, kind) != ("sample", "internal_control"):
                    raise ConfigError(f"plan control_expectations: {outcome} is the sample IPC rule, "
                                      f"not one of {plan_role!r} x {kind!r}")
                row["outcome"] = "any"      # the sample IPC rule of rules.ipc applies instead
            elif outcome == "amplify_le_max":
                if kind != "internal_control":
                    raise ConfigError(f"plan control_expectations: {outcome} takes the internal-control cap, "
                                      f"not for {plan_role!r} x {kind!r}")
                row["max_cq"] = plan["rules"]["ipc_cq_max"]
            elif role == "positive" and outcome in ("amplify", "within_window"):
                row.update(outcome="within_window", window=values.default("positive_window"))
            rows.append(row)
    return rows


def _rules(plan: dict, values: _Values, ipc_scope: str, kinds: set[str]) -> dict:
    defaults, given = values.defaults, plan["rules"]
    has_ipc = "internal_control" in kinds
    required, checks = defaults["required_checks"], dict(defaults["checks"])
    if not has_ipc:
        required = [c for c in required if c != "ipc_matrix_control"]
        checks.pop("ipc_matrix_control", None)
    values.record("required_checks", required, "default")
    values.record("checks", checks, "default")
    levels, n_levels = defaults["curve_min_levels"], len(plan["standards"]["copies"])
    min_levels = values.record("curve_min_levels", min(levels, n_levels), "default" if levels <= n_levels else "plan")
    ipc: dict[str, Any] = {"scope": ipc_scope}
    if has_ipc:
        if "ipc_cq_max" not in given:
            raise ConfigError("plan rules: an internal control needs ipc_cq_max")
        ipc.update(ipc_cq_max=given["ipc_cq_max"], provenance=values.default("ipc_provenance"))
    return {
        "schema": sid("rules"),
        "rules_version": f"{plan['plan_version']}+{values.get('rules_revision', given)}",
        "pinned_before_data": None,
        "control_roles": values.default("control_roles"),
        "calling": {
            "positive_cq_max": given["positive_cq_max"],
            "low_level_cq_min_exclusive": values.get("low_level_cq_min_exclusive", given),
            "replicate_policy": values.get("replicate_policy", plan),
            "rules": values.default("calling_rules"),
        },
        "ipc": ipc,
        "qc": {
            "required_checks": required,
            "curve_fit": {"r2_min": given["r2_min"], "slope_range": given["slope_range"],
                          "efficiency_pct_range": given["efficiency_range_pct"],
                          "min_levels": min_levels},
            "standards_complete": values.default("standards_complete"),
            "replicate_dispersion": {"max_std_replicate_range_cq": values.get("max_std_replicate_range_cq", given)},
            "control_amplification_cq_max": values.control_cap(given),
        },
        "gate": {"not_evaluable_as": values.default("not_evaluable_as"), "rerun_list": True},
        "checks": checks,
        "expectations": _expectations(plan, defaults, values, kinds),
    }


def _plate_shapes(plan: dict) -> tuple[list[tuple[int, int]], list[str]]:
    """(sample slots, replicates) of each plate, the layout keys being the defaults; and the override warnings."""
    columns, problems, warnings = [], [], []
    for key, field, size in (("sample_slots_per_plate", "slots", len),
                             ("sample_replicates_per_target", "replicates", int)):
        default = plan["layout"].get(key)
        own = [size(p[field]) if field in p else None for p in plan["plates"]]
        if default is None:
            problems += [f"plan plate {p['plate_id']}: needs {field} or layout.{key}"
                         for p, value in zip(plan["plates"], own, strict=True) if value is None]
        elif all(value is not None and value != default for value in own):
            problems.append(f"plan layout.{key}: {default} is unused because every plate overrides it")
        else:
            warnings += [f"plan plate {p['plate_id']}: {field} gives {value}, overriding layout.{key} = {default}"
                         for p, value in zip(plan["plates"], own, strict=True) if value not in (None, default)]
        columns.append([default if value is None else value for value in own])
    if problems:
        raise ConfigError(problems)
    return list(zip(*columns, strict=True)), warnings


def _layout(plan: dict, values: _Values, layout_id: str, slots: int, replicates: int) -> dict:
    profile = plan["instrument_profile"]
    blocks = [a for a in plan["assays"] if a.get("block_col") is not None]
    if not blocks:
        raise ConfigError("plan assays: at least one assay needs block_col")
    companions: dict[str, list[str]] = {}
    for assay in plan["assays"]:
        if assay.get("block_col") is None:
            partner = assay.get("multiplexed_with")
            if partner not in {a["id"] for a in blocks}:
                raise ConfigError(f"plan assay {assay['id']}: needs block_col or a partner that has it")
            companions.setdefault(partner, []).append(assay["id"])
    targets = []
    for assay in blocks:
        row = values.record(f"block_row.{assay['id']}", assay.get("block_row", values.defaults["block_row"]),
                            "plan" if "block_row" in assay else "default")
        entry = {"target_id": assay["id"], "row": row, "col": assay["block_col"]}
        if assay["id"] in companions:
            entry["companions"] = companions[assay["id"]]
        targets.append(entry)
    # target_rows transposes the block, so its width runs down the plate rows
    axis, size = ("row", "plate_rows") if plan["layout"]["kind"] == "target_rows" else ("col", "plate_cols")
    starts = sorted({t[axis] for t in targets})
    width = min((b - a for a, b in zip(starts, starts[1:], strict=False)), default=profile[size] - starts[0])
    return {
        "schema": sid("layout"), "layout_id": layout_id, "rows": profile["plate_rows"], "cols": profile["plate_cols"],
        "wells": [],
        "generator": {"kind": plan["layout"]["kind"], "params": {
            "targets": targets, "block_width": width, "sample_slots": slots, "replicates": replicates,
            "standards": plan["standards"]["copies"], "standard_replicates": plan["standards"]["replicates"],
            "controls": {_PLAN_CONTROLS.get(k, k): v for k, v in plan["layout"]["controls_per_target"].items()},
        }},
    }


def _assignment(plan: dict) -> list[dict]:
    primary = plan.get("design", {}).get("primary", {})
    on: dict[str, list[str]] = {}
    for plate in plan["plates"]:
        for sample in plate.get("slots", []):
            on.setdefault(sample, []).append(plate["plate_id"])
    problems = [f"plan design.primary: sample {s} is not on plate {p}"
                for s, p in primary.items() if p not in on.get(s, [])]
    problems += [f"plan design.primary: sample {s} is on several plates and needs a primary plate"
                 for s, plates in sorted(on.items()) if len(plates) > 1 and s not in primary]
    if problems:
        raise ConfigError(problems)
    rows = []
    for plate in plan["plates"]:
        for slot, sample in enumerate(plate.get("slots", []), start=1):
            main = primary.get(sample, plate["plate_id"])
            is_primary = main == plate["plate_id"]
            rows.append({"sample": sample, "plate": plate["plate_id"], "slot": slot,
                         "role": "primary" if is_primary else "replicate",
                         "replicate_of": "" if is_primary else main})
    return rows


def _write_yaml(path: Path, doc: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=120), encoding="utf-8")


def _write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def compile_plan(plan_path: Path, out_dir: Path, *, expand_layout: Callable,
                 load: Callable) -> tuple[dict, list[str]]:
    """Write the config set of a neutral plan into `out_dir`; returns the compile report and the warnings.

    `expand_layout` is `layout.generate.expand` and `load` is what `validate` runs; both are passed in because
    `config` sits below them. Nothing reaches `out_dir` unless the compiled set loads.
    """
    try:
        raw = Path(plan_path).read_bytes()
        plan = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise UnreadableInput(f"{plan_path}: cannot read the plan: {exc}") from exc
    errors = schema_errors("plan", plan, Path(plan_path).name)
    if errors:
        raise ConfigError(errors)
    defaults = yaml.safe_load(DEFAULTS_FILE.read_text(encoding="utf-8"))
    values = _Values(defaults)
    levels = plan["standards"].get("levels", len(plan["standards"]["copies"]))
    if levels != len(plan["standards"]["copies"]):
        raise ConfigError(f"plan standards: levels is {levels} but copies lists {len(plan['standards']['copies'])}")
    out = Path(out_dir)
    profile = plan["instrument_profile"]
    kinds = {a["role"] for a in plan["assays"]}
    internal = [a for a in plan["assays"] if a["role"] == "internal_control"]
    unscoped = [f"plan assay {a['id']}: an internal control needs a scope" for a in internal if "scope" not in a]
    if unscoped:
        raise ConfigError(unscoped)
    scopes = {a["scope"] for a in internal}
    if len(scopes) > 1:
        raise ConfigError("plan assays: internal controls declare different scopes")
    ipc_scope = scopes.pop() if scopes else "none"

    instrument_ref = f"instruments/{profile['id']}.yaml"
    instrument = {"instrument_id": profile["id"], **{k: v for k, v in profile.items() if k != "id"}}
    standards = {"levels": plan["standards"]["copies"], "replicates": plan["standards"]["replicates"]}
    if "dilution_factor" in plan["standards"]:
        standards["dilution_factor"] = plan["standards"]["dilution_factor"]
    targets = []
    for assay in plan["assays"]:
        target = {"target_id": assay["id"], "reporter": assay["reporter"], "chemistry": assay["chemistry"],
                  "target_role": assay["role"]}
        target.update({k: assay[k] for k in ("multiplexed_with", "shared_oligo_group") if assay.get(k)})
        if assay["role"] == "analyte":
            target["standards"] = standards
        targets.append(target)

    shapes, warnings = _plate_shapes(plan)
    ids = {shape: f"blocks_{shape[0]}x{shape[1]}" for shape in shapes}
    layouts = {}
    for shape, layout_id in ids.items():
        try:
            layout = expand_layout(_layout(plan, values, layout_id, *shape), {a["id"] for a in internal})
        except ConfigError as exc:
            using = ", ".join(p["plate_id"] for p, own in zip(plan["plates"], shapes, strict=True) if own == shape)
            raise ConfigError([f"plan plate(s) {using}: {v}" for v in exc.violations]) from exc
        # explicit wells are the authority from here on; a user edits them, not generator parameters
        layouts[f"layouts/{layout_id}.yaml"] = {k: v for k, v in layout.items() if k != "generator"}

    design = plan.get("design", {})
    experiment = {
        "schema": sid("experiment"),
        "experiment_id": values.default("experiment_id"),
        "claim": values.get("claim", plan),
        "instrument_profile": instrument_ref,
        "assays": ["assays/assay.yaml"],
        "layouts": list(layouts),
        "plates": "plates.csv",
        "samples": "samples.csv",
        "rules": "rules.yaml",
        "design": {"assignment": "assignment.csv", "group_by": [], "join_key": "sample_id",
                   "seed": design.get("seed")},
    }
    rules = _rules(plan, values, ipc_scope, kinds)
    assignment = _assignment(plan)
    adapter = _dialect_adapter(values.get("export_dialect", profile))
    plates = [{"plate_id": p["plate_id"], "plate_class": p["class"], "layout": ids[shape],
               "source_file": p["file"], "adapter": adapter} for p, shape in zip(plan["plates"], shapes, strict=True)]
    samples = [{"sample_id": s, "sample_kind": "specimen"} for s in sorted({row["sample"] for row in assignment})]
    report = {
        "plan_sha256": hashlib.sha256(raw).hexdigest(),
        "plan_version": plan["plan_version"],
        "values": values.seen,
        "files": ["experiment.yaml", instrument_ref, "assays/assay.yaml", *layouts, "rules.yaml", "plates.csv",
                  "samples.csv", "assignment.csv"],
    }
    problems = schema_errors("plan_compile_report", report)
    if problems:
        raise ConfigError(problems)

    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp) / "config"
        staged.mkdir()
        _write_yaml(staged / "experiment.yaml", experiment)
        _write_yaml(staged / instrument_ref, instrument)
        _write_yaml(staged / "assays/assay.yaml", {"assay_id": "assay", "targets": targets})
        for ref, layout in layouts.items():
            _write_yaml(staged / ref, layout)
        _write_yaml(staged / "rules.yaml", rules)
        _write_csv(staged / "plates.csv", PLATE_COLUMNS, plates)
        _write_csv(staged / "samples.csv", ["sample_id", "sample_kind"], samples)
        _write_csv(staged / "assignment.csv", ASSIGNMENT_COLUMNS, assignment)
        (staged / "plan_compile_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        load(staged / "experiment.yaml")
        shutil.copytree(staged, out, dirs_exist_ok=True)
    return report, warnings
