"""Validators of the Phase 2 rule vocabulary (PR-A): each new rule is checked for consistency, and every feature
the engine cannot execute yet is refused, so no rule is accepted by the configuration and then ignored.

These read the configuration only; none evaluates a check, a gate or a call.
"""

from __future__ import annotations

import jsonschema

from ..model.coverage import BUILTIN_ROLES, CHECK_NEEDS
from ..model.features import non_executable
from ..model.registry import NO_PARAMS, control_check_role, pipeline_names, pipeline_spec
from ..model.types import Experiment

_TABLE_CONDITIONS = ("n_amplified", "cq_max", "cq_min_exclusive")
# built-in check -> the target kinds (internal control or not) whose expectation outcome it judges
_JUDGED_KINDS = {"ntc_clean": (False, True), "extraction_blank_clean": (False, True), "positive_control": (False, True),
                 "matrix_negative": (False,), "ipc_matrix_control": (True,), "standards_complete": (True,)}


def check_role(check_id: str) -> str:
    return control_check_role(check_id) or CHECK_NEEDS[check_id][0]


def judges(check_id: str, internal: bool) -> bool:
    return control_check_role(check_id) is not None or internal in _JUDGED_KINDS.get(check_id, ())


def row_for(rows: list[dict], role: str, target) -> dict:
    """The most specific expectation row of `role` for `target` (design 4.4); empty when none applies."""
    mine = [r for r in rows if r["role"] == role]
    by_kind = {r.get("target_role"): r for r in mine if not r.get("target_id")}
    return next((r for r in mine if r.get("target_id") == target.target_id),
                by_kind.get(target.target_role, by_kind.get("*", {})))


def _used_layouts(exp: Experiment) -> dict[str, set[tuple[str, str]]]:
    """The (role, target id) pairs that have wells, per layout the plates use."""
    return {p.layout: {(e["role"], e["target_id"]) for e in exp.layouts[p.layout]["wells"]}
            for p in exp.plates if p.layout in exp.layouts}


def _plate_wells(exp: Experiment, role: str, target_id: str) -> list[int]:
    """The number of wells of `role` for `target_id` on each plate of the run."""
    return [sum(e["role"] == role and e["target_id"] == target_id
                for e in exp.layouts.get(p.layout, {}).get("wells", []))
            for p in exp.plates]


def _check_ids(exp: Experiment) -> list[str]:
    return list(dict.fromkeys([*exp.rules["qc"]["required_checks"], *exp.rules["checks"]]))


def pipelines(exp: Experiment) -> list[str]:
    """`analysis.pipelines` names registered pipelines, each once, with the parameters it declares."""
    out: list[str] = []
    seen: set[str] = set()
    converted = [t.target_id for t in exp.targets if (t.standards or {}).get("unit_conversion")]
    if converted and all(e["name"] != "absolute_quantification" for e in exp.doc["analysis"]["pipelines"]):
        out += [f"target {t} standards.unit_conversion: needs absolute_quantification in analysis.pipelines"
                for t in converted]
    for i, entry in enumerate(exp.doc["analysis"]["pipelines"]):
        name, where = entry["name"], f"analysis.pipelines[{i}]"
        if name not in pipeline_names():
            out.append(f"{where}: unknown pipeline {name!r}; registered: {', '.join(pipeline_names())}")
            continue
        if name in seen:
            out.append(f"{where}: pipeline {name} is listed twice")
        if name == "absolute_quantification" and "detection_calls" not in seen:
            out.append(f"{where}: pipeline {name} needs detection_calls listed before it")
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
        if clause["call"] == "positive" and "n_amplified" not in clause:
            out.append(f"{where}: clause {i} calls positive without n_amplified, so nothing need amplify")
        high = clause.get("cq_max")
        if high is not None and high > exp.instrument.n_cycles:
            out.append(f"{where}: clause {i} cq_max {high} exceeds the {exp.instrument.n_cycles} instrument cycles")
    covering: list[list[int | None]] = [[] for _ in table]
    for target in exp.targets:
        cutoff = target.thresholds.get("positive_cq_max", calling["positive_cq_max"])
        bounds: list[tuple[int, float, float]] = []
        for i, clause in enumerate(table, start=1):
            count = clause.get("n_amplified", 0)
            low = clause.get("cq_min_exclusive", float("-inf"))
            high = min(clause.get("cq_max", cutoff if clause["call"] == "positive" and count else float("inf")),
                       exp.instrument.n_cycles)
            if clause.get("cq_max", cutoff) > cutoff:
                out.append(f"{where}: clause {i} cq_max {clause['cq_max']} exceeds the positive cut-off {cutoff} "
                           f"of target {target.target_id}; a table may only be stricter than the cut-off")
            if low >= high:
                out.append(f"{where}: clause {i} cq_min_exclusive {low} must be below cq_max {high} "
                           f"(target {target.target_id})")
            covering[i - 1].append(next((k for k, (n, lo, hi) in enumerate(bounds, start=1)
                                         if n <= count and lo <= low and hi >= high), None))
            bounds.append((count, low, high))
    out += [f"{where}: clause {j} is never reached: clause {max(by)} already decides every case it matches"
            for j, by in enumerate(covering, start=1) if by and all(by)]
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
    rows = exp.rules["expectations"]
    layouts = _used_layouts(exp)
    required = exp.rules["qc"]["required_checks"]
    used = {target for pairs in layouts.values() for _, target in pairs}
    out = []
    for i, row in enumerate(rows):
        if row["outcome"] != "shift_le":
            continue
        where, ref = f"rules.expectations[{i}] ({row['role']})", row["shift"]["reference_role"]
        mine = [t for t in exp.targets if t.target_id in used and row_for(rows, row["role"], t) is row]
        unjudged = [t.target_id for t in mine
                    if not any(judges(c, t.target_role == "internal_control") and check_role(c) == row["role"]
                               for c in required)]
        with_wells = {target for pairs in layouts.values() for role, target in pairs if role == row["role"]}
        if len(unjudged) == len(mine) or with_wells.intersection(unjudged):
            out.append(f"{where}: no required check judges this shift_le row"
                       f"{f' for target(s) {chr(44).join(unjudged)}' if unjudged else ''}, so it would be ignored")
        if ref not in roles:
            out.append(f"{where}: shift reference_role {ref!r} is not declared in rules.control_roles")
        elif ref == row["role"]:
            out.append(f"{where}: shift reference_role must differ from the row's own role")
        elif ref == "sample":
            out.append(f"{where}: shift reference_role sample is not a control role")
        else:
            out += [f"{where}: shift reference_role {ref!r} has no wells for target {t.target_id} on layout {lid}"
                    for lid, pairs in layouts.items() for t in exp.targets
                    if (row["role"], t.target_id) in pairs and row_for(rows, row["role"], t) is row
                    and (ref, t.target_id) not in pairs]
    return out


