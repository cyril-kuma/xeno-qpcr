"""The specificity check (rule 12 of the contracts): hand-computed truth tables, oracle parity, mutation, config.

The hand-built experiment is two probe sets (A, B; shared group G) and one validation plate P. Well A1 holds sample
S1 (A present, B absent), well B1 holds sample S2 (B present, A absent), well C1 holds H (host material only). The
cap is 40 and each probe set needs one detected positive well and one host-negative well.
"""

from __future__ import annotations

import copy
import json
import re
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest
import yaml
from regression._support import compile_config, oracle, plates_for

from cqgate.cli.fixture import find_fixture_dir, load_tool
from cqgate.cli.main import run
from cqgate.cli.pipeline import ingest, load
from cqgate.model.types import Target
from cqgate.qc import verdicts as framework
from cqgate.qc.evaluation import Context, Well
from cqgate.qc.specificity import evaluate_specificity

VARIANTS = find_fixture_dir() / "variants"
ALL_VARIANTS = sorted(p.name for p in VARIANTS.iterdir() if (p / "neutral_plan.json").is_file())
COLUMNS = ["plate_id", "target_id", "check_id", "status", "on_fail", "reason_code", "evidence_wells", "detail"]

LAYOUT = {"A1": ("S1", "present", "absent", "other"), "B1": ("S2", "absent", "present", "other"),
          "C1": ("H", "absent", "absent", "host_negative")}
CLEAR = {("A1", "A"): 25.0, ("A1", "B"): None, ("B1", "A"): None, ("B1", "B"): 25.0,
         ("C1", "A"): None, ("C1", "B"): None}


def judge(tmp_path: Path, cqs=None, *, states=None, layout=LAYOUT, rules=None, composition=True, rows=None):
    cqs, states = {**CLEAR, **(cqs or {})}, states or {}
    base = {"checks": {"specificity": {"on_fail": "withhold", "withholds": ["dependents"]}},
            "qc": {"required_checks": [], "control_amplification_cq_max": 40,
                   "specificity": {"required_evidence": {"host_negative_wells": 1, "own_positive_wells": 1}}},
            "calling": {"positive_cq_max": 40, "rules": ["positive_cut"]}}
    rules = rules(base) or base if rules else base
    table = pd.DataFrame([{"plate_id": "P", "well": w, "target_id": t, "sample_id": s,
                           "expected": a if t == "A" else b, "material": m}
                          for w, (s, a, b, m) in layout.items() for t in "AB"])
    wells: dict = {}
    excluded: dict = {}
    for (w, t), cq in cqs.items():
        state = states.get((w, t), "no_signal" if cq is None else "amplified")
        well = Well(w, "sample", layout[w][0], state, None if state != "amplified" else Decimal(str(cq)), None)
        (excluded if state == "excluded" else wells).setdefault(("P", t), []).append(well)
    targets = {t: Target(target_id=t, reporter=d, chemistry="probe", target_role="analyte", shared_oligo_group="G")
               for t, d in (("A", "FAM"), ("B", "VIC"))}
    ctx = Context(rules, targets, wells, excluded, ["P"], {}, validation=["P"],
                  composition=(table if rows is None else rows(table)) if composition else None)
    (finding,) = evaluate_specificity(ctx, "specificity", "P")
    return {"status": finding.status, "on_fail": finding.on_fail, "reason_code": finding.reason_code,
            "evidence_wells": finding.evidence, "observed": finding.observed, "withholds": finding.withholds,
            "excluded": finding.excluded}


def relations(verdict) -> list[tuple]:
    return [(r["from"], r["to"], r["wells"]) for r in verdict["observed"]["relations"]]


@pytest.mark.parametrize("cq, status, wells", [
    (33.5, "fail", ["B1"]),
    (40.0, "fail", ["B1"]),             # the cap is inclusive
    (40.001, "pass", []),
    (None, "pass", []),
])
def test_an_off_target_detection_up_to_the_cap_fails(tmp_path, cq, status, wells):
    v = judge(tmp_path, {("B1", "A"): cq})
    assert (v["status"], v["evidence_wells"]) == (status, wells)
    assert relations(v) == ([("B", "A", ["B1"])] if wells else [])
    assert v["reason_code"] == ("cross_reactive" if wells else "")
    assert v["observed"]["declared_relation"] == ["G"]      # annotated, never a suppression


