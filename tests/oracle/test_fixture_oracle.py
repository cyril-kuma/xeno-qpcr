"""Phase 0 completion criteria (b) and (c): the fixture regenerates byte-identically and the independent oracle
reproduces the generator's ground truth, which proves the oracle encodes the rules of design 2.6-2.9 and 4.x.

SYNTHETIC DATA ONLY.
"""

from __future__ import annotations

import json

import openpyxl
import pandas as pd
import pytest

ALL = ["syn-core", "syn-core+composition", "syn-s02", "syn-s03", "syn-s04", "syn-384", "syn-dup", "syn-v1",
       "syn-generic", "syn-rtq-rel"]
LEGACY_WORDS = ["2026" + "1001", "Six specimens", "Anopheles", "Plasmodium", "mosquito", "blood meal",
                "three channels"]


def _read(root, variant, rel):
    return pd.read_csv(root / variant / rel)


# ----------------------------------------------------------------------------- (b) regeneration

@pytest.mark.parametrize("variant", ALL)
def test_regeneration_is_byte_identical_to_the_committed_fixture(tool, built, committed, variant):
    assert tool._compare_trees(built / variant, committed / variant, variant) == []


def test_verify_detects_a_drifted_committed_file(tool, built, tmp_path):
    import shutil

    shutil.copytree(built / "syn-v1", tmp_path / "syn-v1", ignore=shutil.ignore_patterns("plates"))
    drift = tmp_path / "syn-v1" / "ground_truth" / "wells_truth.csv"
    drift.write_text(drift.read_text().replace("SYN_001", "SYN_00X", 1))
    assert tool._compare_trees(built / "syn-v1", tmp_path / "syn-v1", "syn-v1") != []


def test_generation_is_deterministic_under_a_seed_override(tool):
    assert tool.verify(variants=["syn-generic"], seed=4242) == []
    assert tool.verify(variants=["syn-rtq-rel"], seed=4242) == []


def test_cli_fixture_verify_single_variant(capsys):
    from cqgate.cli.main import run

    assert run(["fixture", "verify", "--variant", "syn-v1"]) == 0
    assert "fixture verify: OK" in capsys.readouterr().out


def test_plan_rules_reach_both_the_oracle_and_the_ground_truth(tool, tmp_path):
    plan = tool.V.core_plan()
    plan["rules"]["ipc_cq_max"] = 30
    plan["plan_version"] = "neutral-test"
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    assert tool.verify(variants=["syn-core"], plan=str(path)) == []
    tool.generate(tmp_path, variants=["syn-core"], plan=str(path))
    neutral = json.loads((tmp_path / "syn-core" / "neutral_plan.json").read_text())
    assert neutral["plan_version"] == "neutral-test" and neutral["rules"]["ipc_cq_max"] == 30


def test_seed_override_is_the_recorded_seed(tool, tmp_path):
    tool.generate(tmp_path, variants=["syn-core"], seed=7)
    for rel in ("variant.json", "ground_truth/failure_manifest.json"):
        assert json.loads((tmp_path / "syn-core" / rel).read_text())["seed"] == 7


def test_control_cap_follows_the_positive_cut_off_of_the_plan(tool, tmp_path):
    plan = tool.V.core_plan()
    plan["rules"]["positive_cq_max"] = 37
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    assert tool.verify(variants=["syn-core"], plan=str(path)) == []
    tool.generate(tmp_path, variants=["syn-core"], plan=str(path))
    v = _read(tmp_path, "syn-core", "expected/verdicts.csv")
    row = v[(v.check_id == "matrix_negative") & (v.plate_id == "R06") & (v.target_id == "Po")]
    assert row.status.iloc[0] == "pass"                            # the 37.4 well is beyond the cap


def test_derived_variants_take_no_overrides(tool, tmp_path):
    with pytest.raises(SystemExit):
        tool.generate(tmp_path, variants=["syn-s03"], seed=1)


# ----------------------------------------------------------------------------- (c) oracle == ground truth

@pytest.mark.parametrize("variant", ALL)
def test_oracle_agrees_with_ground_truth(tool, built, variant):
    assert tool.check_oracle(built / variant) == []


