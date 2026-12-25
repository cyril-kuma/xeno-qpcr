"""Design 8.3: the 11 injected failures F01a..F08 as regression tests on the synthetic fixture.

Each test asserts the SPECIFIC verdict for its failure, not only the plate-level gate. All are strict-xfail
stubs in Phase 0 and are converted by Phase 2.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd
import pytest
import yaml

from ._support import Results, acceptance, codes, run_package


def _call(r: Results, plate: str, sample: str, target: str) -> pd.Series:
    c = r.calls
    return c[(c.plate_id == plate) & (c.sample_id == sample) & (c.target_id == target)].iloc[0]


@acceptance("T-F01a", 2)
def test_T_F01a_inhibition_no_parasite_dna(core: Results):
    for target in ("Pf", "Pm", "Po"):
        row = _call(core, "R03", "SYN_013", target)
        assert row.call == "invalid"
        assert "ipc_fail_negative_invalid" in codes(row.reasons)
        assert row.call != "negative"
    spec = core.specimens
    assert spec[(spec.plate_id == "R03") & (spec.sample_id == "SYN_013")].result.iloc[0] == "indeterminate"


@acceptance("T-F01b", 2)
def test_T_F01b_inhibition_with_positive(core: Results):
    pf = _call(core, "R03", "SYN_014", "Pf")
    assert pf.call == "positive" and pf.tier == "standard"
    assert pf.cq == pytest.approx(29.03, abs=0.5)
    assert "positive_ipc_fail_stands" in codes(pf.reasons)
    for target in ("Pm", "Po"):
        assert _call(core, "R03", "SYN_014", target).call == "invalid"
    spec = core.specimens
    assert spec[(spec.plate_id == "R03") & (spec.sample_id == "SYN_014")].result.iloc[0] == "detected"


@acceptance("T-F02a", 2)
def test_T_F02a_ntc_contamination(core: Results, tmp_path):
    v = core.verdict("ntc_clean", "R04", "Pf", "fail")
    assert len(v) == 1 and v.iloc[0].reason_code == "FAIL_ntc_contamination"
    assert codes(v.iloc[0].evidence_wells) == ["A3"]
    assert core.gate_of("R04", "Pf") == "closed"
    pair = core.calls[(core.calls.plate_id == "R04") & (core.calls.target_id == "Pf")]
    assert len(pair) == 12 and (pair.call == "withheld").all()          # plan truth: 8 POS + 4 NEG withheld
    assert not pair.call.isin(["positive", "negative"]).any()
    rerun = core.rerun
    assert ((rerun.plate_id == "R04") & (rerun.target_id == "Pf")).any()


@acceptance("T-F02b", 2)
def test_T_F02b_extraction_blank_contamination(core: Results):
    v = core.verdict("extraction_blank_clean", "R04", "Pm", "fail")
    assert len(v) == 1 and v.iloc[0].reason_code == "FAIL_extraction_contamination"
    assert codes(v.iloc[0].evidence_wells) == ["C7"]
    assert core.gate_of("R04", "Pm") == "closed"
    pair = core.calls[(core.calls.plate_id == "R04") & (core.calls.target_id == "Pm")]
    assert len(pair) == 12 and (pair.call == "withheld").all()          # plan truth: 1 POS + 11 NEG withheld
    assert core.gate_of("R04", "Po") == "open"


@acceptance("T-F03a", 2)
def test_T_F03a_outlier_standard_replicate(core: Results):
    curve = core.curves[(core.curves.plate_id == "R02") & (core.curves.target_id == "Pf")].iloc[0]
    assert curve.r2 == pytest.approx(0.99076, abs=5e-4)
    assert curve.slope == pytest.approx(-3.3227, abs=5e-3)
    assert curve.efficiency_pct == pytest.approx(99.97, abs=0.1)
    assert len(core.verdict("curve_fit", "R02", "Pf", "pass")) == 1
    disp = core.verdict("replicate_dispersion", "R02", "Pf", "fail")
    assert len(disp) == 1 and disp.iloc[0].on_fail == "review"
    assert codes(disp.iloc[0].evidence_wells) == ["D2"]
    observed = [float(x) for x in re.findall(r"\d+\.\d+", str(disp.iloc[0].observed))]
    assert any(x == pytest.approx(1.925, abs=1e-3) for x in observed)
    assert core.gate_of("R02", "Pf") == "open"
    pair = core.calls[(core.calls.plate_id == "R02") & (core.calls.target_id == "Pf")]
    assert len(pair) == 12 and not (pair.call == "withheld").any()


@acceptance("T-F03a", 3)
def test_T_F03a_report_lists_the_review_item(core: Results):
    review_section = [s for s in core.text("report.md").split("\n## ") if s.lower().startswith("review items")]
    assert review_section and "R02" in review_section[0]


@acceptance("T-F03b", 2)
def test_T_F03b_inter_plate_replicate_discordance(core: Results):
    p = core.pairs
    p = p[p.sample_id == "SYN_020"].set_index("target_id")
    assert len(p) == 3
    assert p.loc["Pf", "status"] == "discordant"
    assert (p.loc["Pf", "call_a"], p.loc["Pf", "call_b"]) == ("positive", "negative")
    assert p.loc["Pm", "status"] == "not_assessable"        # R05 x Pm is closed by F04
    assert p.loc["Po", "status"] == "concordant"


@acceptance("T-F04", 2)
def test_T_F04_failed_standard_curve(core: Results):
    curve = core.curves[(core.curves.plate_id == "R05") & (core.curves.target_id == "Pm")].iloc[0]
    assert curve.slope == pytest.approx(-3.9100, abs=0.005)
    assert curve.r2 == pytest.approx(0.9536, abs=0.0005)
    assert curve.efficiency_pct == pytest.approx(80.20, abs=0.1)
    v = core.verdict("curve_fit", "R05", "Pm", "fail")
    assert len(v) == 1
    assert {"FAIL_curve_r2", "FAIL_curve_slope", "FAIL_curve_efficiency"} <= set(codes(v.iloc[0].reason_code))
    assert core.gate_of("R05", "Pm") == "closed"
    pair = core.calls[(core.calls.plate_id == "R05") & (core.calls.target_id == "Pm")]
    assert len(pair) == 12 and (pair.call == "withheld").all()          # plan truth: 2 POS + 10 NEG withheld
    assert core.gate_of("R05", "Pf") == "open" and core.gate_of("R05", "Po") == "open"


@acceptance("T-F05", 2)
def test_T_F05_positive_control_dropout(core: Results):
    v = core.verdict("positive_control", "R06", "Po", "fail")
    assert len(v) == 1 and v.iloc[0].reason_code == "FAIL_positive_no_amplification"
    assert codes(v.iloc[0].evidence_wells) == ["H9"]


@acceptance("T-F06", 2)
def test_T_F06_dead_ipc_in_one_matrix_control(core: Results):
    v = core.verdict("ipc_matrix_control", "R03", "IPC", "fail")
    assert len(v) == 1 and v.iloc[0].on_fail == "review"
    assert codes(v.iloc[0].evidence_wells) == ["H2"]
    for target in ("Pf", "Pm", "Po"):
        assert core.gate_of("R03", target) == "open"
    others = core.verdicts[(core.verdicts.check_id == "ipc_matrix_control") & (core.verdicts.status == "fail")]
    assert len(others) == 1                                             # no false IPC-channel fails (legacy: 27)


@acceptance("T-F06", 3)
def test_T_F06_report_lists_the_review_item(core: Results):
    review_section = [s for s in core.text("report.md").split("\n## ") if s.lower().startswith("review items")]
    assert review_section and "ipc_matrix_control" in review_section[0]


@acceptance("T-F07", 2)
def test_T_F07_host_cross_reactivity(core: Results):
    v = core.verdict("matrix_negative", "R06", "Po", "fail")
    assert len(v) == 1 and v.iloc[0].reason_code == "FAIL_host_cross_reactivity"
    assert codes(v.iloc[0].evidence_wells) == ["G10"]
    assert float(v.iloc[0].observed_cq) == pytest.approx(37.4, abs=0.05)     # <= 40, so it counts


@acceptance("T-F05+F07", 2)
def test_T_F05_F07_overlap_and_override(core: Results, tmp_path):
    fails = core.verdicts[(core.verdicts.plate_id == "R06") & (core.verdicts.target_id == "Po")
                          & (core.verdicts.status == "fail")]
    assert len(fails) == 2 and (fails.on_fail == "withhold").all()
    assert core.gate_of("R06", "Po") == "closed"
    pair = core.calls[(core.calls.plate_id == "R06") & (core.calls.target_id == "Po")]
    assert len(pair) == 12 and (pair.call == "withheld").all()          # plan truth: 1 POS + 11 NEG withheld

    ids = list(fails.verdict_id)
    r1 = _run_waiving(core, tmp_path / "partial", "O1", ids[:1])
    assert r1.gate_of("R06", "Po") == "closed"                          # naming only one verdict is not enough

    r2 = _run_waiving(core, tmp_path / "full", "O2", ids)
    assert r2.gate_of("R06", "Po") == "open_override"
    pair2 = r2.calls[(r2.calls.plate_id == "R06") & (r2.calls.target_id == "Po")]
    assert not (pair2.call == "withheld").any() and pair2.override_ids.notna().all()
    assert "O2" in str(r2.manifest["overrides"])


@acceptance("T-F05+F07", 3)
def test_T_F05_F07_report_lists_the_override(core: Results, tmp_path):
    fails = core.verdicts[(core.verdicts.plate_id == "R06") & (core.verdicts.target_id == "Po")
                          & (core.verdicts.status == "fail")]
    assert "O2" in _run_waiving(core, tmp_path / "full", "O2", list(fails.verdict_id)).text("report.md")


def _run_waiving(core: Results, out: Path, override_id: str, verdict_ids: list[str]) -> Results:
    record = {"override_id": override_id, "plate_id": "R06", "target_id": "Po", "verdict_ids": verdict_ids,
              "reason": "Both control wells re-read by the operator; the dropout and the cross-reactive well are documented.",
              "author": "tester", "timestamp": "2026-12-25T12:00:00Z",
              "verdict_table_sha256": core.verdict_table_sha256}
    out.mkdir()
    path = out / "overrides.yaml"
    path.write_text(_yaml([record]))
    return run_package("syn-core", out, overrides=path)


@acceptance("T-F08", 2)
def test_T_F08_inter_assay_bleed(tmp_path):
    r = run_package("syn-core+composition", tmp_path)
    v = r.verdicts[(r.verdicts.check_id == "specificity") & (r.verdicts.plate_id == "V01")]
    assert len(v) == 1 and v.iloc[0].status == "fail" and v.iloc[0].reason_code == "cross_reactive"
    rel = json_cell(v.iloc[0].observed)["relations"]
    assert [(x["from"], x["to"]) for x in rel] == [("Pf", "Pm")]        # exactly one off-target relation
    assert codes(v.iloc[0].evidence_wells) == ["E7"]
    assert "IPC" not in str(rel)                                        # the IPC channel is not cited
    assert "G1" in v.iloc[0].message                                    # declared_relation annotation, no suppression
    assert all(r.gate_of("V01", t) == "open" for t in ("Pf", "Pm", "Po"))


def json_cell(cell):
    return json.loads(cell) if isinstance(cell, str) else cell


def _yaml(records: list[dict]) -> str:
    return yaml.safe_dump(records, sort_keys=False)
