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
from ..model.coverage import BUILTIN_ROLES, CHECK_NEEDS, coverage
from ..model.errors import ConfigError, UnreadableInput
from ..model.registry import CONTROL_CHECK_PREFIX, control_check_role
from ..model.schema_defs import sid

DEFAULTS_FILE = Path(__file__).resolve().parent / "plan_defaults.yaml"
ASSIGNMENT_COLUMNS = ["sample", "plate", "slot", "role", "replicate_of"]
PLATE_COLUMNS = ["plate_id", "plate_class", "layout", "source_file", "adapter"]
OPTIONAL_PLATE_COLUMNS = ["experiment_name"]      # written only when the plan names it for some plate
_PLAN_CONTROLS = {"NTC": "ntc"}
# plan.rules.plate_failure_consequence -> what a failing check does where neither plan nor profile says otherwise
_CONSEQUENCE = {"withhold_calls_for_plate_target": "withhold", "review": "review", "none": "none"}
_SAMPLE_IPC_RULE = "amplify_le_max_else_invalid_if_analyte_negative"


class _Values:
    """Each compiled setting with where it came from: the plan, then its profile, then the engine defaults."""

    def __init__(self, defaults: dict, plan: dict, profile: dict):
        self.defaults, self.plan, self.profile, self.seen = defaults, plan, profile, {}

    def record(self, key: str, value: Any, source: str) -> Any:
        self.seen[key] = {"key": key, "value": value, "source": source}
        return value

    def combined(self, key: str, value: Any, sources: dict) -> Any:
        """A merged value: its one source, or `derived` when several supplied parts of it."""
        found = set(sources.values())
        return self.record(key, value, found.pop() if len(found) == 1 else "derived")

    def default(self, key: str) -> Any:
        """A value no plan key decides."""
        return self.record(key, self.defaults[key], "default")

    def pick(self, key: str, section: str | None = None) -> Any:
        """A value the plan or profile may decide; None when neither they nor the engine defaults have it."""
        for source, doc in (("plan", self.plan), ("profile", self.profile), ("default", self.defaults)):
            held = doc if section is None else doc.get(section, {})
            if key in held:
                return self.record(key, held[key], source)
        return None

    def layered(self, key: str, base: dict, *path: str) -> dict:
        """The mapping at `key`/`path` of the engine `base`, updated by the profile's and then the plan's."""
        merged, sources = dict(base), dict.fromkeys(base, "default")
        for name, doc in (("profile", self.profile), ("plan", self.plan)):
            for step in (key, *path):
                doc = doc.get(step, {})
            merged.update(doc)
            sources.update(dict.fromkeys(doc, name))
        return self.combined(".".join((key, *path)), merged, sources)

    def control_roles(self) -> list[dict]:
        roles = {r["role"]: dict(r) for r in self.defaults["control_roles"]}
        sources = {(role, field): "default" for role, entry in roles.items() for field in entry}
        for name, doc in (("profile", self.profile), ("plan", self.plan)):
            for role in doc.get("control_roles", []):
                roles.setdefault(role["role"], {}).update(role)
                sources.update({(role["role"], field): name for field in role})
        for role in self.plan["layout"]["controls_per_target"]:
            if role not in roles:
                roles[role], sources[role, "role"] = {"role": role}, "plan"
        for role in roles.values():
            if role.get("task_hint") is None:
                role.pop("task_hint", None)
        return self.combined("control_roles", list(roles.values()), sources)

    def control_cap(self, given: dict) -> float:
        for source, doc in (("plan", self.plan), ("profile", self.profile)):
            if "control_amplification_cq_max" in doc.get("rules", {}):
                return self.record("control_amplification_cq_max", doc["rules"]["control_amplification_cq_max"], source)
        return self.record("control_amplification_cq_max", given["positive_cq_max"], "derived")     # design 2.6


def _renamed(mapping: dict, where: str) -> dict:
    """`mapping` with the plan spellings of control roles replaced by the role ids."""
    out: dict = {}
    for key, value in mapping.items():
        role = _PLAN_CONTROLS.get(key, key)
        if role in out:
            raise ConfigError(f"plan {where}: role {role!r} is given twice")
        out[role] = value
    return out


