"""The engine holds no study's values: what a plan does not state is absent, or an error that names the key."""

from __future__ import annotations

import json

import pandas as pd
import pytest
import yaml

from cqgate.cli.fixture import find_fixture_dir
from cqgate.cli.main import run
from cqgate.io.adapters import quantstudio_xlsx
from cqgate.io.adapters.base import unpadded
from cqgate.model.coverage import CHECK_NEEDS
from cqgate.model.errors import PlateMapError
from cqgate.model.tables import WellDesign
from cqgate.qc.plate_map_gate import ReconcilePolicy, reconcile
from cqgate.qc.well_state import assign_states

PROFILE_KEYS = ("profile", "expectation_rows")


def _plan(change=None, *, bare: bool = False) -> dict:
    """syn-generic's plan; `bare` states the starter's values inline and names no profile."""
    plan = json.loads((find_fixture_dir() / "variants" / "syn-generic" / "neutral_plan.json").read_text())
    if bare:
        for key in PROFILE_KEYS:
            plan.pop(key)
        plan.update(replicate_policy={"positive_if": "any"}, curve_min_levels=5, curve_confidence_level=0.9,
                    standards_complete={"min_replicates_amplified": 1, "routine_levels_required": "all"})
        plan["rules"]["max_std_replicate_range_cq"] = 0.8
    if change:
        change(plan)
    return plan


def _compile(tmp_path, plan: dict):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    out = tmp_path / "out"
    code = run(["plan", "compile", str(path), "--out", str(out)])
    rules = yaml.safe_load((out / "rules.yaml").read_text()) if code == 0 else None
    return code, out, rules


def test_engine_adds_no_acceptance_value(tmp_path):
    code, out, rules = _compile(tmp_path, _plan(bare=True))
    assert code == 0
    assert "low_level_cq_min_exclusive" not in rules["calling"]
    assert rules["calling"]["rules"] == ["positive_cut", "ipc_protects_negatives", "replicate_policy"]
    assert rules["calling"]["replicate_policy"] == {"positive_if": "any"}
    assert rules["qc"]["replicate_dispersion"] == {"max_std_replicate_range_cq": 0.8}
    assert not any("pattern" in role for role in rules["control_roles"])
    assert not any("window" in row for row in rules["expectations"])
    assert "specificity" not in rules["checks"]
    assert "claim" not in yaml.safe_load((out / "experiment.yaml").read_text())
    values = json.loads((out / "plan_compile_report.json").read_text())["values"]
    assert not [v for v in values if v["source"] == "profile"]


@pytest.mark.parametrize("key, change", [
    ("replicate_policy", lambda p: p.pop("replicate_policy")),
    ("curve_min_levels", lambda p: p.pop("curve_min_levels")),
    ("standards_complete", lambda p: p.pop("standards_complete")),
    ("rules.max_std_replicate_range_cq", lambda p: p["rules"].pop("max_std_replicate_range_cq")),
    ("rules.r2_min", lambda p: p["rules"].pop("r2_min")),
    ("export_dialect", lambda p: p["instrument_profile"].pop("export_dialect")),
])
def test_a_missing_value_names_its_key(tmp_path, capsys, key, change):
    code, out, _ = _compile(tmp_path, _plan(change, bare=True))
    assert code == 5 and not out.exists()
    assert key in capsys.readouterr().err


@pytest.mark.parametrize("bare", [True, False])
def test_lower_positive_cut_off_needs_no_low_level_tier(tmp_path, capsys, bare):
    code, _, rules = _compile(tmp_path, _plan(lambda p: p["rules"].update(positive_cq_max=35), bare=bare))
    if bare:                                                      # nothing supplies a 38: the cut-off just works
        assert code == 0 and rules["calling"]["positive_cq_max"] == 35
        assert "low_level_tier" not in rules["calling"]["rules"]
    else:                                                         # the named profile's 38 conflicts, visibly
        assert code == 5 and "low_level_cq_min_exclusive 38" in capsys.readouterr().err


