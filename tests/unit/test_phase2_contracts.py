"""The Phase 2 contract (PR-A): vocabulary and configuration rules, with no QC, gate or calling behaviour.

Each rule probe of the software test (P01-P05, P08, P09) is schema-valid in isolation, is rejected by `validate`
(exit 5) naming its feature, and validates once the feature is declared executable: the exit comes from the
feature guard and nothing else.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
from pathlib import Path

import pandas as pd
import pytest
import yaml

from cqgate.cli.main import run
from cqgate.layout.registry import block_template as registry_block_template
from cqgate.model import features, registry
from cqgate.model.checks import schema_errors
from cqgate.model.schema_defs import build_schema
from cqgate.model.states import CALL_STATES, REPLICATE_CALLS, SPECIMEN_RESULTS

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "generic-detection"


@pytest.fixture
def config(tmp_path) -> Path:
    return shutil.copytree(EXAMPLE, tmp_path / "config", ignore=shutil.ignore_patterns("config.local.yaml"))


def edit(path: Path, change) -> None:
    doc = yaml.safe_load(path.read_text())
    change(doc)
    path.write_text(yaml.safe_dump(doc, sort_keys=False))


def rules(change):
    return lambda root: edit(root / "rules.yaml", change)


def target_a(change):
    return lambda root: edit(root / "assays" / "assay.yaml", lambda d: change(d["targets"][0]))


def row(doc: dict, role: str, kind: str = "analyte") -> dict:
    return next(r for r in doc["expectations"] if r["role"] == role and r.get("target_role") == kind)


def add_batch_column(root: Path) -> None:
    frame = pd.read_csv(root / "samples.csv", dtype=str)
    frame["batch"] = "B1"
    frame.to_csv(root / "samples.csv", index=False)


def with_batch(change):
    def apply(root: Path) -> None:
        add_batch_column(root)
        edit(root / "rules.yaml", change)
    return apply


def p01(doc: dict) -> None:
    doc["calling"]["replicate_policy"] = {"max_sample_replicate_range_cq": 1.5, "table": [
        {"n_amplified": 2, "cq_max": 40, "call": "positive"},
        {"n_amplified": 1, "cq_max": 38, "call": "positive"},
        {"n_amplified": 1, "call": "indeterminate"},
        {"call": "negative"}]}


def p03(doc: dict) -> None:
    config_row = row(doc, "negative_matrix", "internal_control")
    config_row.pop("max_cq")
    config_row.update(outcome="shift_le", shift={"reference_role": "positive", "max_shift_cq": 1.5})


def p04(doc: dict) -> None:
    row(doc, "positive")["window"] = {"center": "run_mean_sd", "k_sd": 2.0}


def trend(doc: dict) -> None:
    doc["qc"]["required_checks"].append("positive_control_trend")
    doc["qc"]["positive_control_trend"] = {"k_sd": 3.0}
    doc["checks"]["positive_control_trend"] = {"on_fail": "review", "withholds": []}


def specificity(doc: dict) -> None:
    doc["qc"]["required_checks"].append("specificity")
    doc["qc"]["specificity"] = {"required_evidence": {"host_negative_wells": 1, "own_positive_wells": 1}}
    doc["checks"]["specificity"] = {"on_fail": "review", "withholds": []}


def add_plate(root: Path) -> None:
    frame = pd.read_csv(root / "plates.csv", dtype=str)
    extra = frame.iloc[[0]].assign(plate_id="G03", source_file="G03.xlsx")
    pd.concat([frame, extra]).to_csv(root / "plates.csv", index=False)


def with_third_plate(change):
    def apply(root: Path) -> None:
        add_plate(root)
        edit(root / "rules.yaml", change)
    return apply


def add_no_rt(root: Path, targets=("A", "B"), on_fail="withhold") -> None:
    def layout(doc):
        for n, target in enumerate(targets, start=1):
            doc["wells"].append({**doc["wells"][0], "well": f"A{8 + n}", "role": "no_rt", "sample_id": "NoRT",
                                 "target_id": target, "quantity": None})

    def change(doc):
        doc["control_roles"].append({"role": "no_rt"})
        doc["expectations"].append({"role": "no_rt", "target_role": "analyte", "outcome": "undetermined",
                                    "on_fail": on_fail, "verdict_code": "FAIL_no_rt"})
        doc["qc"]["required_checks"].append("control:no_rt")
        doc["checks"]["control:no_rt"] = {"on_fail": "withhold", "withholds": ["this_target"]}

    edit(root / "layouts" / "blocks_12x1.yaml", layout)
    edit(root / "rules.yaml", change)


# (probe, feature, how the configuration uses it)
PROBES = [
    ("P01", "replicate_policy_table", rules(p01)),
    ("P02", "withholds_group_by", with_batch(lambda d: d["checks"]["extraction_blank_clean"].update(
        withholds=[{"group_by": "batch"}]))),
    ("P03", "outcome_shift_le", rules(p03)),
    ("P04", "window_run_mean_sd", rules(p04)),
    ("P04b", "check_positive_control_trend", with_third_plate(trend)),
    ("P04c", "check_control_role", add_no_rt),
    ("P04d", "check_specificity", rules(specificity)),
    ("P05", "per_target_curve_fit", target_a(lambda t: t.update(
        thresholds={"provenance": "per-target design", "curve_fit": {"r2_min": 0.95}}))),
    ("P05b", "per_target_replicate_dispersion", target_a(lambda t: t.update(
        thresholds={"provenance": "per-target design", "replicate_dispersion": {"max_std_replicate_range_cq": 0.5}}))),
    ("P08", "standards_quantity_unit", target_a(lambda t: t["standards"].update(quantity_unit="IU/mL"))),
    ("P08b", "standards_unit_conversion", target_a(lambda t: t["standards"].update(
        quantity_unit="IU/mL", unit_conversion={"to_unit": "copies_per_reaction", "factor": 5.0}))),
    ("P10", "curve_fit_interval", rules(lambda d: d["qc"]["curve_fit"].update(
        confidence_level=0.95, judge_by="confidence_interval"))),
    ("P11", "vendor_crosscheck_tolerance", rules(lambda d: d["qc"].update(vendor_crosscheck={"slope": 0.005}))),
    ("P09", "standards_background", target_a(lambda t: t["standards"].update(background={"level": 1.0}))),
]
IDS = [p[0] for p in PROBES]
COMPANIONS = {"P08b": ("standards_quantity_unit",)}


def schema_problems(root: Path) -> list[str]:
    problems = []
    for name, ref in (("rules", "rules.yaml"), ("assay", "assays/assay.yaml"), ("experiment", "experiment.yaml")):
        problems += schema_errors(name, yaml.safe_load((root / ref).read_text()), ref)
    return problems


def test_there_is_a_probe_for_every_feature():
    assert {feature for _, feature, _ in PROBES} == set(features.FEATURES)


@pytest.mark.parametrize("probe, feature, mutate", PROBES, ids=IDS)
def test_probe_is_schema_valid_and_rejected_until_its_feature_is_executable(config, capsys, probe, feature, mutate):
    assert run(["--quiet", "validate", str(config / "experiment.yaml")]) == 0      # the unchanged example is fine
    mutate(config)
    assert schema_problems(config) == []
    if features.FEATURES[feature].executable:
        assert run(["--quiet", "validate", str(config / "experiment.yaml")]) == 0
        return
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    err = capsys.readouterr().err
    assert feature in err or features.FEATURES[feature].summary in err


@pytest.mark.parametrize("probe, feature, mutate", [p for p in PROBES if p[1] != "standards_background"], ids=[
    p[0] for p in PROBES if p[1] != "standards_background"])
def test_the_feature_guard_is_the_only_reason_a_probe_is_refused(config, monkeypatch, probe, feature, mutate):
    mutate(config)
    if probe == "P08b":
        pipelines({"name": "detection_calls", "params": {}}, {"name": "absolute_quantification", "params": {}})(config)
    needed = [feature, *COMPANIONS.get(probe, ())]       # a unit conversion states its unit, so both are used
    flipped = dict(features.FEATURES, **{f: dataclasses.replace(features.FEATURES[f], executable=True)
                                         for f in needed})
    monkeypatch.setattr(features, "FEATURES", flipped)
    assert run(["validate", str(config / "experiment.yaml")]) == 0


def test_background_is_refused_until_phase_4_with_that_message(config, capsys):
    target_a(lambda t: t["standards"].update(background=0.5))(config)
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    err = capsys.readouterr().err
    assert "target A standards.background" in err and "not supported until Phase 4" in err


def test_every_violation_is_reported_not_only_the_first(config, capsys):
    rules(p01)(config)
    target_a(lambda t: t["standards"].update(quantity_unit="IU/mL"))(config)
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    err = capsys.readouterr().err
    assert "replicate_policy_table" in err and "standards_quantity_unit" in err


# ------------------------------------------------------------------------------------------------ call states

def test_indeterminate_is_a_call_state_in_every_place_that_enumerates_them():
    assert CALL_STATES == ("positive", "negative", "indeterminate", "invalid", "withheld")
    assert set(REPLICATE_CALLS) == {"positive", "negative", "indeterminate"}      # invalid and withheld are not replicate outcomes
    call = {"plate_id": "R01", "sample_id": "S", "target_id": "T", "call": "indeterminate", "reasons": [],
            "n_wells": 2}
    assert schema_errors("call", call) == []
    assert build_schema("call")["properties"]["call"]["enum"] == list(CALL_STATES)
    result = {"sample_id": "S", "result": "indeterminate", "target_calls": {"A": "indeterminate", "B": "withheld"},
              "reasons": []}
    assert schema_errors("specimen_result", result) == []
    assert build_schema("specimen_result")["properties"]["result"]["enum"] == list(SPECIMEN_RESULTS)
    assert schema_errors("specimen_result", {**result, "target_calls": {"A": "maybe"}})
    assert schema_errors("specimen_result", {**result, "result": "trace"})


def test_a_closed_pair_still_never_emits_a_call():
    call = {"plate_id": "R01", "sample_id": "S", "target_id": "T", "call": "indeterminate", "reasons": [],
            "n_wells": 2}
    assert schema_errors("call", {**call, "gate": "closed"})


def test_verdict_scope_carries_an_optional_group():
    verdict = {"verdict_id": "v1", "scope": {"level": "plate_target", "plate_id": "R01", "target_id": "T"},
               "check_id": "extraction_blank_clean", "status": "fail", "on_fail": "withhold", "rules_hash": "h"}
    assert schema_errors("verdict", verdict) == []
    grouped = {**verdict, "scope": {**verdict["scope"], "group": {"attribute": "batch", "value": "B1"}}}
    assert schema_errors("verdict", grouped) == []
    assert schema_errors("verdict", {**verdict, "scope": {**verdict["scope"], "group": {"attribute": "batch"}}})
    assert schema_errors("verdict", {**verdict, "scope": {"level": "cohort"}})


# --------------------------------------------------------------------------------------- rules schema shape

def _rules_doc() -> dict:
    return yaml.safe_load((EXAMPLE / "rules.yaml").read_text())


def _problems(change) -> list[str]:
    doc = _rules_doc()
    change(doc)
    return schema_errors("rules", doc)


def test_a_replicate_policy_is_the_simple_policy_or_a_table_never_both():
    assert _problems(lambda d: None) == []
    assert _problems(p01) == []

    def both(d):
        p01(d)
        d["calling"]["replicate_policy"]["positive_if"] = "any"

    def neither(d):
        d["calling"]["replicate_policy"] = {"max_sample_replicate_range_cq": 1.5}

    assert _problems(both) and _problems(neither)


@pytest.mark.parametrize("clause", [
    {"call": "withheld"},                                   # the gate decides withholding, not the replicates
    {"call": "invalid"},
    {"cq_max": 40, "call": "positive"},                     # a bound needs the count it qualifies
    {"n_amplified": 0, "call": "positive"},
    {"n_amplified": 1, "call": "positive", "cq_ma": 40},
])
def test_replicate_table_clauses_are_closed(clause):
    assert _problems(lambda d: d["calling"].update(replicate_policy={"table": [clause]}))


def test_window_states_a_half_width_or_a_number_of_standard_deviations():
    def window(**kw):
        return lambda d: row(d, "positive").update(window=kw)

    assert _problems(window(center="run_mean_sd", k_sd=2)) == []
    assert _problems(window(center="plate_median", half_width_cq=2)) == []
    assert _problems(window(center="run_mean_sd"))
    assert _problems(window(center="run_mean_sd", k_sd=2, half_width_cq=2))
    assert _problems(window(center="run_mean_sd", k_sd=0))
    assert _problems(window(center="plate_median", half_width_cq=2, k_sd=2))
    assert _problems(window(center="plate_median"))


def test_shift_le_needs_its_parameters_and_they_belong_to_it_alone():
    ok = {"reference_role": "positive", "max_shift_cq": 1.5}
    assert _problems(p03) == []
    assert _problems(lambda d: row(d, "ntc").update(outcome="shift_le"))
    assert _problems(lambda d: row(d, "ntc").update(shift=ok))                       # outcome undetermined: ignored
    assert _problems(lambda d: row(d, "ntc").update(outcome="shift_le", shift={"reference_role": "positive"}))
    assert _problems(lambda d: row(d, "ntc").update(outcome="shift_le", shift={**ok, "max_shift_cq": -1}))


def test_withholds_is_a_named_scope_or_a_group_by():
    assert _problems(lambda d: d["checks"]["ntc_clean"].update(withholds=["plate", {"group_by": "batch"}])) == []
    assert _problems(lambda d: d["checks"]["ntc_clean"].update(withholds=["cohort"]))
    assert _problems(lambda d: d["checks"]["ntc_clean"].update(withholds=[{"group_by": ""}]))
    assert _problems(lambda d: d["checks"]["ntc_clean"].update(withholds=[{"group_by": "batch", "extra": 1}]))
    assert _problems(lambda d: row(d, "ntc").update(withholds=[{"group_by": "batch"}])) == []


def test_assay_standards_are_closed_and_units_come_in_pairs():
    base = yaml.safe_load((EXAMPLE / "assays" / "assay.yaml").read_text())

    def problems(change) -> list[str]:
        doc = json.loads(json.dumps(base))
        change(doc["targets"][0]["standards"])
        return schema_errors("assay", doc)

    assert problems(lambda s: None) == []
    assert problems(lambda s: s.update(quantity_unit="IU/mL")) == []
    assert problems(lambda s: s.update(quantity_unit="IU/mL", unit_conversion={"to_unit": "x", "factor": 2})) == []
    assert problems(lambda s: s.update(unit_conversion={"to_unit": "x", "factor": 2}))          # needs quantity_unit
    assert problems(lambda s: s.update(quantity_unit="u", unit_conversion={"to_unit": "x", "factor": 0}))
    assert problems(lambda s: s.update(units="IU/mL"))                          # no key is accepted and ignored
    assert problems(lambda s: s.update(background="high"))


# ------------------------------------------------------------------------------------------- cross-field rules

def test_a_replicate_table_ends_in_an_explicit_fallthrough(config, capsys):
    def table(*clauses):
        return rules(lambda d: d["calling"].update(replicate_policy={"table": list(clauses)}))

    def messages(*clauses) -> str:
        table(*clauses)(config)
        assert run(["validate", str(config / "experiment.yaml")]) == 5
        return capsys.readouterr().err

    assert "last clause must state no condition" in messages({"n_amplified": 1, "call": "positive"})
    assert "is never reached" in messages({"call": "negative"}, {"n_amplified": 1, "call": "positive"})
    assert "exceeds the positive cut-off 40" in messages({"n_amplified": 1, "cq_max": 41, "call": "positive"},
                                                         {"call": "negative"})
    assert "must be below cq_max" in messages({"n_amplified": 1, "cq_min_exclusive": 39, "cq_max": 38,
                                               "call": "positive"}, {"call": "negative"})


def test_group_by_must_name_a_sample_attribute(config, capsys):
    rules(lambda d: d["checks"]["ntc_clean"].update(withholds=[{"group_by": "batch"}]))(config)
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    assert "withholds group_by 'batch' is not a sample attribute" in capsys.readouterr().err
    add_batch_column(config)
    assert run(["validate", str(config / "experiment.yaml")]) == 0


def test_shift_reference_role_is_a_declared_other_role_with_wells(config, capsys):
    def shift(role):
        return rules(lambda d: row(d, "positive").update(
            outcome="shift_le", shift={"reference_role": role, "max_shift_cq": 1.0}, window=None)
            or row(d, "positive").pop("window"))

    for role, message in (("nope", "not declared in rules.control_roles"), ("positive", "must differ"),
                          ("sample", "is not a control role")):
        shift(role)(config)
        assert run(["validate", str(config / "experiment.yaml")]) == 5
        assert message in capsys.readouterr().err
        shutil.copy(EXAMPLE / "rules.yaml", config / "rules.yaml")


@pytest.mark.parametrize("role, target_role", [("sample", "internal_control"), ("standard", "analyte"),
                                               ("no_rt", "analyte")])
def test_a_shift_le_row_no_required_check_judges_is_refused(config, capsys, role, target_role):
    def change(doc):
        doc["control_roles"].append({"role": "no_rt"})
        doc["expectations"] = [r for r in doc["expectations"]
                               if (r["role"], r.get("target_role")) != (role, target_role)]
        doc["expectations"].append({"role": role, "target_role": target_role, "outcome": "shift_le",
                                    "shift": {"reference_role": "positive", "max_shift_cq": 1.5},
                                    "verdict_code": "FAIL_shift"})

    rules(change)(config)
    assert "no required check judges this shift_le row" in refusals(config, capsys)


def test_a_shift_le_row_a_required_check_judges_is_accepted(config):
    def change(doc):
        doc["expectations"] = [r for r in doc["expectations"]
                               if (r["role"], r.get("target_role")) != ("positive", "internal_control")]
        doc["expectations"].append({"role": "positive", "target_role": "internal_control", "outcome": "shift_le",
                                    "shift": {"reference_role": "negative_matrix", "max_shift_cq": 1.5},
                                    "verdict_code": "FAIL_shift"})

    rules(change)(config)
    assert run(["validate", str(config / "experiment.yaml")]) == 0


def test_per_target_limits_stay_consistent_and_used(config, capsys):
    def limits(**over):
        return target_a(lambda t: t.update(thresholds={"provenance": "design", **over}))

    cases = [({"curve_fit": {"r2_min": 1.5}}, "r2_min 1.5 must be above 0"),
             ({"curve_fit": {"min_levels": 7}}, "min_levels 7 exceeds the 6 standard levels")]
    for over, message in cases:
        limits(**over)(config)
        assert run(["validate", str(config / "experiment.yaml")]) == 5
        assert message in capsys.readouterr().err
    rules(lambda d: d["qc"]["required_checks"].remove("replicate_dispersion"))(config)
    limits(replicate_dispersion={"max_std_replicate_range_cq": 0.5})(config)
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    assert "unused, because replicate_dispersion is not a required check" in capsys.readouterr().err


def test_positive_control_trend_needs_its_parameter_and_is_not_unused(config, capsys):
    rules(lambda d: d["qc"]["required_checks"].append("positive_control_trend"))(config)
    rules(lambda d: d["checks"].update(positive_control_trend={"on_fail": "review", "withholds": []}))(config)
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    assert "needs qc.positive_control_trend.k_sd" in capsys.readouterr().err


def test_a_control_check_names_a_declared_role(config, capsys):
    rules(lambda d: d["checks"].update({"control:ghost": {"on_fail": "review", "withholds": []}}))(config)
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    assert "check control:ghost names role 'ghost'" in capsys.readouterr().err


def refusals(config, capsys) -> str:
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    return capsys.readouterr().err


def table_of(*clauses):
    return rules(lambda d: d["calling"].update(replicate_policy={"table": list(clauses)}))


FALL = {"call": "negative"}


@pytest.mark.parametrize("clauses, message", [
    (({"call": "positive"},), "clause 1 calls positive without n_amplified"),
    (({"n_amplified": 1, "call": "positive"}, {"n_amplified": 2, "cq_max": 38, "call": "indeterminate"}, FALL),
     "clause 2 is never reached"),
    (({"n_amplified": 1, "cq_min_exclusive": 40, "call": "positive"}, FALL), "must be below cq_max 40"),
])
def test_a_replicate_table_respects_the_cut_off_and_every_clause_can_decide(config, capsys, clauses, message):
    table_of(*clauses)(config)
    assert message in refusals(config, capsys)


def test_a_cut_off_at_the_last_cycle_leaves_nothing_for_a_later_clause(config, capsys):
    edit(next((config / "instruments").glob("*.yaml")), lambda d: d.update(n_cycles=40))
    table_of({"n_amplified": 1, "call": "positive"}, {"n_amplified": 1, "call": "indeterminate"}, FALL)(config)
    assert "clause 2 is never reached" in refusals(config, capsys)


def test_a_table_is_held_to_each_targets_own_cut_off(config, capsys):
    table_of({"n_amplified": 1, "cq_max": 38, "call": "positive"}, FALL)(config)
    target_a(lambda t: t.update(thresholds={"provenance": "design", "positive_cq_max": 35,
                                            "low_level_cq_min_exclusive": 33}))(config)
    assert "cq_max 38 exceeds the positive cut-off 35 of target A" in refusals(config, capsys)


def test_positive_control_trend_needs_three_plates(config, capsys):
    rules(trend)(config)
    assert "needs at least 3 with positive-control wells; target A has 2" in refusals(config, capsys)


def test_shift_reference_wells_are_needed_on_the_same_layout_and_target(config, capsys):
    rules(p03)(config)
    edit(config / "layouts" / "blocks_12x1.yaml", lambda d: d.update(
        wells=[w for w in d["wells"] if (w["role"], w["target_id"]) != ("positive", "IPC")]))
    assert "reference_role 'positive' has no wells for target IPC on layout" in refusals(config, capsys)


def test_run_mean_sd_needs_three_wells_across_the_run(config, capsys):
    rules(p04)(config)
    edit(config / "layouts" / "blocks_12x1.yaml", lambda d: d.update(wells=[
        w for w in d["wells"] if w["role"] != "positive" or w["target_id"] != "A"
    ] + [next(w for w in d["wells"] if w["role"] == "positive" and w["target_id"] == "A")]))
    assert "needs at least 3 wells across the run, target A has 2" in refusals(config, capsys)


@pytest.mark.parametrize("target, limits, message", [
    (2, {"curve_fit": {"r2_min": 0.9}}, "curve_fit does not read internal-control targets"),
    (2, {"replicate_dispersion": {"max_std_replicate_range_cq": 1}}, "does not read internal-control targets"),
    (0, {"curve_fit": {"min_levels": 0}}, "less than the minimum of 1"),
    (0, {"replicate_dispersion": {"max_std_replicate_range_cq": -1}}, "less than the minimum of 0"),
])
def test_per_target_limits_are_readable_and_in_range(config, capsys, target, limits, message):
    edit(config / "assays" / "assay.yaml",
         lambda d: d["targets"][target].update(thresholds={"provenance": "design", **limits}))
    assert message in refusals(config, capsys)


def test_curve_coverage_uses_each_targets_own_min_levels(config, capsys):
    def three_levels(doc):
        levels = sorted({w["quantity"] for w in doc["wells"] if w["role"] == "standard" and "quantity" in w})[:3]
        doc["wells"] = [w for w in doc["wells"] if "quantity" not in w or w["quantity"] in levels]

    edit(config / "layouts" / "blocks_12x1.yaml", three_levels)
    for target in (0, 1):
        edit(config / "assays" / "assay.yaml", lambda d, target=target: d["targets"][target].update(
            thresholds={"provenance": "design", "curve_fit": {"min_levels": 3}}))
    assert run(["--quiet", "validate", str(config / "experiment.yaml")]) == 0      # three levels are enough for both
    target_a(lambda t: t["thresholds"]["curve_fit"].update(min_levels=4))(config)
    assert "no 4-level standard wells for target A" in refusals(config, capsys)


def test_a_control_check_follows_the_built_in_control_rules(config, capsys):
    add_no_rt(config, targets=("A",), on_fail="review")
    err = refusals(config, capsys)
    assert "checks.control:no_rt.on_fail is withhold but expectation row no_rt x analyte says review" in err
    assert "control:no_rt has no no_rt wells for target B on layout" in err
    assert "wells for target IPC" not in err


def test_a_control_check_is_for_custom_roles_only(config, capsys):
    rules(lambda d: d["checks"].update({"control:sample": {"on_fail": "review", "withholds": []}}))(config)
    assert "names the built-in role 'sample'" in refusals(config, capsys)


def test_a_required_control_check_reads_its_role_in_a_compiled_plan(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(features, "FEATURES", dict(features.FEATURES, check_control_role=dataclasses.replace(
        features.FEATURES["check_control_role"], executable=True)))
    plan = json.loads((EXAMPLE / "neutral_plan.json").read_text())
    cells = registry_block_template()["controls"]["negative_matrix"]
    plan["layout"]["controls_per_target"].update(negative_matrix=1, no_rt=1)
    plan["layout"]["block_template"] = {"controls": {"no_rt": [list(cells[1])]}}
    plan["control_expectations"]["no_rt"] = {"analyte": "undetermined", "internal_control": "undetermined"}
    checks = yaml.safe_load((EXAMPLE / "rules.yaml").read_text())["qc"]["required_checks"]
    plan["required_checks"] = [*checks, "control:no_rt"]
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    assert run(["plan", "compile", str(path), "--out", str(tmp_path / "out")]) == 0
    assert "no required check reads the no_rt wells" not in capsys.readouterr().err


@pytest.mark.parametrize("entries, message", [
    (["absolute_quantification"], "needs detection_calls listed before it"),
    (["absolute_quantification", "detection_calls"], "needs detection_calls listed before it"),
])
def test_quantification_follows_detection(config, capsys, entries, message):
    pipelines(*({"name": n, "params": {}} for n in entries))(config)
    assert message in refusals(config, capsys)


def test_a_unit_conversion_needs_the_pipeline_that_reads_it(config, capsys):
    target_a(lambda t: t["standards"].update(
        quantity_unit="IU/mL", unit_conversion={"to_unit": "copies", "factor": 5}))(config)
    assert "needs absolute_quantification in analysis.pipelines" in refusals(config, capsys)


# --------------------------------------------------------------------------------------------- pipelines

def pipelines(*entries):
    return lambda root: edit(root / "experiment.yaml", lambda d: d["analysis"].update(pipelines=list(entries)))


def test_the_experiment_names_its_pipelines_and_the_engine_has_no_default(config, capsys):
    edit(config / "experiment.yaml", lambda d: d.pop("analysis"))
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    assert "analysis" in capsys.readouterr().err
    edit(config / "experiment.yaml", lambda d: d.update(analysis={"pipelines": []}))        # an empty list is no analysis
    assert run(["validate", str(config / "experiment.yaml")]) == 5


@pytest.mark.parametrize("entries, message", [
    ([{"name": "made_up", "params": {}}], "unknown pipeline 'made_up'"),
    ([{"name": "relative_quantification", "params": {}}], "pipeline relative_quantification cannot run yet"),
    ([{"name": "detection_calls", "params": {}}, {"name": "detection_calls", "params": {}}], "listed twice"),
    ([{"name": "detection_calls", "params": {"depth": 3}}], "params"),            # no parameter is read yet
    ([{"name": "detection_calls"}], "'params' is a required property"),
])
def test_pipeline_entries_are_checked_against_the_registry(config, capsys, entries, message):
    pipelines(*entries)(config)
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    assert message in capsys.readouterr().err


def test_registered_pipelines_validate_together(config):
    pipelines({"name": "detection_calls", "params": {}}, {"name": "absolute_quantification", "params": {}})(config)
    assert run(["--quiet", "validate", str(config / "experiment.yaml")]) == 0


def test_a_plan_without_analysis_does_not_compile(tmp_path, capsys):
    plan = json.loads((EXAMPLE / "neutral_plan.json").read_text())
    plan.pop("analysis")
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    assert run(["plan", "compile", str(path), "--out", str(tmp_path / "out")]) == 5
    assert "analysis is needed" in capsys.readouterr().err and not (tmp_path / "out").exists()


# ------------------------------------------------------------------------------------------------ registries

@pytest.fixture
def clean_registries(monkeypatch):
    monkeypatch.setattr(registry, "_CHECKS", dict(registry._CHECKS))
    monkeypatch.setattr(registry, "_PIPELINES", dict(registry._PIPELINES))


def test_register_check_binds_behaviour_to_a_declared_id_and_scope(clean_registries):
    def fn(*args):
        return None

    registry._CHECKS["curve_fit"] = registry.CheckSpec("curve_fit", "plate_target")   # as before qc registered it
    assert registry.check_spec("curve_fit").fn is None
    assert registry.register_check("curve_fit", "plate_target", fn) is fn
    assert registry.check_spec("curve_fit").fn is fn and registry.check_spec("curve_fit").scope == "plate_target"
    with pytest.raises(ValueError, match="already has"):
        registry.register_check("curve_fit", "plate_target", fn)
    with pytest.raises(ValueError, match="declared at scope"):
        registry.register_check("specificity", "run", fn)
    with pytest.raises(ValueError, match="unknown scope"):
        registry.register_check("specificity", "cohort", fn)
    with pytest.raises(ValueError, match="lower-case"):
        registry.register_check("Bad Id", "run", fn)
    registry._CHECKS["control:*"] = registry.CheckSpec("control:*", "plate_target")   # as before qc registered it
    registry.register_check("control:*", "plate_target", fn)             # the one function of every control role
    assert registry.check_spec("control:no_rt").fn is fn
    registry.register_check("site_specific", "plate", fn)
    assert "site_specific" in registry.check_ids() and registry.is_known_check("site_specific")


def test_register_pipeline_binds_behaviour_and_the_params_it_reads(clean_registries):
    assert registry.pipeline_names() == ("detection_calls", "absolute_quantification", "relative_quantification")
    assert not registry.pipeline_spec("relative_quantification").available
    schema = {"type": "object", "additionalProperties": False, "properties": {"floor": {"type": "number"}}}
    spec = registry.register_pipeline("detection_calls", lambda *a: None, params_schema=schema)
    assert spec.fn is not None and registry.pipeline_spec("detection_calls").params_schema == schema
    with pytest.raises(ValueError, match="already has"):
        registry.register_pipeline("detection_calls", lambda *a: None)
    with pytest.raises(KeyError, match="unknown pipeline"):
        registry.pipeline_spec("nope")


def test_a_pipeline_that_declares_params_accepts_them(config, clean_registries):
    registry.register_pipeline("detection_calls", params_schema={
        "type": "object", "additionalProperties": False, "properties": {"floor": {"type": "number"}}})
    pipelines({"name": "detection_calls", "params": {"floor": 1}})(config)
    assert run(["--quiet", "validate", str(config / "experiment.yaml")]) == 0
    pipelines({"name": "detection_calls", "params": {"floor": "x"}})(config)
    assert run(["--quiet", "validate", str(config / "experiment.yaml")]) == 5