def test_oracle_on_syn_core_equals_plan_v21_after_documented_mapping(built):
    plan = _read(built, "syn-core", "ground_truth/expected_calls_plan_v21.csv")
    calls = _read(built, "syn-core", "expected/calls.csv")
    assert len(plan) == len(calls) == 252
    mapping = {"POS": "positive", "NEG": "negative", "INVALID": "invalid"}
    want = plan.assign(call=plan.plan_v21_call.map(mapping))
    want.loc[want.plate_target_should_be_withheld.notna(), "call"] = "withheld"
    merged = want.merge(calls, left_on=["plate", "sample_name", "target"],
                        right_on=["plate_id", "sample_id", "target_id"], suffixes=("_plan", ""))
    assert len(merged) == 252 and (merged.call_plan == merged.call).all()
    counts = calls.call.value_counts().to_dict()
    assert counts == {"negative": 161, "withheld": 48, "positive": 30, "invalid": 13}


# ----------------------------------------------------------------------------- the oracle encodes design 8.3

@pytest.fixture(scope="module")
def core(built):
    return {n: _read(built, "syn-core", f"expected/{n}.csv")
            for n in ("calls", "verdicts", "gate_decisions", "curve_fits", "replicate_pairs")}


def test_closed_set_and_verdict_classes_match_T_CLOSED_SET(core):
    g = core["gate_decisions"]
    closed = set(zip(g[g.gate == "closed"].plate_id, g[g.gate == "closed"].target_id, strict=True))
    assert closed == {("R04", "Pf"), ("R04", "Pm"), ("R05", "Pm"), ("R06", "Po")}
    v = core["verdicts"]
    fails = v[v.status == "fail"]
    withhold = {(r.check_id, r.plate_id, r.target_id) for r in fails[fails.on_fail == "withhold"].itertuples()}
    assert withhold == {("ntc_clean", "R04", "Pf"), ("extraction_blank_clean", "R04", "Pm"),
                        ("curve_fit", "R05", "Pm"), ("positive_control", "R06", "Po"),
                        ("matrix_negative", "R06", "Po")}
    review = {(r.check_id, r.plate_id, r.target_id) for r in fails[fails.on_fail == "review"].itertuples()}
    assert review == {("replicate_dispersion", "R02", "Pf"), ("replicate_dispersion", "R05", "Pm"),
                      ("ipc_matrix_control", "R03", "IPC")}
    assert not (v.status == "not_evaluable").any() or set(v[v.status == "not_evaluable"].check_id) == {"specificity"}


def test_evidence_wells_and_codes_match_the_injected_failures(core):
    v = core["verdicts"]

    def one(check, plate, target):
        row = v[(v.check_id == check) & (v.plate_id == plate) & (v.target_id == target)]
        assert len(row) == 1
        return row.iloc[0]

    assert one("ntc_clean", "R04", "Pf").evidence_wells == "A3"
    assert one("ntc_clean", "R04", "Pf").reason_code == "FAIL_ntc_contamination"
    assert one("extraction_blank_clean", "R04", "Pm").evidence_wells == "C7"
    assert one("replicate_dispersion", "R02", "Pf").evidence_wells == "D2"
    assert one("positive_control", "R06", "Po").evidence_wells == "H9"
    assert one("matrix_negative", "R06", "Po").evidence_wells == "G10"
    assert one("ipc_matrix_control", "R03", "IPC").evidence_wells == "H2"
    assert one("curve_fit", "R05", "Pm").reason_code == "FAIL_curve_r2|FAIL_curve_slope|FAIL_curve_efficiency"
    assert one("curve_fit", "R02", "Pf").status == "pass"          # F03a: the curve still passes


def test_ipc_channel_has_exactly_one_fail_and_none_on_clean_plates(core):
    v = core["verdicts"]
    ipc = v[(v.target_id == "IPC") & (v.status == "fail")]
    assert list(zip(ipc.plate_id, ipc.check_id, strict=True)) == [("R03", "ipc_matrix_control")]


