"""Cross-field validators of a config set (design 5.1). Each returns its violations; none stops at the first."""

from __future__ import annotations

import posixpath
import re
from collections import Counter
from collections.abc import Callable

from ..model.coverage import CHECK_NEEDS, coverage
from ..model.errors import ConfigError
from ..model.ids import RULES, normalise
from ..model.registry import control_check_role, is_known_check
from ..model.types import Experiment
from . import contracts


def _wells(exp: Experiment):
    for layout in exp.layouts.values():
        for entry in layout["wells"]:
            yield layout["layout_id"], entry


def unique_ids(exp: Experiment) -> list[str]:
    out = [f"duplicate target_id {k}" for k, n in Counter(t.target_id for t in exp.targets).items() if n > 1]
    roles = Counter(r["role"] for r in exp.rules["control_roles"])
    out += [f"rules: control role {k} is declared twice" for k, n in roles.items() if n > 1]
    key = exp.doc.get("design", {}).get("join_key", "sample_id")
    if exp.samples is not None and key in exp.samples.columns:
        out += [f"duplicate sample id {k}" for k, n in Counter(exp.samples[key]).items() if n > 1]
    return out


def targets_exist(exp: Experiment) -> list[str]:
    known = {t.target_id for t in exp.targets}
    used = {(f"layout {lid}", e["target_id"]) for lid, e in _wells(exp)}
    used |= {(f"target {t.target_id} multiplexed_with", t.multiplexed_with) for t in exp.targets if t.multiplexed_with}
    used |= {("rules.expectations", r["target_id"]) for r in exp.rules["expectations"] if r.get("target_id")}
    return [f"{where}: unknown target {target}" for where, target in sorted(used) if target not in known]


def plates_and_layouts(exp: Experiment) -> list[str]:
    out = [f"plate {p.plate_id}: unknown layout {p.layout}" for p in exp.plates if p.layout not in exp.layouts]
    shape = (exp.instrument.plate_rows, exp.instrument.plate_cols)
    out += [f"layout {lid}: {d['rows']} x {d['cols']} does not fit the instrument ({shape[0]} x {shape[1]})"
            for lid, d in exp.layouts.items() if (d["rows"], d["cols"]) != shape]
    by_file: dict[str, list[str]] = {}
    for p in exp.plates:
        by_file.setdefault(posixpath.normpath(p.source_file), []).append(p.plate_id)
    out += [f"plates {', '.join(ids)} name one workbook, {file}" for file, ids in by_file.items() if len(ids) > 1]
    return out


def reporters(exp: Experiment) -> list[str]:
    return [f"target {t.target_id}: reporter {t.reporter} is not a dye of the instrument"
            for t in exp.targets if t.reporter not in exp.instrument.dyes]


def expectation_coverage(exp: Experiment) -> list[str]:
    roles = {r["role"] for r in exp.rules["control_roles"]}
    target_role = {t.target_id: t.target_role for t in exp.targets}
    used = sorted({(e["role"], e["target_id"]) for _, e in _wells(exp) if e["target_id"] in target_role})
    out = [f"role {role} is used by a layout but not declared in rules.control_roles"
           for role in sorted({r for r, _ in used} - roles)]
    missing = set()
    for role, target in used:
        covered = any(r["role"] == role and (r.get("target_id") == target or
                      (not r.get("target_id") and r.get("target_role") in (target_role[target], "*")))
                      for r in exp.rules["expectations"])
        if not covered:
            missing.add((role, target_role[target]))
    out += [f"no expectation row for (role {role}, target_role {kind})" for role, kind in sorted(missing)]
    rows = exp.rules["expectations"]
    out += [f"rules.expectations: role {role} is not declared in rules.control_roles"
            for role in sorted({r["role"] for r in rows} - roles - {"sample"})]
    keys = Counter((r["role"], "target_id", r["target_id"]) if r.get("target_id")
                   else (r["role"], "target_role", r.get("target_role")) for r in rows)
    out += [f"rules.expectations: {n} rows for (role {role}, {field} {value})"
            for (role, field, value), n in keys.items() if n > 1]
    return out


def control_patterns_exclusive(exp: Experiment) -> list[str]:
    patterns = []
    out = []
    for role in exp.rules["control_roles"]:
        if role.get("pattern"):
            try:
                patterns.append((role["role"], re.compile(role["pattern"])))
            except re.error as exc:
                out.append(f"rules: pattern of role {role['role']} is not a regular expression: {exc}")
    for sample in sorted({e["sample_id"] for _, e in _wells(exp) if e["role"] != "sample"}):
        hits = [role for role, pattern in patterns if pattern.search(sample)]
        if len(hits) > 1:
            out.append(f"control name {sample!r} matches several control-role patterns: {', '.join(hits)}")
    return out


