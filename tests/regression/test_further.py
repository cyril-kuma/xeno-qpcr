"""Design 8.5 further regression tests (T-V01 ... T-META) as strict-xfail stubs, and A.2 (T-QUIRK-1..5)."""

from __future__ import annotations

import hashlib
import re
import subprocess
import zipfile
from pathlib import Path

import pandas as pd
import pytest
import yaml

from ._support import (
    Results,
    acceptance,
    cli,
    codes,
    compile_config,
    converted,
    edit_workbook,
    ingest_package,
    oracle,
    run_config,
    run_package,
    set_data_root,
    truth,
)


@converted("T-V01", 1)
def test_T_V01_status_drift_aborts_ingest(tmp_path, monkeypatch):
    exp = compile_config("syn-core", tmp_path)
    from cqgate.io.adapters import quantstudio_xlsx

    real_read = quantstudio_xlsx.read

    def drifting_read(path, options):
        raw = real_read(path, options)
        first = raw.index[0]
        raw.loc[first, "vendor_flag"] = "Amp" if raw.loc[first, "vendor_flag"] != "Amp" else "No Amp"
        return raw

    monkeypatch.setattr(quantstudio_xlsx, "read", drifting_read)
    assert cli("ingest", str(exp), "--out", str(tmp_path / "out")).returncode == 2


@acceptance("T-V01", 3)
def test_T_V01_weaker_guarantee_is_reported(tmp_path):
    exp = compile_config("syn-core", tmp_path)
    table = exp.with_name("plates.csv")
    pd.read_csv(table).assign(adapter_options='{"independent_reread": false}').to_csv(table, index=False)
    assert "independent_reread: false" in run_config(exp, tmp_path / "results").text("report.md")


@converted("T-ROLE", 1)
def test_T_ROLE_design_role_must_agree_with_instrument_task(tmp_path):
    exp = _experiment_with_renamed_control(tmp_path, plate="R01", well="A3", new_role="positive")
    proc = cli("ingest", str(exp), "--out", str(tmp_path / "out"))
    assert proc.returncode == 6 and "A3" in proc.stderr


@converted("T-DUPID", 1)
def test_T_DUPID_two_inputs_same_plate_id(tmp_path):
    exp = _experiment_with_duplicate_plate_id(tmp_path, plate="R01")
    assert cli("ingest", str(exp), "--out", str(tmp_path / "out")).returncode == 3


@converted("T-SLOT", 1)
def test_T_SLOT_out_of_range_layout_slots(tmp_path):
    for slot in (0, 13):
        exp = _experiment_with_slot(tmp_path / f"s{slot}", slot=slot, n_slots=12)
        proc = cli("validate", str(exp))
        assert proc.returncode == 5                                        # ConfigError; no silent wells


@converted("T-COLL", 1)
def test_T_COLL_id_normalisation_collision():
    from cqgate.model.ids import normalise

    with pytest.raises(ValueError) as err:
        normalise(pd.Series(["NS_003", "NS003"]), rule="strip_separators")
    assert "NS_003" in str(err.value) and "NS003" in str(err.value)


@converted("T-V02", 1)
def test_T_V02_misspelled_join_key_lists_columns(tmp_path):
    exp = _experiment_with_join_key(tmp_path, key="smpl_key")
    proc = cli("validate", str(exp))
    assert proc.returncode == 5
    for column in pd.read_csv(exp.with_name("samples.csv")).columns:        # the available columns are listed
        assert re.search(rf"\b{re.escape(column)}\b", proc.stderr), column


