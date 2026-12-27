"""Ingest gaps of the software test (SYNTHETIC datasets): a wrong plate, quantity, reporter or Cq is never valid.

Every fault is injected by editing a generated workbook or config set, never by a hand-made fixture file.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pandas as pd
import pytest
import yaml

from cqgate.cli.fixture import find_fixture_dir
from cqgate.cli.main import run
from cqgate.cli.pipeline import _primary_once, load
from cqgate.layout.compile import compile_layout
from cqgate.model.checks import schema_errors
from cqgate.model.types import PlateRow

from ._support import VARIANTS, Results, cli, compile_config, edit_workbook, plates_for, set_data_root

R01 = "SYNTHETIC_18S_qPCR_R01.xlsx"
NAME = "SYNTHETIC_Plas_18S_{}"          # the experiment name the generator writes into each preamble
N_CYCLES = 45


def _titles(ws) -> tuple[int, dict[str, int]]:
    """The header row of the Results sheet and its column numbers."""
    for row in ws.iter_rows():
        values = [c.value for c in row]
        if "Well Position" in values:
            return row[0].row, {v: i + 1 for i, v in enumerate(values) if v}
    raise AssertionError("no header row")


def _each_row(ws):
    """(row number, columns) of every result row."""
    header, columns = _titles(ws)
    for r in range(header + 1, ws.max_row + 1):
        if ws.cell(r, columns["Well Position"]).value:
            yield r, columns


def _set(ws, where, column: str, change) -> list[str]:
    """Apply `change(old)` to `column` of every result row satisfying `where(get)`; returns their wells."""
    touched = []
    for r, columns in _each_row(ws):
        def get(title, r=r, columns=columns):
            return ws.cell(r, columns[title]).value

        if where(get):
            cell = ws.cell(r, columns[column])
            cell.value = change(cell.value)
            touched.append(get("Well Position"))
    return touched


def _plates(exp: Path, change) -> None:
    table = exp.with_name("plates.csv")
    frame = pd.read_csv(table, dtype=str, keep_default_na=False)
    change(frame).to_csv(table, index=False)


def _ingest(tmp_path: Path, edit=None, *, plates=None, assay=None, file: str = R01):
    """Compile syn-core, fault one workbook and the config set as asked, then `cqgate ingest`."""
    exp = compile_config("syn-core", tmp_path)
    if edit is not None:
        set_data_root(exp, edit_workbook("syn-core", file, tmp_path, edit))
    if plates is not None:
        _plates(exp, plates)
    if assay is not None:
        path = exp.parent / "assays" / "assay.yaml"
        doc = yaml.safe_load(path.read_text())
        assay(doc)
        path.write_text(yaml.safe_dump(doc))
    result = cli("ingest", str(exp), "--out", str(tmp_path / "out"))
    return result, Results(tmp_path / "out")


def _declare_names(frame: pd.DataFrame) -> pd.DataFrame:
    return frame.assign(experiment_name=[NAME.format(p) for p in frame.plate_id])


# --- Q-1 ------------------------------------------------------------------------------------------------------

def test_Q1_matching_experiment_names_pass_and_are_audited(tmp_path):
    result, out = _ingest(tmp_path, plates=_declare_names)
    assert result.returncode == 0
    audit = out.table("ingest_audit")
    assert set(audit.experiment_name_status) == {"match"}
    assert list(audit.experiment_name) == list(audit.experiment_name_declared)


def test_Q1_an_export_of_another_run_aborts_and_is_audited(tmp_path):
    result, out = _ingest(tmp_path, lambda ws: ws.cell(5, 2, NAME.format("R02")), plates=_declare_names)
    assert result.returncode == 2
    assert "R01" in result.stderr and NAME.format("R02") in result.stderr
    audit = out.table("ingest_audit").set_index("plate_id")
    assert audit.loc["R01", "experiment_name_status"] == "mismatch"
    assert audit.loc["R01", "experiment_name"] == NAME.format("R02")
    assert not (out.root / "observations.csv").exists()
    assert out.manifest["commands"][0]["exit_code"] == 2


def test_Q1_an_undeclared_name_is_recorded_not_compared(tmp_path):
    result, out = _ingest(tmp_path)
    assert result.returncode == 0
    audit = out.table("ingest_audit")
    assert set(audit.experiment_name_status) == {"undeclared"} and audit.experiment_name.notna().all()
    assert "warning: plate(s) R01, R02, R03, R04, R05, R06, V01: no experiment_name is declared" in result.stderr


def test_Q1_a_plan_carries_the_experiment_names_to_the_plates_table(tmp_path):
    plan = json.loads((VARIANTS / "syn-core" / "neutral_plan.json").read_text())
    for p in plan["plates"]:
        p["experiment_name"] = NAME.format(p["plate_id"])
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    assert run(["--quiet", "plan", "compile", str(path), "--out", str(tmp_path / "config")]) == 0
    exp = tmp_path / "config" / "experiment.yaml"
    set_data_root(exp, plates_for("syn-core"))
    assert cli("ingest", str(exp), "--out", str(tmp_path / "ok")).returncode == 0
    assert set(Results(tmp_path / "ok").table("ingest_audit").experiment_name_status) == {"match"}
    # the real Q06 fault: the exports of two runs filed under each other's plate
    plates = tmp_path / "swapped"
    shutil.copytree(plates_for("syn-core"), plates)
    first, second = plates / R01, plates / R01.replace("R01", "R02")
    held = first.read_bytes()
    first.write_bytes(second.read_bytes())
    second.write_bytes(held)
    set_data_root(exp, plates)
    assert cli("ingest", str(exp), "--out", str(tmp_path / "bad")).returncode == 2


def test_Q1_two_plate_rows_naming_one_workbook_abort(tmp_path):
    result, _ = _ingest(tmp_path, plates=lambda f: f.assign(source_file=[R01, R01, *f.source_file[2:]]))
    assert result.returncode == 5
    assert "R01, R02 name one workbook" in result.stderr


def test_Q1_a_copied_export_under_another_name_aborts(tmp_path):
    exp = compile_config("syn-core", tmp_path)
    plates = tmp_path / "plates"
    shutil.copytree(plates_for("syn-core"), plates)
    shutil.copyfile(plates / R01, plates / R01.replace("R01", "R02"))
    set_data_root(exp, plates)
    result = cli("ingest", str(exp), "--out", str(tmp_path / "out"))
    assert result.returncode == 2
    assert "plates R01, R02: the export files are identical" in result.stderr
    assert not (tmp_path / "out" / "observations.csv").exists()


def test_Q1_an_absolute_and_a_relative_name_of_one_workbook_abort(tmp_path):
    absolute = str(plates_for("syn-core") / R01)
    result, _ = _ingest(tmp_path, plates=lambda f: f.assign(source_file=[R01, absolute, *f.source_file[2:]]))
    assert result.returncode == 5 and "R01, R02 name one workbook" in result.stderr


@pytest.mark.parametrize("column", ["Quantity", "Reporter"])
def test_an_export_without_an_optional_column_warns(tmp_path, column):
    def rename(ws):
        header, columns = _titles(ws)
        ws.cell(header, columns[column], "Other")

    result, out = _ingest(tmp_path, rename)
    assert result.returncode == 0
    assert f"warning: plate(s) R01: the export has no {column} column" in result.stderr
    assert not out.table("ingest_audit").set_index("plate_id").loc["R01", f"{column.lower()}_checked"]


@pytest.mark.parametrize("folder", ["config", "config/../config"])
def test_an_out_folder_holding_an_input_is_refused_untouched(tmp_path, folder):
    exp = compile_config("syn-core", tmp_path)
    before = {p: p.read_bytes() for p in exp.parent.rglob("*") if p.is_file()}
    result = cli("ingest", str(exp), "--out", str(tmp_path / folder))
    assert result.returncode == 5 and "plates.csv" in result.stderr
    assert {p: p.read_bytes() for p in exp.parent.rglob("*") if p.is_file()} == before


def test_a_failed_load_keeps_inputs_beside_an_earlier_manifest(tmp_path):
    exp = compile_config("syn-core", tmp_path)
    earlier = {"outputs": [{"path": "observations.csv"}]}
    exp.with_name("run_manifest.json").write_text(json.dumps(earlier))
    exp.with_name("observations.csv").write_text("earlier")
    plates = exp.with_name("plates.csv").read_bytes()
    exp.with_name("rules.yaml").write_text("{}")
    assert cli("ingest", str(exp), "--out", str(exp.parent)).returncode == 5
    assert exp.with_name("plates.csv").read_bytes() == plates
    assert not exp.with_name("observations.csv").exists() and not exp.with_name("run_manifest.json").exists()


@pytest.mark.parametrize("manifest", [None, {"outputs": [{"path": "observations.csv"}]}])
def test_ingest_into_another_config_folder_is_refused_untouched(tmp_path, manifest):
    exp = compile_config("syn-core", tmp_path / "a")
    other = compile_config("syn-core", tmp_path / "b").parent
    if manifest is not None:
        (other / "run_manifest.json").write_text(json.dumps(manifest))
    before = {p: p.read_bytes() for p in other.rglob("*") if p.is_file()}
    result = cli("ingest", str(exp), "--out", str(other))
    assert result.returncode == 5 and "plates.csv" in result.stderr
    assert {p: p.read_bytes() for p in other.rglob("*") if p.is_file()} == before


@pytest.mark.parametrize("column, value, code", [("CT", None, 4), ("Reporter", "VIC", 2)])
def test_a_corrected_rerun_into_the_same_folder_succeeds(tmp_path, column, value, code):
    def fault(ws):
        header, columns = _titles(ws)
        if value is None:
            ws.cell(header, columns[column], "Other")
        else:
            _set(ws, lambda g: g("Target Name") == "IPC", column, lambda v: value)

    result, out = _ingest(tmp_path, fault)
    assert result.returncode == code, result.stderr
    assert (out.root / "plates.csv").exists() == (code == 2)
    exp = tmp_path / "config" / "experiment.yaml"
    set_data_root(exp, plates_for("syn-core"))
    assert cli("ingest", str(exp), "--out", str(out.root)).returncode == 0


def test_an_unreadable_cell_is_reported_with_the_other_disagreements(tmp_path):
    def wrong_name(frame):
        return frame.assign(experiment_name=["other run" if p == "R01" else "" for p in frame.plate_id])

    result, out = _ingest(tmp_path, lambda ws: _set(ws, lambda g: g("Well Position") == "A1" and
                                                   g("Target Name") == "Pf", "CT", lambda v: "12,5"),
                          plates=wrong_name, file=R01.replace("R01", "R02"))
    assert result.returncode == 2
    assert "'12,5' is not a number" in result.stderr and "'other run'" in result.stderr
    audit = set(out.table("ingest_audit").plate_id)
    assert "R01" in audit and "R02" not in audit


# --- Q-2 ------------------------------------------------------------------------------------------------------

def _scale_pf_standards(factor: float):
    return lambda ws: _set(ws, lambda g: g("Task") == "STANDARD" and g("Target Name") == "Pf", "Quantity",
                           lambda q: q * factor)


def test_Q2_standard_quantities_off_the_layout_abort_naming_the_wells(tmp_path):
    result, out = _ingest(tmp_path, _scale_pf_standards(0.1))
    assert result.returncode == 2
    assert "plate R01" in result.stderr and "exported quantity disagrees" in result.stderr
    assert "A1 Pf" in result.stderr
    assert out.table("ingest_audit").set_index("plate_id").loc["R01", "quantity_checked"]


def test_Q2_the_declared_tolerance_decides(tmp_path):
    def tolerance(doc):
        for target in doc["targets"]:
            if target.get("standards"):
                target["standards"]["quantity_rel_tolerance"] = 0.02

    assert _ingest(tmp_path / "within", _scale_pf_standards(1.01), assay=tolerance)[0].returncode == 0
    assert _ingest(tmp_path / "beyond", _scale_pf_standards(1.05), assay=tolerance)[0].returncode == 2
    assert _ingest(tmp_path / "tighter", _scale_pf_standards(1.005), assay=lambda d: tolerance(d) or [
        t["standards"].update(quantity_rel_tolerance=0.001) for t in d["targets"] if t.get("standards")]
    )[0].returncode == 2


def test_Q2_the_tolerance_comes_from_the_plan_or_its_profile_never_the_engine(tmp_path):
    def drop(doc):
        for target in doc["targets"]:
            (target.get("standards") or {}).pop("quantity_rel_tolerance", None)

    result, out = _ingest(tmp_path / "none", assay=drop)
    assert result.returncode == 2 and "standards.quantity_rel_tolerance" in result.stderr
    assert not out.table("ingest_audit").quantity_checked.any()
    exp = compile_config("syn-core", tmp_path / "compiled")
    report = json.loads((exp.parent / "plan_compile_report.json").read_text())
    assert [v["source"] for v in report["values"] if v["key"] == "quantity_rel_tolerance"] == ["profile"]


def test_Q2_a_duplicated_standard_row_is_the_plate_maps_finding(tmp_path):
    def duplicate(ws):
        for r, columns in _each_row(ws):
            if ws.cell(r, columns["Task"]).value == "STANDARD" and ws.cell(r, columns["Target Name"]).value == "Pf":
                row = ws.max_row + 1
                for c in columns.values():
                    ws.cell(row, c, ws.cell(r, c).value)
                return

    result, _ = _ingest(tmp_path, duplicate)
    assert result.returncode == 6 and "several rows for one well x target" in result.stderr


def test_Q2_an_empty_standard_quantity_is_a_disagreement(tmp_path):
    result, _ = _ingest(tmp_path, lambda ws: _set(ws, lambda g: g("Task") == "STANDARD" and g("Target Name") == "Pf",
                                                 "Quantity", lambda q: None))
    assert result.returncode == 2 and "export empty" in result.stderr


def test_Q2_an_absent_standard_row_is_the_plate_maps_finding(tmp_path):
    def remove(ws):
        for r, columns in _each_row(ws):
            if ws.cell(r, columns["Task"]).value == "STANDARD" and ws.cell(r, columns["Target Name"]).value == "Pf":
                ws.delete_rows(r)
                return

    result, out = _ingest(tmp_path, remove)
    assert result.returncode == 6, result.stderr
    assert "absent" in set(out.table("plate_map_validation").status)


@pytest.mark.parametrize("role", ["reference", "calibrator"])
def test_Q2_every_assay_with_standard_quantities_gets_the_tolerance(tmp_path, role):
    plan = json.loads((VARIANTS / "syn-core" / "neutral_plan.json").read_text())
    next(a for a in plan["assays"] if a["id"] == "Pm")["role"] = role
    for per_kind in plan["control_expectations"].values():
        per_kind[role] = per_kind["analyte"]
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    assert run(["--quiet", "plan", "compile", str(path), "--out", str(tmp_path / "config")]) == 0
    exp = tmp_path / "config" / "experiment.yaml"
    set_data_root(exp, plates_for("syn-core"))
    result = cli("ingest", str(exp), "--out", str(tmp_path / "out"))
    assert result.returncode == 0, result.stderr
    assert Results(tmp_path / "out").table("ingest_audit").quantity_checked.all()


# --- Q-3 ------------------------------------------------------------------------------------------------------

def test_Q3_a_reporter_other_than_the_assays_aborts(tmp_path):
    result, out = _ingest(tmp_path, lambda ws: _set(ws, lambda g: g("Target Name") == "IPC", "Reporter",
                                                   lambda v: "VIC"))
    assert result.returncode == 2
    assert "exported reporter disagrees with the assay" in result.stderr and "IPC" in result.stderr
    assert "assay Cy5, export VIC" in result.stderr
    assert out.table("ingest_audit").set_index("plate_id").loc["R01", "reporter_checked"]


# --- Q-4 ------------------------------------------------------------------------------------------------------

def test_Q4_a_cq_above_the_declared_cycles_is_rejected(tmp_path):
    result, _ = _ingest(tmp_path, lambda ws: _set(ws, lambda g: g("Well Position") == "A1" and
                                                 g("Target Name") == "Pf", "CT", lambda v: N_CYCLES + 3.2))
    assert result.returncode == 2
    assert f"above the declared {N_CYCLES} cycles" in result.stderr and "R01 A1 Pf" in result.stderr


def test_Q4_a_cq_at_the_cycle_count_is_not_rejected(tmp_path):
    result, _ = _ingest(tmp_path, lambda ws: _set(ws, lambda g: g("Well Position") == "A1" and
                                                 g("Target Name") == "Pf", "CT", lambda v: float(N_CYCLES)))
    assert result.returncode == 0


# --- Q-5 ------------------------------------------------------------------------------------------------------

def _list_empty_wells(ws) -> None:
    header, columns = _titles(ws)
    for well in ("H13", "H14", "H15"):
        row = ws.max_row + 1
        ws.cell(row, columns["Well Position"], well)
        ws.cell(row, columns["Omit"], False)
        ws.cell(row, columns["CT"], "Undetermined")


def test_Q5_empty_wells_are_skipped_and_listed_in_the_audit(tmp_path):
    result, out = _ingest(tmp_path, _list_empty_wells)
    assert result.returncode == 0, result.stderr
    audit = out.table("ingest_audit").set_index("plate_id")
    assert audit.loc["R01", "n_empty_wells"] == 3 and audit.loc["R01", "empty_wells"] == "H13;H14;H15"
    assert set(audit.drop("R01").n_empty_wells) == {0}
    assert not out.table("observations").well.isin(["H13", "H14", "H15"]).any()


# --- Q-8 ------------------------------------------------------------------------------------------------------

def test_Q8_the_plates_table_reaches_the_ingest_output(tmp_path):
    def describe(frame):
        return frame.assign(run_date=[f"2026-02-0{i + 1}" for i in range(len(frame))], operator="op-a",
                            freezer_box=[f"box{i}" for i in range(len(frame))])

    result, out = _ingest(tmp_path, plates=describe)
    assert result.returncode == 0
    table = pd.read_csv(out.root / "plates.csv", dtype=str)
    assert list(table.columns)[-3:] == ["run_date", "operator", "freezer_box"]
    assert list(table.plate_id) == ["R01", "R02", "R03", "R04", "R05", "R06", "V01"]
    assert table.run_date[0] == "2026-02-01" and set(table.operator) == {"op-a"} and table.freezer_box[6] == "box6"
    assert any(o["path"] == "plates.csv" for o in out.manifest["outputs"])


# --- QC is not performed ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("flags", [(), ("--quiet",)])
def test_ingest_says_that_qc_was_not_performed(tmp_path, flags):
    exp = compile_config("syn-core", tmp_path)
    result = cli(*flags, "ingest", str(exp), "--out", str(tmp_path / "out"))
    assert result.returncode == 0
    assert "QC not performed (Phase 2 not run)" in result.stderr
    assert "QC not performed (Phase 2 not run)" in Results(tmp_path / "out").manifest["notes"]


# --- regression guards ----------------------------------------------------------------------------------------

def test_a_decimal_comma_still_aborts(tmp_path):
    result, _ = _ingest(tmp_path, lambda ws: _set(ws, lambda g: g("Well Position") == "A1" and
                                                 g("Target Name") == "Pf", "CT", lambda v: "12,5"))
    assert result.returncode == 2 and "'12,5' is not a number" in result.stderr


def test_an_omitted_well_still_becomes_excluded(tmp_path):
    result, out = _ingest(tmp_path, lambda ws: _set(ws, lambda g: g("Well Position") == "A1" and
                                                   g("Target Name") == "Pf", "Omit", lambda v: True))
    assert result.returncode == 0
    obs = out.table("observations")
    row = obs[(obs.plate_id == "R01") & (obs.well == "A1") & (obs.target_id == "Pf")].iloc[0]
    assert (row.state, row.state_reason) == ("excluded", "vendor_omit")
    assert (obs.state == "excluded").sum() == 1


# --- primary rows are unique per sample and target ---------------------------------------------------------------

def _two_plate_config(tmp_path: Path):
    """syn-generic's config set as two plates, for targets A and B, each with the internal control."""
    fixtures = find_fixture_dir()
    plan = fixtures / "variants" / "syn-generic" / "neutral_plan.json"
    assert run(["--quiet", "plan", "compile", str(plan), "--out", str(tmp_path / "config")]) == 0
    exp = load(tmp_path / "config" / "experiment.yaml")
    layout = next(iter(exp.layouts.values()))
    only_b = {**layout, "layout_id": "only_b", "wells": [w for w in layout["wells"] if w["target_id"] != "A"]}
    other = {**layout, "layout_id": "only_a", "wells": [w for w in layout["wells"] if w["target_id"] != "B"]}
    assert all("IPC" in {w["target_id"] for w in d["wells"]} for d in (only_b, other))
    plates = [PlateRow(plate_id="P1", layout="only_a", plate_class="routine", source_file="a.xlsx",
                       adapter="quantstudio_xlsx"),
              PlateRow(plate_id="P2", layout="only_b", plate_class="routine", source_file="b.xlsx",
                       adapter="quantstudio_xlsx")]
    return exp.model_copy(update={"layouts": {"only_a": other, "only_b": only_b}, "plates": plates})


