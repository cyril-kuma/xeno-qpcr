"""Validators of the Phase 2 rule vocabulary (PR-A): each new rule is checked for consistency, and every feature
the engine cannot execute yet is refused, so no rule is accepted by the configuration and then ignored.

These read the configuration only; none evaluates a check, a gate or a call.
"""

from __future__ import annotations

import jsonschema

from ..model.features import non_executable
from ..model.registry import NO_PARAMS, control_check_role, pipeline_names, pipeline_spec
from ..model.types import Experiment

_TABLE_CONDITIONS = ("n_amplified", "cq_max", "cq_min_exclusive")


def used_roles(exp: Experiment) -> set[str]:
    """The roles of the wells on the layouts the plates use."""
    return {e["role"] for p in exp.plates for e in exp.layouts.get(p.layout, {}).get("wells", [])}


def _check_ids(exp: Experiment) -> list[str]:
    return list(dict.fromkeys([*exp.rules["qc"]["required_checks"], *exp.rules["checks"]]))


def pipelines(exp: Experiment) -> list[str]:
    """`analysis.pipelines` names registered pipelines, each once, with the parameters it declares."""
    out: list[str] = []
    seen: set[str] = set()
    for i, entry in enumerate(exp.doc["analysis"]["pipelines"]):
        name, where = entry["name"], f"analysis.pipelines[{i}]"
        if name not in pipeline_names():
            out.append(f"{where}: unknown pipeline {name!r}; registered: {', '.join(pipeline_names())}")
            continue
        if name in seen:
            out.append(f"{where}: pipeline {name} is listed twice")
        seen.add(name)
        spec = pipeline_spec(name)
        if not spec.available:
            out.append(f"{where}: pipeline {name} cannot run yet: {spec.reason}")
        schema = spec.params_schema or NO_PARAMS
        out += [f"{where} ({name}).params{''.join(f'/{p}' for p in e.absolute_path)}: {e.message}"
                for e in jsonschema.Draft202012Validator(schema).iter_errors(entry["params"])]
    return out


def non_executable_features(exp: Experiment) -> list[str]:
    """A feature the schemas accept but the engine cannot execute yet is an error naming the feature (exit 5)."""
    targets = [t.model_dump() for t in exp.targets]
    return [feature.message(where) for feature, where in non_executable(exp.rules, targets)]


def replicate_table(exp: Experiment) -> list[str]:
    calling = exp.rules["calling"]
    table = calling["replicate_policy"].get("table")
    if table is None:
        return []
    out = []
    where = "rules.calling.replicate_policy.table"
    for i, clause in enumerate(table, start=1):
        conditional = any(k in clause for k in _TABLE_CONDITIONS)
        if not conditional and i < len(table):
            out.append(f"{where}: clause {i} has no condition, so the {len(table) - i} clause(s) after it "
                       "are never reached")
        low, high = clause.get("cq_min_exclusive"), clause.get("cq_max")
        if low is not None and high is not None and low >= high:
            out.append(f"{where}: clause {i} cq_min_exclusive {low} must be below cq_max {high}")
        if high is not None and high > calling["positive_cq_max"]:
            out.append(f"{where}: clause {i} cq_max {high} exceeds calling.positive_cq_max "
                       f"{calling['positive_cq_max']}; a table may only be stricter than the cut-off")
        if high is not None and high > exp.instrument.n_cycles:
            out.append(f"{where}: clause {i} cq_max {high} exceeds the {exp.instrument.n_cycles} instrument cycles")
    if any(k in table[-1] for k in _TABLE_CONDITIONS):
        out.append(f"{where}: the last clause must state no condition: it is the call for every case the clauses "
                   "above do not decide (there is no engine default)")
    return out


def _withholding(exp: Experiment):
    for check, entry in exp.rules["checks"].items():
        yield f"rules.checks.{check}", entry
    for i, row in enumerate(exp.rules["expectations"]):
        yield f"rules.expectations[{i}] ({row['role']} x {row.get('target_id') or row.get('target_role')})", row


