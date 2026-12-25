"""Behaviour of the Phase 1 layers: well states, ids, reconciliation, config validation, ingest and manifest."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from qpkg.cli.fixture import find_fixture_dir, load_tool
from qpkg.cli.main import run
from qpkg.io.adapters import quantstudio_xlsx
from qpkg.io.excel import read_workbook
from qpkg.layout.compile import compile_layout
from qpkg.model.errors import ConfigError, PlateMapError, SchemaViolation, UnreadableInput
from qpkg.model.ids import normalise
from qpkg.model.tables import Observations, WellDesign, read_table
from qpkg.qc.plate_map_gate import ReconcilePolicy, ValidatedObservations, reconcile, reconcile_specimens
from qpkg.qc.well_state import assign_states


def _raw(flag, cq, **extra) -> pd.DataFrame:
    return pd.DataFrame([{"plate_id": "P1", "well": "A1", "target_id": "T1", "vendor_flag": flag, "cq_vendor": cq,
                          **extra}])


@pytest.mark.parametrize("flag, cq, state, censored", [
    ("Amp", 25.0, "amplified", None),
    ("No Amp", 22.71, "no_signal", 45),
    ("Inconclusive", 38.0, "inconclusive", None),
    (None, None, "undetermined", 45),
    (None, 30.0, "undetermined", 45),
    ("Amp", None, "undetermined", 45),
])
def test_well_state_table(flag, cq, state, censored):
    row = assign_states(_raw(flag, cq), None, 45).frame.iloc[0]
    assert row.state == state and row.censored_at_cycle == censored
    assert (row.cq == cq) if state == "amplified" else pd.isna(row.cq)


def test_omitted_well_is_excluded_with_a_reason():
    row = assign_states(_raw("Amp", 25.0, omitted=True), None, 45).frame.iloc[0]
    assert (row.state, row.state_reason) == ("excluded", "vendor_omit")


def test_format_without_flags_uses_cq_presence():
    vocab = quantstudio_xlsx.vocabulary()._replace(flags=False)
    assert assign_states(_raw(None, 30.0), vocab, 45).frame.state.iloc[0] == "amplified"


def test_unknown_vendor_status_is_not_guessed():
    with pytest.raises(UnreadableInput):
        assign_states(_raw("Maybe", 30.0), None, 45)


def test_normaliser_keeps_distinct_ids_apart():
    assert list(normalise(pd.Series(["A-1", "B-1", "A-1"]), "strip_separators")) == ["a1", "b1", "a1"]


def test_tables_reject_rows_that_break_their_schema(tmp_path):
    with pytest.raises(SchemaViolation):
        Observations.validate(pd.DataFrame([{"plate_id": "P1", "well": "A1", "target_id": "T1", "state": "clean",
                                             "censored_at_cycle": None}]))
    path = tmp_path / "wells.csv"
    path.write_text("plate_id,well,target_id,role,sample_id\nP1,A01,T1,sample,S1\n")
    with pytest.raises(SchemaViolation):
        read_table("well", path)


def _plate(samples: dict[str, str], tasks: dict[str, str] | None = None):
    """A design of sample wells and the matching observations; `samples` maps well -> exported sample name."""
    design = WellDesign.validate(pd.DataFrame(
        [{"plate_id": "P1", "well": w, "target_id": "T1", "role": "sample", "sample_id": s}
         for w, s in {"A1": "S1", "B1": "S2"}.items()]))
    obs = assign_states(pd.concat([_raw("No Amp", None, sample_name=name,
                                        task=(tasks or {}).get(well, "unknown")).assign(well=well)
                                   for well, name in samples.items()], ignore_index=True), None, 45)
    return obs, design


POLICY = ReconcilePolicy({"sample": "unknown"})


@pytest.mark.parametrize("exported, tasks, expected", [
    ({"A1": "S2", "B1": "S1"}, None, {"A1": "wrong_slot", "B1": "wrong_slot"}),
    ({"A1": "S9", "B1": "S2"}, None, {"A1": "misplaced", "B1": "matched"}),
    ({"A1": "S1", "B1": "S2"}, {"B1": "ntc"}, {"A1": "matched", "B1": "misplaced"}),
    ({"A1": "S1", "C1": "S2"}, None, {"A1": "matched", "B1": "absent", "C1": "unexpected"}),
])
def test_reconciliation_classifies_both_directions(exported, tasks, expected):
    with pytest.raises(PlateMapError) as err:
        reconcile(*_plate(exported, tasks), POLICY)
    assert {r["well"]: r["status"] for r in err.value.rows} == expected


def test_validated_observations_only_come_from_the_gate():
    obs, design = _plate({"A1": "S1", "B1": "S2"})
    assert isinstance(reconcile(obs, design, POLICY), ValidatedObservations)
    with pytest.raises(TypeError):
        ValidatedObservations(obs.frame, [])


@pytest.mark.parametrize("listed, status", [(["S1", "S2", "S3"], {"S3": "no_wells"}), (["S1"], {"S2": "unlisted"})])
def test_specimen_reconciliation_runs_both_ways(listed, status):
    _, design = _plate({"A1": "S1", "B1": "S2"})
    assignment = pd.DataFrame({"sample": ["S1", "S2"]})
    with pytest.raises(PlateMapError) as err:
        reconcile_specimens(listed, assignment, design.frame)
    assert {r["sample_id"]: r["status"] for r in err.value.specimens if r["status"] != "matched"} == status


def test_presets_compile_and_report_their_wells():
    for preset in ("96_blocks", "96_rows", "384_quadrant"):
        wells = compile_layout(preset, plate="X")
        assert len(wells) and not wells.frame.duplicated(["well", "target_id"]).any()


def test_assignment_slot_outside_the_layout_is_an_error():
    for slot in (0, 13):
        frame = pd.DataFrame([{"sample": "S1", "plate": "X", "slot": slot, "role": "primary"}])
        with pytest.raises(ConfigError, match="out of range"):
            compile_layout("96_blocks", "X", frame)


@pytest.fixture(scope="module")
def generic(tmp_path_factory) -> Path:
    """A compiled config set of syn-generic pointing at its generated plates."""
    fixtures = find_fixture_dir()
    root = tmp_path_factory.mktemp("generic")
    load_tool(fixtures).generate(root / "data", variants=["syn-generic"])
    plan = fixtures / "variants" / "syn-generic" / "neutral_plan.json"
    assert run(["--quiet", "plan", "compile", str(plan), "--out", str(root / "config")]) == 0
    local = {"data_root": str(root / "data" / "syn-generic" / "plates")}
    (root / "config" / "config.local.yaml").write_text(yaml.safe_dump(local))
    return root


def test_both_excel_engines_give_the_same_adapter_rows(generic):
    pytest.importorskip("python_calamine")
    path = generic / "data" / "syn-generic" / "plates" / "G01.xlsx"
    calamine, openpyxl = (read_workbook(path, engine)["Results"] for engine in ("calamine", "openpyxl"))
    def trimmed(rows):
        out = [[v for v in row] for row in rows]
        for row in out:
            while row and row[-1] is None:
                row.pop()
        return out
    assert trimmed(calamine) == trimmed(openpyxl)


def test_compile_report_says_where_each_value_came_from(generic, tmp_path):
    def sources(report: Path) -> dict:
        return {v["key"]: v["source"] for v in json.loads(report.read_text())["values"]}

    assert sources(generic / "config" / "plan_compile_report.json")["claim"] == "default"
    plan = Path(__file__).resolve().parents[2] / "examples" / "generic-detection" / "neutral_plan.json"
    assert run(["--quiet", "plan", "compile", str(plan), "--out", str(tmp_path)]) == 0
    assert sources(tmp_path / "plan_compile_report.json")["claim"] == "plan"


def test_validate_prints_every_violation(generic, tmp_path, capsys):
    exp = generic / "config" / "experiment.yaml"
    rules = generic / "config" / "rules.yaml"
    original = rules.read_text()
    doc = yaml.safe_load(original)
    doc["calling"]["positive_cq_max"] = 50
    doc["qc"]["required_checks"].append("no_such_check")
    rules.write_text(yaml.safe_dump(doc))
    try:
        assert run(["validate", str(exp)]) == 5
    finally:
        rules.write_text(original)
    err = capsys.readouterr().err
    assert "positive_cq_max 50" in err and "no_such_check" in err


def test_disabled_independent_reread_is_recorded(generic, tmp_path):
    table = generic / "config" / "plates.csv"
    original = table.read_text()
    pd.read_csv(table).assign(adapter_options='{"independent_reread": false}').to_csv(table, index=False)
    try:
        assert run(["--quiet", "ingest", str(generic / "config" / "experiment.yaml"), "--out", str(tmp_path)]) == 0
    finally:
        table.write_text(original)
    audit = read_table("ingest_audit", tmp_path / "ingest_audit.csv")
    assert not audit.independent_reread.any()


def test_mismatch_writes_the_evidence_and_no_observations(generic, tmp_path):
    table = generic / "config" / "assignment.csv"
    original = table.read_text()
    frame = pd.read_csv(table)
    first = frame.index[:2]
    frame.loc[first, "slot"] = frame.loc[first, "slot"].to_numpy()[::-1]
    frame.to_csv(table, index=False)
    (tmp_path / "observations.csv").write_text("stale")
    try:
        assert run(["ingest", str(generic / "config" / "experiment.yaml"), "--out", str(tmp_path)]) == 6
    finally:
        table.write_text(original)
    assert not (tmp_path / "observations.csv").exists()
    rows = read_table("plate_map_validation", tmp_path / "plate_map_validation.csv")
    assert set(rows.status) == {"matched", "wrong_slot"}
    assert json.loads((tmp_path / "run_manifest.json").read_text())["commands"][0]["exit_code"] == 6


def test_missing_plate_file_is_unreadable_input(generic, tmp_path):
    local = generic / "config" / "config.local.yaml"
    original = local.read_text()
    local.write_text(yaml.safe_dump({"data_root": str(tmp_path / "nowhere")}))
    try:
        assert run(["ingest", str(generic / "config" / "experiment.yaml"), "--out", str(tmp_path / "out")]) == 4
    finally:
        local.write_text(original)


def test_data_root_is_not_part_of_the_resolved_config_hash(generic, tmp_path):
    exp = generic / "config" / "experiment.yaml"
    hashes = []
    local = generic / "config" / "config.local.yaml"
    original = local.read_text()
    moved = tmp_path / "moved"
    moved.symlink_to(generic / "data" / "syn-generic" / "plates")
    try:
        for name in ("first", "second"):
            assert run(["--quiet", "ingest", str(exp), "--out", str(tmp_path / name)]) == 0
            hashes.append(json.loads((tmp_path / name / "run_manifest.json").read_text())["config"]["resolved_sha256"])
            local.write_text(yaml.safe_dump({"data_root": str(moved)}))
    finally:
        local.write_text(original)
    assert hashes[0] == hashes[1]


def test_schema_check_reports_drift(tmp_path, capsys):
    assert run(["--quiet", "schema", "check"]) == 0
    assert run(["schema", "emit", "--quiet", "--out", str(tmp_path)]) == 0
    (tmp_path / "well.schema.json").write_text("{}\n")
    assert run(["--log-json", "schema", "check", "--out", str(tmp_path)]) == 9
    assert "well.schema.json: differs" in capsys.readouterr().err