def test_curve_fits_cover_21_pairs_and_f03a_f04_numbers(core):
    fits = core["curve_fits"].set_index(["plate_id", "target_id"])
    assert len(fits) == 21
    f03a, f04 = fits.loc[("R02", "Pf")], fits.loc[("R05", "Pm")]
    assert f03a.r2 == pytest.approx(0.99076, abs=5e-4) and f03a.slope == pytest.approx(-3.3227, abs=5e-3)
    assert f03a.efficiency_pct == pytest.approx(99.97, abs=0.1)
    assert f04.slope == pytest.approx(-3.9100, abs=5e-3) and f04.r2 == pytest.approx(0.9536, abs=5e-4)
    assert f04.efficiency_pct == pytest.approx(80.20, abs=0.1)


def test_inhibition_and_replicate_cases(core):
    c = core["calls"].set_index(["plate_id", "sample_id", "target_id"])
    for t in ("Pf", "Pm", "Po"):
        assert c.loc[("R03", "SYN_013", t)].call == "invalid"
        assert c.loc[("R03", "SYN_013", t)].reasons == "ipc_fail_negative_invalid"
    f01b = c.loc[("R03", "SYN_014", "Pf")]
    assert f01b.call == "positive" and f01b.tier == "standard" and "positive_ipc_fail_stands" in f01b.reasons
    assert c.loc[("R03", "SYN_014", "Pm")].call == "invalid"
    pairs = core["replicate_pairs"].set_index(["sample_id", "target_id"])
    assert pairs.loc[("SYN_020", "Pf")].status == "discordant"
    assert pairs.loc[("SYN_020", "Pm")].status == "not_assessable"
    assert pairs.loc[("SYN_020", "Po")].status == "concordant"
    assert len(pairs.loc["SYN_020"]) == 3


def test_closed_pairs_have_no_positive_or_negative_rows(core):
    c = core["calls"]
    for plate, target in (("R04", "Pf"), ("R04", "Pm"), ("R05", "Pm"), ("R06", "Po")):
        pair = c[(c.plate_id == plate) & (c.target_id == target)]
        assert len(pair) == 12 and (pair.call == "withheld").all()


def test_low_level_tier_only_inside_a_closed_pair(core, committed):
    c = core["calls"]
    low = c[c.tier == "low_level"]
    assert low.empty                                               # the only Cq in (38, 40] is withheld (R04 x Pf)
    truth = pd.read_csv(committed / "syn-core" / "ground_truth" / "expected_calls_plan_v21.csv")
    window = truth[(truth.true_ct > 38) & (truth.true_ct <= 40)]
    assert list(zip(window.plate, window.sample_name, window.target, strict=True)) == [("R04", "SYN_058", "Pf")]


def test_f08_specificity_needs_composition(built):
    bare = _read(built, "syn-core", "expected/verdicts.csv")
    s = bare[bare.check_id == "specificity"].iloc[0]
    assert s.status == "not_evaluable" and s.reason_code == "insufficient_evidence" and s.detail == "missing=composition"
    comp = _read(built, "syn-core+composition", "expected/verdicts.csv")
    s = comp[comp.check_id == "specificity"].iloc[0]
    assert s.status == "fail" and s.on_fail == "review" and s.reason_code == "cross_reactive"
    assert s.evidence_wells == "E7" and s.detail.startswith("relations=Pf>Pm@E7") and "declared_relation=G1" in s.detail
    gate = _read(built, "syn-core+composition", "expected/gate_decisions.csv")
    assert (gate[gate.plate_id == "V01"].gate == "open").all()      # no enabled rule depends on specificity


# ----------------------------------------------------------------------------- the derived audit variants

def test_s02_has_no_host_negative_and_no_own_positive_wells(built):
    v = _read(built, "syn-s02", "expected/verdicts.csv")
    s = v[v.check_id == "specificity"].iloc[0]
    assert s.status == "not_evaluable" and s.reason_code == "insufficient_evidence"
    for t in ("Pf", "Pm", "Po"):
        assert f"{t}:own_positive=0<1" in s.detail
    assert "host_negative=0<1" in s.detail
    calls = _read(built, "syn-s02", "expected/calls.csv")
    assert not (calls[calls.plate_id == "V01"].call == "invalid").any()