def _primary(*rows: tuple[str, str]) -> pd.DataFrame:
    return pd.DataFrame([{"sample": s, "plate": p, "slot": 1, "role": "primary", "replicate_of": ""}
                         for s, p in rows])


def test_one_eluate_primary_on_two_plates_for_different_targets_loads(tmp_path):
    exp = _two_plate_config(tmp_path)
    assert _primary_once(exp.model_copy(update={"assignment": _primary(("S1", "P1"), ("S1", "P2"))})) == []


def test_one_eluate_primary_on_two_plates_for_one_target_is_rejected(tmp_path):
    exp = _two_plate_config(tmp_path)
    exp = exp.model_copy(update={"plates": [exp.plates[0], exp.plates[1].model_copy(update={"layout": "only_a"})]})
    violations = _primary_once(exp.model_copy(update={"assignment": _primary(("S1", "P1"), ("S1", "P2"))}))
    assert violations == ["assignment: sample S1 is primary on plates P1, P2 for target A"]


def test_a_custom_layout_counts_only_the_targets_of_the_assigned_slot(tmp_path):
    exp = _two_plate_config(tmp_path)

    def well(name, target, slot):
        return {"well": name, "target_id": target, "role": "sample", "sample_id": "", "slot": slot}

    custom = {"layout_id": "custom", "rows": 8, "cols": 12, "wells": [well("A1", "A", 1), well("A2", "B", 2)]}
    exp = exp.model_copy(update={"layouts": {"custom": custom},
                                 "plates": [p.model_copy(update={"layout": "custom"}) for p in exp.plates]})
    rows = _primary(("S1", "P1"), ("S1", "P2"))
    assert _primary_once(exp.model_copy(update={"assignment": rows.assign(slot=[1, 2])})) == []
    assert _primary_once(exp.model_copy(update={"assignment": rows.assign(slot=[2, 2])})) == [
        "assignment: sample S1 is primary on plates P1, P2 for target B"]