def _only_ntc_and_positive(plan: dict) -> None:
    plan["layout"]["controls_per_target"] = {"NTC": 2, "positive": 2}


def test_required_checks_follow_the_controls_the_layout_holds(tmp_path, capsys):
    """The silent trap: no extraction-blank or matrix-negative wells, so neither check may be required."""
    code, out, rules = _compile(tmp_path, _plan(_only_ntc_and_positive))
    assert code == 0
    assert rules["qc"]["required_checks"] == ["ntc_clean", "positive_control", "standards_complete", "curve_fit",
                                              "replicate_dispersion"]
    assert not {"extraction_blank_clean", "matrix_negative"} & set(rules["checks"])
    err = capsys.readouterr().err
    assert "extraction_blank_clean is not required" in err and "matrix_negative is not required" in err


@pytest.mark.parametrize("check", sorted(set(CHECK_NEEDS) - {"ipc_matrix_control"}))
def test_a_required_check_without_its_wells_is_rejected(tmp_path, capsys, check):
    def change(plan):
        plan["layout"]["controls_per_target"] = {}
        plan.pop("standards")
        plan["required_checks"] = [check]

    code, out, _ = _compile(tmp_path, _plan(change))
    assert code == 5 and not out.exists()
    needs = {"curve_fit": "2-level standard", "replicate_dispersion": "replicated standard"}
    role = needs.get(check, CHECK_NEEDS[check][0])
    assert f"required check {check} has no {role} wells" in capsys.readouterr().err


def test_hand_edited_rules_cannot_require_an_uncovered_check(tmp_path, capsys):
    code, out, rules = _compile(tmp_path, _plan(_only_ntc_and_positive))
    rules["qc"]["required_checks"].append("matrix_negative")
    rules["checks"]["matrix_negative"] = {"on_fail": "withhold", "withholds": ["this_target"]}
    (out / "rules.yaml").write_text(yaml.safe_dump(rules))
    assert code == 0 and run(["validate", str(out / "experiment.yaml")]) == 5
    assert "matrix_negative has no negative_matrix wells" in capsys.readouterr().err


def test_end_point_detection_needs_no_standards(tmp_path):
    def change(plan):
        del plan["standards"]
        for key in ("r2_min", "slope_range", "efficiency_range_pct", "max_std_replicate_range_cq"):
            plan["rules"].pop(key, None)
        plan.pop("curve_min_levels", None)
        plan.pop("standards_complete", None)

    code, out, rules = _compile(tmp_path, _plan(change, bare=True))
    assert code == 0
    assert set(rules["qc"]["required_checks"]) == {"ntc_clean", "extraction_blank_clean", "positive_control",
                                                   "matrix_negative", "ipc_matrix_control"}
    assert not {"curve_fit", "standards_complete", "replicate_dispersion"} & set(rules["qc"])
    layout = yaml.safe_load(next((out / "layouts").glob("*.yaml")).read_text())
    assert "standard" not in {w["role"] for w in layout["wells"]}


@pytest.mark.parametrize("consequence, on_fail, withholds", [
    ("withhold_calls_for_plate_target", "withhold", ["this_target"]), ("review", "review", []), ("none", "none", []),
])
def test_plate_failure_consequence_reaches_every_analyte_check(tmp_path, consequence, on_fail, withholds):
    code, _, rules = _compile(tmp_path, _plan(lambda p: p["rules"].update(plate_failure_consequence=consequence)))
    assert code == 0
    assert rules["checks"]["ntc_clean"] == {"on_fail": on_fail, "withholds": withholds}
    assert {r["on_fail"] for r in rules["expectations"]
            if r["target_role"] == "analyte" and r["role"] != "sample"} == {on_fail}


_ONE_BLOCK_TEMPLATE = {      # six or four rows hold no standard row below the controls
    "standard_rows": [0, 1, 2, 3], "sample_cells": [], "fill_from_column": 4, "fill_rows": [0, 1, 2, 3],
    "controls": {"ntc": [[0, 2], [1, 2]], "extraction_blank": [[2, 2], [3, 2]], "positive": [[0, 3], [1, 3]],
                 "negative_matrix": [[2, 3], [3, 3]]},
}