def _normalise_roles(plan: dict, defaults: dict) -> dict:
    """The plan with one spelling per role; a role or row that would be read by nothing is an error."""
    layout = dict(plan["layout"])
    layout["controls_per_target"] = _renamed(layout["controls_per_target"], "layout.controls_per_target")
    template = dict(layout.get("block_template", {}))
    for key in ("controls", "names"):
        if key in template:
            template[key] = _renamed(template[key], f"layout.block_template.{key}")
    if template:
        layout["block_template"] = template
    out = {**plan, "layout": layout,
           "control_expectations": _renamed(plan["control_expectations"], "control_expectations")}
    if "control_roles" in plan:
        out["control_roles"] = [{**r, "role": _PLAN_CONTROLS.get(r["role"], r["role"])} for r in plan["control_roles"]]
    declared = {r["role"] for r in [*defaults["control_roles"], *out.get("control_roles", [])]}
    declared |= set(layout["controls_per_target"])
    problems = [f"plan layout.block_template.{key}: unknown role {role!r}"
                for key in ("controls", "names") for role in template.get(key, {}) if role not in declared]
    named = [r["role"] for r in out.get("control_roles", [])]
    problems += [f"plan control_roles: role {role!r} is given twice"
                 for role in sorted(set(named)) if named.count(role) > 1]
    if "expectation_rows" in plan:
        out["expectation_rows"] = _renamed(plan["expectation_rows"], "expectation_rows")
        problems += [f"plan expectation_rows: {role!r} x {kind!r} has no row in control_expectations"
                     for role, per in out["expectation_rows"].items() for kind in per
                     if kind not in out["control_expectations"].get(role, {})]
    if problems:
        raise ConfigError(problems)
    return out


def _load_profile(name: str | None) -> tuple[dict, dict | None]:
    """The shipped profile a plan names, and its identity for the report."""
    if name is None:
        return {}, None
    path = DEFAULTS_FILE.with_name(f"profile_{name}.yaml")
    if not path.is_file():
        known = ", ".join(p.stem.removeprefix("profile_") for p in sorted(path.parent.glob("profile_*.yaml")))
        raise ConfigError(f"plan profile: unknown profile {name!r}; known: {known}")
    raw = path.read_bytes()
    return yaml.safe_load(raw), {"name": name, "sha256": hashlib.sha256(raw).hexdigest()}


def _dialect_adapter(dialect: str) -> str:
    return dialect.rsplit("_v", 1)[0]


def _expectations(plan: dict, values: _Values, roles: list[dict], kinds: set[str]) -> list[dict]:
    rows = []
    declared = {r["role"] for r in roles}
    consequence = _CONSEQUENCE[plan["rules"]["plate_failure_consequence"]]
    for role, per_kind in plan["control_expectations"].items():
        for kind, outcome in per_kind.items():
            if kind not in kinds:
                continue
            if role not in declared:
                raise ConfigError(f"plan control_expectations: no rule for role {role!r} x {kind!r}; declare it "
                                  "in control_roles or layout.controls_per_target")
            unlisted = {"verdict_code": f"FAIL_{role}_expectation"}
            base = values.defaults["expectation_rows"].get(role, {}).get(kind, unlisted)
            meta = values.layered("expectation_rows", base, role, kind)
            row: dict[str, Any] = {"role": role, "target_role": kind, "outcome": outcome, "on_fail": consequence,
                                   **meta}
            if outcome == _SAMPLE_IPC_RULE:
                if (role, kind) != ("sample", "internal_control"):
                    raise ConfigError(f"plan control_expectations: {outcome} is the sample IPC rule, "
                                      f"not one of {role!r} x {kind!r}")
                row["outcome"] = "any"      # the sample IPC rule of rules.ipc applies instead
            elif outcome == "amplify_le_max":
                if kind != "internal_control":
                    raise ConfigError(f"plan control_expectations: {outcome} takes the internal-control cap, "
                                      f"not for {role!r} x {kind!r}")
                row["max_cq"] = plan["rules"]["ipc_cq_max"]
            elif outcome == "within_window" or (role == "positive" and outcome == "amplify"):
                window = values.pick("positive_window")
                if window is not None:
                    row.update(outcome="within_window", window=window)
                elif outcome == "within_window":
                    raise ConfigError(f"plan control_expectations: {role!r} x {kind!r} is within_window but "
                                      "neither the plan nor its profile gives positive_window")
            rows.append(row)
    return rows