def test_s03_removes_vendor_curve_statistics_but_not_the_calls(built):
    for f in sorted((built / "syn-s03" / "plates").glob("*.xlsx")):
        ws = openpyxl.load_workbook(f, read_only=True)["Results"]
        header = [c for c in next(ws.iter_rows(min_row=47, max_row=47, values_only=True)) if c]
        assert not {"Y-Intercept", "R(superscript 2)", "Slope", "Efficiency"} & set(header)
    pd.testing.assert_frame_equal(_read(built, "syn-s03", "expected/calls.csv"),
                                  _read(built, "syn-core", "expected/calls.csv"))
    pd.testing.assert_frame_equal(_read(built, "syn-s03", "expected/curve_fits.csv"),
                                  _read(built, "syn-core", "expected/curve_fits.csv"))


def test_s04_planted_no_amp_well_is_no_signal_and_flipping_it_fails_the_ntc(tool, built, tmp_path):
    ws = openpyxl.load_workbook(built / "syn-s04" / "plates" / "SYNTHETIC_18S_qPCR_R01.xlsx")["Results"]
    header = {ws.cell(47, j).value: j for j in range(1, ws.max_column + 1)}
    row = next(r for r in range(48, ws.max_row + 1) if ws.cell(r, header["Well Position"]).value == "A7"
               and ws.cell(r, header["Target Name"]).value == "Pm")
    assert (ws.cell(row, header["CT"]).value, ws.cell(row, header["Amp Status"]).value) == (22.71, "No Amp")
    v = _read(built, "syn-s04", "expected/verdicts.csv")
    assert v[(v.check_id == "ntc_clean") & (v.plate_id == "R01") & (v.target_id == "Pm")].status.iloc[0] == "pass"
    # the same well with `Amp` flips the verdict: QC follows the same state as calling
    import shutil

    shutil.copytree(built / "syn-s04" / "plates", tmp_path / "plates")
    path = tmp_path / "plates" / "SYNTHETIC_18S_qPCR_R01.xlsx"
    wb = openpyxl.load_workbook(path)
    wb["Results"].cell(row, header["Amp Status"], "Amp")
    wb.save(path)
    desc = json.loads((built / "syn-s04" / "variant.json").read_text())
    flipped = tool.ORACLE.run_oracle(desc, tmp_path / "plates")["verdicts"]
    assert flipped[(flipped.check_id == "ntc_clean") & (flipped.plate_id == "R01")
                   & (flipped.target_id == "Pm")].status.iloc[0] == "fail"


# ----------------------------------------------------------------------------- verdicts no committed variant triggers

def _rerun_r01(tool, built, tmp_path, edit):
    """The oracle's syn-core outputs after `edit(value_of, set_value, rows)` on the R01 Results sheet."""
    import shutil

    shutil.copytree(built / "syn-core" / "plates", tmp_path / "plates")
    path = tmp_path / "plates" / "SYNTHETIC_18S_qPCR_R01.xlsx"
    wb = openpyxl.load_workbook(path)
    ws = wb["Results"]
    header = {ws.cell(47, j).value: j for j in range(1, ws.max_column + 1)}
    edit(lambda r, c: ws.cell(r, header[c]).value, lambda r, c, v: ws.cell(r, header[c], v),
         range(48, ws.max_row + 1))
    wb.save(path)
    desc = json.loads((built / "syn-core" / "variant.json").read_text())
    return tool.ORACLE.run_oracle(desc, tmp_path / "plates")


def _row(results, check, target):
    v = results["verdicts"]
    return v[(v.plate_id == "R01") & (v.check_id == check) & (v.target_id == target)].iloc[0]


def test_amplified_positive_controls_outside_the_window_are_drift(tool, built, tmp_path):
    def edit(get, put, rows):
        wells = [r for r in rows if get(r, "Sample Name") == "Pos_Pf" and get(r, "Target Name") == "Pf"]
        for r, cq in zip(wells, (25.0, 30.0), strict=True):
            put(r, "CT", cq)

    row = _row(_rerun_r01(tool, built, tmp_path, edit), "positive_control", "Pf")
    assert row.status == "fail" and row.reason_code == "FAIL_positive_drift"