def thresholds(exp: Experiment) -> list[str]:
    out = []
    calling = exp.rules["calling"]
    sets = [("rules.calling", calling)]
    for target in exp.targets:
        if target.thresholds:
            sets.append((f"target {target.target_id} thresholds", {**calling, **target.thresholds}))
            if not target.thresholds.get("provenance"):
                out.append(f"target {target.target_id}: per-target thresholds need a provenance string")
    for where, values in sets:
        high, low = values["positive_cq_max"], values.get("low_level_cq_min_exclusive")
        if high > exp.instrument.n_cycles:
            out.append(f"{where}: positive_cq_max {high} exceeds the {exp.instrument.n_cycles} instrument cycles")
        if low is not None and low >= high:
            out.append(f"{where}: low_level_cq_min_exclusive {low} must be below positive_cq_max {high}")
    return out


def ipc(exp: Experiment) -> list[str]:
    settings = exp.rules["ipc"]
    internal = [t for t in exp.targets if t.target_role == "internal_control"]
    out = []
    if internal and "ipc_cq_max" not in settings:
        out.append("rules.ipc: internal-control targets need ipc_cq_max")
    if settings["scope"] == "none":
        return out
    if not internal:
        return [*out, f"rules.ipc.scope {settings['scope']} needs an internal_control target"]
    on_layouts = {lid: {e["target_id"] for e in d["wells"]} for lid, d in exp.layouts.items()}
    for target in internal:
        if not target.multiplexed_with:
            if settings["scope"] == "per_well":
                out.append(f"target {target.target_id}: a per_well internal control needs multiplexed_with")
            out += [f"layout {lid}: internal control {target.target_id} has no wells"
                    for lid, used in on_layouts.items() if target.target_id not in used]
            continue
        out += [f"layout {lid}: {target.target_id} needs its partner {target.multiplexed_with} and vice versa"
                for lid, used in on_layouts.items()
                if (target.target_id in used) != (target.multiplexed_with in used)]
    return out


def registered_checks(exp: Experiment) -> list[str]:
    used = [*exp.rules["qc"]["required_checks"], *exp.rules["checks"]]
    out = [f"rules: unknown check {c}" for c in sorted(c for c in set(used) if not is_known_check(c))]
    out += [f"rules.checks: required check {c} has no consequence"
            for c in exp.rules["qc"]["required_checks"] if c not in exp.rules["checks"]]
    return out


def consequences_agree(exp: Experiment) -> list[str]:
    """A check and the expectation row each of its targets resolves to (design 4.4) state one consequence."""
    out: list[str] = []
    checked = [(check, role, internal) for check, (role, internal) in CHECK_NEEDS.items()
               if check not in ("curve_fit", "replicate_dispersion")]
    checked += [(check, control_check_role(check), None) for check in exp.rules["checks"] if control_check_role(check)]
    for check, role, internal in checked:
        if check not in exp.rules["checks"]:
            continue
        stated = exp.rules["checks"][check]["on_fail"]
        for target in exp.targets:
            if internal is not None and (target.target_role == "internal_control") != internal:
                continue
            row = contracts.row_for(exp.rules["expectations"], role, target)
            if row.get("on_fail", stated) != stated:
                message = (f"rules: checks.{check}.on_fail is {stated} but expectation row {role} x "
                           f"{row.get('target_id') or row['target_role']} says {row['on_fail']}; "
                           f"state the same on_fail in checks.{check} and "
                           f"expectation_rows.{role}.{target.target_role}")
                if message not in out:
                    out.append(message)
    return out


def required_checks_coverable(exp: Experiment) -> list[str]:
    """Every required check has its control wells on every plate x target it applies to, and its limits."""
    qc = exp.rules["qc"]
    internal = {t.target_id for t in exp.targets if t.target_role == "internal_control"}
    used = {p.layout: exp.layouts[p.layout] for p in exp.plates if p.layout in exp.layouts}
    own_levels = {t.target_id: t.thresholds["curve_fit"]["min_levels"] for t in exp.targets
                  if "min_levels" in t.thresholds.get("curve_fit", {})}
    parameters = {"curve_fit": ("curve_fit", ("r2_min", "slope_range", "efficiency_pct_range", "min_levels")),
                  "standards_complete": ("standards_complete", ("min_replicates_amplified", "routine_levels_required")),
                  "replicate_dispersion": ("replicate_dispersion", ("max_std_replicate_range_cq",))}
    out = []
    for check in qc["required_checks"]:
        if check in CHECK_NEEDS:
            min_levels = qc.get("curve_fit", {}).get("min_levels", 2)
            covered, uncovered = coverage(check, used, internal, min_levels, own_levels)
            role = CHECK_NEEDS[check][0]
            if check == "replicate_dispersion":
                role = "replicated standard"
            for lid, target in uncovered:
                wells = f"{max(own_levels.get(target, min_levels), 2)}-level standard" if check == "curve_fit" else role
                out.append(f"rules: required check {check} has no {wells} wells for target {target} on layout {lid}")
            if not covered and not uncovered:
                out.append(f"rules: required check {check} applies to no target of any layout")
        section, keys = parameters.get(check, ("", ()))
        out += [f"rules: required check {check} needs qc.{section}.{key}"
                for key in keys if key not in qc.get(section, {})]
    return out


