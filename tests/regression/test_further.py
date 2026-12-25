"""Design 8.5 further regression tests (T-V01 ... T-META) as strict-xfail stubs, and A.2 (T-QUIRK-1..5)."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import pandas as pd
import pytest
import yaml

from ._support import Results, acceptance, cli, codes, compile_config, oracle, plates_for, run_package, truth


@acceptance("T-V01", 1)
def test_T_V01_corrupt_status_cell_aborts_ingest(tmp_path):
    corrupted = _corrupt_one_status_cell(tmp_path)
    proc = cli("ingest", str(corrupted), "--out", str(tmp_path / "out"))
    assert proc.returncode == 2
    weaker = run_package("syn-core", tmp_path / "w", extra=("--adapter-option", "independent_reread=false"))
    assert "independent_reread: false" in weaker.text("report.md")


@acceptance("T-ROLE", 1)
def test_T_ROLE_design_role_must_agree_with_instrument_task(tmp_path):
    exp = _experiment_with_renamed_control(tmp_path, plate="R01", well="A3", new_role="positive")
    proc = cli("ingest", str(exp), "--out", str(tmp_path / "out"))
    assert proc.returncode == 6 and "A3" in proc.stderr


@acceptance("T-DUPID", 1)
def test_T_DUPID_two_inputs_same_plate_id(tmp_path):
    exp = _experiment_with_duplicate_plate_id(tmp_path, plate="R01")
    assert cli("ingest", str(exp), "--out", str(tmp_path / "out")).returncode == 3


@acceptance("T-SLOT", 1)
def test_T_SLOT_out_of_range_layout_slots(tmp_path):
    for slot in (0, 13):
        exp = _experiment_with_slot(tmp_path / f"s{slot}", slot=slot, n_slots=12)
        proc = cli("validate", str(exp))
        assert proc.returncode == 5                                        # ConfigError; no silent wells


@acceptance("T-COLL", 1)
def test_T_COLL_id_normalisation_collision():
    from qpkg.model.ids import normalise

    with pytest.raises(ValueError) as err:
        normalise(pd.Series(["NS_003", "NS003"]), rule="strip_separators")
    assert "NS_003" in str(err.value) and "NS003" in str(err.value)


@acceptance("T-V02", 1)
def test_T_V02_misspelled_join_key_lists_columns(tmp_path):
    exp = _experiment_with_join_key(tmp_path, key="sample_idd")
    proc = cli("validate", str(exp))
    assert proc.returncode == 5 and "sample_id" in proc.stderr             # the available columns are listed


@acceptance("T-OVR", 2)
def test_T_OVR_invalid_overrides_write_nothing(core: Results, tmp_path):
    good = {"override_id": "O1", "plate_id": "R04", "target_id": "Pf", "author": "tester",
            "timestamp": "2026-12-25T12:00:00Z", "verdict_ids": [core.verdict("ntc_clean", "R04", "Pf").iloc[0].verdict_id],
            "reason": "x" * 40, "verdict_table_sha256": core.manifest["verdict_table_sha256"]}
    cases = {"short reason": dict(good, reason="too short"),
             "unknown verdict": dict(good, verdict_ids=["deadbeef0000"]),
             "stale hash": dict(good, verdict_table_sha256="0" * 64)}
    for name, record in cases.items():
        path = tmp_path / f"{name.replace(' ', '_')}.yaml"
        path.write_text(yaml.safe_dump([record]))
        out = tmp_path / f"out_{name.replace(' ', '_')}"
        proc = cli("gate", "exp.yaml", "--in", str(core.root), "--overrides", str(path), "--out", str(out))
        assert proc.returncode == 7, name
        assert not out.exists() or not any(out.iterdir())                  # nothing written


@acceptance("T-RERUN", 2)
def test_T_RERUN_list_and_fail_on_closed(core: Results):
    rerun = core.rerun
    assert len(rerun) == 4
    assert set(zip(rerun.plate_id, rerun.target_id, strict=True)) == {("R04", "Pf"), ("R04", "Pm"), ("R05", "Pm"), ("R06", "Po")}
    assert rerun.reason_codes.map(bool).all() and rerun.corrective_actions.map(bool).all()
    assert cli("gate", "exp.yaml", "--in", str(core.root), "--fail-on-closed").returncode == 10


@acceptance("T-REPORT", 3)
def test_T_REPORT_section3_equals_gate_decisions(core: Results):
    section = [s for s in core.text("report.md").split("\n## ") if s.lower().startswith("gate and re-run")][0]
    g = core.gate
    for row in g[g.gate == "closed"].itertuples():
        assert row.plate_id in section and row.target_id in section
    assert section.count("closed") >= int((g.gate == "closed").sum())


@acceptance("T-REPLICATE-AMBIG", 2)
def test_T_REPLICATE_AMBIG_primary_by_design_not_file_order(tmp_path):
    a = run_package("syn-core", tmp_path / "a")
    b = run_package("syn-core", tmp_path / "b", extra=("--shuffle-plate-order", "7"))
    pd.testing.assert_frame_equal(a.specimens.sort_values(list(a.specimens.columns)).reset_index(drop=True),
                                  b.specimens.sort_values(list(b.specimens.columns)).reset_index(drop=True))


@acceptance("T-DET", 1)
def test_T_DET_byte_identical_outputs(tmp_path):
    a = run_package("syn-core", tmp_path / "a")
    b = run_package("syn-core", tmp_path / "b")
    for name in ("calls.csv", "verdicts.csv", "curve_fits.csv"):
        assert (a.root / name).read_bytes() == (b.root / name).read_bytes()
    ma, mb = a.manifest, b.manifest
    for key in ("run_id", "created", "commands"):
        ma.pop(key), mb.pop(key)
    assert ma == mb                                                         # differ only in run_id, time, commands


@acceptance("T-MANIFEST", 1)
def test_T_MANIFEST_validates_and_hashes(core: Results):
    import jsonschema

    from qpkg.model.schema_defs import build_schema

    manifest = core.manifest
    jsonschema.Draft202012Validator(build_schema("manifest")).validate(manifest)
    for item in manifest["inputs"]:
        assert hashlib.sha256(Path(item["path"]).read_bytes()).hexdigest() == item["sha256"]
    rules = Path(manifest["rules"]["path"]).read_bytes()
    assert manifest["rules"]["sha256"] == hashlib.sha256(rules).hexdigest()
    assert {"design", "bootstrap"} <= set(manifest["seeds"])                # keys present, null allowed


@acceptance("T-384", 1)
def test_T_384_layout_validates(tmp_path):
    from qpkg.layout.compile import compile_layout

    wells = compile_layout("384_quadrant", plate="Q01", assignment=None)
    assert set(wells.well) <= {f"{r}{c}" for r in "ABCDEFGHIJKLMNOP" for c in range(1, 25)}
    assert {"ntc", "extraction_blank", "standard", "positive", "negative_matrix", "sample"} <= set(wells.role)
    assert set(wells.target_id) >= {"T1", "T2", "T3", "T4"}                  # every quadrant carries its own controls


@acceptance("T-384", 2)
def test_T_384_calls_equal_oracle(tmp_path):
    r = run_package("syn-384", tmp_path)
    expected = oracle("syn-384", "calls")
    got = r.calls.sort_values(["plate_id", "sample_id", "target_id"]).reset_index(drop=True)
    assert list(got.call) == list(expected.call)                            # all four analyte targets call
    assert {"T1", "T2", "T3", "T4"} <= set(got.target_id)
    gate = oracle("syn-384", "gate_decisions")
    for row in gate.itertuples():
        assert r.gate_of(row.plate_id, row.target_id) == row.gate           # expectation matrix holds per quadrant
    assert r.text("figure_data.csv")                                        # plate heatmap handles 16 x 24


@acceptance("T-DUP", 2)
def test_T_DUP_replicate_policy_and_flags(tmp_path):
    r = run_package("syn-dup", tmp_path)
    plan_truth = truth("syn-dup", "expected_calls_plan_v21")
    got = r.calls.merge(plan_truth, left_on=["plate_id", "sample_id", "target_id"],
                        right_on=["plate", "sample_name", "target"])
    assert (got.n_wells_x == got.n_wells_y).all() and set(got.n_wells_x) == {1, 2, 3}
    flags = {(row.plate_id, row.sample_id, row.target_id): set(codes(row.replicate_flags_x)) for row in got.itertuples()}
    assert "discordant" in flags[("D02", "SYN_013", "T1")]                  # the injected dropout
    assert "high_dispersion" in flags[("D03", "SYN_019", "T1")]             # the injected high-dispersion pair
    d01 = r.verdicts[(r.verdicts.plate_id == "D01") & (r.verdicts.check_id == "sample_dispersion")]
    assert d01.empty                                                         # n = 1: dispersion QC absent


@acceptance("T-NOIPC", 2)
def test_T_NOIPC_scope_none(tmp_path):
    r = run_package("syn-v1", tmp_path)
    assert not (r.calls.call == "invalid").any()
    assert not r.verdicts.check_id.eq("ipc_matrix_control").any()
    assert "IPC not used" in r.text("report.md")
    withheld = r.calls[r.calls.call == "withheld"]
    assert set(zip(withheld.plate_id, withheld.target_id, strict=True)) == {("W02", "Pf")}


def _quirk_run(tmp_path) -> Results:
    return run_package("syn-core", tmp_path)


@acceptance("T-QUIRK-1", 1)
def test_T_QUIRK_1_cq_reported_for_no_amp_wells(tmp_path):
    obs = pd.read_csv(_quirk_run(tmp_path).root.parent / "ingest" / "observations.csv")
    row = obs[(obs.plate_id == "R01") & (obs.well == "A7") & (obs.target_id == "Pm")].iloc[0]
    assert row.state == "no_signal" and pd.isna(row.cq) and row.cq_vendor == pytest.approx(22.71)


@acceptance("T-QUIRK-2", 1)
def test_T_QUIRK_2_ct_mean_sd_ignored(tmp_path):
    r = _quirk_run(tmp_path)
    obs = pd.read_csv(r.root.parent / "ingest" / "observations.csv")
    assert "ct_mean" not in obs.columns and "ct_sd" not in obs.columns       # never an input to any statistic


@acceptance("T-QUIRK-3", 1)
def test_T_QUIRK_3_threshold_unit_mismatch(tmp_path):
    r = _quirk_run(tmp_path)
    obs = pd.read_csv(r.root.parent / "ingest" / "observations.csv")
    assert obs.threshold_mode.isin(["auto", "manual", "unknown"]).all()
    assert "threshold" in r.text("report.md").lower() and "not comparable" in r.text("report.md")


@acceptance("T-QUIRK-4", 1)
def test_T_QUIRK_4_fit_stats_only_from_standard_rows(tmp_path):
    r = _quirk_run(tmp_path)
    obs = pd.read_csv(r.root.parent / "ingest" / "observations.csv")
    with_stats = obs[obs.vendor_stats.notna()]
    wells = pd.read_csv(r.root.parent / "ingest" / "wells.csv")
    roles = wells.set_index(["plate_id", "well", "target_id"]).role
    keyed = list(zip(with_stats.plate_id, with_stats.well, with_stats.target_id, strict=True))
    assert {roles[k] for k in keyed} == {"standard"}


@acceptance("T-QUIRK-5", 1)
def test_T_QUIRK_5_numeric_strings_are_coerced_and_counted(tmp_path):
    numeric_strings = _make_numeric_strings(tmp_path)
    assert cli("ingest", str(numeric_strings), "--out", str(tmp_path / "ok")).returncode == 0
    audit = pd.read_csv(tmp_path / "ok" / "ingest_audit.csv")
    assert (audit.coerced_values > 0).any()
    broken = _make_uncoercible(tmp_path)
    assert cli("ingest", str(broken), "--out", str(tmp_path / "x")).returncode == 2


@acceptance("T-RDES", 3)
def test_T_RDES_round_trip_and_validation(core: Results, tmp_path):
    out = tmp_path / "export"
    assert cli("export", "exp.yaml", "--in", str(core.root), "--format", "rdes", "--out", str(out)).returncode == 0
    assert cli("import", str(next(out.glob("*.rdes*"))), "--format", "rdes", "--out", str(tmp_path / "rt")).returncode == 0
    pd.testing.assert_frame_equal(pd.read_csv(tmp_path / "rt" / "observations.csv"),
                                  pd.read_csv(core.root.parent / "ingest" / "observations.csv"))


@acceptance("T-RDML", 3)
def test_T_RDML_round_trip_and_all_versions(core: Results, tmp_path):
    out = tmp_path / "export"
    assert cli("export", "exp.yaml", "--in", str(core.root), "--format", "rdml13", "--out", str(out)).returncode == 0
    from qpkg.io.adapters import rdml

    baseline = None
    for version in ("1.1", "1.2", "1.3", "1.4"):
        table = rdml.read(out / f"sample_v{version}.rdml", {})
        baseline = table if baseline is None else baseline
        pd.testing.assert_frame_equal(table, baseline)                      # same observation table from every version


@acceptance("T-PARITY", 5)
def test_T_PARITY_cli_vs_nextflow(tmp_path):
    cli = run_package("syn-core", tmp_path / "cli")
    nf = subprocess.run(["nextflow", "run", "workflows/main.nf", "--exp", str(tmp_path / "cli" / "config" / "experiment.yaml"),
                         "--out", str(tmp_path / "nf")], capture_output=True, text=True)
    assert nf.returncode == 0
    for name in ("calls.csv", "verdicts.csv", "curve_fits.csv"):
        assert (cli.root / name).read_bytes() == (tmp_path / "nf" / name).read_bytes()


@acceptance("T-GRAPH", 1)
def test_T_GRAPH_import_graph_has_no_upward_edge():
    from qpkg.testing import import_graph

    graph = import_graph()
    assert graph.upward_edges() == []
    assert graph.imports_of("qpkg.provenance") <= {"qpkg.model"}


@acceptance("T-META", 1)
def test_T_META_metadata_agrees():
    from qpkg.testing import metadata_view

    view = metadata_view()
    assert len({view.pyproject_version, view.package_version, view.citation_version}) == 1
    assert len({view.pyproject_license, view.license_file_spdx, view.identity_license}) == 1
    assert len({view.pyproject_repository, view.citation_repository, view.identity_repository}) == 1


# Builders for corrupted inputs. They describe the exact input each test needs; the Phase 1 builder adapts
# them to the final config layout (file names under `config/`), not the assertions above.

def _edit_workbook(variant: str, plate_file: str, tmp_path: Path, edit) -> Path:
    """Copy the plates of `variant` to tmp_path and apply `edit(Results worksheet)` to one workbook."""
    import shutil

    import openpyxl

    root = tmp_path / "plates"
    shutil.copytree(plates_for(variant), root)
    path = root / plate_file
    wb = openpyxl.load_workbook(path)
    edit(wb["Results"])
    wb.save(path)
    return root


def _headers(ws) -> dict:
    return {ws.cell(47, j).value: j for j in range(1, ws.max_column + 1)}


def _corrupt_one_status_cell(tmp_path: Path) -> Path:
    def edit(ws):
        h = _headers(ws)
        ws.cell(48 + 5, h["Amp Status"], "Inconclusive" if ws.cell(48 + 5, h["Amp Status"]).value != "Inconclusive" else "Amp")
    return _edit_workbook("syn-core", "SYNTHETIC_18S_qPCR_R01.xlsx", tmp_path, edit)


def _make_numeric_strings(tmp_path: Path) -> Path:
    def edit(ws):
        h = _headers(ws)
        for r in range(48, 60):
            v = ws.cell(r, h["CT"]).value
            if isinstance(v, float):
                ws.cell(r, h["CT"], repr(v))
    return _edit_workbook("syn-core", "SYNTHETIC_18S_qPCR_R01.xlsx", tmp_path, edit)


def _make_uncoercible(tmp_path: Path) -> Path:
    def edit(ws):
        h = _headers(ws)
        ws.cell(48, h["CT"], "12,5x")
    return _edit_workbook("syn-core", "SYNTHETIC_18S_qPCR_R01.xlsx", tmp_path / "bad", edit)


def _experiment_with_renamed_control(tmp_path: Path, plate: str, well: str, new_role: str) -> Path:
    exp = compile_config("syn-core", tmp_path)
    layout_file = exp.with_name("layouts") / f"{plate}.yaml"
    layout = yaml.safe_load(layout_file.read_text())
    layout["wells"][well]["role"] = new_role
    layout_file.write_text(yaml.safe_dump(layout))
    return exp


def _experiment_with_duplicate_plate_id(tmp_path: Path, plate: str) -> Path:
    exp = compile_config("syn-core", tmp_path)
    table = exp.with_name("plates.csv")
    plates = pd.read_csv(table)
    dup = plates[plates.plate_id == plate].copy()
    dup["source_file"] = dup["source_file"] + ".copy"
    pd.concat([plates, dup]).to_csv(table, index=False)
    return exp


def _experiment_with_slot(tmp_path: Path, slot: int, n_slots: int) -> Path:
    exp = compile_config("syn-core", tmp_path)
    assignment = exp.with_name("assignment.csv")
    frame = pd.read_csv(assignment)
    frame.loc[0, "slot"] = slot
    assert slot < 1 or slot > n_slots
    frame.to_csv(assignment, index=False)
    return exp


def _experiment_with_join_key(tmp_path: Path, key: str) -> Path:
    exp = compile_config("syn-core", tmp_path)
    doc = yaml.safe_load(exp.read_text())
    doc["design"] = {"assignment": "assignment.csv", "join_key": key}
    exp.write_text(yaml.safe_dump(doc))
    return exp