def test_vendor_statistics_that_disagree_are_a_review_item(tool, built, tmp_path):
    def edit(get, put, rows):
        for r in rows:
            if get(r, "Task") == "STANDARD" and get(r, "Target Name") == "Pf":
                put(r, "Slope", -3.0)

    results = _rerun_r01(tool, built, tmp_path, edit)
    row = _row(results, "vendor_crosscheck", "Pf")
    assert (row.status, row.on_fail, row.reason_code) == ("fail", "review", "INFO_vendor_mismatch")
    assert (results["gate_decisions"].query("plate_id == 'R01'").gate == "open").all()


def test_missing_matrix_negative_ipc_wells_are_not_evaluable(tool, built, tmp_path):
    def edit(get, put, rows):
        for r in rows:
            if get(r, "Sample Name") == "Neg_Ctl" and get(r, "Target Name") == "IPC":
                put(r, "Target Name", "unused")

    assert _row(_rerun_r01(tool, built, tmp_path, edit), "ipc_matrix_control", "IPC").status == "not_evaluable"


@pytest.mark.parametrize(("sample", "check"), [("NTC_Pf", "ntc_clean"), ("ExB_Pf", "extraction_blank_clean"),
                                              ("Pf_STD_1", "standards_complete"), ("Pos_Pf", "positive_control")])
def test_ipc_signal_in_a_control_well_is_reviewed_and_withholds_nothing(tool, built, tmp_path, sample, check):
    def edit(get, put, rows):
        r = next(r for r in rows if get(r, "Sample Name") == sample and get(r, "Target Name") == "IPC")
        put(r, "CT", 25.0)
        put(r, "Amp Status", "Amp")

    results = _rerun_r01(tool, built, tmp_path, edit)
    row = _row(results, check, "IPC")
    assert (row.status, row.on_fail) == ("fail", "review")
    assert (results["gate_decisions"].query("plate_id == 'R01'").gate == "open").all()


@pytest.mark.parametrize(("silent", "curve"), [((6,), "pass"), ((5, 6), "not_evaluable")])
def test_silent_standard_levels_close_the_pair(tool, built, tmp_path, silent, curve):
    def edit(get, put, rows):
        for r in rows:
            if get(r, "Sample Name") in {f"Pf_STD_{n}" for n in silent} and get(r, "Target Name") == "Pf":
                put(r, "CT", "Undetermined")
                put(r, "Amp Status", "No Amp")

    results = _rerun_r01(tool, built, tmp_path, edit)
    row = _row(results, "standards_complete", "Pf")
    assert (row.status, row.reason_code) == ("fail", "FAIL_standards_incomplete")
    assert _row(results, "curve_fit", "Pf").status == curve
    gate = results["gate_decisions"].set_index(["plate_id", "target_id"]).gate
    assert gate[("R01", "Pf")] == "closed"


def test_every_run_and_plate_records_its_integrity_checks(built):
    v = _read(built, "syn-core", "expected/verdicts.csv")
    assert list(v[v.check_id == "ingest_integrity"].status) == ["pass"]
    plates = v[v.check_id == "plate_map_gate"]
    assert sorted(plates.plate_id) == ["R01", "R02", "R03", "R04", "R05", "R06", "V01"]
    assert (plates.status == "pass").all()


def test_exports_without_vendor_statistics_pass_the_crosscheck_as_null(built):
    v = _read(built, "syn-s03", "expected/verdicts.csv")
    cross = v[v.check_id == "vendor_crosscheck"]
    assert len(cross) == 21 and (cross.status == "pass").all() and (cross.detail == "vendor=null").all()


# ----------------------------------------------------------------------------- the generated variants

def test_syn_384_geometry_and_gate(built):
    desc = json.loads((built / "syn-384" / "variant.json").read_text())
    assert [t["id"] for t in desc["targets"]] == ["T1", "T2", "T3", "T4"] and desc["geometry"] == "384_quadrants"
    truth = _read(built, "syn-384", "ground_truth/wells_truth.csv")
    rows = sorted({w[0] for w in truth.well})
    assert rows[-1] == "P" and truth.well.str[1:].astype(int).max() > 12      # all four quadrants in use
    g = _read(built, "syn-384", "expected/gate_decisions.csv")
    assert set(zip(g[g.gate == "closed"].plate_id, g[g.gate == "closed"].target_id, strict=True)) == {("Q02", "T3")}
    calls = _read(built, "syn-384", "expected/calls.csv")
    assert set(calls.target_id) == {"T1", "T2", "T3", "T4"} and len(calls) == 2 * 24 * 4