@acceptance("T-OVR", 2)
def test_T_OVR_invalid_overrides_write_nothing(core: Results, tmp_path):
    good = {"override_id": "O1", "plate_id": "R04", "target_id": "Pf", "author": "tester",
            "timestamp": "2026-12-25T12:00:00Z", "verdict_ids": [core.verdict("ntc_clean", "R04", "Pf").iloc[0].verdict_id],
            "reason": "x" * 40, "verdict_table_sha256": core.verdict_table_sha256}
    cases = {"short reason": dict(good, reason="too short"),
             "unknown verdict": dict(good, verdict_ids=["deadbeef0000"]),
             "stale hash": dict(good, verdict_table_sha256="0" * 64)}
    for name, record in cases.items():
        path = tmp_path / f"{name.replace(' ', '_')}.yaml"
        path.write_text(yaml.safe_dump([record]))
        out = tmp_path / f"out_{name.replace(' ', '_')}"
        proc = cli("gate", str(core.exp), "--in", str(core.root), "--overrides", str(path), "--out", str(out))
        assert proc.returncode == 7, name
        assert not out.exists() or not any(out.iterdir())                  # nothing written


@acceptance("T-RERUN", 2)
def test_T_RERUN_list_and_fail_on_closed(core: Results, tmp_path):
    rerun = core.rerun
    assert len(rerun) == 4
    assert set(zip(rerun.plate_id, rerun.target_id, strict=True)) == {("R04", "Pf"), ("R04", "Pm"), ("R05", "Pm"), ("R06", "Po")}
    assert rerun.reason_codes.map(codes).map(bool).all()
    assert rerun.corrective_actions.fillna("").str.strip().astype(bool).all()
    proc = cli("gate", str(core.exp), "--in", str(core.root), "--out", str(tmp_path / "gate"), "--fail-on-closed")
    assert proc.returncode == 10


@acceptance("T-REPORT", 3)
def test_T_REPORT_section3_equals_gate_decisions(core: Results, tmp_path):
    g = core.gate
    closed = set(zip(g[g.gate == "closed"].plate_id, g[g.gate == "closed"].target_id, strict=True))
    assert _listed_pairs(_gate_section(core), g) == closed
    open_run = run_package("syn-generic", tmp_path / "open")
    assert not (open_run.gate.gate == "closed").any()
    assert "no pair closed" in _gate_section(open_run)                     # present when empty
    assert _listed_pairs(_gate_section(open_run), open_run.gate) == set()


def _listed_pairs(section: str, gate: pd.DataFrame) -> set[tuple[str, str]]:
    """The plate x target pairs that have a table row in a report section."""
    rows = [{cell.strip() for cell in line.split("|")} for line in section.splitlines() if line.startswith("|")]
    return {(p, t) for p, t in zip(gate.plate_id, gate.target_id, strict=True) if any(p in r and t in r for r in rows)}


def _gate_section(r: Results) -> str:
    return [s for s in r.text("report.md").split("\n## ") if s.lower().startswith("gate and re-run")][0]


@acceptance("T-REPLICATE-AMBIG", 2)
def test_T_REPLICATE_AMBIG_primary_by_design_not_file_order(tmp_path):
    # SYN_020: Pf positive on R01; Pf negative and Pm withheld on R05
    for primary, want in (("R01", "detected"), ("R05", "indeterminate")):
        results = []
        for order in (1, -1):
            exp = compile_config("syn-core", tmp_path / f"{primary}_{order}")
            table = exp.with_name("plates.csv")
            pd.read_csv(table).iloc[::order].to_csv(table, index=False)
            _set_primary(exp, "SYN_020", primary)
            spec = run_config(exp, tmp_path / f"{primary}_{order}" / "results").specimens
            assert list(spec[spec.sample_id == "SYN_020"].result) == [want]
            results.append(spec.sort_values(list(spec.columns)).reset_index(drop=True))
        pd.testing.assert_frame_equal(*results)


def _set_primary(exp: Path, sample: str, plate: str) -> None:
    table = exp.with_name("assignment.csv")
    frame = pd.read_csv(table)
    mine = frame["sample"] == sample
    frame.loc[mine, "role"] = (frame.loc[mine, "plate"] == plate).map({True: "primary", False: "replicate"})
    frame.loc[mine, "replicate_of"] = (frame.loc[mine, "plate"] != plate).map({True: plate, False: ""})
    frame.to_csv(table, index=False)