def test_every_source_of_a_sample_is_named_and_a_sample_without_one_is_the_host(tmp_path):
    both = {**LAYOUT, "A1": ("S1", "present", "present", "other"), "D1": ("S3", "present", "absent", "other")}
    cqs = {("A1", "B"): 25.0, ("C1", "A"): 30.0, ("D1", "A"): 25.0, ("D1", "B"): 35.0}
    v = judge(tmp_path, cqs, layout=both)
    assert relations(v) == [("A", "B", ["D1"]), ("host", "A", ["C1"])]
    assert v["evidence_wells"] == ["C1", "D1"]


@pytest.mark.parametrize("cqs, states, missing", [
    ({("A1", "A"): None}, {}, ["A:own_positive=0<1"]),                      # declared present, never detected
    ({("A1", "A"): 40.001}, {}, ["A:own_positive=0<1"]),
    ({}, {("B1", "B"): "excluded"}, ["B:own_positive=0<1"]),
    ({}, {("C1", "B"): "excluded"}, ["host_negative=0<1"]),                 # every probe set must meet the host
    ({}, {("C1", "A"): "inconclusive"}, ["host_negative=0<1"]),
    ({}, {("C1", "A"): "undetermined"}, []),                                # read, and nothing detected
])
def test_evidence_that_is_short_is_never_a_pass(tmp_path, cqs, states, missing):
    v = judge(tmp_path, cqs, states=states)
    assert v["observed"]["missing"] == missing
    assert (v["status"], v["reason_code"]) == (("not_evaluable", "insufficient_evidence") if missing else ("pass", ""))
    assert v["evidence_wells"] == []


def test_no_composition_is_insufficient_evidence(tmp_path):
    v = judge(tmp_path, {("B1", "A"): 20.0}, composition=False)
    assert (v["status"], v["observed"]["missing"]) == ("not_evaluable", ["composition"])


def test_an_observed_detection_fails_even_when_other_evidence_is_short(tmp_path):
    v = judge(tmp_path, {("B1", "A"): 30.0, ("C1", "A"): None}, states={("C1", "A"): "excluded"})
    assert v["status"] == "fail" and v["observed"]["missing"] == ["host_negative=0<1"]


@pytest.mark.parametrize("entry, calling_rules, on_fail, closed", [
    ({"on_fail": "withhold", "withholds": ["dependents"]}, ["positive_cut"], "review", []),
    ({"on_fail": "withhold", "withholds": ["dependents"]}, ["codetection_exclusion"], "withhold",
     [{"scope": "dependents"}]),
    ({"on_fail": "withhold", "withholds": ["this_target"]}, ["positive_cut"], "withhold", [{"scope": "this_target"}]),
    ({"on_fail": "withhold"}, ["positive_cut"], "withhold", [{"scope": "this_target"}]),
    ({"on_fail": "withhold", "withholds": []}, ["positive_cut"], "withhold", [{"scope": "this_target"}]),
    ({"on_fail": "review", "withholds": []}, ["positive_cut"], "review", []),
])
def test_the_consequence_is_the_rules(tmp_path, entry, calling_rules, on_fail, closed):
    def change(rules):
        rules["checks"]["specificity"] = entry
        rules["calling"]["rules"] = calling_rules

    v = judge(tmp_path, {("B1", "A"): 30.0}, rules=change)
    assert (v["on_fail"], v["withholds"]) == (on_fail, closed)
    assert judge(tmp_path, rules=change)["withholds"] == []             # a pass closes nothing