def test_syn_dup_has_n1_n2_n3_and_the_injected_flags(built):
    calls = _read(built, "syn-dup", "expected/calls.csv")
    assert set(calls.n_wells) == {1, 2, 3}
    flags = calls.set_index(["plate_id", "sample_id", "target_id"]).replicate_flags
    assert "discordant" in flags[("D02", "SYN_013", "T1")]
    assert "high_dispersion" in flags[("D03", "SYN_019", "T1")]
    assert (calls[calls.plate_id == "D01"].replicate_flags.fillna("") == "").all()
    v = _read(built, "syn-dup", "expected/verdicts.csv")
    assert not ((v.plate_id == "D01") & (v.check_id == "sample_dispersion")).any()      # n = 1: no dispersion row
    assert ((v.plate_id == "D04") & (v.target_id == "T2") & (v.check_id == "replicate_dispersion")
            & (v.status == "fail")).any()                                              # the injected standard outlier
    fm = json.loads((built / "syn-dup" / "ground_truth" / "failure_manifest.json").read_text())
    assert len(fm["failures"]) == 3


def test_syn_v1_has_three_targets_and_no_ipc(built):
    desc = json.loads((built / "syn-v1" / "variant.json").read_text())
    assert desc["ipc"]["scope"] == "none" and len(desc["targets"]) == 3
    truth = _read(built, "syn-v1", "ground_truth/wells_truth.csv")
    assert "IPC" not in set(truth.target)
    calls = _read(built, "syn-v1", "expected/calls.csv")
    assert not (calls.call == "invalid").any()
    assert not _read(built, "syn-v1", "expected/verdicts.csv").check_id.eq("ipc_matrix_control").any()


@pytest.mark.parametrize("variant", ["syn-generic", "syn-rtq-rel"])
def test_organism_free_variants_hold_no_organism_terms(built, variant):
    for path in sorted((built / variant).rglob("*")):
        if path.is_file() and path.suffix in {".csv", ".json", ".md"}:
            text = path.read_text(encoding="utf-8")
            for word in LEGACY_WORDS:
                assert word not in text, (path.name, word)


def test_syn_generic_has_one_replicate_specimen(built):
    pairs = _read(built, "syn-generic", "expected/replicate_pairs.csv")
    assert pairs.sample_id.nunique() == 1 and set(pairs.sample_id) == {"S_001"}
    desc = json.loads((built / "syn-generic" / "variant.json").read_text())
    assert desc["design_seed"] == 31337 and [t["id"] for t in desc["targets"]] == ["A", "B"]


def test_every_variant_is_labelled_synthetic(built):
    for variant in ALL:
        desc = json.loads((built / variant / "variant.json").read_text())
        assert "SYNTHETIC" in desc["label"]
        assert (built / variant / "README_SYNTHETIC.md").read_text().startswith("# SYNTHETIC DATA")
        ws = openpyxl.load_workbook(next((built / variant / "plates").glob("*.xlsx")), read_only=True)["Results"]
        assert any("SYNTHETIC" in str(v) for row in ws.iter_rows(min_row=1, max_row=13, values_only=True) for v in row)


# ----------------------------------------------------------------------------- the second kind: gene expression

def test_syn_rtq_rel_is_a_different_kind_of_assay(built):
    desc = json.loads((built / "syn-rtq-rel" / "variant.json").read_text())
    assert desc["design"]["kind"] == "relative_expression" and desc["geometry"] == "384_quadrants"
    assert [t["role"] for t in desc["targets"]] == ["analyte", "reference"] and desc["ipc"]["scope"] == "none"
    roles = [c["role"] for c in desc["design"]["controls"]]
    assert "no_rt" in roles and not {"standard", "extraction_blank", "negative_matrix"} & set(roles)
    truth = _read(built, "syn-rtq-rel", "ground_truth/wells_truth.csv")
    assert not (truth.task == "STANDARD").any() and truth.well.str[1:].astype(int).max() > 12
    calls = _read(built, "syn-rtq-rel", "expected/calls.csv")
    assert set(calls.n_wells) == {1}                                           # singlicate sample wells
    assert _read(built, "syn-rtq-rel", "expected/curve_fits.csv").empty