def group_withholds(exp: Experiment) -> list[str]:
    """`withholds: {group_by: <attribute>}` names a column of the sample list that carries the group."""
    out = []
    key = exp.doc.get("design", {}).get("join_key", "sample_id")
    columns = [] if exp.samples is None else [c for c in exp.samples.columns if c not in (key, "sample_kind")]
    for where, entry in _withholding(exp):
        for item in entry.get("withholds", []):
            if isinstance(item, dict) and item["group_by"] not in columns:
                known = ", ".join(columns) if columns else "the sample list has no attribute column"
                out.append(f"{where}: withholds group_by {item['group_by']!r} is not a sample attribute; "
                           f"available: {known}")
    return out


def shift_rows(exp: Experiment) -> list[str]:
    roles = {r["role"] for r in exp.rules["control_roles"]}
    present = used_roles(exp)
    out = []
    for i, row in enumerate(exp.rules["expectations"]):
        if row["outcome"] != "shift_le":
            continue
        where, ref = f"rules.expectations[{i}] ({row['role']})", row["shift"]["reference_role"]
        if ref not in roles:
            out.append(f"{where}: shift reference_role {ref!r} is not declared in rules.control_roles")
        elif ref == row["role"]:
            out.append(f"{where}: shift reference_role must differ from the row's own role")
        elif ref not in present:
            out.append(f"{where}: shift reference_role {ref!r} has no wells on any layout")
    return out


def per_target_limits(exp: Experiment) -> list[str]:
    """A per-target curve or dispersion limit overrides a required check's limit, and must stay consistent with it."""
    required = set(exp.rules["qc"]["required_checks"])
    out = []
    for target in exp.targets:
        for check in ("curve_fit", "replicate_dispersion"):
            over = target.thresholds.get(check)
            if over is None:
                continue
            where = f"target {target.target_id} thresholds.{check}"
            if check not in required:
                out.append(f"{where}: unused, because {check} is not a required check")
                continue
            merged = {**exp.rules["qc"].get(check, {}), **over}
            for key in ("slope_range", "efficiency_pct_range"):
                if key in merged and merged[key][0] >= merged[key][1]:
                    out.append(f"{where}: {key} {merged[key]} must run from low to high")
            if "r2_min" in merged and not 0 < merged["r2_min"] <= 1:
                out.append(f"{where}: r2_min {merged['r2_min']} must be above 0 and at most 1")
            levels = (target.standards or {}).get("levels")
            if "min_levels" in merged and levels is not None and merged["min_levels"] > len(levels):
                out.append(f"{where}: min_levels {merged['min_levels']} exceeds the {len(levels)} standard levels")
    return out


def positive_control_trend(exp: Experiment) -> list[str]:
    qc = exp.rules["qc"]
    required = "positive_control_trend" in qc["required_checks"]
    section = qc.get("positive_control_trend")
    out = []
    if required and not (section or {}).get("k_sd"):
        out.append("rules: required check positive_control_trend needs qc.positive_control_trend.k_sd")
    if section is not None and not required:
        out.append("rules.qc.positive_control_trend: unused, because positive_control_trend is not a required check")
    if required:
        with_positive = [p.plate_id for p in exp.plates
                         if any(e["role"] == "positive" for e in exp.layouts.get(p.layout, {}).get("wells", []))]
        if len(with_positive) < 2:
            out.append("rules: required check positive_control_trend compares plates, but fewer than two plates "
                       "have positive-control wells")
    return out


def standards_units(exp: Experiment) -> list[str]:
    out = []
    for target in exp.targets:
        series = target.standards or {}
        conversion = series.get("unit_conversion")
        if conversion and conversion["to_unit"] == series.get("quantity_unit"):
            out.append(f"target {target.target_id} standards.unit_conversion: to_unit equals quantity_unit")
    return out


def control_checks(exp: Experiment) -> list[str]:
    """`control:<role>` names a declared control role; a required one needs that role's wells."""
    roles = {r["role"] for r in exp.rules["control_roles"]}
    present = used_roles(exp)
    required = set(exp.rules["qc"]["required_checks"])
    out = []
    for check in _check_ids(exp):
        if not check.startswith("control:"):
            continue
        role = control_check_role(check)
        if role is None:
            out.append(f"rules: check {check!r} is not control:<role> with a role id")
        elif role not in roles:
            out.append(f"rules: check {check} names role {role!r}, which is not declared in rules.control_roles")
        elif check in required and role not in present:
            out.append(f"rules: required check {check} has no {role} wells on any layout")
    return out