def test_the_cap_falls_back_to_the_positive_cut_off(tmp_path):
    def change(rules):
        del rules["qc"]["control_amplification_cq_max"]
        rules["calling"]["positive_cq_max"] = 35

    assert judge(tmp_path, {("B1", "A"): 36.0}, rules=change)["status"] == "pass"
    assert judge(tmp_path, {("B1", "A"): 35.0}, rules=change)["status"] == "fail"


def test_a_host_well_of_a_sample_that_holds_a_target_is_no_host_evidence(tmp_path):
    mixed = {**LAYOUT, "C1": ("S1", "absent", "present", "host_negative")}
    v = judge(tmp_path, {("C1", "B"): 25.0}, layout=mixed)
    assert (v["status"], v["observed"]["missing"]) == ("not_evaluable", ["host_negative=0<1"])


def test_an_omitted_well_is_listed_and_is_no_evidence(tmp_path):
    v = judge(tmp_path, states={("C1", "A"): "excluded"})
    assert v["excluded"] == ["C1 A"] and v["observed"]["missing"] == ["host_negative=0<1"]


def qc_row(variant: str, tmp_path: Path) -> dict:
    exp = compile_config(variant, tmp_path)
    out = tmp_path / "out"
    assert run(["--quiet", "ingest", str(exp), "--out", str(out)]) == 0
    assert run(["--quiet", "qc", str(exp), "--in", str(out)]) == 0
    verdicts = pd.read_csv(out / "verdicts.csv", dtype=str, keep_default_na=False)
    (row,) = verdicts[verdicts.check_id == "specificity"].to_dict("records")
    return row


def test_cqgate_qc_runs_the_configured_check_from_the_shipped_profile(tmp_path):
    """T-F08 through `cqgate qc` with the compiled rules untouched: the bleed fails one plate-level verdict."""
    row = qc_row("syn-core+composition", tmp_path)
    assert (row["status"], row["target_id"], row["evidence_wells"]) == ("fail", "*", '["E7"]')
    assert json.loads(row["scope"]) == {"level": "plate", "plate_id": row["plate_id"]}
    assert all(set(w) == {"scope"} for w in json.loads(row["withholds"]))


def test_cqgate_qc_gives_no_evidence_a_verdict_from_the_shipped_profile(tmp_path):
    """T-S02: a composition without host-negative or own-positive wells is a not_evaluable row, never an absent one and never a pass."""
    row = qc_row("syn-s02", tmp_path)
    assert (row["status"], row["reason_code"]) == ("not_evaluable", "insufficient_evidence")


def test_a_required_check_without_a_validation_plate_is_not_evaluable():
    def ctx(rules):
        return Context(rules, {}, {}, {}, ["R01"], {})

    base = {"checks": {"specificity": {"on_fail": "withhold"}}, "qc": {"required_checks": ["specificity"]},
            "calling": {"rules": ["positive_cut"]}}
    (finding,) = evaluate_specificity(ctx(base), "specificity", "R01")
    assert (finding.status, finding.reason_code, finding.withholds) == (
        "not_evaluable", "insufficient_evidence", [{"scope": "this_target"}])
    base["qc"]["required_checks"] = []
    assert evaluate_specificity(ctx(base), "specificity", "R01") == []


# ------------------------------------------------------------------------------ parity with the oracle

def package_verdicts(variant: str, out: Path, change=None) -> list[dict]:
    exp = load(compile_config(variant, out))
    rules = copy.deepcopy(exp.rules)
    if change:
        change(rules)
    exp = exp.model_copy(update={"rules": rules})
    table = framework.evaluate(ingest(exp).validated, exp.rules, exp).frame
    return table[table.check_id == "specificity"].to_dict("records")


def as_oracle_row(v: dict) -> dict:
    """The oracle's flat spelling of one package verdict."""
    missing, found = v["observed"]["missing"], v["observed"]["relations"]
    if v["status"] == "not_evaluable":
        detail = "missing=composition" if missing == ["composition"] else ";".join(missing)
    else:
        text = ";".join(f"{r['from']}>{r['to']}@{'|'.join(r['wells'])}" for r in found)
        detail = f"relations={text};declared_relation={'|'.join(v['observed']['declared_relation'])}"
    return {**{k: v[k] for k in ("plate_id", "target_id", "check_id", "status", "on_fail", "reason_code")},
            "evidence_wells": ";".join(v["evidence_wells"]), "detail": detail}


