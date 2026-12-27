"""The verdict framework: hand-computed truth tables (rule contracts 3 and 4), coverage and omitted wells."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest

from cqgate.model.types import Target
from cqgate.qc import controls, standards  # noqa: F401 - registration
from cqgate.qc.evaluation import Context, Well
from cqgate.qc.ipc import evaluate_ipc


def well(name: str, role: str, cq: float | None, sample: str = "", quantity: float | None = None,
         state: str | None = None) -> Well:
    state = state or ("no_signal" if cq is None else "amplified")
    return Well(name, role, sample or role, state, None if cq is None else Decimal(str(cq)), quantity)


def context(wells: list[Well], rows: list[dict], *, check: str = "control:matrix", withholds=("this_target",),
            samples: dict | None = None, excluded: list[Well] = (), on_fail: str = "withhold") -> Context:
    rules = {"expectations": rows, "checks": {check: {"on_fail": on_fail, "withholds": list(withholds)}},
             "qc": {"control_amplification_cq_max": 40}, "calling": {"positive_cq_max": 40}, "ipc": {"scope": "none"}}
    target = Target(target_id="A", reporter="FAM", chemistry="probe", target_role="analyte")
    return Context(rules, {"A": target}, {("P1", "A"): list(wells)}, {("P1", "A"): list(excluded)}, ["P1"],
                   samples or {})


def row(role: str, outcome: str, **more) -> dict:
    return {"role": role, "target_role": "analyte", "outcome": outcome, "verdict_code": f"FAIL_{role}", **more}


def only(ctx: Context, check: str):
    (finding,) = controls.evaluate_control(ctx, check, "P1", "A")
    return finding


# ------------------------------------------------------------------------------------------------ shift_le (rule 3)

REFERENCE = [well("A1", "reference", 24.1), well("A2", "reference", 24.3)]          # mean 24.2
SHIFT = [row("matrix", "shift_le", shift={"reference_role": "reference", "max_shift_cq": 1.5})]   # limit 25.7


@pytest.mark.parametrize("cq, status", [
    (25.2, "pass"), (25.7, "pass"),          # 1.0 and exactly 1.5 later
    (25.700001, "fail"), (26.0, "fail"),     # just over, and 1.8 later
    (20.0, "pass"),                          # earlier than the reference always passes
    (None, "fail"),                          # no amplification
])
def test_shift_le_truth_table(cq, status):
    finding = only(context([*REFERENCE, well("B1", "matrix", cq)], SHIFT), "control:matrix")
    assert finding.status == status
    assert finding.evidence == ([] if status == "pass" else ["B1"])
    assert finding.reason_code == ("" if status == "pass" else "FAIL_matrix")


def test_a_shift_at_the_limit_is_not_decided_by_binary_rounding():
    assert 21.8 - (20.2 + 20.4) / 2 > 1.5                                       # floats call this over the limit
    assert not controls.shift_exceeded(Decimal("21.8"), [Decimal("20.2"), Decimal("20.4")], Decimal("1.5"))


@pytest.mark.parametrize("reference", [[], [well("A1", "reference", None)]], ids=["no wells", "silent"])
def test_shift_le_without_an_amplified_reference_is_not_evaluable(reference):
    finding = only(context([*reference, well("B1", "matrix", 25.0)], SHIFT), "control:matrix")
    assert (finding.status, finding.reason_code) == ("not_evaluable", "NOT_EVALUABLE_no_reference")


# ------------------------------------------------------------------------------------- group-scoped key (rule 2)

BATCHES = {"blank_e1": {"batch": "E1"}, "blank_e2": {"batch": "E2"}, "blank_none": {"batch": ""}}
BLANK = [row("blank", "undetermined")]


def blanks(*wells: Well, withholds=({"group_by": "batch"},)):
    ctx = context(list(wells), BLANK, check="control:blank", withholds=withholds, samples=BATCHES)
    return controls.evaluate_control(ctx, "control:blank", "P1", "A")


@pytest.mark.parametrize("wells, expected", [
    # one contaminated blank: its batch, and only its evidence
    ([("A1", 36.0, "blank_e1"), ("A2", None, "blank_e2")], [("fail", "E1", ["A1"])]),
    # two contaminated batches: one verdict each, so neither is lost
    ([("A1", 36.0, "blank_e1"), ("A2", 37.0, "blank_e2")], [("fail", "E1", ["A1"]), ("fail", "E2", ["A2"])]),
    # a contaminated blank with no batch is not evaluable, beside the verdict of the known one
    ([("A1", 36.0, "blank_e1"), ("A2", 37.0, "blank_none")], [("fail", "E1", ["A1"]),
                                                              ("not_evaluable", None, ["A2"])]),
    # a clean blank carries no group
    ([("A1", None, "blank_e1")], [("pass", None, [])]),
    # amplification after the contamination cap does not fail the blank
    ([("A1", 40.001, "blank_e1")], [("pass", None, [])]),
])
def test_group_by_truth_table(wells, expected):
    findings = blanks(*(well(name, "blank", cq, sample) for name, cq, sample in wells))
    assert [(f.status, f.group and f.group["value"], f.evidence) for f in findings] == expected
    for finding in findings:
        if finding.group:
            assert finding.group["attribute"] == "batch" and finding.withholds == [{"group_by": "batch"}]


@pytest.mark.parametrize("wells", [[], [well("A1", "blank", 36.0, "blank_none")]], ids=["no wells", "no batch"])
def test_a_group_verdict_without_a_group_still_closes_its_own_pair(wells):
    (finding,) = blanks(*wells)
    assert finding.status == "not_evaluable" and {"scope": "this_target"} in finding.withholds


def test_group_by_and_named_scopes_combine_and_review_withholds_nothing():
    (finding,) = blanks(well("A1", "blank", 36.0, "blank_e1"), withholds=("this_target", {"group_by": "batch"}))
    assert finding.withholds == [{"scope": "this_target"}, {"group_by": "batch"}]
    review = context([well("A1", "blank", 36.0, "blank_e1")], BLANK, check="control:blank", on_fail="review",
                     withholds=({"group_by": "batch"},), samples=BATCHES)
    finding = only(review, "control:blank")
    assert (finding.status, finding.withholds, finding.group) == ("fail", [], None)


# ------------------------------------------------------------------------------- outcomes and aggregation

@pytest.mark.parametrize("aggregation, more, status", [
    ("all_wells", {}, "fail"), ("any_well", {}, "pass"),
    ("min_fraction", {"min_fraction": 0.5}, "pass"), ("min_fraction", {"min_fraction": 0.75}, "fail")])
def test_aggregation(aggregation, more, status):
    wells = [well("A1", "matrix", 25.0), well("A2", "matrix", None)]
    rows = [row("matrix", "amplify", aggregation=aggregation, **more)]
    assert only(context(wells, rows), "control:matrix").status == status


@pytest.mark.parametrize("cqs, status, reason", [
    ([30.0, 34.0], "pass", ""),                                   # median 32, both exactly 2 away
    ([30.0, 34.001], "fail", "FAIL_matrix_drift"),
    ([30.0, None], "fail", "FAIL_matrix"),
])
def test_window_around_the_plate_median(cqs, status, reason):
    wells = [well(f"A{i}", "matrix", cq) for i, cq in enumerate(cqs, start=1)]
    rows = [row("matrix", "within_window", window={"center": "plate_median", "half_width_cq": 2.0})]
    finding = only(context(wells, rows), "control:matrix")
    assert (finding.status, finding.reason_code) == (status, reason)


def test_a_window_without_a_data_source_never_passes():
    rows = [row("matrix", "within_window", window={"center": "reference_series", "half_width_cq": 2.0})]
    assert only(context([well("A1", "matrix", 25.0)], rows), "control:matrix").status == "not_evaluable"


# ------------------------------------------------------------------------------------------ omitted wells (L-2)

def test_an_omitted_well_is_not_evaluated_and_is_listed():
    ctx = context([well("A2", "matrix", None)], [row("matrix", "undetermined")],
                  excluded=[well("A1", "matrix", None, state="excluded")])
    finding = only(ctx, "control:matrix")
    assert (finding.status, finding.excluded) == ("pass", ["A1"])


def test_a_control_omitted_in_full_is_not_evaluable():
    ctx = context([], [row("matrix", "undetermined")], excluded=[well("A1", "matrix", None, state="excluded")])
    finding = only(ctx, "control:matrix")
    assert (finding.status, finding.reason_code, finding.excluded) == ("not_evaluable", "NOT_EVALUABLE_no_wells", ["A1"])


def test_a_level_omitted_in_full_is_a_missing_level():
    wells = [well("A1", "standard", 20.0, quantity=1000.0)]
    ctx = context(wells, [row("standard", "amplify")], check="standards_complete",
                  excluded=[well("B1", "standard", None, quantity=100.0, state="excluded")])
    ctx.rules["qc"]["standards_complete"] = {"min_replicates_amplified": 1, "routine_levels_required": "all"}
    (finding,) = standards.evaluate_standards(ctx, "standards_complete", "P1", "A")
    assert finding.status == "fail" and finding.observed["levels_short"] == [100.0]


@pytest.mark.parametrize("amplified, min_replicates, min_levels, short, enough", [
    ({10.0: 2, 100.0: 2}, 2, 2, [], True),
    ({10.0: 1, 100.0: 2}, 2, 2, [10.0], False),
    ({10.0: 1, 100.0: 1}, 1, 3, [], False),
])
def test_missing_levels(amplified, min_replicates, min_levels, short, enough):
    assert standards.missing_levels({10.0, 100.0}, amplified, min_replicates, min_levels) == (short, enough)


# ------------------------------------------------------------------------------------------------- IPC flags

@pytest.mark.parametrize("scope, keys", [
    ("per_sample", [("s1", "", False), ("s2", "", True)]),
    ("per_well", [("s1", "A1", True), ("s1", "A2", False), ("s2", "A3", True)]),
    ("per_plate", [("", "", False)]),
    ("none", []),
])
def test_ipc_flags_by_scope(scope, keys):
    wells = [well("A1", "sample", 25.0, "s1"), well("A2", "sample", 33.0, "s1"), well("A3", "sample", 32.0, "s2")]
    ic = Target(target_id="IC", reporter="Cy5", chemistry="probe", target_role="internal_control")
    ctx = context([], [])
    ctx.targets, ctx.wells, ctx.excluded = {"IC": ic}, {("P1", "IC"): wells}, {}
    ctx.rules["ipc"] = {"scope": scope, "ipc_cq_max": 32}
    assert [(r["sample_id"], r["well"], r["ipc_pass"]) for r in evaluate_ipc(ctx)] == keys


@pytest.mark.parametrize("scope, partner", [("per_sample", None), ("per_well", "A")])
def test_a_sample_without_internal_control_wells_has_a_failing_flag(scope, partner):
    ic = Target(target_id="IC", reporter="Cy5", chemistry="probe", target_role="internal_control",
                multiplexed_with=partner)
    ctx = context([well("A1", "sample", 25.0, "s1"), well("A2", "sample", 25.0, "s2")], [])
    ctx.targets["IC"] = ic
    ctx.wells[("P1", "IC")] = [well("A1", "sample", 25.0, "s1")]
    ctx.rules["ipc"] = {"scope": scope, "ipc_cq_max": 32}
    assert [(r["sample_id"], r["ipc_pass"]) for r in evaluate_ipc(ctx)] == [("s1", True), ("s2", False)]


@pytest.mark.parametrize("scope, expected", [
    ("per_sample", [("P1", "IC1", "s1", True), ("P1", "IC1", "s2", False), ("P2", "IC2", "s3", True)]),
    ("per_plate", [("P1", "IC1", "", True), ("P2", "IC2", "", True)]),
])
@pytest.mark.parametrize("shared", [False, True])
def test_ipc_flags_stay_with_the_internal_control_of_their_duplex(scope, expected, shared):
    def target(name: str, kind: str, partner: str) -> Target:
        return Target(target_id=name, reporter="FAM", chemistry="probe", target_role=kind, multiplexed_with=partner)

    ctx = context([], [])
    ctx.targets = {t: target(t, "analyte", ic) for t, ic in (("A", "IC1"), ("B", "IC2"))}
    ctx.targets |= {ic: target(ic, "internal_control", t) for ic, t in (("IC1", "A"), ("IC2", "B"))}
    first = [well("A1", "sample", 25.0, "s1"), well("A2", "sample", 25.0, "s2")]
    second = [well("B1", "sample", 25.0, "s3")]
    other = "P1" if shared else "P2"
    ctx.plates = list(dict.fromkeys(["P1", other]))
    ctx.wells = {("P1", "A"): first, ("P1", "IC1"): first[:1], (other, "B"): second, (other, "IC2"): second}
    ctx.excluded = {}
    ctx.rules["ipc"] = {"scope": scope, "ipc_cq_max": 32}
    got = [(r["plate_id"], r["target_id"], r["sample_id"], r["ipc_pass"]) for r in evaluate_ipc(ctx)]
    assert got == [(other if plate == "P2" else plate, *rest) for plate, *rest in expected]


@pytest.mark.parametrize("omitted, amplified, expected", [
    # a silent level: one verdict for the batch of its wells
    ([], [well("A2", "standard", None, "blank_e1", quantity=100.0)], [("fail", "E1", ["A2"])]),
    # a level omitted in full has no well to take a group from
    ([well("A2", "standard", None, quantity=100.0, state="excluded")], [], [("not_evaluable", None, [])]),
])
def test_a_failing_standard_series_never_loses_its_group_scoped_verdict(omitted, amplified, expected):
    ctx = context([well("A1", "standard", 20.0, "blank_e1", quantity=1000.0), *amplified],
                  [row("standard", "amplify")], check="standards_complete", excluded=omitted,
                  withholds=({"group_by": "batch"},), samples=BATCHES)
    ctx.rules["qc"]["standards_complete"] = {"min_replicates_amplified": 1, "routine_levels_required": "all"}
    findings = standards.evaluate_standards(ctx, "standards_complete", "P1", "A")
    assert [(f.status, f.group and f.group["value"], f.evidence) for f in findings] == expected
    assert all(f.withholds for f in findings)
    assert findings[0].group or {"scope": "this_target"} in findings[0].withholds


def test_a_withholding_verdict_that_names_no_scope_closes_its_own_pair():
    finding = only(context([well("A1", "matrix", 25.0)], [row("matrix", "undetermined")], withholds=()),
                   "control:matrix")
    assert (finding.status, finding.withholds) == ("fail", [{"scope": "this_target"}])


def test_control_roles_outside_the_row_are_not_judged():
    ctx = context([well("A1", "matrix", 25.0)], [])
    assert controls.evaluate_control(ctx, "control:matrix", "P1", "A") == []
    assert controls.applies(SimpleNamespace(is_internal=lambda _: True), "matrix_negative", "A") is None