@pytest.mark.parametrize("rows, cols", [(6, 8), (4, 8)])
def test_small_plates_compile_with_their_own_block_template(tmp_path, rows, cols):
    def change(plan):
        plan["instrument_profile"].update(plate_rows=rows, plate_cols=cols)
        plan["assays"] = plan["assays"][:1]
        plan["standards"].update(copies=plan["standards"]["copies"][:4], levels=4)
        plan["layout"].update(block_template=_ONE_BLOCK_TEMPLATE, sample_slots_per_plate=4)
        plan["plates"] = [dict(plan["plates"][0], slots=["a", "b", "c", "d"])]
        plan["design"] = {}

    code, out, _ = _compile(tmp_path, _plan(change))
    assert code == 0
    layout = yaml.safe_load(next((out / "layouts").glob("*.yaml")).read_text())
    assert (layout["rows"], layout["cols"]) == (rows, cols)
    assert {w["role"] for w in layout["wells"]} >= {"standard", "ntc", "positive", "sample"}


def test_a_control_role_of_the_labs_own_compiles(tmp_path):
    def change(plan):
        del plan["layout"]["controls_per_target"]["negative_matrix"]                  # its cells are reused
        plan["layout"]["controls_per_target"]["spike_recovery"] = 2
        plan["layout"]["block_template"] = {"controls": {"spike_recovery": [[6, 1], [7, 1]]}}
        plan["control_expectations"]["spike_recovery"] = {"analyte": "amplify", "internal_control": "undetermined"}

    code, out, rules = _compile(tmp_path, _plan(change))
    assert code == 0
    assert "spike_recovery" in {r["role"] for r in rules["control_roles"]}
    row = next(r for r in rules["expectations"] if r["role"] == "spike_recovery")
    assert row["verdict_code"] == "FAIL_spike_recovery_expectation"
    layout = yaml.safe_load(next((out / "layouts").glob("*.yaml")).read_text())
    assert "spike_recovery_A" in {w["sample_id"] for w in layout["wells"]}


def test_internal_control_in_its_own_block_needs_no_partner(tmp_path):
    def change(plan):
        plan["instrument_profile"]["dyes"].append("Cy5")
        plan["assays"].append({"id": "IC", "reporter": "Cy5", "chemistry": "intercalating_dye",
                               "role": "internal_control", "block_col": 8, "scope": "per_sample"})
        plan["rules"]["ipc_cq_max"] = 30

    code, out, rules = _compile(tmp_path, _plan(change))
    assert code == 0
    assert "ipc_matrix_control" in rules["qc"]["required_checks"]
    layout = yaml.safe_load(next((out / "layouts").glob("*.yaml")).read_text())
    assert "standard" not in {w["role"] for w in layout["wells"] if w["target_id"] == "IC"}
    assert "multiplexed_with" not in yaml.safe_load((out / "assays" / "assay.yaml").read_text())["targets"][-1]


def test_the_plan_spelling_of_a_role_reaches_every_override(tmp_path):
    def change(plan):
        plan["expectation_rows"] = {"NTC": {"analyte": {"on_fail": "review"}}}
        plan["checks"] = {"ntc_clean": {"on_fail": "review", "withholds": []}}
        plan["layout"]["block_template"] = {"names": {"NTC": "blank_{target}"}}
        plan["control_roles"] = [{"role": "NTC", "pattern": "^blank_"}]

    code, out, rules = _compile(tmp_path, _plan(change))
    assert code == 0
    row = next(r for r in rules["expectations"] if (r["role"], r["target_role"]) == ("ntc", "analyte"))
    assert row["on_fail"] == "review"
    assert [r["pattern"] for r in rules["control_roles"] if r["role"].casefold() == "ntc"] == ["^blank_"]
    layout = yaml.safe_load(next((out / "layouts").glob("*.yaml")).read_text())
    assert {w["sample_id"] for w in layout["wells"] if w["role"] == "ntc"} == {"blank_A", "blank_B"}