def rows(frame: pd.DataFrame) -> list[dict]:
    return frame[frame.check_id == "specificity"].fillna("")[COLUMNS].to_dict("records")


@pytest.mark.parametrize("variant", ALL_VARIANTS)
def test_verdicts_equal_the_oracles(variant, tmp_path):
    got = package_verdicts(variant, tmp_path)
    assert [as_oracle_row(v) for v in got] == rows(oracle(variant, "verdicts"))
    assert not re.search(r"(?<![A-Za-z_])clean(?![A-Za-z_])", json.dumps(got), flags=re.IGNORECASE)


def test_f08_one_bleed_is_named_at_layer_level(tmp_path):
    (v,) = package_verdicts("syn-core+composition", tmp_path)
    assert relations(v) == [("Pf", "Pm", ["E7"])] and v["evidence_wells"] == ["E7"]
    assert "IPC" not in str(v["observed"]["relations"]) and v["observed"]["declared_relation"] == ["G1"]


def test_s02_names_both_kinds_of_missing_evidence(tmp_path):
    (v,) = package_verdicts("syn-s02", tmp_path)
    assert v["status"] == "not_evaluable" and v["reason_code"] == "insufficient_evidence"
    assert v["observed"]["missing"] == ["Pf:own_positive=0<1", "Pm:own_positive=0<1", "Po:own_positive=0<1",
                                        "host_negative=0<1"]


# The plan's 7.4 mutation: perturbed profile values change the outputs, and package and oracle still agree.
@pytest.mark.parametrize("cap, host, own, status", [
    (33, 1, 1, "pass"),                     # the bleed (Cq about 33.5) is now later than the cap
    (33, 2, 1, "not_evaluable"),            # one host-negative well per probe set is no longer enough
    (33, 1, 50, "not_evaluable"),
    (40, 2, 50, "fail"),                    # short evidence never hides the observed bleed
])
def test_perturbed_values_change_both_implementations_alike(tmp_path, cap, host, own, status):
    def change(rules):
        rules["qc"]["control_amplification_cq_max"] = cap
        rules["qc"]["specificity"]["required_evidence"] = {"host_negative_wells": host, "own_positive_wells": own}

    variant = "syn-core+composition"
    got = package_verdicts(variant, tmp_path, change)
    descriptor = json.loads((VARIANTS / variant / "variant.json").read_text())
    descriptor["rules"].update(control_amplification_cq_max=cap, min_host_negative_wells=host,
                               min_own_positive_wells=own)
    tool = load_tool(find_fixture_dir())
    expected = tool.ORACLE.run_oracle(descriptor, plates_for(variant), VARIANTS / variant / "composition.csv")
    assert [as_oracle_row(v) for v in got] == rows(expected["verdicts"])
    assert got[0]["status"] == status
    if status == "fail":                    # the flat row is the committed one; only the missing evidence is new
        assert got[0]["observed"]["missing"][-1] == "host_negative=1<2"
    else:
        assert rows(expected["verdicts"]) != rows(oracle(variant, "verdicts"))


# ------------------------------------------------------------------------------------------ configuration

def test_the_evidence_minimums_come_from_the_plan_or_its_profile(tmp_path):
    plan = json.loads((VARIANTS / "syn-core" / "neutral_plan.json").read_text())
    assert load(compile_config("syn-core", tmp_path)).rules["qc"]["specificity"] == {
        "required_evidence": {"host_negative_wells": 1, "own_positive_wells": 1}}
    plan["specificity"] = {"required_evidence": {"host_negative_wells": 3, "own_positive_wells": 4}}
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    assert run(["--quiet", "plan", "compile", str(tmp_path / "plan.json"), "--out", str(tmp_path / "own")]) == 0
    rules = yaml.safe_load((tmp_path / "own" / "rules.yaml").read_text())
    assert rules["qc"]["specificity"] == plan["specificity"]