def _required_checks(values: _Values, layouts: dict, internal: set[str], warnings: list[str]) -> list[str]:
    """The checks the plan or profile requires; otherwise every check the layouts hold control wells for, and
    `control:<role>` for every custom control role on the layouts.

    A check with wells for only some targets stays required, so `validate` reports the ones without.
    """
    stated = values.pick("required_checks")
    if stated is not None:
        return stated
    required, omitted = [], []
    for check, (role, _) in CHECK_NEEDS.items():
        covered, uncovered = coverage(check, layouts, internal)
        if covered:
            required.append(check)
        elif uncovered:
            omitted.append(check)
            needs = {"curve_fit": "two standard levels", "replicate_dispersion": "two standard wells at one level"}
            warnings.append(f"check {check} is not required: no layout has "
                            f"{needs.get(check, f'the {role} wells it reads')}")
    custom = {w["role"] for layout in layouts.values() for w in layout["wells"]} - BUILTIN_ROLES
    required += [check for check in (f"{CONTROL_CHECK_PREFIX}{role}" for role in sorted(custom))
                 if control_check_role(check)]
    values.record("omitted_checks", omitted, "derived")
    return values.record("required_checks", required, "derived")


def _unread_roles(values: _Values, layouts: dict, required: list[str], warnings: list[str]) -> None:
    """Report the control roles on the layouts that no required check reads."""
    used = {w["role"] for layout in layouts.values() for w in layout["wells"]} - {"sample"}
    read = {CHECK_NEEDS[c][0] for c in required if c in CHECK_NEEDS}
    read |= {control_check_role(c) for c in required}
    unread = sorted(used - read)
    warnings += [f"no required check reads the {role} wells" for role in unread]
    values.record("unread_control_roles", unread, "derived")