@converted("T-DET", 1)
def test_T_DET_ingest_outputs_are_byte_identical(tmp_path):
    exp = compile_config("syn-core", tmp_path)
    for name in ("a", "b"):
        assert cli("ingest", str(exp), "--out", str(tmp_path / name)).returncode == 0
    a, b = Results(tmp_path / "a"), Results(tmp_path / "b")
    tables = sorted(p.name for p in a.root.glob("*.csv"))
    assert tables == ["ingest_audit.csv", "observations.csv", "plate_map_validation.csv", "plates.csv",
                      "specimen_reconciliation.csv", "wells.csv"]
    for name in tables:
        assert (a.root / name).read_bytes() == (b.root / name).read_bytes(), name
    ma, mb = a.manifest, b.manifest
    for key in ("run_id", "created", "commands"):
        ma.pop(key), mb.pop(key)
    assert ma == mb                                                         # differ only in run_id, time, commands


@acceptance("T-DET", 2)
def test_T_DET_byte_identical_outputs(tmp_path):
    exp = compile_config("syn-core", tmp_path)
    a = run_config(exp, tmp_path / "a")
    b = run_config(exp, tmp_path / "b")
    for name in ("calls.csv", "verdicts.csv", "curve_fits.csv"):
        assert (a.root / name).read_bytes() == (b.root / name).read_bytes()
    ma, mb = a.manifest, b.manifest
    for key in ("run_id", "created", "commands"):
        ma.pop(key), mb.pop(key)
    assert ma == mb                                                         # differ only in run_id, time, commands


@converted("T-MANIFEST", 1)
def test_T_MANIFEST_validates_and_hashes(tmp_path):
    import jsonschema

    from cqgate.model.schema_defs import build_schema

    ingest = ingest_package("syn-core", tmp_path)
    manifest = ingest.manifest
    jsonschema.Draft202012Validator(build_schema("manifest")).validate(manifest)
    for item in manifest["inputs"]:
        assert hashlib.sha256(Path(item["path"]).read_bytes()).hexdigest() == item["sha256"]
    rules = ingest.exp.parent / yaml.safe_load(ingest.exp.read_text())["rules"]
    assert manifest["rules"]["sha256"] == hashlib.sha256(rules.read_bytes()).hexdigest()
    assert {"design", "bootstrap"} <= set(manifest["seeds"])                # keys present, null allowed


@converted("T-384", 1)
def test_T_384_layout_validates(tmp_path):
    from cqgate.layout.compile import compile_layout
    from cqgate.layout.registry import get_layout

    layout = get_layout("384_quadrant")                                      # presets hold geometry only
    layout["generator"]["params"].update(standards=[1e5, 1e4, 1e3, 1e2, 1e1, 1e0], standard_replicates=2)
    wells = compile_layout(layout, plate="Q01", assignment=None)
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


@acceptance("T-384", 3)
def test_T_384_plate_heatmap_data(tmp_path):
    assert run_package("syn-384", tmp_path).text("figure_data.csv")         # plate heatmap handles 16 x 24


@acceptance("T-DUP", 2)
def test_T_DUP_replicate_policy_and_flags(tmp_path):
    r = run_package("syn-dup", tmp_path)
    plan_truth = truth("syn-dup", "expected_calls_plan_v21")
    got = r.calls.merge(plan_truth, left_on=["plate_id", "sample_id", "target_id"],
                        right_on=["plate", "sample_name", "target"])
    assert len(got) == len(plan_truth) == len(r.calls)
    assert (got.call == got.plan_v21_call.map({"POS": "positive", "NEG": "negative", "INVALID": "invalid"})).all()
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
    withheld = r.calls[r.calls.call == "withheld"]
    assert set(zip(withheld.plate_id, withheld.target_id, strict=True)) == {("W02", "Pf")}


@acceptance("T-NOIPC", 3)
def test_T_NOIPC_report_states_ipc_not_used(tmp_path):
    assert "IPC not used" in run_package("syn-v1", tmp_path).text("report.md")


def _observations(variant: str, tmp_path: Path) -> pd.DataFrame:
    return ingest_package(variant, tmp_path).table("observations")