def test_a_plan_stating_only_the_limits_is_refused(tmp_path, capsys):
    plan = json.loads((VARIANTS / "syn-core" / "neutral_plan.json").read_text())
    bare = json.loads((VARIANTS / "syn-core" / "neutral_plan.json").read_text())
    del bare["profile"]
    bare.update(replicate_policy={"positive_if": "any"}, curve_min_levels=5, curve_confidence_level=0.95,
                standards_complete={"min_replicates_amplified": 1, "routine_levels_required": "all"},
                positive_window={"center": "plate_median", "half_width_cq": 2.0},
                specificity={"required_evidence": {"host_negative_wells": 1, "own_positive_wells": 1}})
    bare["rules"]["max_std_replicate_range_cq"] = 1.0
    bare["standards"]["quantity_rel_tolerance"] = plan["standards"].get("quantity_rel_tolerance", 0.01)
    (tmp_path / "plan.json").write_text(json.dumps(bare))
    assert run(["plan", "compile", str(tmp_path / "plan.json"), "--out", str(tmp_path / "out")]) == 5
    assert "rules.qc.specificity: no specificity check is configured" in capsys.readouterr().err


def _table(root: Path, change) -> None:
    path = root / "composition.csv"
    change(pd.read_csv(path, dtype=str, keep_default_na=False)).to_csv(path, index=False)


def _set(column: str, value: str, row: int = 0):
    def change(frame):
        frame.loc[row, column] = value
        return frame

    return lambda root: _table(root, change)


def _rules(change):
    def apply(root: Path) -> None:
        rules = yaml.safe_load((root / "rules.yaml").read_text())
        change(rules)
        (root / "rules.yaml").write_text(yaml.safe_dump(rules))

    return apply


BROKEN = {
    "no limits": (_rules(lambda r: r["qc"].pop("specificity")), "needs qc.specificity.required_evidence"),
    "zero limit": (_rules(lambda r: r["qc"]["specificity"]["required_evidence"].update(host_negative_wells=0)),
                   "less than the minimum"),
    "limits without the check or a composition": (
        lambda r: ((r / "composition.csv").unlink(), _rules(lambda d: d["checks"].pop("specificity"))(r)),
        "rules.qc.specificity: no specificity check is configured"),
    "check not configured": (_rules(lambda r: r["checks"].pop("specificity")), "it would be ignored"),
    "routine plate": (_set("plate_id", "R01"), "R01 is not a plate of class validation"),
    "unknown well": (_set("well", "H12"), "the design has no analyte sample well"),
    "wrong sample": (_set("sample_id", "VAL_99"), "the design has no analyte sample well"),
    "duplicate row": (lambda r: _table(r, lambda f: pd.concat([f, f.iloc[[0]]])), "declared twice"),
    "missing row": (lambda r: _table(r, lambda f: f.iloc[1:]), "analyte sample well x target undeclared"),
    "unknown expectation": (_set("expected", "maybe"), "'maybe' is not one of"),
    "unknown material": (_set("material", "host-negative"), "'host-negative' is not one of"),
    "host expected present": (_set("expected", "present"), "can only be expected absent"),
    "missing column": (lambda r: _table(r, lambda f: f.drop(columns=["expected"])), "missing column(s) expected"),
}


@pytest.mark.parametrize("mutate, message", BROKEN.values(), ids=BROKEN)
def test_a_declaration_the_check_would_misread_is_refused(tmp_path, capsys, mutate, message):
    exp = compile_config("syn-core+composition", tmp_path)
    assert run(["validate", str(exp)]) == 0
    capsys.readouterr()
    mutate(exp.parent)
    assert run(["validate", str(exp)]) == 5
    assert message in capsys.readouterr().err


def test_the_composition_is_part_of_the_config_hash(tmp_path):
    exp = compile_config("syn-core+composition", tmp_path)
    before = load(exp).resolved_sha256
    _set("material", "target_positive", row=3)(exp.parent)
    assert load(exp).resolved_sha256 != before