def _rules(plan: dict, values: _Values, ipc_scope: str, kinds: set[str], required: list[str],
           warnings: list[str]) -> dict:
    given = plan["rules"]
    has_ipc = "internal_control" in kinds
    consequence = _CONSEQUENCE[given["plate_failure_consequence"]]
    failing = {"on_fail": consequence, "withholds": ["this_target"] if consequence == "withhold" else []}
    stated = {**values.profile.get("checks", {}), **plan.get("checks", {})}
    # a stated consequence of a check the layouts cannot support is dropped with that check
    checks = {c: stated.get(c, failing) for c in required}
    checks.update({c: v for c, v in stated.items() if c not in CHECK_NEEDS})
    for check, entry in checks.items():
        source = next((name for name, doc in (("plan", plan), ("profile", values.profile))
                       if check in doc.get("checks", {})), "derived")
        values.record(f"checks.{check}", entry, source)
    warnings += [f"plan checks.{c} is unused: that check is not required"
                 for c in plan.get("checks", {}) if c not in checks]
    values.record("plate_failure_consequence", given["plate_failure_consequence"], "plan")
    missing: list[str] = []

    def need(key: str, section: str | None = None) -> Any:
        value = values.pick(key, section)
        if value is None:
            missing.append(f"plan: {section + '.' if section else ''}{key} is needed (state it, or name a profile)")
        return value

    qc: dict[str, Any] = {"required_checks": required}
    if "curve_fit" in required:
        fit = {"r2_min": need("r2_min", "rules"), "slope_range": need("slope_range", "rules"),
               "efficiency_pct_range": need("efficiency_range_pct", "rules")}
        levels, n_levels = need("curve_min_levels"), len(plan.get("standards", {}).get("copies", []))
        if levels is not None and levels > n_levels:
            if "curve_min_levels" in plan:
                raise ConfigError(f"plan curve_min_levels: {levels} levels are needed but standards list {n_levels}")
            warnings.append(f"curve_min_levels of the profile lowered from {levels} to the {n_levels} standard levels")
            levels = values.record("curve_min_levels", max(n_levels, 1), "derived")
        judge = values.pick("curve_judge_by")
        qc["curve_fit"] = {**fit, "min_levels": levels, "confidence_level": need("curve_confidence_level"),
                           **({} if judge is None else {"judge_by": judge})}
    tolerance = values.pick("vendor_crosscheck_tolerance")
    if tolerance is not None and plan.get("standards"):
        qc["vendor_crosscheck"] = tolerance
    if "standards_complete" in required:
        qc["standards_complete"] = need("standards_complete")
    if "replicate_dispersion" in required:
        qc["replicate_dispersion"] = {"max_std_replicate_range_cq": need("max_std_replicate_range_cq", "rules")}
    qc["control_amplification_cq_max"] = values.control_cap(given)
    # limits a plan states without the check are written too, so that loading the result refuses them
    if ("specificity" in checks or "specificity" in plan) and (evidence := values.pick("specificity")) is not None:
        qc["specificity"] = evidence
    replicate_policy = need("replicate_policy")
    ipc: dict[str, Any] = {"scope": ipc_scope}
    if has_ipc:
        if "ipc_cq_max" not in given:
            raise ConfigError("plan rules: an internal control needs ipc_cq_max")
        ipc.update(ipc_cq_max=given["ipc_cq_max"], provenance=values.default("ipc_provenance"))
    low = values.pick("low_level_cq_min_exclusive", "rules")
    calling_rules = ["positive_cut"]
    if low is not None:
        calling_rules.append("low_level_tier")
    if has_ipc and plan["control_expectations"].get("sample", {}).get("internal_control") == _SAMPLE_IPC_RULE:
        calling_rules.append("ipc_protects_negatives")
    calling_rules.append("replicate_policy")
    roles = values.control_roles()
    expectations = _expectations(plan, values, roles, kinds)
    if missing:
        raise ConfigError(missing)
    return {
        "schema": sid("rules"),
        "rules_version": f"{plan['plan_version']}+{values.default('rules_revision')}",
        "pinned_before_data": None,
        "control_roles": roles,
        "calling": {
            "positive_cq_max": given["positive_cq_max"],
            **({} if low is None else {"low_level_cq_min_exclusive": low}),
            "replicate_policy": replicate_policy,
            "rules": values.record("calling_rules", calling_rules, "derived"),
        },
        "ipc": ipc,
        "qc": qc,
        "gate": {"not_evaluable_as": values.default("not_evaluable_as"), "rerun_list": True},
        "checks": checks,
        "expectations": expectations,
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
    standards = plan.get("standards", {"copies": [], "replicates": 0})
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
    template, sources = {}, {}
    for name, doc in (("profile", values.profile), ("plan", plan["layout"])):
        for key, value in doc.get("block_template", {}).items():
            template[key] = {**template.get(key, {}), **value} if isinstance(value, dict) else value
            sources.update({(key, part): name for part in value} if isinstance(value, dict) else {(key, None): name})
    if sources:
        values.combined("block_template", template, sources)
    return {
        "schema": sid("layout"), "layout_id": layout_id, "rows": profile["plate_rows"], "cols": profile["plate_cols"],
        "wells": [],
        "generator": {"kind": plan["layout"]["kind"], "params": {
            "targets": targets, "block_width": width, "sample_slots": slots, "replicates": replicates,
            "standards": standards["copies"], "standard_replicates": standards["replicates"],
            **({"template": template} if template else {}),
            "controls": plan["layout"]["controls_per_target"],
        }},
    }


def _assignment(plan: dict) -> list[dict]:
    primary = plan.get("design", {}).get("primary", {})
    on: dict[str, list[str]] = {}
    for plate in plan["plates"]:
        for sample in plate.get("slots", []):
            if plate["plate_id"] not in on.setdefault(sample, []):      # two slots of one plate are one plate
                on[sample].append(plate["plate_id"])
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


class _NoAliasDumper(yaml.SafeDumper):
    def ignore_aliases(self, data: Any) -> bool:
        return True


def _write_yaml(path: Path, doc: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.dump(doc, Dumper=_NoAliasDumper, sort_keys=False, allow_unicode=True, width=120)
    path.write_text(text, encoding="utf-8")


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
    plan = _normalise_roles(plan, defaults)
    profile_doc, profile_id = _load_profile(plan.get("profile"))
    values = _Values(defaults, plan, profile_doc)
    standards = plan.get("standards")
    if standards and standards.get("levels", len(standards["copies"])) != len(standards["copies"]):
        raise ConfigError(f"plan standards: levels is {standards['levels']} but copies lists "
                          f"{len(standards['copies'])}")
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
    series = None
    if standards:
        series = {"levels": standards["copies"], "replicates": standards["replicates"]}
        if "dilution_factor" in standards:
            series["dilution_factor"] = standards["dilution_factor"]
        tolerance = values.pick("quantity_rel_tolerance", "standards")      # plan or profile; never an engine default
        if tolerance is not None:
            series["quantity_rel_tolerance"] = tolerance
    targets = []
    for assay in plan["assays"]:
        target = {"target_id": assay["id"], "reporter": assay["reporter"], "chemistry": assay["chemistry"],
                  "target_role": assay["role"]}
        target.update({k: assay[k] for k in ("multiplexed_with", "shared_oligo_group") if assay.get(k)})
        if assay["role"] != "internal_control" and series:
            target["standards"] = series
        targets.append(target)

    if "export_dialect" not in profile:
        raise ConfigError("plan instrument_profile: export_dialect is needed")
    shapes, warnings = _plate_shapes(plan)
    ids = {shape: f"blocks_{shape[0]}x{shape[1]}" for shape in shapes}
    layouts, expanded = {}, {}
    for shape, layout_id in ids.items():
        try:
            layout = expand_layout(_layout(plan, values, layout_id, *shape), {a["id"] for a in internal})
        except ConfigError as exc:
            using = ", ".join(p["plate_id"] for p, own in zip(plan["plates"], shapes, strict=True) if own == shape)
            raise ConfigError([f"plan plate(s) {using}: {v}" for v in exc.violations]) from exc
        expanded[layout_id] = layout
        # explicit wells are the authority from here on; a user edits them, not generator parameters
        layouts[f"layouts/{layout_id}.yaml"] = {k: v for k, v in layout.items() if k != "generator"}

    design = plan.get("design", {})
    claim = values.pick("claim")
    analysis = values.pick("analysis")
    if analysis is None:
        raise ConfigError("plan: analysis is needed (state analysis.pipelines); "
                          "the engine has no default analysis")
    experiment = {
        "schema": sid("experiment"),
        "experiment_id": values.default("experiment_id"),
        **({} if claim is None else {"claim": claim}),
        "instrument_profile": instrument_ref,
        "assays": ["assays/assay.yaml"],
        "layouts": list(layouts),
        "plates": "plates.csv",
        "samples": "samples.csv",
        "rules": "rules.yaml",
        "design": {"assignment": "assignment.csv", "group_by": [], "join_key": "sample_id",
                   "seed": design.get("seed")},
        "analysis": analysis,
    }
    required = _required_checks(values, expanded, {a["id"] for a in internal}, warnings)
    _unread_roles(values, expanded, required, warnings)
    rules = _rules(plan, values, ipc_scope, kinds, required, warnings)
    assignment = _assignment(plan)
    adapter = _dialect_adapter(values.record("export_dialect", profile["export_dialect"], "plan"))
    plates = [{"plate_id": p["plate_id"], "plate_class": p["class"], "layout": ids[shape],
               "source_file": p["file"], "adapter": adapter, "experiment_name": p.get("experiment_name", "")}
              for p, shape in zip(plan["plates"], shapes, strict=True)]
    plate_columns = PLATE_COLUMNS + [c for c in OPTIONAL_PLATE_COLUMNS if any(p[c] for p in plates)]
    samples = [{"sample_id": s, "sample_kind": "specimen"} for s in sorted({row["sample"] for row in assignment})]
    report = {
        "plan_sha256": hashlib.sha256(raw).hexdigest(),
        "plan_version": plan["plan_version"],
        "values": list(values.seen.values()),
        "files": ["experiment.yaml", instrument_ref, "assays/assay.yaml", *layouts, "rules.yaml", "plates.csv",
                  "samples.csv", "assignment.csv"],
        **({"profile": profile_id} if profile_id else {}),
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
        _write_csv(staged / "plates.csv", plate_columns, [{k: p[k] for k in plate_columns} for p in plates])
        _write_csv(staged / "samples.csv", ["sample_id", "sample_kind"], samples)
        _write_csv(staged / "assignment.csv", ASSIGNMENT_COLUMNS, assignment)
        (staged / "plan_compile_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        load(staged / "experiment.yaml")
        shutil.copytree(staged, out, dirs_exist_ok=True)
    return report, warnings