def standard_rows(exp: Experiment) -> list[str]:
    """No check reads what an analyte-like standard row expects beyond amplification."""
    rows = exp.rules["expectations"]
    out = []
    for i, row in enumerate(rows):
        if row["role"] != "standard" or row["outcome"] in ("amplify", "any"):
            continue
        ignored = [t.target_id for t in exp.targets
                   if t.target_role != "internal_control" and row_for(rows, "standard", t) is row]
        if ignored:
            out.append(f"rules.expectations[{i}] (standard): outcome {row['outcome']} is not judged for target(s) "
                       f"{', '.join(ignored)}; state amplify or any")
    return out


def run_mean_sd_rows(exp: Experiment) -> list[str]:
    """The tested well is left out of its own mean and SD, so two other wells must remain."""
    rows = exp.rules["expectations"]
    out = []
    for i, row in enumerate(rows):
        if (row.get("window") or {}).get("center") != "run_mean_sd":
            continue
        for target in exp.targets:
            if row_for(rows, row["role"], target) is not row:
                continue
            pooled = sum(_plate_wells(exp, row["role"], target.target_id))
            if 0 < pooled < 3:
                out.append(f"rules.expectations[{i}] ({row['role']}): window run_mean_sd needs at least 3 wells "
                           f"across the run, target {target.target_id} has {pooled}")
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
            if target.target_role == "internal_control":
                out.append(f"{where}: unused, because {check} does not read internal-control targets")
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
        if "dependents" in exp.rules["checks"].get("positive_control_trend", {}).get("withholds", []):
            out.append("rules.checks.positive_control_trend: withholds cannot name dependents, because a plate mean "
                       "has no dependents; name this_target or plate")
        layouts = _used_layouts(exp)
        for target in exp.targets:
            if target.target_role == "internal_control" or not any(
                    target.target_id == t for pairs in layouts.values() for _, t in pairs):
                continue
            plates = sum(n > 0 for n in _plate_wells(exp, "positive", target.target_id))
            if plates < 3:
                out.append("rules: required check positive_control_trend compares plates and needs at least 3 "
                           f"with positive-control wells; target {target.target_id} has {plates}")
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
    """`control:<role>` names a custom control role; a required one needs its wells wherever a row applies."""
    roles = {r["role"] for r in exp.rules["control_roles"]}
    rows = exp.rules["expectations"]
    required = set(exp.rules["qc"]["required_checks"])
    layouts = _used_layouts(exp)
    out = []
    for check in _check_ids(exp):
        if not check.startswith("control:"):
            continue
        role = control_check_role(check)
        if role is None:
            out.append(f"rules: check {check!r} is not control:<role> with a role id")
        elif role in BUILTIN_ROLES:
            out.append(f"rules: check {check} names the built-in role {role!r}; control:<role> is for custom roles")
        elif role not in roles:
            out.append(f"rules: check {check} names role {role!r}, which is not declared in rules.control_roles")
        elif check in required:
            applies = [(lid, t.target_id) for lid, pairs in layouts.items() for t in exp.targets
                       if any(t.target_id == used for _, used in pairs) and row_for(rows, role, t)]
            if not applies:
                out.append(f"rules: required check {check} applies to no target: no expectation row of role {role}")
            out += [f"rules: required check {check} has no {role} wells for target {target} on layout {lid}"
                    for lid, target in applies if (role, target) not in layouts[lid]]
    return out


def vendor_crosscheck(exp: Experiment) -> list[str]:
    """The cross-check is information: it may be reviewed or ignored, never withhold a call."""
    entry = exp.rules["checks"].get("vendor_crosscheck", {})
    if entry.get("on_fail") != "withhold" and not entry.get("withholds"):
        return []
    return ["rules.checks.vendor_crosscheck: the vendor cross-check is informational; on_fail must be review or none "
            "and withholds empty"]