@converted("T-QUIRK-1", 1)
def test_T_QUIRK_1_cq_reported_for_no_amp_wells(tmp_path):
    obs = _observations("syn-s04", tmp_path)
    row = obs[(obs.plate_id == "R01") & (obs.well == "A7") & (obs.target_id == "Pm")].iloc[0]
    assert row.state == "no_signal" and pd.isna(row.cq) and row.cq_vendor == pytest.approx(22.71)


@converted("T-QUIRK-2", 1)
def test_T_QUIRK_2_ct_mean_sd_ignored(tmp_path):
    obs = _observations("syn-core", tmp_path)
    assert "ct_mean" not in obs.columns and "ct_sd" not in obs.columns       # never an input to any statistic


@converted("T-QUIRK-3", 1)
def test_T_QUIRK_3_threshold_unit_mismatch(tmp_path):
    obs = _observations("syn-core", tmp_path)
    assert obs.threshold_mode.isin(["auto", "manual", "unknown"]).all()


@acceptance("T-QUIRK-3", 3)
def test_T_QUIRK_3_report_states_units_are_not_comparable(tmp_path):
    report = run_package("syn-core", tmp_path).text("report.md")
    assert "threshold" in report.lower() and "not comparable" in report


@converted("T-QUIRK-4", 1)
def test_T_QUIRK_4_fit_stats_only_from_standard_rows(tmp_path):
    r = ingest_package("syn-core", tmp_path)
    obs = r.table("observations")
    with_stats = obs[obs.vendor_stats.notna()]
    roles = r.table("wells").set_index(["plate_id", "well", "target_id"]).role
    keyed = list(zip(with_stats.plate_id, with_stats.well, with_stats.target_id, strict=True))
    assert {roles[k] for k in keyed} == {"standard"}


@converted("T-QUIRK-5", 1)
def test_T_QUIRK_5_numeric_strings_are_coerced_and_counted(tmp_path):
    exp = compile_config("syn-core", tmp_path / "ok")
    set_data_root(exp, _make_numeric_strings(tmp_path / "ok"))
    assert cli("ingest", str(exp), "--out", str(tmp_path / "ok" / "out")).returncode == 0
    audit = pd.read_csv(tmp_path / "ok" / "out" / "ingest_audit.csv")
    assert (audit.coerced_values > 0).any()
    broken = compile_config("syn-core", tmp_path / "bad")
    set_data_root(broken, _make_uncoercible(tmp_path / "bad"))
    assert cli("ingest", str(broken), "--out", str(tmp_path / "bad" / "out")).returncode == 2


@acceptance("T-RDES", 3)
def test_T_RDES_round_trip_and_validation(core: Results, tmp_path):
    out = tmp_path / "export"
    assert cli("export", str(core.exp), "--in", str(core.root), "--format", "rdes", "--out", str(out)).returncode == 0
    assert cli("import", str(next(out.glob("*.rdes*"))), "--format", "rdes", "--out", str(tmp_path / "rt")).returncode == 0
    pd.testing.assert_frame_equal(pd.read_csv(tmp_path / "rt" / "observations.csv"), core.table("observations"))


@acceptance("T-RDML", 3)
def test_T_RDML_round_trip_and_all_versions(core: Results, tmp_path):
    out = tmp_path / "export"
    assert cli("export", str(core.exp), "--in", str(core.root), "--format", "rdml13", "--out", str(out)).returncode == 0
    exported = next(out.glob("*.rdml"))
    assert cli("import", str(exported), "--format", "rdml", "--out", str(tmp_path / "rt")).returncode == 0
    pd.testing.assert_frame_equal(pd.read_csv(tmp_path / "rt" / "observations.csv"), core.table("observations"))

    from lxml import etree

    specs = Path(__file__).resolve().parents[1] / "_spec_cache"
    with zipfile.ZipFile(exported) as archive:
        document = etree.fromstring(archive.read(archive.namelist()[0]))
    etree.XMLSchema(etree.parse(str(specs / "RDML_v1_3.xsd"))).assertValid(document)

    from cqgate.io.adapters import rdml

    tables = [rdml.read(specs / f"sample_v{version}.rdml", {}) for version in ("1.1", "1.2", "1.3", "1.4")]
    for table in tables[1:]:
        pd.testing.assert_frame_equal(table, tables[0])                     # same observation table from every version


