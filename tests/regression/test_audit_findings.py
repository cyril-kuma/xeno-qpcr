"""Design 8.4: the five audit findings (S-01..S-05) as regression tests, plus T-BYPASS and T-WORD."""

from __future__ import annotations

import re
import shutil

import pytest

from ._support import (
    CLOSED_PAIRS,
    Results,
    acceptance,
    assert_curves_match,
    cli,
    codes,
    compile_config,
    converted,
    edit_workbook,
    oracle,
    run_config,
    run_package,
    set_data_root,
)

LEGACY_WORDS = ["2026" + "1001", "Six specimens", "Anopheles", "Plasmodium", "mosquito", "blood meal", "three channels"]


@acceptance("T-S01", 2)
def test_T_S01_qc_reported_not_enforced(core: Results):
    c = core.calls
    for plate, target in CLOSED_PAIRS:
        pair = c[(c.plate_id == plate) & (c.target_id == target)]
        assert not pair.call.isin(["positive", "negative"]).any()   # the legacy pipeline emitted 11 positives here
    assert (c.call == "withheld").sum() == 48
    assert len(core.rerun) == 4


@acceptance("T-S01", 3)
def test_T_S01_report_lists_closed_pairs_with_reason_codes(core: Results):
    section3 = [s for s in core.text("report.md").split("\n## ") if s.lower().startswith("gate and re-run")][0]
    for plate, target in CLOSED_PAIRS:
        assert plate in section3 and target in section3
    v = oracle("syn-core", "verdicts")
    for cell in v[(v.status == "fail") & (v.on_fail == "withhold")].reason_code:
        for code in codes(cell):
            assert code in section3, code


@acceptance("T-BYPASS", 2)
def test_T_BYPASS_gate_cannot_be_skipped(core: Results, tmp_path):
    from cqgate.calling.engine import GateBypassError, call
    from cqgate.qc.gate import GatedObservations
    from cqgate.testing import validated_observations

    validated = validated_observations("syn-core")
    for forbidden in (validated, validated.frame, object()):
        with pytest.raises(GateBypassError):
            call(forbidden, rules=None, curve_fits=None, exp=None)
    with pytest.raises(GateBypassError):
        call(GatedObservations(validated.frame), rules=None, curve_fits=None, exp=None)    # hand-built
    edited = shutil.copytree(core.root, tmp_path / "edited")
    gated = edited / "gated_observations.csv"
    gated.write_text(gated.read_text() + "\n")                             # break gate_manifest_sha256
    proc = cli("call", str(core.exp), "--gated", str(edited), "--out", str(tmp_path / "called"))
    assert proc.returncode == 8


@acceptance("T-S02", 2)
def test_T_S02_clean_requires_evidence(tmp_path):
    r = run_package("syn-s02", tmp_path)
    v = r.verdicts[(r.verdicts.check_id == "specificity") & (r.verdicts.plate_id == "V01")].iloc[0]
    assert v.status == "not_evaluable" and v.reason_code == "insufficient_evidence"
    observed = str(v.observed)
    assert "host_negative" in observed and "own_positive" in observed        # missing counts per target
    text = r.all_output_text()
    assert not re.search(r"(?<![A-Za-z_])clean(?![A-Za-z_])", text, flags=re.IGNORECASE)   # no `clean` verdict word
    assert "negative in all three channels" not in text
    targets = set(r.calls.target_id)
    assert targets == {"Pf", "Pm", "Po"}                                      # channels equal the config's targets
    two = run_package("syn-generic", tmp_path / "two")
    assert set(two.calls.target_id) == {"A", "B"}                             # a 2-target config prints two
    assert "three channels" not in two.all_output_text()


@acceptance("T-S03", 2)
def test_T_S03_curve_qc_without_vendor_stats(tmp_path):
    r = run_package("syn-s03", tmp_path)                                      # exits 0, no KeyError
    assert len(r.curves) == 21
    assert_curves_match(r.curves, "syn-s03")
    cross = r.verdicts[r.verdicts.check_id == "vendor_crosscheck"]
    assert len(cross) == 21 and (cross.status == "pass").all() and cross.observed.astype(str).str.contains("null|None|nan").all()
    r_core = run_package("syn-core", tmp_path / "core")
    diffs = r_core.curves.filter(like="vendor_diff")
    assert len(diffs) == 21 and diffs.shape[1] and diffs.notna().all().all()
    for column, tolerance in {"vendor_diff_slope": 0.005, "vendor_diff_intercept": 0.05, "vendor_diff_r2": 0.001,
                              "vendor_diff_efficiency_pct": 0.1}.items():
        assert (diffs[column].abs() <= tolerance).all(), column                # each reported, none exceeds its tol


