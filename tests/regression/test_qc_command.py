"""`cqgate qc` end to end: coverage (L-4), omitted wells (L-2), what it refuses, and the mutation test of plan 7.4."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pandas as pd
import pytest
import yaml

from cqgate.cli.fixture import find_fixture_dir, load_tool
from cqgate.cli.pipeline import ingest, load
from cqgate.qc.verdicts import evaluate

from ._support import VARIANTS, cli, compile_config, edit_workbook, plates_for, set_data_root
from .test_qc_parity import COMPARED, NOT_YET, comparable

VARIANT, PLATE = "syn-generic", "G01.xlsx"


def ok(*args: str) -> str:
    done = cli(*args)
    assert done.returncode == 0, done.stderr
    return done.stderr


def table(root: Path, name: str) -> pd.DataFrame:
    return pd.read_csv(root / f"{name}.csv", keep_default_na=False, dtype=str)


def set_well(ws, sample: str, target: str, occurrence: int = 0, **values) -> str:
    """Set cells of one result row (header on row 47); keys are cq, flag and omit."""
    head = {ws.cell(47, j).value: j for j in range(1, ws.max_column + 1) if ws.cell(47, j).value}
    columns = {"cq": "CT", "flag": "Amp Status", "omit": "Omit"}
    rows = [r for r in range(48, ws.max_row + 1)
            if ws.cell(r, head["Sample Name"]).value == sample and ws.cell(r, head["Target Name"]).value == target]
    for key, value in values.items():
        ws.cell(rows[occurrence], head[columns[key]], value)
    return ws.cell(rows[occurrence], head["Well Position"]).value


def run_qc(tmp_path: Path, plates: Path | None = None, variant: str = VARIANT) -> tuple[Path, Path, str]:
    exp = compile_config(variant, tmp_path)
    if plates is not None:
        set_data_root(exp, plates)
    out = tmp_path / "out"
    ok("ingest", str(exp), "--out", str(out))
    return exp, out, ok("qc", str(exp), "--in", str(out))


# ------------------------------------------------------------------------------------------- L-4: coverage

@pytest.mark.parametrize("variant", [VARIANT, "syn-rtq-rel"])
def test_every_required_check_has_a_row_for_every_plate_x_target(tmp_path, variant):
    exp, out, _ = run_qc(tmp_path, variant=variant)
    loaded = load(exp)
    rows = table(out, "verdicts")
    internal = {t.target_id for t in loaded.targets if t.target_role == "internal_control"}
    pairs = {(p.plate_id, w["target_id"]) for p in loaded.plates for w in loaded.layouts[p.layout]["wells"]}
    for check in loaded.rules["qc"]["required_checks"]:
        wanted = {pair for pair in pairs if (pair[1] in internal) == (check == "ipc_matrix_control")}
        got = rows[rows.check_id == check]
        assert wanted <= set(zip(got.plate_id, got.target_id, strict=True)), check
    assert not rows.duplicated(["plate_id", "target_id", "check_id"]).any() and rows.verdict_id.is_unique


def test_a_plate_without_standards_still_has_every_pair_in_the_table(tmp_path):
    exp = load(compile_config(VARIANT, tmp_path))
    validated = ingest(exp).validated
    before = evaluate(validated, exp.rules, exp).frame
    layouts = {name: {**doc, "wells": [w for w in doc["wells"] if (w["role"], w["target_id"]) != ("standard", "A")]}
               for name, doc in exp.layouts.items()}
    bare = evaluate(validated, exp.rules, exp.model_copy(update={"layouts": layouts})).frame
    key = ["plate_id", "target_id", "check_id"]
    assert bare[key].values.tolist() == before[key].values.tolist()
    mine = bare[(bare.check_id == "standards_complete") & (bare.target_id == "A")]
    assert set(mine.status) == {"not_evaluable"} and set(mine.on_fail) == {"withhold"}


# --------------------------------------------------------------------------------------- L-2: omitted wells

def test_omitted_wells_are_excluded_listed_and_agree_with_the_oracle(tmp_path):
    wells = []

    def omit_ntc(ws):
        wells.extend(set_well(ws, "NTC_A", "A", i, omit=True) for i in range(2))

    plates = edit_workbook(VARIANT, PLATE, tmp_path, omit_ntc)
    _, out, stderr = run_qc(tmp_path, plates)
    rows = table(out, "verdicts")
    ntc = rows[(rows.check_id == "ntc_clean") & (rows.plate_id == "G01") & (rows.target_id == "A")].iloc[0]
    assert (ntc.status, ntc.reason_code) == ("not_evaluable", "NOT_EVALUABLE_no_wells")
    assert all(w in ntc.excluded_wells and w in ntc.message for w in wells)
    gate = rows[(rows.check_id == "plate_map_gate") & (rows.plate_id == "G01")].iloc[0]
    assert all(f"{w} A" in gate.excluded_wells for w in wells)
    assert "omitted wells were not evaluated" in stderr
    assert_oracle_agrees(VARIANT, plates, out)


# ---------------------------------------------------------------------------------- mutation (plan 7.4)

def descriptor() -> dict:
    return json.loads((VARIANTS / VARIANT / "variant.json").read_text())


def oracle_run(plates: Path, desc: dict) -> dict[str, pd.DataFrame]:
    return load_tool(find_fixture_dir()).ORACLE.run_oracle(desc, plates)


def assert_oracle_agrees(variant: str, plates: Path, out: Path, desc: dict | None = None,
                         tmp: Path | None = None) -> pd.DataFrame:
    expected = oracle_run(plates, desc or descriptor())["verdicts"]
    path = (tmp or out) / "oracle_verdicts.csv"
    expected.to_csv(path, index=False)
    expected = pd.read_csv(path, keep_default_na=False, dtype=str)
    mine = table(out, "verdicts")
    assert comparable(mine[~mine.check_id.isin(NOT_YET)]) == comparable(expected[~expected.check_id.isin(NOT_YET)])
    return mine[COMPARED]


def inject(ws) -> None:
    """Data that straddle both values of every perturbed limit."""
    set_well(ws, "NTC_A", "A", cq=37.0, flag="Amp")                      # between the caps 35 and 40
    set_well(ws, "Pos_B", "B", 0, cq=29.0, flag="Amp")                   # 1.5 each side of the median 30.5
    set_well(ws, "Pos_B", "B", 1, cq=32.0, flag="Amp")
    for i in range(2):
        set_well(ws, "Pos_A", "IPC", i, cq=24.0, flag="Amp")             # the shift_le reference
    set_well(ws, "Neg_Ctl", "IPC", 0, cq=25.0, flag="Amp")               # 1.0 later than the reference


def expectation(rules: dict, role: str, target_role: str) -> dict:
    return next(r for r in rules["expectations"] if r["role"] == role and r["target_role"] == target_role)


def test_a_silent_standard_level_fails_with_its_wells_as_the_oracle_says(tmp_path):
    wells = []

    def silence(ws):
        wells.extend(set_well(ws, "A_STD_3", "A", i, cq="Undetermined", flag="No Amp") for i in range(2))

    plates = edit_workbook(VARIANT, PLATE, tmp_path, silence)
    _, out, _ = run_qc(tmp_path, plates)
    rows = assert_oracle_agrees(VARIANT, plates, out)
    mine = rows[(rows.check_id == "standards_complete") & (rows.plate_id == "G01") & (rows.target_id == "A")].iloc[0]
    assert mine.status == "fail" and all(w in mine.evidence_wells for w in wells)


@pytest.mark.parametrize("replicates, status", [(1, "pass"), (2, "fail")])
def test_min_replicates_amplified_is_read_from_the_rules(tmp_path, replicates, status):
    plates = edit_workbook(VARIANT, PLATE, tmp_path,
                           lambda ws: set_well(ws, "A_STD_3", "A", cq="Undetermined", flag="No Amp"))
    exp = compile_config(VARIANT, tmp_path)
    set_data_root(exp, plates)
    rules = yaml.safe_load(exp.with_name("rules.yaml").read_text())
    rules["qc"]["standards_complete"]["min_replicates_amplified"] = replicates
    exp.with_name("rules.yaml").write_text(yaml.safe_dump(rules, sort_keys=False))
    out = tmp_path / "out"
    ok("ingest", str(exp), "--out", str(out))
    ok("qc", str(exp), "--in", str(out))
    desc = descriptor()
    desc["rules"]["min_replicates_amplified"] = replicates
    rows = assert_oracle_agrees(VARIANT, plates, out, desc)
    mine = rows[(rows.check_id == "standards_complete") & (rows.plate_id == "G01") & (rows.target_id == "A")]
    assert list(mine.status) == [status]


@pytest.mark.parametrize("target", ["T1", "IPC"])
def test_an_omitted_sample_replicate_is_read_by_neither_side(tmp_path, target):
    """syn-dup D02 holds duplicates: omit one well of one sample, then compare the IPC flags and the replicate calls."""
    plates = edit_workbook("syn-dup", "D02.xlsx", tmp_path,
                           lambda ws: set_well(ws, "SYN_014", target, omit=True, cq="Undetermined", flag="No Amp"))
    _, out, _ = run_qc(tmp_path, plates, "syn-dup")
    desc = json.loads((VARIANTS / "syn-dup" / "variant.json").read_text())
    calls = load_tool(find_fixture_dir()).ORACLE.run_oracle(desc, plates)["calls"]
    mine = calls[(calls.plate_id == "D02") & (calls.sample_id == "SYN_014")]
    assert set(mine.ipc_pass) == {"true"} and int(mine[mine.target_id == "T1"].n_wells.iloc[0]) == (1 if target == "T1" else 2)
    assert not mine.replicate_flags.str.contains("discordant").any()
    flags = table(out, "ipc_flags")
    assert {(r.plate_id, r.sample_id): r.ipc_pass.lower() for r in flags.itertuples()} == {
        (r.plate_id, r.sample_id): r.ipc_pass for r in calls.itertuples()}


def test_the_qc_manifest_names_the_exports_that_were_ingested(copy_of, tmp_path):
    exp, out = copy_of
    ingested = json.loads((out / "run_manifest.json").read_text())["inputs"]
    assert ingested
    set_data_root(exp, tmp_path / "moved")                                    # not part of the config hash
    ok("qc", str(exp), "--in", str(out))
    assert json.loads((out / "run_manifest.json").read_text())["inputs"] == ingested


def test_plan_compile_requires_the_check_of_a_custom_control_role(tmp_path):
    plan = json.loads((VARIANTS / "syn-rtq-rel" / "neutral_plan.json").read_text())
    del plan["required_checks"]
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    ok("plan", "compile", str(path), "--out", str(tmp_path / "config"))
    exp = tmp_path / "config" / "experiment.yaml"
    set_data_root(exp, plates_for("syn-rtq-rel"))
    assert "control:no_rt" in load(exp).rules["qc"]["required_checks"]
    ok("ingest", str(exp), "--out", str(tmp_path / "out"))
    ok("qc", str(exp), "--in", str(tmp_path / "out"))
    assert len(table(tmp_path / "out", "verdicts").query("check_id == 'control:no_rt'")) == 6


def set_up(desc: dict, rules: dict, **limits) -> None:
    """The same limits for the oracle's descriptor and the package's rules."""
    ipc_codes = {c["role"]: c["ipc"]["code"] for c in desc["design"]["controls"]}
    for role, code in ipc_codes.items():                                    # the study family's verdict codes
        expectation(rules, role, "internal_control")["verdict_code"] = code
    desc["rules"]["control_amplification_cq_max"] = rules["qc"]["control_amplification_cq_max"] = limits["cap"]
    desc["rules"]["positive_window_cq"] = limits["window"]
    expectation(rules, "positive", "analyte")["window"]["half_width_cq"] = limits["window"]
    matrix = expectation(rules, "negative_matrix", "internal_control")
    if "max_shift" in limits:
        design = next(c for c in desc["design"]["controls"] if c["role"] == "negative_matrix")
        design["ipc"].update(mode="shift_le", reference_role="positive", max_shift_cq=limits["max_shift"])
        matrix.pop("max_cq")
        matrix.update(outcome="shift_le", shift={"reference_role": "positive", "max_shift_cq": limits["max_shift"]})
    else:
        desc["rules"]["ipc_cq_max"] = rules["ipc"]["ipc_cq_max"] = matrix["max_cq"] = limits["ipc_cq_max"]


BASE = {"cap": 40, "window": 2.0, "ipc_cq_max": 32}
SHIFT = {"cap": 40, "window": 2.0, "max_shift": 1.5}


def verdicts_under(tmp_path: Path, plates: Path, limits: dict, name: str) -> pd.DataFrame:
    root = tmp_path / name
    exp = compile_config(VARIANT, root)
    set_data_root(exp, plates)
    desc = descriptor()
    rules = yaml.safe_load(exp.with_name("rules.yaml").read_text())
    set_up(desc, rules, **limits)
    exp.with_name("rules.yaml").write_text(yaml.safe_dump(rules, sort_keys=False))
    out = root / "out"
    ok("ingest", str(exp), "--out", str(out))
    ok("qc", str(exp), "--in", str(out))
    return assert_oracle_agrees(VARIANT, plates, out, desc, root)


@pytest.mark.parametrize("base, change, moved", [
    (BASE, {"cap": 35}, ("A", "ntc_clean")),
    (BASE, {"window": 1.0}, ("B", "positive_control")),
    (BASE, {"ipc_cq_max": 24}, ("IPC", "ipc_matrix_control")),
    (SHIFT, {"max_shift": 0.5}, ("IPC", "ipc_matrix_control")),
], ids=["cap", "window", "ipc_cq_max", "max_shift"])
def test_perturbing_a_limit_changes_the_verdicts_of_oracle_and_package_alike(tmp_path, base, change, moved):
    plates = edit_workbook(VARIANT, PLATE, tmp_path, inject)
    before = verdicts_under(tmp_path, plates, base, "before")
    after = verdicts_under(tmp_path, plates, {**base, **change}, "after")
    key = ["plate_id", "target_id", "check_id"]
    both = before.merge(after, on=key, suffixes=("_before", "_after"))
    changed = both[both.status_before != both.status_after]
    assert ("G01", *moved) in set(zip(changed.plate_id, changed.target_id, changed.check_id, strict=True))


# ------------------------------------------------------------------------------------ the command's contract

@pytest.fixture(scope="module")
def ingested(tmp_path_factory) -> tuple[Path, Path]:
    root = tmp_path_factory.mktemp("ingested")
    exp = compile_config(VARIANT, root)
    ok("ingest", str(exp), "--out", str(root / "out"))
    return exp, root / "out"


@pytest.fixture
def copy_of(ingested, tmp_path) -> tuple[Path, Path]:
    exp, out = ingested
    shutil.copytree(exp.parent, tmp_path / "config")
    shutil.copytree(out, tmp_path / "out")
    return tmp_path / "config" / exp.name, tmp_path / "out"


def refused(exp: Path, out: Path, code: int, message: str) -> None:
    done = cli("qc", str(exp), "--in", str(out))
    assert done.returncode == code, done.stderr
    assert message in done.stderr and not (out / "verdicts.csv").exists()


def test_qc_needs_an_ingest(copy_of, tmp_path):
    refused(copy_of[0], tmp_path / "nothing", 4, "run `ingest --out")


def test_qc_refuses_observations_edited_after_the_ingest(copy_of):
    exp, out = copy_of
    path = out / "observations.csv"
    path.write_text(path.read_text().replace("amplified", "no_signal", 1))
    refused(exp, out, 2, "observations.csv changed since the ingest")


def test_qc_refuses_a_re_export_in_a_new_data_root(copy_of, tmp_path):
    exp, out = copy_of
    corrected = edit_workbook(VARIANT, PLATE, tmp_path,
                              lambda ws: set_well(ws, "NTC_A", "A", cq=30.0, flag="Amp"))
    set_data_root(exp, corrected)
    refused(exp, out, 2, f"the export {PLATE} changed since the ingest")


def test_qc_refuses_a_configuration_that_changed_since_the_ingest(copy_of):
    exp, out = copy_of
    rules = exp.with_name("rules.yaml")
    rules.write_text(rules.read_text().replace("half_width_cq: 2.0", "half_width_cq: 3.0"))
    refused(exp, out, 2, "the configuration changed since the ingest")


def test_one_folder_keeps_one_manifest_and_a_new_ingest_drops_the_verdicts(copy_of):
    exp, out = copy_of
    ok("qc", str(exp), "--in", str(out))
    ok("qc", str(exp), "--in", str(out))                                    # and it can be run again
    manifest = json.loads((out / "run_manifest.json").read_text())
    listed = {o["path"] for o in manifest["outputs"]}
    assert {"observations.csv", "plates.csv", "verdicts.csv", "ipc_flags.csv"} <= listed
    assert [c["argv"][1] for c in manifest["commands"]] == ["ingest", "qc", "qc"]
    assert not any("QC not performed" in note for note in manifest["notes"])
    ok("ingest", str(exp), "--out", str(out))
    assert not (out / "verdicts.csv").exists() and not (out / "ipc_flags.csv").exists()


def test_two_runs_write_identical_verdicts(copy_of):
    exp, out = copy_of
    runs = []
    for _ in range(2):
        ok("qc", str(exp), "--in", str(out))
        runs.append([(out / name).read_bytes() for name in ("verdicts.csv", "ipc_flags.csv")])
    assert runs[0] == runs[1]


def test_a_qc_that_cannot_load_the_configuration_drops_the_earlier_verdicts(copy_of):
    exp, out = copy_of
    ok("qc", str(exp), "--in", str(out))
    exp.with_name("rules.yaml").write_text("schema: nonsense\n")
    refused(exp, out, 5, "rules")
    assert not (out / "ipc_flags.csv").exists() and (out / "observations.csv").is_file()


def test_qc_keeps_a_verdicts_file_no_run_wrote(copy_of):
    exp, out = copy_of
    (out / "verdicts.csv").write_text("mine\n")
    done = cli("qc", str(exp), "--in", str(out))
    assert done.returncode == 5 and "no earlier run's manifest lists" in done.stderr
    assert (out / "verdicts.csv").read_text() == "mine\n"


def test_a_shift_le_control_omitted_in_full_has_no_wells_in_oracle_and_package(tmp_path):
    def omit(ws):
        for i in range(2):
            set_well(ws, "Neg_Ctl", "IPC", i, omit=True)

    plates = edit_workbook(VARIANT, PLATE, tmp_path, omit)
    rows = verdicts_under(tmp_path, plates, SHIFT, "omitted")
    mine = rows[(rows.check_id == "ipc_matrix_control") & (rows.plate_id == "G01")]
    assert list(mine.reason_code) == ["NOT_EVALUABLE_no_wells"]


def test_a_tightened_vendor_tolerance_is_reported_by_qc_and_a_new_ingest_drops_the_curves(tmp_path):
    exp = compile_config(VARIANT, tmp_path)
    rules = exp.with_name("rules.yaml")
    doc = yaml.safe_load(rules.read_text())
    doc["qc"]["vendor_crosscheck"] = {"slope": 0.0}
    rules.write_text(yaml.safe_dump(doc, sort_keys=False))
    out = tmp_path / "out"
    ok("ingest", str(exp), "--out", str(out))
    ok("qc", str(exp), "--in", str(out))
    vendor = table(out, "verdicts").query("check_id == 'vendor_crosscheck'")
    assert "INFO_vendor_mismatch" in set(vendor.reason_code) and set(vendor.on_fail) == {"review"}
    assert (out / "curve_fits.csv").is_file()
    ok("ingest", str(exp), "--out", str(out))
    assert not (out / "curve_fits.csv").exists()