@acceptance("T-PARITY", 5)
def test_T_PARITY_cli_vs_nextflow(tmp_path):
    cli = run_package("syn-core", tmp_path / "cli")
    nf = subprocess.run(["nextflow", "run", "workflows/main.nf", "--exp", str(cli.exp),
                         "--out", str(tmp_path / "nf")], capture_output=True, text=True)
    assert nf.returncode == 0
    for name in ("calls.csv", "verdicts.csv", "curve_fits.csv"):
        assert (cli.root / name).read_bytes() == (tmp_path / "nf" / name).read_bytes()


@converted("T-GRAPH", 1)
def test_T_GRAPH_import_graph_has_no_upward_edge():
    from cqgate.testing import import_graph

    graph = import_graph()
    assert graph.upward_edges() == []
    assert graph.imports_of("cqgate.provenance") <= {"cqgate.model"}


@converted("T-META", 1)
def test_T_META_metadata_agrees():
    from cqgate.testing import metadata_view

    view = metadata_view()
    assert view.pyproject_version == view.package_version
    assert (view.pyproject_license or "TBD-F9") == view.identity_license    # nothing declared means undecided
    assert (view.pyproject_repository or "TBD-F9") == view.identity_repository
    assert view.license_files and all(path.is_file() for path in view.license_files)


@acceptance("T-META", 5, needs="F9", raises=AssertionError)
def test_T_META_legacy_metadata_agrees():
    from cqgate.testing import metadata_view

    view = metadata_view()
    root = Path(__file__).resolve().parents[2]
    citation = yaml.safe_load((root / "CITATION.cff").read_text(encoding="utf-8"))
    licence_title = view.license_files[0].read_text(encoding="utf-8").splitlines()[0]
    documented = re.search(r"\*\*Version (\S+?)\.\*\*", (root / "README.md").read_text(encoding="utf-8"))
    assert {
        "CITATION.cff": (citation.get("version"), citation.get("license"), citation.get("repository-code")),
        "LICENSE": licence_title.removesuffix(" License"),
        "README.md": documented and documented[1],
    } == {
        "CITATION.cff": (view.package_version, view.identity_license, view.identity_repository),
        "LICENSE": view.identity_license,
        "README.md": view.package_version,
    }


# Builders for corrupted inputs. They describe the exact input each test needs; the Phase 1 builder adapts
# them to the final config layout (file names under `config/`), not the assertions above.

def _headers(ws) -> dict:
    return {ws.cell(47, j).value: j for j in range(1, ws.max_column + 1)}


def _make_numeric_strings(tmp_path: Path) -> Path:
    def edit(ws):
        h = _headers(ws)
        for r in range(48, 60):
            v = ws.cell(r, h["CT"]).value
            if isinstance(v, float):
                ws.cell(r, h["CT"], repr(v))
    return edit_workbook("syn-core", "SYNTHETIC_18S_qPCR_R01.xlsx", tmp_path, edit)


def _make_uncoercible(tmp_path: Path) -> Path:
    def edit(ws):
        h = _headers(ws)
        ws.cell(48, h["CT"], "12,5x")
    return edit_workbook("syn-core", "SYNTHETIC_18S_qPCR_R01.xlsx", tmp_path / "bad", edit)


def _experiment_with_renamed_control(tmp_path: Path, plate: str, well: str, new_role: str) -> Path:
    exp = compile_config("syn-core", tmp_path)
    plates = pd.read_csv(exp.with_name("plates.csv"))
    layout_file = exp.with_name("layouts") / f"{plates[plates.plate_id == plate].layout.iloc[0]}.yaml"
    layout = yaml.safe_load(layout_file.read_text())
    for entry in layout["wells"]:
        if entry["well"] == well:
            entry["role"] = new_role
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
