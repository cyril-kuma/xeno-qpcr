"""The gate (design 4.5, 4.7; plan 7.1, 7.4): parity with the oracle, hand-computed truth tables, overrides, bypass.

The design's T-OVR, T-RERUN and T-BYPASS stubs chain `cqgate run` and `call`, so they stay strict xfails; these are
their gate-side halves. The gate is fed the oracle's committed `expected/verdicts.csv`, re-spelled in the package's
verdict schema here (test code; the oracle and the package share none).

SYNTHETIC DATA ONLY.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from cqgate import testing
from cqgate.calling.engine import call
from cqgate.cli.fixture import find_fixture_dir, load_tool
from cqgate.cli.pipeline import ingest, load
from cqgate.model.errors import GateBypassError, InvalidOverride, SchemaViolation
from cqgate.model.tables import Observations, Verdicts, WellDesign, read_table, table_text, write_table
from cqgate.model.types import Experiment, PlateRow, Target
from cqgate.provenance.hashing import sha256_file
from cqgate.provenance.overrides import append_override
from cqgate.qc.gate import MISSING_REASON, GatedObservations, apply_gate, require_gated
from cqgate.qc.plate_map_gate import ReconcilePolicy, ValidatedObservations, reconcile
from cqgate.qc.verdicts import evaluate

from ._support import CLOSED_PAIRS, VARIANTS, cli, codes, compile_config, oracle

ALL_VARIANTS = sorted(p.name for p in VARIANTS.iterdir() if (p / "expected").is_dir())
REASON = "The operator re-read the control wells and documented the cause."


# --- the oracle's verdicts in the package's schema -------------------------------------------------

def adapt(frame: pd.DataFrame, rules_hash: str) -> pd.DataFrame:
    rows = []
    for r in frame.astype(object).fillna("").to_dict("records"):
        scope = {}
        if r["plate_id"] != "*":
            scope["plate_id"] = r["plate_id"]
        if r["target_id"] != "*":
            scope["target_id"] = r["target_id"]
        scope["level"] = "plate_target" if "target_id" in scope else "plate" if "plate_id" in scope else "run"
        row = {"verdict_id": verdict_id(r["plate_id"], r["target_id"], r["check_id"], rules_hash), "scope": scope,
               "check_id": r["check_id"], "status": r["status"], "on_fail": r["on_fail"], "rules_hash": rules_hash}
        if r["reason_code"]:
            row["reason_code"] = r["reason_code"]
        rows.append(row)
    return pd.DataFrame(rows)


def verdict_id(plate, target, check, rules_hash) -> str:
    return hashlib.sha1(f"{plate}|{target}|{check}|{rules_hash}".encode()).hexdigest()[:12]


@pytest.fixture(scope="module")
def loaded(tmp_path_factory):
    """variant -> (experiment.yaml, experiment, validated observations), compiled and ingested once."""
    held = {}

    def get(variant):
        if variant not in held:
            path = compile_config(variant, tmp_path_factory.mktemp("cfg"))
            exp = load(path)
            held[variant] = path, exp, ingest(exp).validated
        return held[variant]
    return get


def gate_variant(loaded, variant, overrides=(), verdicts=None, rules=None):
    _, exp, validated = loaded(variant)
    digest = sha256_file(exp.rules_path)
    if verdicts is None:
        verdicts = adapt(oracle(variant, "verdicts"), digest)
    table = Verdicts.validate(verdicts)
    return (*apply_gate(validated, table, rules or exp.rules, overrides, exp=exp, rules_hash=digest), table)


def section(rerun: pd.DataFrame, name: str = "withheld") -> pd.DataFrame:
    return rerun[rerun.section == name]


def as_oracle(decisions: pd.DataFrame, verdicts: Verdicts) -> list[tuple]:
    check_of = dict(zip(verdicts.frame.verdict_id, verdicts.frame.check_id, strict=True))

    def checks(ids):
        return ";".join(sorted(check_of.get(i, i) for i in ids))
    return [(d.plate_id, d.target_id, d.gate, checks(d.failing_checks), checks(d.review_checks), d.rerun_required)
            for d in decisions.itertuples()]


def expected_decisions(frame: pd.DataFrame) -> list[tuple]:
    return [(r.plate_id, r.target_id, r.gate, r.failing_checks, r.review_checks, str(r.rerun_required).lower() == "true")
            for r in frame.astype(object).fillna("").itertuples()]


# --- parity on every variant, kind two included ----------------------------------------------------

@pytest.mark.parametrize("variant", ALL_VARIANTS)
def test_gate_reproduces_the_oracles_decisions_and_rerun_list(loaded, variant):
    gated, decisions, rerun, table = gate_variant(loaded, variant)
    assert as_oracle(decisions.frame, table) == expected_decisions(oracle(variant, "gate_decisions"))
    expected, calls, verdicts = (oracle(variant, n) for n in ("gate_decisions", "calls", "verdicts"))
    closed = [(r.plate_id, r.target_id) for r in expected.itertuples() if r.gate == "closed"]
    reviewed = section(rerun, "review")
    assert list(zip(reviewed.plate_id, reviewed.target_id, strict=True)) == [
        (r.plate_id, r.target_id) for r in expected.fillna("").itertuples() if r.review_checks]
    rerun = section(rerun)
    assert list(zip(rerun.plate_id, rerun.target_id, strict=True)) == closed
    for row in rerun.itertuples():
        here = (verdicts.plate_id == row.plate_id) & (verdicts.target_id == row.target_id)
        failing = verdicts[here & (verdicts.on_fail == "withhold") & (verdicts.status != "pass")]
        assert set(row.reason_codes) == set(failing.reason_code)
        withheld = calls[(calls.plate_id == row.plate_id) & (calls.target_id == row.target_id)
                         & (calls.call == "withheld")]
        assert row.n_calls_withheld == len(withheld)
        assert row.corrective_actions and all(a.strip() for a in row.corrective_actions)
    frame = gated.frame
    marked = frame[(frame.role == "sample") & (frame.gate == "closed")]
    assert set(zip(marked.plate_id, marked.sample_id, marked.target_id, strict=True)) == {
        (r.plate_id, r.sample_id, r.target_id) for r in calls[calls.call == "withheld"].itertuples()}


def test_T_RERUN_list_is_the_closed_pairs_of_the_core_fixture(loaded):
    rerun = section(gate_variant(loaded, "syn-core")[2])
    assert set(zip(rerun.plate_id, rerun.target_id, strict=True)) == CLOSED_PAIRS
    assert list(rerun.n_calls_withheld) == [12] * 4


def test_an_empty_verdict_table_closes_every_pair(loaded):
    _, exp, _ = loaded("syn-core")
    empty = adapt(oracle("syn-core", "verdicts").iloc[:0], "x").reindex(
        columns=["verdict_id", "scope", "check_id", "status", "on_fail", "rules_hash"])
    _, decisions, rerun, _ = gate_variant(loaded, "syn-core", verdicts=empty)
    rerun = section(rerun)
    assert (decisions.frame.gate == "closed").all() and len(rerun) == len(decisions.frame) > 0
    assert set(rerun.reason_codes.sum()) == {MISSING_REASON}


@pytest.mark.parametrize("not_evaluable_as", ["fail", "pass"])
def test_one_missing_required_verdict_closes_its_pair_whatever_not_evaluable_as_says(loaded, not_evaluable_as):
    _, exp, _ = loaded("syn-core")
    verdicts = oracle("syn-core", "verdicts")
    gone = (verdicts.plate_id == "R01") & (verdicts.target_id == "Pm") & (verdicts.check_id == "ntc_clean")
    rules = {**exp.rules, "gate": {"not_evaluable_as": not_evaluable_as}}
    _, decisions, _, _ = gate_variant(loaded, "syn-core", rules=rules,
                                      verdicts=adapt(verdicts[~gone], sha256_file(exp.rules_path)))
    d = decisions.frame
    assert set(zip(d[d.gate == "closed"].plate_id, d[d.gate == "closed"].target_id, strict=True)) == (
        CLOSED_PAIRS | {("R01", "Pm")})


# --- a hand-built run: two plates, targets A and B with internal control I ------------------------
# P1 holds samples S1, S2; P2 holds S3, S4. Batches: S1 = E1, S2 = E2, S3 = E1, S4 = unknown.

PLATES = {"P1": ["S1", "S2"], "P2": ["S3", "S4"]}
EVERY = {(p, t) for p in PLATES for t in "AB"}
HASH = "h" * 8


def small(checks=None, expectations=(), required=(), scope="per_sample", not_evaluable_as="fail"):
    rows, wells = [], []
    for plate, samples in PLATES.items():
        for i, sample in enumerate([*samples, "NTC"]):
            for target in ("A", "B", "I"):
                key = {"plate_id": plate, "well": f"A{i + 1}", "target_id": target}
                rows.append({**key, "state": "undetermined", "censored_at_cycle": None, "sample_name": sample,
                             "task": "x"})
                wells.append({**key, "role": "ntc" if sample == "NTC" else "sample", "sample_id": sample})
    validated = reconcile(Observations.validate(pd.DataFrame(rows)), WellDesign.validate(pd.DataFrame(wells)),
                          ReconcilePolicy({}))
    rules = {"checks": checks or {}, "qc": {"required_checks": list(required)}, "expectations": list(expectations),
             "ipc": {"scope": scope}, "gate": {"not_evaluable_as": not_evaluable_as}}
    target = {"reporter": "r", "chemistry": "c"}
    exp = Experiment.model_construct(
        doc={"design": {"id_rule": "strip_separators"}}, rules=rules,
        targets=[Target(target_id="A", target_role="analyte", **target),
                 Target(target_id="B", target_role="analyte", **target),
                 Target(target_id="I", target_role="internal_control", multiplexed_with="A", **target)],
        plates=[PlateRow(plate_id=p, layout="l", plate_class="routine", source_file="-", adapter="-") for p in PLATES],
        samples=pd.DataFrame({"sample_id": ["s-1", "S2", "S3", "S4"], "batch": ["E1", "E2", "E1", ""]}))
    return validated, rules, exp


def verdict(check="ntc_clean", plate="P1", target="A", status="fail", on_fail="withhold", vid="v1", group=None,
            withholds=None, level=None):
    scope = {k: v for k, v in (("plate_id", plate), ("target_id", target)) if v}
    scope["level"] = level or ("run" if not plate else "plate_target" if target else "plate")
    if group:
        scope["group"] = {"attribute": group[0], "value": group[1]}
    row = {"verdict_id": vid, "scope": scope, "check_id": check, "status": status, "on_fail": on_fail,
           "rules_hash": HASH}
    if withholds is not None:
        row["withholds"] = withholds                      # as `cqgate qc` writes them: the scopes as declared
    return row


def run_small(rows, overrides=(), **config):
    validated, rules, exp = small(**config)
    table = Verdicts.validate(pd.DataFrame(rows))
    gated, decisions, rerun = apply_gate(validated, table, rules, overrides, exp=exp, rules_hash=HASH)
    return gated, decisions.frame, rerun, table


def closed(decisions) -> set:
    d = decisions[decisions.gate == "closed"]
    return set(zip(d.plate_id, d.target_id, strict=True))


def withheld_samples(gated) -> set:
    f = gated.frame
    f = f[(f.role == "sample") & (f.gate == "closed") & (f.target_id != "I")]
    return set(zip(f.plate_id, f.sample_id, f.target_id, strict=True))


@pytest.mark.parametrize(("status", "on_fail", "not_evaluable_as", "gate", "reviewed"), [
    ("pass", "withhold", "fail", "open", False),
    ("fail", "withhold", "fail", "closed", False),
    ("fail", "withhold", "pass", "closed", False),
    ("not_evaluable", "withhold", "fail", "closed", False),
    ("not_evaluable", "withhold", "pass", "open", True),
    ("fail", "review", "fail", "open", True),
    ("not_evaluable", "review", "fail", "open", False),
    ("fail", "none", "fail", "open", False),
])
def test_truth_table_status_by_consequence(status, on_fail, not_evaluable_as, gate, reviewed):
    _, d, _, _ = run_small([verdict(status=status, on_fail=on_fail)], not_evaluable_as=not_evaluable_as)
    row = d[(d.plate_id == "P1") & (d.target_id == "A")].iloc[0]
    assert (row.gate, list(row.review_checks)) == (gate, ["v1"] if reviewed else [])
    assert closed(d) == ({("P1", "A")} if gate == "closed" else set())


@pytest.mark.parametrize(("withholds", "row", "expected"), [
    (["this_target"], verdict(), {("P1", "A")}),
    ([], verdict(), {("P1", "A")}),                                          # nothing named: its own pair
    (["plate"], verdict(), {("P1", "A"), ("P1", "B")}),
    (["dependents"], verdict(), set()),                                      # nothing leans on an analyte
    (["dependents"], verdict(target="I"), {("P1", "A"), ("P1", "B")}),
    (["this_target"], verdict(target="I"), {("P1", "A"), ("P1", "B")}),      # an internal control has no calls
    (["this_target"], verdict(target=None), {("P1", "A"), ("P1", "B")}),     # plate verdict
    (["this_target"], verdict(plate=None), {("P1", "A"), ("P2", "A")}),      # run verdict
    (["this_target"], verdict(withholds=[{"scope": "plate"}]), {("P1", "A"), ("P1", "B")}),
    ([], verdict(plate=None, withholds=[{"scope": "this_target"}]), {("P1", "A"), ("P2", "A")}),
])
def test_truth_table_cascades(withholds, row, expected):
    _, d, rerun, _ = run_small([row], checks={"ntc_clean": {"on_fail": "withhold", "withholds": withholds}})
    assert closed(d) == expected
    rerun = section(rerun)
    assert set(zip(rerun.plate_id, rerun.target_id, strict=True)) == expected


def test_a_per_well_internal_control_leans_only_on_its_partner():
    _, d, _, _ = run_small([verdict(target="I")], scope="per_well",
                           checks={"ntc_clean": {"on_fail": "withhold", "withholds": ["dependents"]}})
    assert closed(d) == {("P1", "A")}


def test_an_ungrouped_blank_let_through_by_not_evaluable_as_pass_is_still_reported():
    row = blank(status="not_evaluable", withholds=[{"scope": "this_target"}, {"group_by": "batch"}])
    _, d, rerun, _ = run_small([row], checks=GROUP, not_evaluable_as="pass")
    assert closed(d) == set()
    assert {(r.plate_id, r.target_id) for r in d.itertuples() if list(r.review_checks) == ["v1"]} == {("P1", "A")}
    assert [(r.section, r.plate_id, r.target_id, r.n_calls_withheld) for r in rerun.itertuples()] == [
        ("review", "P1", "A", 0)]


@pytest.mark.parametrize("not_evaluable_as", ["fail", "pass"])
@pytest.mark.parametrize("status", ["fail", "not_evaluable"])
def test_specificity_dependents_close_nothing_and_are_still_reported(status, not_evaluable_as):
    _, d, rerun, _ = run_small([verdict(check="specificity", target=None, status=status)],
                               checks={"specificity": {"on_fail": "withhold", "withholds": ["dependents"]}},
                               not_evaluable_as=not_evaluable_as)
    assert closed(d) == set()
    assert {(r.plate_id, r.target_id) for r in d.itertuples() if list(r.review_checks) == ["v1"]} == {
        ("P1", "A"), ("P1", "B")}
    assert list(rerun.section) == ["review", "review"]


def test_a_missing_verdict_that_closes_nothing_is_reported():
    checks = {"specificity": {"on_fail": "withhold", "withholds": ["dependents"]}}
    _, d, _, _ = run_small([verdict(status="pass")], checks=checks, required=["specificity"])
    assert closed(d) == set()
    assert {(r.plate_id, r.target_id): list(r.review_checks) for r in d.itertuples()} == {
        (p, t): [f"missing:specificity:{p}:{t}"] for p, t in EVERY}


def test_a_specificity_verdict_is_owed_on_validation_plates_only():
    """Contracts section 12: one verdict per `validation` plate, so a routine plate without one is not missing it."""
    validated, rules, exp = small(checks={"specificity": {"on_fail": "withhold", "withholds": ["this_target"]}},
                                  required=["specificity"])
    plates = [p.model_copy(update={"plate_class": "validation" if p.plate_id == "P1" else "routine"})
              for p in exp.plates]
    exp = exp.model_copy(update={"plates": plates})
    for row, expected in ((verdict(check="specificity", target=None, status="pass"), set()),
                          (verdict(status="pass"), {("P1", "A"), ("P1", "B")})):      # P1's own verdict is absent
        _, decisions, _ = apply_gate(validated, Verdicts.validate(pd.DataFrame([row])), rules, exp=exp,
                                     rules_hash=HASH)
        assert closed(decisions.frame) == expected


@pytest.mark.parametrize("linked", ["A", "B"])
def test_a_per_well_internal_control_link_counts_from_either_side(linked):
    validated, rules, exp = small(scope="per_well",
                                  checks={"ntc_clean": {"on_fail": "withhold", "withholds": ["dependents"]}})
    declared = {linked: "I"}
    exp = exp.model_copy(update={"targets": [t.model_copy(update={"multiplexed_with": declared.get(t.target_id)})
                                             for t in exp.targets]})
    _, decisions, _ = apply_gate(validated, Verdicts.validate(pd.DataFrame([verdict(target="I")])), rules, exp=exp,
                                 rules_hash=HASH)
    assert closed(decisions.frame) == {("P1", linked)}


@pytest.mark.parametrize(("on_fail", "gate", "reviewed"), [("withhold", "closed", []),
                                                           ("review", "open", ["missing:ntc_clean:P1:I"])])
def test_a_missing_internal_control_verdict_follows_its_expectation_row(on_fail, gate, reviewed):
    rows = [{"role": "ntc", "target_role": "internal_control", "outcome": "undetermined", "verdict_code": "F",
             "on_fail": on_fail}]
    present = [verdict(plate=p, target=t, status="pass", vid=f"{p}{t}") for p, t in sorted(EVERY)]
    _, d, _, _ = run_small(present, expectations=rows, required=["ntc_clean"],
                           checks={"ntc_clean": {"on_fail": "withhold", "withholds": []}})
    here = d[d.plate_id == "P1"]
    assert list(here.gate) == [gate, gate]
    assert [list(r) for r in here.review_checks] == [reviewed, reviewed]


def test_a_check_the_rules_do_not_list_closes_its_own_pair():
    _, d, _, _ = run_small([verdict(check="no_rt_clean")])
    assert closed(d) == {("P1", "A")}


def test_an_expectation_row_adds_to_what_its_check_withholds():
    rows = [{"role": "ntc", "target_role": "analyte", "outcome": "undetermined", "verdict_code": "F",
             "withholds": ["plate"], "corrective_action": "Renew the reagents."}]
    _, d, rerun, _ = run_small([verdict()], expectations=rows)
    assert closed(d) == {("P1", "A"), ("P1", "B")}
    assert list(rerun.corrective_actions.iloc[0]) == ["Renew the reagents."]


# --- group scope ----------------------------------------------------------------------------------

GROUP = {"extraction_blank_clean": {"on_fail": "withhold", "withholds": [{"group_by": "batch"}]}}


def blank(**kw):
    return verdict(check="extraction_blank_clean", **kw)


def test_group_withholds_the_batch_on_every_plate_and_leaves_the_others_callable():
    gated, d, rerun, _ = run_small([blank(group=("batch", "E1"))], checks=GROUP)
    # S1 and S3 are in E1; S4 has no batch, so nobody knows it is clean. S1 is spelled s-1 in the sample list.
    assert withheld_samples(gated) == {("P1", "S1", "A"), ("P2", "S3", "A"), ("P2", "S4", "A")}
    by_pair = {(r.plate_id, r.target_id): (r.gate, list(r.withheld_samples), r.rerun_required) for r in d.itertuples()}
    assert by_pair[("P1", "A")] == ("open", ["S1"], True)
    assert by_pair[("P2", "A")] == ("closed", [], True)                  # every sample of the pair is withheld
    assert by_pair[("P1", "B")] == by_pair[("P2", "B")] == ("open", [], False)
    assert list(rerun.n_calls_withheld) == [1, 2]
    control = gated.frame.query("role == 'ntc' and plate_id == 'P1' and target_id == 'A'")
    assert list(control.gate) == ["open"]


@pytest.mark.parametrize("group", [None, ("operator", "E1")])
def test_an_unknown_group_withholds_the_target_everywhere(group):
    _, d, _, _ = run_small([blank(group=group)], checks=GROUP)
    assert closed(d) == {("P1", "A"), ("P2", "A")}


def test_each_group_verdict_is_grouped_by_its_own_attribute_only():
    checks = {"extraction_blank_clean": {"on_fail": "withhold",
                                         "withholds": [{"group_by": "batch"}, {"group_by": "operator"}]}}
    rows = [blank(group=("batch", "E2"), withholds=[{"group_by": "batch"}])]
    gated, d, _, _ = run_small(rows, checks=checks)
    assert closed(d) == set()
    assert withheld_samples(gated) == {("P1", "S2", "A"), ("P2", "S4", "A")}


def test_group_and_named_scopes_combine():
    checks = {"extraction_blank_clean": {"on_fail": "withhold", "withholds": ["this_target", {"group_by": "batch"}]}}
    gated, d, _, _ = run_small([blank(group=("batch", "E2"))], checks=checks)
    assert closed(d) == {("P1", "A")}
    assert withheld_samples(gated) == {("P1", "S1", "A"), ("P1", "S2", "A"), ("P2", "S4", "A")}


@pytest.mark.parametrize("value", ["e1", ""])
def test_a_group_value_no_sample_has_is_refused(value):
    with pytest.raises(SchemaViolation, match="no sample has batch"):
        run_small([blank(group=("batch", value))], checks=GROUP)


# --- review items ---------------------------------------------------------------------------------

@pytest.mark.parametrize(("row", "scope", "pairs"), [
    (verdict(check="specificity", target=None, on_fail="review"), "per_sample", {("P1", "A"), ("P1", "B")}),
    (verdict(check="specificity", plate=None, target=None, on_fail="review"), "per_sample", EVERY),
    (verdict(check="ipc_matrix_control", target="I", on_fail="review"), "per_sample", {("P1", "A"), ("P1", "B")}),
    (verdict(check="ipc_matrix_control", target="I", on_fail="review"), "per_well", {("P1", "A")}),
])
def test_a_failing_review_verdict_is_listed_on_every_pair_it_is_about(row, scope, pairs):
    _, d, rerun, _ = run_small([row], scope=scope)
    assert {(r.plate_id, r.target_id) for r in d.itertuples() if list(r.review_checks) == ["v1"]} == pairs
    assert closed(d) == set()
    assert {(r.section, r.plate_id, r.target_id) for r in rerun.itertuples()} == {("review", *p) for p in pairs}


def test_a_closed_pair_with_a_review_item_is_in_both_sections():
    _, _, rerun, _ = run_small([verdict(), verdict(vid="v2", on_fail="review")])
    assert [(r.section, r.plate_id, r.target_id, list(r.failing_verdict_ids)) for r in rerun.itertuples()] == [
        ("withheld", "P1", "A", ["v1"]), ("review", "P1", "A", ["v2"])]


# --- overrides ------------------------------------------------------------------------------------

def record(table: Verdicts, plate="P1", target="A", ids=("v1",), oid="O1", **changes):
    return {"override_id": oid, "plate_id": plate, "target_id": target, "verdict_ids": list(ids), "reason": REASON,
            "author": "tester", "timestamp": "2026-12-25T12:00:00Z", "verdict_table_sha256": table.sha256, **changes}


def test_an_override_needs_every_blocking_verdict_of_its_pair(loaded):
    _, _, _, table = gate_variant(loaded, "syn-core")
    f = table.frame
    here = f.scope.map(lambda s: s.get("plate_id") == "R06" and s.get("target_id") == "Po")
    ids = list(f[here & (f.status == "fail")].verdict_id)
    assert len(ids) == 2
    for named, gate in ((ids[:1], "closed"), (ids, "open_override")):
        gated, decisions, rerun, _ = gate_variant(loaded, "syn-core", [record(table, "R06", "Po", named)])
        row = decisions.frame.query("plate_id == 'R06' and target_id == 'Po'").iloc[0]
        assert row.gate == gate and list(row.override_ids) == ["O1"] and len(row.failing_checks) == 2
        assert row.rerun_required == (gate == "closed") and len(section(rerun)) == (4 if gate == "closed" else 3)
        pair = gated.frame.query("plate_id == 'R06' and target_id == 'Po'")
        assert set(pair.gate) == {gate} and set(pair.override_ids) == {("O1",)}


def test_an_override_waives_a_cascaded_verdict_for_one_pair_only():
    rows = [verdict(target=None)]
    _, _, _, table = run_small(rows)
    _, d, _, _ = run_small(rows, [record(table)])
    assert closed(d) == {("P1", "B")}
    assert d.query("plate_id == 'P1' and target_id == 'A'").gate.iloc[0] == "open_override"


def test_an_override_releases_a_group_withholding():
    rows = [blank(group=("batch", "E1"))]
    _, _, _, table = run_small(rows, checks=GROUP)
    gated, d, _, _ = run_small(rows, [record(table)], checks=GROUP)
    assert withheld_samples(gated) == {("P2", "S3", "A"), ("P2", "S4", "A")}
    assert d.query("plate_id == 'P1' and target_id == 'A'").gate.iloc[0] == "open_override"


@pytest.mark.parametrize("changes", [
    {"reason": "too short"}, {"reason": "short" + " " * 40}, {"author": "  "}, {"verdict_ids": ["deadbeef0000"]},
    {"verdict_ids": []}, {"verdict_table_sha256": "0" * 64}, {"verdict_table_sha256": None},
    {"verdict_ids": ["passed"]}, {"plate_id": "P2"}, {"timestamp": "yesterday, after lunch"},
])
def test_T_OVR_an_invalid_override_is_refused(changes):
    rows = [verdict(), verdict(vid="passed", target="B", status="pass")]
    _, _, _, table = run_small(rows)
    bad = {k: v for k, v in record(table, **changes).items() if v is not None}
    with pytest.raises(InvalidOverride):
        run_small(rows, [bad])


def test_duplicate_override_ids_and_missing_verdicts_cannot_open_a_pair():
    _, _, _, table = run_small([verdict()])
    with pytest.raises(InvalidOverride):
        run_small([verdict()], [record(table), record(table)])
    with pytest.raises(InvalidOverride):
        run_small([verdict()], [record(table, ids=["missing:positive_control:P1:A"])], required=["positive_control"])


def test_a_changed_verdict_table_makes_an_override_stale():
    _, _, _, table = run_small([verdict()])
    with pytest.raises(InvalidOverride, match="does not match"):
        run_small([verdict(), verdict(vid="v2", target="B", status="pass")], [record(table)])


@pytest.mark.parametrize("row", [
    {**verdict(), "rules_hash": "other"}, verdict(plate="P9"), verdict(target="Z"), verdict(withholds=[{"plate_id": "P2", "target_id": "A"}]),
    verdict(withholds=[{"scope": "everything"}]),
])
def test_a_verdict_table_of_another_run_is_refused(row):
    with pytest.raises(SchemaViolation):
        run_small([row])


def test_a_verdict_id_used_twice_is_refused():
    with pytest.raises(SchemaViolation):
        run_small([verdict(), verdict(target="B")])


# --- T-BYPASS at library level --------------------------------------------------------------------

def test_T_BYPASS_only_the_gate_makes_gated_observations(loaded):
    validated = loaded("syn-core")[2]
    gated, _, _, table = gate_variant(loaded, "syn-core")
    hollow = object.__new__(GatedObservations)
    for forbidden in (validated, validated.frame, gated.frame, object(), None, hollow):
        with pytest.raises(GateBypassError):
            require_gated(forbidden)
        with pytest.raises(GateBypassError):
            call(forbidden, rules=None, curve_fits=None, exp=None)
    for build in (lambda: GatedObservations(validated.frame), lambda: GatedObservations(gated.frame, object()),
                  lambda: type("Mine", (GatedObservations,), {})):
        with pytest.raises(GateBypassError):
            build()
    with pytest.raises(TypeError):
        ValidatedObservations(validated.frame, [])
    _, exp, _ = loaded("syn-core")
    for observations, verdicts in ((validated.frame, table), (validated, table.frame)):
        with pytest.raises(GateBypassError):
            apply_gate(observations, verdicts, exp.rules, exp=exp, rules_hash="x")
    assert require_gated(gated) is gated


def test_editing_the_returned_frame_does_not_open_a_closed_pair(loaded):
    gated = gate_variant(loaded, "syn-core")[0]
    frame = gated.frame
    frame["gate"] = "open"
    assert (gated.frame.gate == "closed").any()


def test_testing_helpers_run_the_real_gate():
    assert testing.gated_frame(30.0, testing.passing_verdicts()).frame.gate.tolist() == ["open"]
    failing = testing.passing_verdicts().frame.assign(status="fail")
    assert testing.gated_frame(30.0, Verdicts.validate(failing)).frame.gate.tolist() == ["closed"]


# --- plan 7.4: values flow from the profile, and the gate holds none ------------------------------

@pytest.mark.parametrize(("key", "value"), [("positive_cq_max", 30), ("control_amplification_cq_max", 30)])
def test_mutated_profile_values_change_the_decisions_and_still_agree(loaded, tmp_path, key, value):
    tool = load_tool(find_fixture_dir())
    tool.generate(tmp_path, variants=["syn-core"])
    descriptor = json.loads((VARIANTS / "syn-core" / "variant.json").read_text())
    mutated = copy.deepcopy(descriptor)
    mutated["rules"][key] = value
    plates = tmp_path / "syn-core" / "plates"
    run_oracle = tool._load("oracle").run_oracle
    before, after = (run_oracle(d, plates) for d in (descriptor, mutated))
    assert not before["gate_decisions"].equals(after["gate_decisions"])
    _, exp, _ = loaded("syn-core")
    _, decisions, _, table = gate_variant(loaded, "syn-core",
                                          verdicts=adapt(after["verdicts"], sha256_file(exp.rules_path)))
    assert as_oracle(decisions.frame, table) == expected_decisions(after["gate_decisions"])


def test_the_gate_holds_no_acceptance_value():
    package = Path(testing.__file__).parent
    for name in ("qc/gate.py", "model/overrides.py", "provenance/overrides.py", "cli/gate.py"):
        tree = ast.parse((package / name).read_text(encoding="utf-8"))
        literals = {n.value for n in ast.walk(tree)
                    if isinstance(n, ast.Constant) and type(n.value) in (int, float)}
        assert literals <= {0, 1, 2, 10, 100, -1}, name


# --- the commands ---------------------------------------------------------------------------------

@pytest.fixture
def folder(loaded, tmp_path):
    """variant -> (experiment.yaml, a folder with what `qc` leaves: observations.csv and verdicts.csv)."""
    def make(variant):
        path, exp, validated = loaded(variant)
        source = tmp_path / f"qc_{variant}"
        source.mkdir()
        write_table("observation", validated.frame, source / "observations.csv")
        write_table("verdict", adapt(oracle(variant, "verdicts"), sha256_file(exp.rules_path)),
                    source / "verdicts.csv")
        return path, source
    return make


def test_cqgate_gate_writes_the_decisions_the_rerun_list_and_the_manifest(folder, tmp_path):
    exp, source = folder("syn-core")
    out = tmp_path / "gate"
    assert cli("gate", str(exp), "--in", str(source), "--out", str(out)).returncode == 0
    decisions, rerun = pd.read_csv(out / "gate_decisions.csv"), pd.read_csv(out / "rerun_list.csv")
    rerun = section(rerun)
    assert set(zip(rerun.plate_id, rerun.target_id, strict=True)) == CLOSED_PAIRS
    assert (decisions.gate == "closed").sum() == 4 and rerun.reason_codes.map(codes).map(bool).all()
    manifest = json.loads((out / "run_manifest.json").read_text())
    assert manifest["gate"] == {"closed": 4, "open_override": 0, "rerun_list": "rerun_list.csv"}
    assert manifest["commands"][0]["exit_code"] == 0
    assert cli("gate", str(exp), "--in", str(source), "--out", str(out), "--fail-on-closed").returncode == 10
    assert (out / "gate_decisions.csv").is_file()
    assert json.loads((out / "run_manifest.json").read_text())["commands"][0]["exit_code"] == 10


def test_fail_on_closed_passes_when_nothing_is_closed(folder, tmp_path):
    exp, source = folder("syn-generic")
    proc = cli("gate", str(exp), "--in", str(source), "--out", str(tmp_path / "out"), "--fail-on-closed")
    assert proc.returncode == 0, proc.stderr
    assert json.loads((tmp_path / "out" / "run_manifest.json").read_text())["commands"][0]["exit_code"] == 0


def test_override_add_then_gate_opens_the_pair_until_the_verdicts_change(folder, tmp_path):
    exp, source = folder("syn-core")
    table = Verdicts.read(source / "verdicts.csv")
    ntc = [v for v, s, c, st in zip(table.frame.verdict_id, table.frame.scope, table.frame.check_id,
                                    table.frame.status, strict=True)
           if (s.get("plate_id"), s.get("target_id"), c, st) == ("R04", "Pf", "ntc_clean", "fail")]
    path = tmp_path / "overrides.yaml"
    add = ["override", "add", str(exp), "--in", str(source), "--plate", "R04", "--target", "Pf", "--verdict", ntc[0],
           "--author", "tester", "--overrides", str(path), "--reason"]
    assert cli(*add, "too short").returncode == 7 and not path.exists()
    assert cli(*add, REASON).returncode == 0
    saved = path.read_text()
    assert cli(*add, "short").returncode == 7 and path.read_text() == saved
    assert cli(*add, REASON).returncode == 0                                   # a second record is appended
    assert [r["override_id"] for r in yaml.safe_load(path.read_text())] == ["O1", "O2"]
    out = tmp_path / "gate"
    assert cli("gate", str(exp), "--in", str(source), "--overrides", str(path), "--out", str(out)).returncode == 0
    assert pd.read_csv(out / "gate_decisions.csv").query("plate_id == 'R04' and target_id == 'Pf'").gate.iloc[0] \
        == "open_override"
    manifest = json.loads((out / "run_manifest.json").read_text())
    assert [r["override_id"] for r in manifest["overrides"]] == ["O1", "O2"]
    changed = table.frame.iloc[1:]
    (source / "verdicts.csv").write_text(table_text("verdict", changed))
    proc = cli("gate", str(exp), "--in", str(source), "--overrides", str(path), "--out", str(out))
    assert proc.returncode == 7
    assert not (out / "gate_decisions.csv").exists()                           # no stale decisions left behind
    assert "override_id O1 from the overrides file" in proc.stderr and "override_id O2 from" in proc.stderr
    path.write_text("[]\n")
    assert cli("gate", str(exp), "--in", str(source), "--overrides", str(path), "--out", str(out)).returncode == 0


def test_T_OVR_invalid_override_file_exits_7_and_writes_nothing(folder, tmp_path):
    exp, source = folder("syn-core")
    table = Verdicts.read(source / "verdicts.csv")
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump([record(table, "R04", "Pf", ["deadbeef0000"])]))
    out = tmp_path / "out"
    assert cli("gate", str(exp), "--in", str(source), "--overrides", str(path), "--out", str(out)).returncode == 7
    assert not out.exists()


def test_gate_refuses_edited_observations_and_its_own_input_folder(folder, tmp_path):
    exp, source = folder("syn-core")
    assert cli("gate", str(exp), "--in", str(source), "--out", str(source)).returncode == 5
    observations = source / "observations.csv"
    observations.write_text(observations.read_text() + "\n")
    assert cli("gate", str(exp), "--in", str(source), "--out", str(tmp_path / "out")).returncode == 2


# --- rows and records the gate must not lose ------------------------------------------------------

@pytest.mark.parametrize("dropped", ["plate", "target"])
def test_observations_the_experiment_does_not_cover_are_refused_not_passed_as_open(loaded, dropped):
    _, exp, validated = loaded("syn-core")
    digest = sha256_file(exp.rules_path)
    frame = oracle("syn-core", "verdicts")
    if dropped == "plate":
        short = exp.model_copy(update={"plates": [p for p in exp.plates if p.plate_id != "R04"]})
        frame = frame[frame.plate_id != "R04"]
    else:
        short = exp.model_copy(update={"targets": [t for t in exp.targets if t.target_id != "Pf"]})
        frame = frame[frame.target_id != "Pf"]
    with pytest.raises(GateBypassError):
        apply_gate(validated, Verdicts.validate(adapt(frame, digest)), exp.rules, exp=short, rules_hash=digest)


def test_a_missing_internal_control_review_is_listed_on_the_pairs_that_lean_on_it():
    checks = {"ipc_matrix_control": {"on_fail": "review", "withholds": []}}
    rows = [{"role": "negative_matrix", "target_role": "internal_control", "outcome": "amplify", "verdict_code": "F"}]
    _, d, _, _ = run_small([verdict(check="other", status="pass")], checks=checks, expectations=rows,
                           required=["ipc_matrix_control"])
    assert {(r.plate_id, r.target_id): list(r.review_checks) for r in d.itertuples()} == {
        (p, t): [f"missing:ipc_matrix_control:{p}:I"] for p, t in EVERY}


def test_no_verdict_is_owed_for_an_internal_control_without_an_expectation_row():
    checks = {"ipc_matrix_control": {"on_fail": "withhold", "withholds": []}}
    _, d, rerun, _ = run_small([verdict(check="other", status="pass")], checks=checks, required=["ipc_matrix_control"])
    assert closed(d) == set() and rerun.empty


@pytest.mark.parametrize("text", ["[{override_id: O9}]\n", "  - override_id: O9\n"])
def test_appending_to_a_file_that_is_not_a_block_list_is_refused(tmp_path, text):
    path = tmp_path / "overrides.yaml"
    path.write_text(text)
    with pytest.raises(InvalidOverride):
        append_override(path, {"override_id": "O1"})
    assert path.read_text() == text


def test_appending_keeps_the_comments_of_a_file_without_records(tmp_path):
    path = tmp_path / "overrides.yaml"
    path.write_text("# who may sign: the bench lead\n")
    append_override(path, {"override_id": "O1"})
    assert path.read_text().startswith("# who may sign") and yaml.safe_load(path.read_text()) == [{"override_id": "O1"}]


def test_gate_leaves_another_commands_output_folder_alone(folder, tmp_path):
    exp, source = folder("syn-core")
    other = tmp_path / "ingest"
    assert cli("ingest", str(exp), "--out", str(other)).returncode == 0
    held = {p.name: p.read_bytes() for p in other.iterdir()}
    assert cli("gate", str(exp), "--in", str(source), "--out", str(other)).returncode == 5
    assert {p.name: p.read_bytes() for p in other.iterdir()} == held


# --- the real producer: `cqgate qc` verdicts, as written --------------------------------------------

def test_ingest_qc_gate_closes_the_pairs_the_oracle_closes_on_kind_two(tmp_path):
    exp = compile_config("syn-rtq-rel", tmp_path)
    run_dir, out = tmp_path / "run", tmp_path / "gate"
    for command in (["ingest", str(exp), "--out", str(run_dir)], ["qc", str(exp), "--in", str(run_dir)],
                    ["gate", str(exp), "--in", str(run_dir), "--out", str(out)]):
        proc = cli(*command)
        assert proc.returncode == 0, proc.stderr
    assert '""scope"": ""this_target""' in (run_dir / "verdicts.csv").read_text()
    table = Verdicts.read(run_dir / "verdicts.csv")
    decisions = read_table("gate_decision", out / "gate_decisions.csv")
    assert as_oracle(decisions, table) == expected_decisions(oracle("syn-rtq-rel", "gate_decisions"))


@pytest.mark.parametrize("spelled", ["E1", "E1 "])
def test_a_group_verdict_from_qc_withholds_that_batch_only(loaded, spelled):
    _, exp, validated = loaded("syn-core")
    rules = copy.deepcopy(exp.rules)
    rules["checks"]["extraction_blank_clean"]["withholds"] = [{"group_by": "batch"}]
    wells = pd.DataFrame(validated.validation)
    plate = wells[(wells.plate_id == "R04") & (wells.target_id == "Pm")]
    blanks = sorted(set(plate[plate.expected_role == "extraction_blank"].expected_sample_id))
    samples = sorted(set(plate[plate.expected_role == "sample"].expected_sample_id))
    batch = {**{s: "E2" for s in wells.expected_sample_id}, **{s: "E1" for s in [*blanks, *samples[::2]]}}
    batch[samples[0]] = spelled
    listed = pd.DataFrame({"sample_id": list(batch), "batch": list(batch.values())})
    changed = exp.model_copy(update={"rules": rules, "samples": listed})
    table = evaluate(validated, rules, changed)
    gated, _, _ = apply_gate(validated, table, rules, exp=changed, rules_hash=sha256_file(exp.rules_path))
    frame = gated.frame.query("role == 'sample' and plate_id == 'R04' and target_id == 'Pm'")
    group_ids = set(table.frame.verdict_id[table.frame.scope.map(lambda x: "group" in x)])
    assert group_ids
    by_group = frame.withheld_by.map(lambda ids: bool(group_ids & set(ids)))
    assert set(frame.sample_id[by_group]) == set(samples[::2])


def test_qc_group_verdict_without_a_group_closes_its_own_pair_only(loaded):
    _, exp, validated = loaded("syn-core")
    rules = copy.deepcopy(exp.rules)
    rules["checks"]["extraction_blank_clean"]["withholds"] = [{"group_by": "batch"}]
    wells = pd.DataFrame(validated.validation)
    blanks = set(wells[wells.expected_role == "extraction_blank"].expected_sample_id)
    ids = sorted(set(wells.expected_sample_id))
    listed = pd.DataFrame({"sample_id": ids, "batch": ["" if s in blanks else "E1" for s in ids]})
    changed = exp.model_copy(update={"rules": rules, "samples": listed})
    table = evaluate(validated, rules, changed)
    frame = table.frame
    ungrouped = frame[(frame.check_id == "extraction_blank_clean") & (frame.status == "not_evaluable")]
    assert len(ungrouped) and not any("group" in s for s in ungrouped.scope)
    _, decisions, _ = apply_gate(validated, table, rules, exp=changed, rules_hash=sha256_file(exp.rules_path))
    internal = {t.target_id for t in exp.targets if t.target_role == "internal_control"}
    listed_somewhere = 0
    for row in ungrouped.itertuples():
        hit = {(d.plate_id, d.target_id) for d in decisions.frame.itertuples() if row.verdict_id in d.failing_checks}
        listed_somewhere += len(hit)
        assert {p for p, _ in hit} <= {row.scope["plate_id"]}
        if row.scope["target_id"] not in internal:
            assert {t for _, t in hit} <= {row.scope["target_id"]}
    assert listed_somewhere


def test_a_group_by_configuration_passes_validation_and_goes_through_qc_and_gate(tmp_path):
    exp = compile_config("syn-core", tmp_path)
    doc = yaml.safe_load(exp.read_text())
    rules_path, samples = exp.parent / doc["rules"], exp.parent / doc["samples"]
    rules = yaml.safe_load(rules_path.read_text())
    rules["checks"]["extraction_blank_clean"]["withholds"] = [{"group_by": "batch"}]
    rules["qc"]["required_checks"].remove("curve_fit")
    rules_path.write_text(yaml.safe_dump(rules, sort_keys=False))
    listed = pd.read_csv(samples, dtype=str)
    listed["batch"] = ["E1" if i % 2 else "E2" for i in range(len(listed))]
    blank_row = pd.DataFrame([{"sample_id": "ExB_Pm", "sample_kind": "control", "batch": "E1"}])
    pd.concat([listed, blank_row]).to_csv(samples, index=False)
    run_dir, out = tmp_path / "run", tmp_path / "gate"
    for command in (["validate", str(exp)], ["ingest", str(exp), "--out", str(run_dir)],
                    ["qc", str(exp), "--in", str(run_dir)],
                    ["gate", str(exp), "--in", str(run_dir), "--out", str(out)]):
        proc = cli(*command)
        assert proc.returncode == 0, proc.stderr
    wells = read_table("well", run_dir / "wells.csv")
    here = wells[(wells.plate_id == "R03") & (wells.target_id == "Pm") & (wells.role == "sample")]
    in_batch = set(here.sample_id) & set(listed.sample_id[listed.batch == "E1"])
    assert in_batch and set(here.sample_id) - in_batch
    decisions = read_table("gate_decision", out / "gate_decisions.csv")
    (row,) = decisions[(decisions.plate_id == "R03") & (decisions.target_id == "Pm")].itertuples()
    assert (row.gate, set(row.withheld_samples)) == ("open", in_batch)
