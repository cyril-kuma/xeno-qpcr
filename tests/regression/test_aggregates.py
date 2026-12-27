"""Design 8.3 aggregate invariants on syn-core (T-GATE-1, T-GATE-2, T-CLOSED-SET, T-INV-1, T-IPC-0, T-CURVE, T-LOW)."""

from __future__ import annotations

import pandas as pd
import pytest
import yaml

from ._support import CLOSED_PAIRS, Results, acceptance, assert_curves_match, codes, run_package, truth


@acceptance("T-GATE-1", 2)
def test_T_GATE_1_withheld_rows(core: Results):
    c = core.calls
    assert len(c) == 252
    assert (c.call == "withheld").sum() == 48
    for plate, target in CLOSED_PAIRS:
        pair = c[(c.plate_id == plate) & (c.target_id == target)]
        assert len(pair) == 12 and (pair.call == "withheld").all()
        assert not pair.call.isin(["positive", "negative"]).any()
    open_rows = c[[(p, t) not in CLOSED_PAIRS for p, t in zip(c.plate_id, c.target_id, strict=True)]]
    assert not (open_rows.call == "withheld").any()


@acceptance("T-GATE-2", 2)
def test_T_GATE_2_open_row_counts(core: Results):
    c = core.calls
    open_rows = c[c.call != "withheld"]
    assert len(open_rows) == 204
    assert open_rows.call.value_counts().to_dict() == {"negative": 161, "positive": 30, "invalid": 13}
    plan = truth("syn-core", "expected_calls_plan_v21")
    in_closed = plan[plan.plate_target_should_be_withheld.notna() & (plan.plan_v21_call == "POS")]
    assert in_closed.groupby(["plate", "target"]).size().to_dict() == {
        ("R04", "Pf"): 8, ("R04", "Pm"): 1, ("R05", "Pm"): 2, ("R06", "Po"): 1}
    emitted = set(zip(open_rows[open_rows.call == "positive"].plate_id, open_rows[open_rows.call == "positive"].sample_id,
                      open_rows[open_rows.call == "positive"].target_id, strict=True))
    assert not any((r.plate, r.sample_name, r.target) in emitted for r in in_closed.itertuples())


@acceptance("T-CLOSED-SET", 2)
def test_T_CLOSED_SET(core: Results):
    g = core.gate
    assert set(zip(g[g.gate == "closed"].plate_id, g[g.gate == "closed"].target_id, strict=True)) == CLOSED_PAIRS
    v = core.verdicts
    fails = v[v.status == "fail"]
    withhold = {(r.check_id, r.plate_id, r.target_id) for r in fails[fails.on_fail == "withhold"].itertuples()}
    assert withhold == {("ntc_clean", "R04", "Pf"), ("extraction_blank_clean", "R04", "Pm"), ("curve_fit", "R05", "Pm"),
                        ("positive_control", "R06", "Po"), ("matrix_negative", "R06", "Po")}
    review = {(r.check_id, r.plate_id, r.target_id) for r in fails[fails.on_fail == "review"].itertuples()}
    assert review == {("replicate_dispersion", "R02", "Pf"), ("replicate_dispersion", "R05", "Pm"),
                      ("ipc_matrix_control", "R03", "IPC")}
    # plus the specificity fail on V01 exists only once the composition is declared (syn-core+composition, T-F08)


@acceptance("T-INV-1", 2)
def test_T_INV_1_invalid_and_withheld_never_negative(core: Results):
    c = core.calls
    per_target = c.groupby("target_id").call.value_counts().unstack(fill_value=0)
    assert per_target.get("negative", 0).sum() == 161            # invalid (13) and withheld (48) are not merged in


@acceptance("T-INV-1", 3)
def test_T_INV_1_report_summary_prints_four_states(core: Results):
    summary = core.text("report.md")
    for state in ("positive", "negative", "invalid", "withheld"):
        assert state in summary


@acceptance("T-IPC-0", 2)
def test_T_IPC_0_no_false_ipc_channel_fails(core: Results):
    v = core.verdicts
    ipc = v[(v.target_id == "IPC") & (v.status == "fail")]
    assert len(ipc) == 1 and ipc.iloc[0].plate_id == "R03"       # total IPC-channel fails = 1 (F06); clean plates 0


@acceptance("T-CURVE", 2)
def test_T_CURVE_all_21_fits(core: Results):
    assert len(core.curves) == 21
    assert_curves_match(core.curves, "syn-core")


@acceptance("T-LOW", 2)
def test_T_LOW_boundary_table_and_fixture_case(tmp_path):
    from cqgate.calling.engine import call
    from cqgate.testing import gated_frame, passing_verdicts

    table = [(37.999, "positive", "standard"), (38.000, "positive", "standard"), (38.001, "positive", "low_level"),
             (40.000, "positive", "low_level"), (40.001, "negative", None)]
    for cq, want_call, want_tier in table:
        gated = gated_frame(cq=cq, verdicts=passing_verdicts())
        row = call(gated, rules=None, curve_fits=None, exp=None).iloc[0]
        assert row.call == want_call and (row.tier if isinstance(row.tier, str) else None) == want_tier
        if cq > 40:
            assert "cq_above_cutoff" in codes(row.reasons)
    # on the fixture the only Cq in (38, 40] is SYN_058 Pf on R04 (38.316): closed by default, low_level under override
    plan = truth("syn-core", "expected_calls_plan_v21")
    window = plan[(plan.true_ct > 38) & (plan.true_ct <= 40)]
    assert list(zip(window.plate, window.sample_name, window.target, strict=True)) == [("R04", "SYN_058", "Pf")]
    assert window.true_ct.iloc[0] == pytest.approx(38.316, abs=1e-3)
    assert pd.notna(window.plate_target_should_be_withheld.iloc[0])

    core = run_package("syn-core", tmp_path / "base")
    ntc = core.verdict("ntc_clean", "R04", "Pf", "fail").iloc[0]
    record = {"override_id": "O1", "plate_id": "R04", "target_id": "Pf", "verdict_ids": [ntc.verdict_id],
              "reason": "NTC well re-read by the operator; the contamination is documented and accepted.",
              "author": "tester", "timestamp": "2026-12-25T12:00:00Z",
              "verdict_table_sha256": core.verdict_table_sha256}
    overrides = tmp_path / "overrides.yaml"
    overrides.write_text(yaml.safe_dump([record]))
    c = run_package("syn-core", tmp_path / "waived", overrides=overrides).calls
    row = c[(c.plate_id == "R04") & (c.sample_id == "SYN_058") & (c.target_id == "Pf")].iloc[0]
    assert row.call == "positive" and row.tier == "low_level" and "O1" in codes(row.override_ids)