def test_engine_names_no_control_after_one_bench(tmp_path):
    code, out, _ = _compile(tmp_path, _plan(bare=True))
    layout = yaml.safe_load(next((out / "layouts").glob("*.yaml")).read_text())
    assert code == 0
    assert {"ntc_A", "positive_A", "negative_matrix_A", "A_standard_1"} <= {w["sample_id"] for w in layout["wells"]}


def test_plan_switches_the_profile_tier_off(tmp_path):
    change = {"positive_cq_max": 35, "low_level_cq_min_exclusive": None}
    code, _, rules = _compile(tmp_path, _plan(lambda p: p["rules"].update(change)))
    assert code == 0 and "low_level_cq_min_exclusive" not in rules["calling"]
    assert "low_level_tier" not in rules["calling"]["rules"]


def test_controls_no_required_check_reads_are_reported(tmp_path, capsys):
    code, out, _ = _compile(tmp_path, _plan(lambda p: p.update(required_checks=["positive_control"])))
    assert code == 0
    assert "no required check reads the ntc wells" in capsys.readouterr().err
    values = json.loads((out / "plan_compile_report.json").read_text())["values"]
    unread = next(v["value"] for v in values if v["key"] == "unread_control_roles")
    assert {"ntc", "extraction_blank", "negative_matrix", "standard"} <= set(unread)


def test_a_curve_cannot_be_required_below_its_levels(tmp_path, capsys):
    code, out, rules = _compile(tmp_path, _plan())
    path = next((out / "layouts").glob("*.yaml"))
    layout = yaml.safe_load(path.read_text())
    layout["wells"] = [w for w in layout["wells"] if w["role"] != "standard" or w["level_index"] <= 2]
    path.write_text(yaml.safe_dump(layout))
    assert code == 0 and run(["validate", str(out / "experiment.yaml")]) == 5
    assert "curve_fit has no 5-level standard wells" in capsys.readouterr().err


def test_an_undeclared_task_is_not_compared():
    design = WellDesign.validate(pd.DataFrame([{"plate_id": "P1", "well": "A1", "target_id": "T1", "role": "sample",
                                                "sample_id": "S1"}]))
    raw = pd.DataFrame([{"plate_id": "P1", "well": "A1", "target_id": "T1", "vendor_flag": "Amp", "cq_vendor": 20.0,
                         "sample_name": "S1", "task": "something else"}])
    observed = assign_states(raw, quantstudio_xlsx.vocabulary(), 45)
    assert reconcile(observed, design, ReconcilePolicy({})).validation[0]["status"] == "matched"
    with pytest.raises(PlateMapError):
        reconcile(observed, design, ReconcilePolicy({"sample": "unknown"}))


def test_two_letter_rows_lose_their_zero_padding():
    assert [unpadded(w) for w in ("A01", "A10", "AA01", "AF48")] == ["A1", "A10", "AA1", "AF48"]


def test_unknown_profile_is_named(tmp_path, capsys):
    code, _, _ = _compile(tmp_path, _plan(lambda p: p.update(profile="nope")))
    assert code == 5 and "unknown profile 'nope'; known: starter" in capsys.readouterr().err


@pytest.mark.parametrize("key, value", [
    ("checks", {"ntc_clean": {"on_fail": "review", "withholds": []}}),
    ("expectation_rows", {"ntc": {"analyte": {"on_fail": "review"}}}),
])
def test_a_consequence_stated_on_one_side_only_is_rejected(tmp_path, capsys, key, value):
    code, out, _ = _compile(tmp_path, _plan(lambda p: p.update({key: value})))
    assert code == 5 and not out.exists()
    err = capsys.readouterr().err
    assert "checks.ntc_clean" in err and "expectation_rows.ntc.analyte" in err


