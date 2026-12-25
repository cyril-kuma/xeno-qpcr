"""Design 8.4: the five audit findings (S-01..S-05) as regression tests, plus T-BYPASS and T-WORD."""

from __future__ import annotations

import re

import pytest

from ._support import CLOSED_PAIRS, Results, acceptance, cli, run_package

LEGACY_WORDS = ["2026" + "1001", "Six specimens", "Anopheles", "Plasmodium", "mosquito", "blood meal", "three channels"]


@acceptance("T-S01", 2)
def test_T_S01_qc_reported_not_enforced(core: Results):
    c = core.calls
    for plate, target in CLOSED_PAIRS:
        pair = c[(c.plate_id == plate) & (c.target_id == target)]
        assert not pair.call.isin(["positive", "negative"]).any()   # the legacy pipeline emitted 11 positives here
    assert (c.call == "withheld").sum() == 48
    assert len(core.rerun) == 4
    section3 = [s for s in core.text("report.md").split("\n## ") if s.lower().startswith("gate and re-run")][0]
    for plate, target in CLOSED_PAIRS:
        assert plate in section3 and target in section3


@acceptance("T-BYPASS", 2)
def test_T_BYPASS_gate_cannot_be_skipped(core: Results, tmp_path):
    from qpkg.calling.engine import GateBypassError, call
    from qpkg.qc.gate import GatedObservations
    from qpkg.testing import validated_observations

    validated = validated_observations("syn-core")
    for forbidden in (validated, validated.frame, object()):
        with pytest.raises(GateBypassError):
            call(forbidden, rules=None, curve_fits=None, exp=None)
    with pytest.raises(GateBypassError):
        call(GatedObservations(validated.frame), rules=None, curve_fits=None, exp=None)    # hand-built
    edited = tmp_path / "gated_observations.csv"
    edited.write_text(core.text("gated_observations.csv") + "\n")          # break gate_manifest_sha256
    proc = cli("call", "exp.yaml", "--gated", str(tmp_path))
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


@acceptance("T-S03", 2)
def test_T_S03_curve_qc_without_vendor_stats(tmp_path):
    r = run_package("syn-s03", tmp_path)                                      # exits 0, no KeyError
    assert len(r.curves) == 21
    cross = r.verdicts[r.verdicts.check_id == "vendor_crosscheck"]
    assert (cross.status == "pass").all() and cross.observed.astype(str).str.contains("null|None|nan").all()
    r_core = run_package("syn-core", tmp_path / "core")
    diffs = r_core.curves.filter(like="vendor_diff")
    assert diffs.abs().to_numpy().max() <= 0.5                                # each difference reported, none exceeds tol


@acceptance("T-S04", 1)
def test_T_S04_well_state_unit():
    from qpkg.qc.well_state import assign_states

    raw = _raw_row(amp_status="No Amp", ct=22.71)
    obs = assign_states(raw, vocab=None, n_cycles=45).iloc[0]
    assert obs.state == "no_signal" and obs.cq != obs.cq and obs.cq_vendor == 22.71    # cq is null, vendor kept


@acceptance("T-S04", 2)
def test_T_S04_one_definition_of_amplified_on_fixture(tmp_path):
    r = run_package("syn-s04", tmp_path)
    assert len(r.verdict("ntc_clean", "R01", "Pm", "pass")) == 1
    assert not ((r.calls.plate_id == "R01") & (r.calls.cq == 22.71)).any()
    # static contract: controls, specificity, ipc and the calling engine never read vendor columns
    from pathlib import Path

    import qpkg
    src = Path(qpkg.__file__).parent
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
        text = run_package(variant, tmp_path / variant).all_output_text().lower()
        assert "compliant" not in text