def test_syn_rtq_rel_no_rt_role_drives_a_required_check(built):
    v = _read(built, "syn-rtq-rel", "expected/verdicts.csv")
    rows = v[v.check_id == "control:no_rt"]
    assert len(rows) == 6                                                      # three plates x two targets
    fail = rows[rows.status == "fail"].iloc[0]
    assert (fail.plate_id, fail.target_id, fail.on_fail) == ("Q03", "REF", "withhold")
    assert fail.reason_code == "FAIL_no_rt_expectation" and fail.evidence_wells == "C15"
    g = _read(built, "syn-rtq-rel", "expected/gate_decisions.csv")
    assert set(zip(g[g.gate == "closed"].plate_id, g[g.gate == "closed"].target_id, strict=True)) == {
        ("Q02", "TGT"), ("Q03", "REF")}
    assert not (v.check_id.isin(["curve_fit", "standards_complete", "extraction_blank_clean"])).any()


def test_syn_rtq_rel_expected_outcomes_come_from_the_failure_manifest(built):
    fm = json.loads((built / "syn-rtq-rel" / "ground_truth" / "failure_manifest.json").read_text())
    assert {(f["plate"], f["target"], f["kind"]) for f in fm["failures"]} == {
        ("Q02", "TGT", "ntc_contamination"), ("Q03", "REF", "no_rt_contamination")}
    truth = _read(built, "syn-rtq-rel", "ground_truth/expected_calls_plan_v21.csv")
    shut = truth[truth.plate_target_should_be_withheld.notna()]
    assert set(zip(shut.plate, shut.target, strict=True)) == {("Q02", "TGT"), ("Q03", "REF")}


def test_syn_rtq_rel_relative_quantity_follows_the_latent_fold_change(built):
    import numpy as np

    rel = _read(built, "syn-rtq-rel", "expected/relative_expression.csv")
    assert set(rel.status) == {"quantified", "withheld"}
    assert set(rel[rel.status == "withheld"].plate_id) == {"Q02", "Q03"}       # a closed gene closes the pair
    latent = _read(built, "syn-rtq-rel", "ground_truth/latent_fold_change.csv").set_index("sample_name").true_fold
    q = rel[rel.status == "quantified"]
    assert len(q) == 16
    error = np.log2(q.relative_quantity) - np.log2(q.sample_id.map(latent))
    # Cq noise sd 0.18 per well (every template is far above the low-copy range) gives ddCq sd 0.18 * sqrt(2) *
    # sqrt(1 + 1/8) = 0.27 against eight calibrators; 4 sd, plus 0.01 for a slope of -3.33 against base 2, is 1.1
    assert error.abs().max() < 1.1
    np.testing.assert_allclose(np.log2(q.relative_quantity), -q.ddcq, rtol=0, atol=1e-6)    # the stated 2^-ddCq
    calibrators = q[q.sample_id.str.startswith("CAL_")]                       # true fold 1, mean ddCq 0 by definition
    assert len(calibrators) == 8 and abs(np.log2(calibrators.relative_quantity).mean()) < 1e-6


def test_syn_rtq_rel_truth_and_oracle_agree_on_replicate_wells(tool, tmp_path):
    spec = tool.V.generated_spec("syn-rtq-rel")
    for plate in spec["plates"]:
        plate["replicates"] = 2
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(spec))
    assert tool.verify(variants=["syn-rtq-rel"], plan=str(path)) == []


def test_a_contamination_beyond_the_control_cap_closes_nothing(tool, tmp_path):
    spec = tool.V.generated_spec("syn-rtq-rel")
    spec["plates"][1]["failures"][0]["cq"] = 41.0
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(spec))
    assert tool.verify(variants=["syn-rtq-rel"], plan=str(path)) == []
    tool.generate(tmp_path, variants=["syn-rtq-rel"], plan=str(path))
    gates = _read(tmp_path, "syn-rtq-rel", "expected/gate_decisions.csv").set_index(["plate_id", "target_id"]).gate
    assert gates[("Q02", "TGT")] == "open"