def test_the_starter_profile_agrees_with_itself_without_a_plate_consequence(tmp_path):
    def change(plan):
        plan["instrument_profile"]["dyes"].append("Cy5")
        plan["assays"].append({"id": "IC", "reporter": "Cy5", "chemistry": "intercalating_dye",
                               "role": "internal_control", "block_col": 8, "scope": "per_sample"})
        plan["rules"].update(ipc_cq_max=30, plate_failure_consequence="none")

    code, _, rules = _compile(tmp_path, _plan(change))
    assert code == 0
    row = next(r for r in rules["expectations"]
               if (r["role"], r["target_role"]) == ("negative_matrix", "internal_control"))
    assert rules["checks"]["ipc_matrix_control"]["on_fail"] == row["on_fail"] == "review"
    assert rules["checks"]["ntc_clean"]["on_fail"] == "none"


def test_editing_one_check_in_the_rules_file_leaves_the_others(tmp_path):
    _, out, _ = _compile(tmp_path, _plan())
    checks = yaml.safe_load((out / "rules.yaml").read_text())["checks"]
    checks["ntc_clean"]["withholds"].append("plate")
    assert checks["positive_control"]["withholds"] == ["this_target"]


def test_an_analyte_beside_an_internal_control_block_keeps_its_standards(tmp_path):
    def change(plan):
        plan["instrument_profile"]["dyes"].append("Cy5")
        plan["assays"] = [plan["assays"][0],
                          {"id": "IC", "reporter": "Cy5", "chemistry": "hydrolysis_probe", "role": "internal_control",
                           "block_col": 0, "scope": "per_sample"}]
        analyte = plan["assays"][0]
        del analyte["block_col"]
        analyte["multiplexed_with"] = "IC"
        plan["rules"]["ipc_cq_max"] = 30

    code, out, rules = _compile(tmp_path, _plan(change))
    assert code == 0
    assert "curve_fit" in rules["qc"]["required_checks"]
    layout = yaml.safe_load(next((out / "layouts").glob("*.yaml")).read_text())
    standards = [w for w in layout["wells"] if w["role"] == "standard"]
    analyte = {w["well"]: w.get("quantity") for w in standards if w["target_id"] != "IC"}
    control = {w["well"]: w.get("quantity") for w in standards if w["target_id"] == "IC"}
    assert analyte and analyte.keys() == control.keys()
    assert all(analyte.values()) and not any(control.values())


@pytest.mark.parametrize("role, pattern", [
    ("ntc", "{sample}"), ("ntc", "{level}"), ("ntc", "{}"), ("ntc", "{"), ("standard", "{target.x}"),
])
def test_a_sample_name_with_an_unknown_placeholder_names_the_key(tmp_path, capsys, role, pattern):
    code, out, _ = _compile(tmp_path, _plan(lambda p: p["layout"].update(block_template={"names": {role: pattern}})))
    assert code == 5 and not out.exists()
    assert f"block_template.names.{role}" in capsys.readouterr().err


def test_a_null_task_hint_drops_the_task_check(tmp_path):
    def change(plan):
        plan["control_roles"] = [{"role": "positive", "task_hint": None}]

    code, _, rules = _compile(tmp_path, _plan(change))
    assert code == 0
    roles = {r["role"]: r for r in rules["control_roles"]}
    assert "task_hint" not in roles["positive"] and roles["ntc"]["task_hint"] == "ntc"


def test_a_row_naming_an_internal_control_target_is_not_held_to_the_analyte_check(tmp_path):
    def change(plan):
        plan["instrument_profile"]["dyes"].append("Cy5")
        plan["assays"].append({"id": "IC", "reporter": "Cy5", "chemistry": "intercalating_dye",
                               "role": "internal_control", "block_col": 8, "scope": "per_sample"})
        plan["rules"]["ipc_cq_max"] = 30

    code, out, rules = _compile(tmp_path, _plan(change))
    rules["expectations"].append({"role": "ntc", "target_id": "IC", "outcome": "undetermined", "on_fail": "review",
                                  "verdict_code": "FAIL_ntc_contamination"})
    (out / "rules.yaml").write_text(yaml.safe_dump(rules))
    assert code == 0 and run(["validate", str(out / "experiment.yaml")]) == 0