def assignment(exp: Experiment) -> list[str]:
    if exp.assignment is None or not {"sample", "plate"} <= set(exp.assignment.columns):
        return []
    plates = {p.plate_id for p in exp.plates}
    rows = exp.assignment.to_dict("records")
    primary = [(r["sample"], r["plate"]) for r in rows if r.get("role") == "primary"]
    out = [f"assignment: unknown plate {r['plate']} for sample {r['sample']}" for r in rows if r["plate"] not in plates]
    # a sample is primary once per target: on one plate in several slots, or on several plates for different targets
    layout_of = {p.plate_id: exp.layouts.get(p.layout) for p in exp.plates}
    holders: dict[tuple[str, str], set[str]] = {}
    for sample, plate in primary:
        layout = layout_of.get(plate)
        for target in sorted({e["target_id"] for e in layout["wells"] if e["role"] == "sample"} if layout else ()):
            holders.setdefault((sample, target), set()).add(plate)
    out += [f"assignment: sample {sample} is primary on plates {', '.join(sorted(held))} for target {target}"
            for (sample, target), held in sorted(holders.items()) if len(held) > 1]
    for row in rows:
        sample, of = row["sample"], row.get("replicate_of")
        if isinstance(of, str) and of.strip():
            if (sample, of) not in primary:
                out.append(f"assignment: sample {sample} on plate {row['plate']} replicates {of}, "
                           "which has no primary row for it")
        elif row.get("role") == "replicate":
            out.append(f"assignment: replicate row of sample {sample} on plate {row['plate']} needs replicate_of")
    return out


def id_rule(exp: Experiment) -> list[str]:
    design = exp.doc.get("design", {})
    rule = design.get("id_rule", "exact")
    if rule not in RULES:
        return [f"design.id_rule: unknown id rule {rule!r}; known: {', '.join(RULES)}"]
    key = design.get("join_key", "sample_id")
    listed = list(exp.samples[key]) if exp.samples is not None and key in exp.samples.columns else []
    designed = [e["sample_id"] for p in exp.plates for e in exp.layouts.get(p.layout, {}).get("wells", [])
                if e["sample_id"]]
    if exp.assignment is not None and "sample" in exp.assignment.columns:
        designed += list(exp.assignment["sample"])
    out = []
    for source, ids in (("sample list", listed), ("layouts and assignment", designed)):
        try:
            normalise(ids, rule)
        except ConfigError as exc:
            out += [f"{source}: {v}" for v in exc.violations]
    return out


def overrides(exp: Experiment) -> list[str]:
    pairs = {(p.plate_id, e["target_id"]) for p in exp.plates for e in exp.layouts.get(p.layout, {}).get("wells", [])}
    return [f"override {o.get('override_id')}: no plate x target pair ({o.get('plate_id')}, {o.get('target_id')})"
            for o in exp.overrides if (o.get("plate_id"), o.get("target_id")) not in pairs]


VALIDATORS: tuple[Callable[[Experiment], list[str]], ...] = (
    unique_ids, targets_exist, plates_and_layouts, reporters, expectation_coverage, control_patterns_exclusive,
    thresholds, ipc, registered_checks, consequences_agree,
    required_checks_coverable, assignment, id_rule, overrides,
    # the Phase 2 rule vocabulary (PR-A); the last one refuses every feature the engine cannot execute yet
    contracts.pipelines, contracts.replicate_table, contracts.group_withholds, contracts.shift_rows,
    contracts.run_mean_sd_rows,
    contracts.per_target_limits, contracts.positive_control_trend, contracts.standards_units,
    contracts.control_checks, contracts.non_executable_features,
)


def validate_config_set(exp: Experiment) -> list[str]:
    return [violation for validator in VALIDATORS for violation in validator(exp)]