def test_the_second_plate_of_the_two_plate_config_is_counted(tmp_path):
    exp = _two_plate_config(tmp_path)
    exp = exp.model_copy(update={"plates": [exp.plates[1].model_copy(update={"plate_id": "P1"}), exp.plates[1]]})
    violations = _primary_once(exp.model_copy(update={"assignment": _primary(("S1", "P1"), ("S1", "P2"))}))
    assert violations == ["assignment: sample S1 is primary on plates P1, P2 for target B"]


def test_one_sample_in_two_slots_of_one_plate_is_one_primary(tmp_path):
    exp = _two_plate_config(tmp_path)
    assert _primary_once(exp.model_copy(update={"assignment": _primary(("S1", "P1"), ("S1", "P1"))})) == []


def test_a_plan_with_a_sample_in_two_slots_of_one_plate_compiles(tmp_path):
    plan = json.loads((find_fixture_dir() / "variants" / "syn-generic" / "neutral_plan.json").read_text())
    plan["plates"][0]["slots"][1] = plan["plates"][0]["slots"][0]
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    assert run(["--quiet", "plan", "compile", str(path), "--out", str(tmp_path / "out")]) == 0
    frame = pd.read_csv(tmp_path / "out" / "assignment.csv")
    first = plan["plates"][0]["slots"][0]
    rows = frame[(frame["sample"] == first) & (frame.plate == plan["plates"][0]["plate_id"])]
    assert len(rows) == 2 and set(rows.role) == {"primary"}


# --- a single-ring rotor ---------------------------------------------------------------------------------------

def test_a_rotor_of_100_positions_declares_as_one_by_n():
    ring = {"layout_id": "ring", "rows": 1, "cols": 100,
            "wells": [{"well": f"A{c}", "target_id": "T1", "role": "sample", "sample_id": f"S{c}"}
                      for c in range(1, 101)]}
    assert len(compile_layout(ring, "P1")) == 100
    instrument = {"instrument_id": "rotor", "plate_rows": 1, "plate_cols": 100, "dyes": ["FAM"], "n_cycles": 40}
    assert schema_errors("instrument", instrument) == []
    assert schema_errors("instrument", {**instrument, "plate_cols": 101})