@converted("T-S04", 1)
def test_T_S04_well_state_unit():
    from cqgate.io.adapters import quantstudio_xlsx
    from cqgate.qc.well_state import assign_states

    raw = _raw_row(amp_status="No Amp", ct=22.71)
    obs = assign_states(raw, vocab=quantstudio_xlsx.vocabulary(), n_cycles=45).iloc[0]
    assert obs.state == "no_signal" and obs.cq != obs.cq and obs.cq_vendor == 22.71    # cq is null, vendor kept


@acceptance("T-S04", 2)
def test_T_S04_one_definition_of_amplified_on_fixture(tmp_path):
    r = run_package("syn-s04", tmp_path)
    assert len(r.verdict("ntc_clean", "R01", "Pm", "pass")) == 1
    assert not ((r.calls.plate_id == "R01") & (r.calls.cq == 22.71)).any()

    def ntc_pm(ws, column, value):
        h = {ws.cell(47, j).value: j for j in range(1, ws.max_column + 1)}
        row = next(i for i in range(48, ws.max_row + 1)
                   if ws.cell(i, h["Well Position"]).value == "A7" and ws.cell(i, h["Target Name"]).value == "Pm")
        ws.cell(row, h[column], value)

    def silent_specimen(ws, value):
        h = {ws.cell(47, j).value: j for j in range(1, ws.max_column + 1)}
        row = next(i for i in range(48, ws.max_row + 1) if ws.cell(i, h["Task"]).value == "UNKNOWN"
                   and ws.cell(i, h["Target Name"]).value != "IPC" and ws.cell(i, h["Amp Status"]).value == "No Amp")
        ws.cell(row, h["CT"], value)

    def rerun_with(name, edit):
        plates = edit_workbook("syn-s04", "SYNTHETIC_18S_qPCR_R01.xlsx", tmp_path / name, edit)
        exp = compile_config("syn-s04", tmp_path / name)
        set_data_root(exp, plates)
        return run_config(exp, tmp_path / name / "results")

    amplified = rerun_with("amp", lambda ws: ntc_pm(ws, "Amp Status", "Amp"))
    assert len(amplified.verdict("ntc_clean", "R01", "Pm", "fail")) == 1
    for name, edit in (("control", lambda ws: ntc_pm(ws, "CT", 12.0)),        # both wells stay No Amp
                       ("specimen", lambda ws: silent_specimen(ws, 12.0))):
        perturbed = rerun_with(name, edit)
        for column in ("call", "cq"):
            assert perturbed.calls[column].equals(r.calls[column])
        assert perturbed.verdicts.status.equals(r.verdicts.status)
    # static contract: controls, specificity, ipc and the calling engine never read vendor columns
    from pathlib import Path

    import cqgate
    src = Path(cqgate.__file__).parent
    for rel in ("qc/controls.py", "qc/specificity.py", "qc/ipc.py", "calling/engine.py"):
        text = (src / rel).read_text()
        assert "cq_vendor" not in text and "Amp Status" not in text and "No Amp" not in text


def _raw_row(amp_status: str, ct: float):
    import pandas as pd
    return pd.DataFrame([{"plate_id": "R01", "well": "A7", "target_id": "Pm", "vendor_flag": amp_status, "cq_vendor": ct,
                          "cq_confidence": 0.0}])


@acceptance("T-S05", 3)
def test_T_S05_no_hardcoded_provenance_or_narrative(tmp_path):
    generic = run_package("syn-generic", tmp_path / "generic")
    text = generic.all_output_text()
    for word in LEGACY_WORDS:
        assert word not in text, word
    assert generic.manifest["seeds"]["design"] == 31337
    core = run_package("syn-core", tmp_path / "core")
    assert core.manifest["seeds"]["design"] is None
    assert "not recorded" in core.text("report.md")
    # the replicate-specimen count sentence equals the computed count (1 for syn-generic)
    assert re.search(r"\b1 replicate specimen", generic.text("report.md"))


@acceptance("T-WORD", 3)
def test_T_WORD_never_claims_compliance(tmp_path):
    for variant in ("syn-core", "syn-generic"):
        r = run_package(variant, tmp_path / variant)
        r.text("report.md")
        text = r.all_output_text().lower()
        assert "compliant" not in text