def test_a_wildcard_row_is_held_to_the_internal_control_check_too(tmp_path, capsys):
    def change(plan):
        plan["instrument_profile"]["dyes"].append("Cy5")
        plan["assays"].append({"id": "IC", "reporter": "Cy5", "chemistry": "intercalating_dye",
                               "role": "internal_control", "block_col": 8, "scope": "per_sample"})
        plan["rules"]["ipc_cq_max"] = 30

    code, out, rules = _compile(tmp_path, _plan(change))
    rules["expectations"] = [r for r in rules["expectations"] if r["role"] != "negative_matrix"]
    rules["expectations"].append({"role": "negative_matrix", "target_role": "*", "outcome": "any",
                                  "on_fail": "withhold", "verdict_code": "FAIL_matrix_negative"})
    (out / "rules.yaml").write_text(yaml.safe_dump(rules))
    assert code == 0 and run(["validate", str(out / "experiment.yaml")]) == 5
    assert "checks.ipc_matrix_control.on_fail is review" in capsys.readouterr().err


@pytest.mark.parametrize("role, shadowed", [("negative_matrix", "withhold"), ("ntc", "review")])
def test_a_wildcard_row_that_specific_rows_shadow_is_not_compared(tmp_path, role, shadowed):
    def change(plan):
        plan["instrument_profile"]["dyes"].append("Cy5")
        plan["assays"].append({"id": "IC", "reporter": "Cy5", "chemistry": "intercalating_dye",
                               "role": "internal_control", "block_col": 8, "scope": "per_sample"})
        plan["rules"]["ipc_cq_max"] = 30

    code, out, rules = _compile(tmp_path, _plan(change))
    rules["expectations"].append({"role": role, "target_role": "*", "outcome": "any", "on_fail": shadowed,
                                  "verdict_code": "FAIL_fallback"})
    (out / "rules.yaml").write_text(yaml.safe_dump(rules))
    assert code == 0 and run(["validate", str(out / "experiment.yaml")]) == 0


def _report_values(out) -> list[dict]:
    return json.loads((out / "plan_compile_report.json").read_text())["values"]


def test_the_report_names_where_each_value_came_from(tmp_path):
    _, out, _ = _compile(tmp_path, _plan(bare=True))
    values = {v["key"]: v["source"] for v in _report_values(out)}
    assert {s for k, s in values.items() if k.startswith("checks.")} == {"derived"}
    assert values["control_roles"] == "default"


def test_the_report_separates_profile_values_from_plan_derived_ones(tmp_path):
    def change(plan):
        plan["standards"].update(copies=plan["standards"]["copies"][:3], levels=3)

    _, out, _ = _compile(tmp_path, _plan(change))
    listed = _report_values(out)
    values = {v["key"]: v["source"] for v in listed}
    assert len(values) == len(listed)
    assert (values["checks.ntc_clean"], values["checks.replicate_dispersion"]) == ("derived", "profile")
    assert values["curve_min_levels"] == values["control_roles"] == "derived"
    assert values["block_template"] == "profile"


def test_one_control_role_in_two_spellings_is_rejected(tmp_path, capsys):
    roles = [{"role": "NTC", "pattern": "^a"}, {"role": "ntc", "pattern": "^b"}]
    code, out, _ = _compile(tmp_path, _plan(lambda p: p.update(control_roles=roles)))
    assert code == 5 and not out.exists()
    assert "control_roles: role 'ntc' is given twice" in capsys.readouterr().err


def test_an_omitted_standards_check_says_what_is_missing(tmp_path, capsys):
    def change(plan):
        plan["standards"].update(copies=plan["standards"]["copies"][:1], levels=1, replicates=1)

    code, _, _ = _compile(tmp_path, _plan(change))
    err = capsys.readouterr().err
    assert code == 0
    assert "curve_fit is not required: no layout has two standard levels" in err
    assert "replicate_dispersion is not required: no layout has two standard wells at one level" in err
