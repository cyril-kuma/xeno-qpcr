"""Behaviour of the Phase 1 layers: well states, ids, reconciliation, config validation, ingest and manifest."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import openpyxl
import pandas as pd
import pytest
import yaml

from cqgate.cli.fixture import find_fixture_dir, load_tool
from cqgate.cli.main import run
from cqgate.cli.pipeline import load
from cqgate.config.validate import VALIDATORS
from cqgate.io.adapters import quantstudio_xlsx
from cqgate.io.excel import read_workbook
from cqgate.layout.compile import compile_layout
from cqgate.layout.generate import validate as validate_layout
from cqgate.layout.registry import get_layout
from cqgate.model.errors import ConfigError, PlateMapError, SchemaViolation, UnreadableInput
from cqgate.model.ids import normalise
from cqgate.model.tables import Observations, WellDesign, read_table
from cqgate.qc.plate_map_gate import ReconcilePolicy, ValidatedObservations, reconcile, reconcile_specimens
from cqgate.qc.well_state import assign_states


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
    row = assign_states(_raw(flag, cq), quantstudio_xlsx.vocabulary(), 45).frame.iloc[0]
    assert row.state == state and row.censored_at_cycle == censored
    assert (row.cq == cq) if state == "amplified" else pd.isna(row.cq)


def test_omitted_well_is_excluded_with_a_reason():
    row = assign_states(_raw("Amp", 25.0, omitted=True), quantstudio_xlsx.vocabulary(), 45).frame.iloc[0]
    assert (row.state, row.state_reason) == ("excluded", "vendor_omit")


def test_format_without_flags_uses_cq_presence():
    vocab = quantstudio_xlsx.vocabulary()._replace(flags=False)
    assert assign_states(_raw(None, 30.0), vocab, 45).frame.state.iloc[0] == "amplified"


def test_unknown_vendor_status_is_not_guessed():
    with pytest.raises(UnreadableInput):
        assign_states(_raw("Maybe", 30.0), quantstudio_xlsx.vocabulary(), 45)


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
                                   for well, name in samples.items()], ignore_index=True), quantstudio_xlsx.vocabulary(), 45)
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

    assert "claim" not in sources(generic / "config" / "plan_compile_report.json")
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


@pytest.mark.parametrize("variant", ["syn-core", "syn-384", "syn-v1", "syn-rtq-rel"])
def test_fixture_variant_ingests_with_zero_mismatches(variant, tmp_path):
    fixtures = find_fixture_dir()
    load_tool(fixtures).generate(tmp_path / "data", variants=[variant])
    config = tmp_path / "config"
    plan = fixtures / "variants" / variant / "neutral_plan.json"
    assert run(["--quiet", "plan", "compile", str(plan), "--out", str(config)]) == 0
    local = {"data_root": str(tmp_path / "data" / variant / "plates")}
    (config / "config.local.yaml").write_text(yaml.safe_dump(local))
    assert run(["--quiet", "ingest", str(config / "experiment.yaml"), "--out", str(tmp_path / "out")]) == 0
    assert set(read_table("plate_map_validation", tmp_path / "out" / "plate_map_validation.csv").status) == {"matched"}
    key = ["plate_id", "well", "target_id"]
    wells = read_table("well", tmp_path / "out" / "wells.csv").sort_values(key, ignore_index=True)
    truth = pd.read_csv(fixtures / "variants" / variant / "ground_truth" / "wells_truth.csv")
    truth = truth.rename(columns={"plate": "plate_id", "target": "target_id"}).sort_values(key, ignore_index=True)
    assert wells[key].to_numpy().tolist() == truth[key].to_numpy().tolist()
    assert list(wells.sample_id) == list(truth.sample_name)
    standards = truth.task == "STANDARD"
    assert list(wells.quantity[standards].fillna(0)) == list(truth.true_copies[standards])


def test_id_rule_matches_spellings_across_sources_and_aborts_collisions_within_one():
    policy = ReconcilePolicy({"sample": "unknown"}, "strip_separators")
    obs, design = _plate({"A1": "s-1", "B1": "S 2"})
    assert {r["status"] for r in reconcile(obs, design, policy).validation} == {"matched"}
    rows = reconcile_specimens(["S_1", "S.2"], pd.DataFrame({"sample": ["S1", "S2"]}), design.frame,
                               "strip_separators")
    assert [r["status"] for r in rows] == ["matched", "matched"]
    with pytest.raises(ConfigError, match="collide"):
        reconcile(*_plate({"A1": "S-1", "B1": "S1"}), policy)
    with pytest.raises(ConfigError, match="collide"):
        reconcile_specimens(["S-1", "S1"], pd.DataFrame({"sample": ["S1"]}), design.frame, "strip_separators")


@pytest.fixture
def config(generic, tmp_path) -> Path:
    """A private, editable copy of the syn-generic config set."""
    copy = shutil.copytree(generic / "config", tmp_path / "config")
    return copy


def _edit_yaml(path: Path, change) -> None:
    doc = yaml.safe_load(path.read_text())
    change(doc)
    path.write_text(yaml.safe_dump(doc))


def _edit_csv(path: Path, change) -> None:
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    change(frame).to_csv(path, index=False)


def _layout(root: Path) -> Path:
    return next((root / "layouts").glob("*.yaml"))


def _assay(root: Path) -> Path:
    return root / "assays" / "assay.yaml"


def _rules(change):
    return lambda root: _edit_yaml(root / "rules.yaml", change)


def _wells(change):
    return lambda root: _edit_yaml(_layout(root), lambda d: change(d["wells"]))


def _keep_one_positive_a_well(root):
    def layout(doc):
        mine = [w for w in doc["wells"] if w["role"] == "positive" and w["target_id"] == "A"]
        doc["wells"] = [w for w in doc["wells"] if w not in mine[1:]]

    _edit_yaml(_layout(root), layout)
    _rules(lambda d: next(e for e in d["expectations"] if e["role"] == "positive").update(
        window={"center": "run_mean_sd", "k_sd": 2}))(root)


MUTATIONS = {
    "unique_ids": (lambda r: _edit_yaml(_assay(r), lambda d: d["targets"].append(d["targets"][0])),
                   "duplicate target_id"),
    "targets_exist": (_wells(lambda w: w[0].update(target_id="Nope")), "unknown target Nope"),
    "plates_and_layouts": (lambda r: _edit_csv(r / "plates.csv", lambda f: f.assign(layout="nope")),
                           "unknown layout"),
    "reporters": (lambda r: _edit_yaml(_assay(r), lambda d: d["targets"][0].update(reporter="ZZZ")),
                  "not a dye"),
    "expectation_coverage": (_rules(lambda d: d.update(expectations=[e for e in d["expectations"]
                                                                     if e["role"] != "ntc"])),
                             "no expectation row"),
    "control_patterns_exclusive": (_rules(lambda d: d["control_roles"][0].update(pattern="_")),
                                   "matches several"),
    "thresholds": (lambda r: _edit_yaml(_assay(r), lambda d: d["targets"][0].update(
                   thresholds={"positive_cq_max": 39})), "need a provenance"),
    "ipc": (_rules(lambda d: d["ipc"].pop("ipc_cq_max")), "need ipc_cq_max"),
    "registered_checks": (_rules(lambda d: d["qc"]["required_checks"].append("made_up")), "unknown check made_up"),
    "consequences_agree": (_rules(lambda d: d["checks"]["ntc_clean"].update(on_fail="review")),
                           "checks.ntc_clean.on_fail is review"),
    "assignment": (lambda r: _edit_csv(r / "assignment.csv", lambda f: f.assign(plate="Z99")), "unknown plate Z99"),
    "overrides": (lambda r: _add_override(r, "Z99"), "no plate x target pair"),
    "id_rule": (lambda r: _edit_yaml(r / "experiment.yaml", lambda d: d["design"].update(id_rule="fuzzy")),
                "unknown id rule"),
    "samples": (lambda r: _edit_csv(r / "samples.csv", lambda f: f.assign(sample_kind="bogus")), "bogus"),
    "samples_schema": (lambda r: (r / "samples.schema.yaml").write_text("required: [site]\n"), "'site' is missing"),
    "expected_controls": (lambda r: _edit_yaml(_layout(r), lambda d: d.update(expected_controls={"ntc": {"A": 9}})),
                          "expected_controls says 9"),
    "pipelines": (lambda r: _edit_yaml(r / "experiment.yaml", lambda d: d["analysis"]["pipelines"].append(
                  {"name": "made_up", "params": {}})), "unknown pipeline 'made_up'"),
    "replicate_table": (_rules(lambda d: d["calling"].update(replicate_policy={"table": [
                        {"n_amplified": 1, "call": "positive"}]})), "last clause must state no condition"),
    "group_withholds": (_rules(lambda d: d["checks"]["ntc_clean"].update(withholds=[{"group_by": "batch"}])),
                        "is not a sample attribute"),
    "shift_rows": (_rules(lambda d: d["expectations"][0].update(
                   outcome="shift_le", shift={"reference_role": "nope", "max_shift_cq": 1.5})),
                   "is not declared in rules.control_roles"),
    "standard_rows": (_rules(lambda d: next(e for e in d["expectations"] if e["role"] == "standard").update(
                      outcome="amplify_le_max", max_cq=35)), "outcome amplify_le_max is not judged"),
    "run_mean_sd_rows": (_keep_one_positive_a_well, "needs at least 3 wells across the run"),
    "per_target_limits": (lambda r: _edit_yaml(_assay(r), lambda d: d["targets"][0].update(
                          thresholds={"provenance": "test", "curve_fit": {"slope_range": [-3.1, -3.58]}})),
                          "must run from low to high"),
    "positive_control_trend": (_rules(lambda d: d["qc"].update(positive_control_trend={"k_sd": 2})),
                               "is not a required check"),
    "standards_units": (lambda r: _edit_yaml(_assay(r), lambda d: d["targets"][0]["standards"].update(
                        quantity_unit="u", unit_conversion={"to_unit": "u", "factor": 2})),
                        "to_unit equals quantity_unit"),
    "control_checks": (_rules(lambda d: d["checks"].update({"control:ghost": {"on_fail": "review", "withholds": []}})),
                       "names role 'ghost'"),
    "vendor_crosscheck": (_rules(lambda d: d["checks"].update(
                          {"vendor_crosscheck": {"on_fail": "withhold", "withholds": ["this_target"]}})),
                          "cross-check is informational"),
    "non_executable_features": (lambda r: _edit_yaml(_assay(r), lambda d: d["targets"][0]["standards"].update(
                                background=0.5)), "not supported until Phase 4"),
    "required_checks_coverable": (_wells(lambda w: w.__setitem__(slice(None), [e for e in w if e["role"] != "ntc"])),
                                  "required check ntc_clean has no ntc wells"),
}


def _add_override(root: Path, plate: str) -> None:
    record = {"override_id": "O1", "plate_id": plate, "target_id": "A", "verdict_ids": ["x"], "author": "tester",
              "reason": "r" * 40, "timestamp": "2026-01-01T00:00:00Z"}
    (root / "overrides.yaml").write_text(yaml.safe_dump([record]))
    _edit_yaml(root / "experiment.yaml", lambda d: d.update(overrides="overrides.yaml"))


@pytest.mark.parametrize("mutate, message", MUTATIONS.values(), ids=MUTATIONS)
def test_each_validator_reports_its_violation(config, capsys, mutate, message):
    mutate(config)
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    assert message in capsys.readouterr().err


def test_every_cross_field_validator_has_a_mutation():
    assert {v.__name__ for v in VALIDATORS} <= set(MUTATIONS)


def test_per_well_override_replaces_the_generated_entry():
    layout = get_layout("96_blocks")
    layout["wells"] = [{"well": "A3", "target_id": "T1", "role": "positive", "sample_id": "Pos_T1"}]
    wells = compile_layout(layout, "X").frame
    assert list(wells[(wells.well == "A3") & (wells.target_id == "T1")].role) == ["positive"]
    assert len(wells) == len(compile_layout("96_blocks", "X"))


@pytest.mark.parametrize("name, change", {
    "oligos": lambda r: _edit_yaml(_assay(r), lambda d: d["targets"][0].update(oligos={"lot": "2"})),
    "dialect": lambda r: _edit_yaml(next((r / "instruments").glob("*.yaml")),
                                    lambda d: d.update(export_dialect="quantstudio_xlsx_v2")),
    "operator": lambda r: _edit_csv(r / "plates.csv", lambda f: f.assign(operator="someone")),
    "lab_metadata": lambda r: ((r / "lab.yaml").write_text("kit: a\n"),
                               _edit_yaml(r / "experiment.yaml", lambda d: d.update(lab_metadata="lab.yaml"))),
}.items())
def test_resolved_hash_sees_every_config_edit(config, name, change):
    before = load(config / "experiment.yaml").resolved_sha256
    change(config)
    assert load(config / "experiment.yaml").resolved_sha256 != before


def test_plan_control_cap_and_unknown_rule_keys(tmp_path, capsys):
    source = find_fixture_dir() / "variants" / "syn-generic" / "neutral_plan.json"
    plan = json.loads(source.read_text())

    def compile_with(rules: dict, out: str) -> int:
        path = tmp_path / f"{out}.json"
        path.write_text(json.dumps(dict(plan, rules={**plan["rules"], **rules})))
        return run(["--quiet", "plan", "compile", str(path), "--out", str(tmp_path / out)])

    for out, rules, cap in (("default", {"positive_cq_max": 39}, 39), ("given", {"control_amplification_cq_max": 43}, 43)):
        assert compile_with(rules, out) == 0
        compiled = yaml.safe_load((tmp_path / out / "rules.yaml").read_text())
        assert compiled["qc"]["control_amplification_cq_max"] == cap
    assert compile_with({"low_level_cq_min": 37}, "typo") == 5
    assert "low_level_cq_min" in capsys.readouterr().err
    assert compile_with({"control_cq_cap": 43}, "alias") == 5


@pytest.mark.parametrize("abort, code", [(False, 0), (True, 6)])
def test_unquoted_yaml_extras_reach_the_manifest_as_json(config, tmp_path, abort, code):
    _add_override(config, "G01")
    path = config / "overrides.yaml"
    path.write_text(path.read_text() + "  expires: 2026-12-31\n  2026-01-02: {on: 2026-01-03, 7: x}\n")
    (config / "metadata.yaml").write_text("2026-01-01: a\nb: 2\n3: c\n")
    _edit_yaml(config / "experiment.yaml", lambda d: d.update(lab_metadata="metadata.yaml"))
    if abort:
        _edit_csv(config / "assignment.csv", lambda f: f.assign(slot=f.slot.to_numpy()[::-1]))
    out = tmp_path / "out"
    assert run(["ingest", str(config / "experiment.yaml"), "--out", str(out)]) == code
    record, = json.loads((out / "run_manifest.json").read_text())["overrides"]
    assert record["expires"] == "2026-12-31"
    assert record["2026-01-02"] == {"True": "2026-01-03", "7": "x"}


def test_failed_rerun_leaves_no_manifest_of_the_earlier_one(config, tmp_path):
    exp = str(config / "experiment.yaml")
    assert run(["--quiet", "ingest", exp, "--out", str(tmp_path / "out")]) == 0
    local = config / "config.local.yaml"
    original = local.read_text()
    local.write_text(yaml.safe_dump({"data_root": str(tmp_path / "nowhere")}))
    assert run(["ingest", exp, "--out", str(tmp_path / "out")]) == 4
    assert not (tmp_path / "out" / "run_manifest.json").exists()
    local.write_text(original)
    _edit_csv(config / "assignment.csv", lambda f: f.assign(slot=f.slot.to_numpy()[::-1]))
    assert run(["ingest", exp, "--out", str(tmp_path / "out")]) == 6
    manifest = json.loads((tmp_path / "out" / "run_manifest.json").read_text())
    assert len(manifest["inputs"]) == 2


def _compile_plan(tmp_path, change, variant: str = "syn-generic") -> tuple[int, Path]:
    plan = json.loads((find_fixture_dir() / "variants" / variant / "neutral_plan.json").read_text())
    change(plan)
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    return run(["--quiet", "plan", "compile", str(path), "--out", str(tmp_path / "compiled")]), tmp_path / "compiled"


def _internal(exp) -> set[str]:
    return {t.target_id for t in exp.targets if t.target_role == "internal_control"}


def _sample_wells(root: Path, plate: str) -> pd.DataFrame:
    exp = load(root / "experiment.yaml")
    row = next(p for p in exp.plates if p.plate_id == plate)
    wells = compile_layout(exp.layouts[row.layout], row, internal_controls=_internal(exp)).frame
    return wells[(wells.role == "sample") & (wells.target_id == exp.targets[0].target_id)]


def test_plate_without_shape_inherits_the_layout_keys(tmp_path):
    def change(plan):
        del plan["plates"][0]["replicates"], plan["plates"][0]["slots"]
        plan["design"].pop("primary", None)
        plan["layout"].update(sample_replicates_per_target=2, sample_slots_per_plate=5)
        plan["plates"][1].update(replicates=2, slots=plan["plates"][1]["slots"][:5])

    code, out = _compile_plan(tmp_path, change)
    assert code == 0
    wells = _sample_wells(out, pd.read_csv(out / "plates.csv").plate_id[0])
    assert (wells.sample_id.nunique(), len(wells)) == (5, 10)


def test_plate_override_is_warned(tmp_path, capsys):
    code, out = _compile_plan(tmp_path, lambda p: p["plates"][1].update(replicates=2,
                                                                       slots=p["plates"][1]["slots"][:4]))
    assert code == 0
    second = pd.read_csv(out / "plates.csv").plate_id[1]
    err = capsys.readouterr().err
    assert f"plate {second}: slots gives 4" in err and f"plate {second}: replicates gives 2" in err
    assert len(_sample_wells(out, second)) == 8


@pytest.mark.parametrize("change, message", [
    (lambda p: p["plates"][0].update(replicates=0), "replicates"),
    (lambda p: p["plates"][0].update(slots=[]), "slots"),
    (lambda p: p["layout"].update(sample_slots_per_plate=0), "sample_slots_per_plate"),
    (lambda p: p["plates"][0].update(replicates=9), "do not fit"),
    (lambda p: p["plates"][0].update(slots=[f"extra{i}" for i in range(90)]), "90 slots x 1 replicates do not fit"),
    (lambda p: p["layout"].update(sample_replicates_per_target=2), "sample_replicates_per_target: 2 is unused"),
    (lambda p: (p["layout"].pop("sample_replicates_per_target"), p["plates"][0].pop("replicates")),
     "needs replicates or layout"),
    (lambda p: p["assays"][-1].pop("scope"), "needs a scope"),
    (lambda p: p["assays"][-1].update(scop="per_well"), "scop"),
    (lambda p: p["layout"].update(sample_replicate=2), "sample_replicate"),
    (lambda p: p["standards"].update(replicate=2), "replicate"),
    (lambda p: p.setdefault("design", {}).update(primry={}), "primry"),
    (lambda p: p["plates"][0].update(replicate=2), "replicate"),
    (lambda p: p["instrument_profile"].update(export_dialet="x"), "export_dialet"),
    (lambda p: p["control_expectations"]["NTC"].update(analtye="undetermined"), "analtye"),
    (lambda p: p["plates"][0].update({"class": "Validation"}), "plate_class"),
    (lambda p: p.update(expectation_rows={"negativ_matrix": {"analyte": {"on_fail": "review"}}}), "negativ_matrix"),
    (lambda p: p.update(expectation_rows={"ntc": {"analtye": {"on_fail": "review"}}}), "analtye"),
    (lambda p: p["layout"].update(block_template={"names": {"ntcc": "x"}}), "unknown role 'ntcc'"),
    (lambda p: p["control_expectations"].update(ntc=p["control_expectations"]["NTC"]), "given twice"),
    (lambda p: p.update(curve_min_levels=9), "9 levels are needed"),
])
def test_plan_compile_rejects_what_it_would_ignore_or_miswrite(tmp_path, capsys, change, message):
    code, out = _compile_plan(tmp_path, change)
    assert code == 5 and not out.exists()
    assert message in capsys.readouterr().err


@pytest.mark.parametrize("role", ["NTC", "positive", "sample"])
def test_amplify_le_max_is_rejected_on_an_analyte(tmp_path, capsys, role):
    code, _ = _compile_plan(tmp_path, lambda p: p["control_expectations"][role].update(analyte="amplify_le_max"))
    assert code == 5
    assert "internal-control cap" in capsys.readouterr().err


def test_compile_report_records_the_values_written(tmp_path):
    def change(plan):
        plan["standards"].update(copies=plan["standards"]["copies"][:3], levels=3)

    code, out = _compile_plan(tmp_path, change, "syn-v1")
    assert code == 0
    values = {v["key"]: v for v in json.loads((out / "plan_compile_report.json").read_text())["values"]}
    rules = yaml.safe_load((out / "rules.yaml").read_text())
    assert (values["curve_min_levels"]["value"], values["curve_min_levels"]["source"]) == (3, "derived")
    assert "ipc_matrix_control" not in values["required_checks"]["value"] + [key.removeprefix("checks.") for key in values if key.startswith("checks.")]
    for row in rules["expectations"]:
        filled = values[f"expectation_rows.{row['role']}.{row['target_role']}"]["value"]
        assert filled.items() <= row.items()


def test_misspelled_assay_threshold_is_rejected(config, capsys):
    _edit_yaml(_assay(config), lambda d: d["targets"][0].update(thresholds={"positive_cq_mx": 39, "provenance": "x"}))
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    assert "positive_cq_mx" in capsys.readouterr().err


@pytest.mark.parametrize("change, message", [
    (lambda r: _edit_yaml(_assay(r), lambda d: d["targets"][0].update(threshold={})), "threshold"),
    (lambda r: _edit_yaml(r / "experiment.yaml", lambda d: d["design"].update(assigment="x.csv")), "assigment"),
    (lambda r: _edit_yaml(r / "rules.yaml", lambda d: d["expectations"][0].update(on_fial="review")), "on_fial"),
])
def test_misspelled_config_key_is_rejected(config, capsys, change, message):
    change(config)
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    assert message in capsys.readouterr().err


def test_blank_wells_cell_falls_back_to_the_slot(config, tmp_path, capsys):
    table = config / "assignment.csv"
    exp = load(config / "experiment.yaml")
    plate = next(p for p in exp.plates if p.plate_id == pd.read_csv(table).plate[0])
    wells = compile_layout(exp.layouts[plate.layout], plate, internal_controls=_internal(exp)).frame
    listed = ";".join(sorted(set(wells[(wells.role == "sample") & (wells.slot == 1)].well)))
    _edit_csv(table, lambda f: f.assign(wells=[listed] + [""] * (len(f) - 1)))
    assert run(["--quiet", "ingest", str(config / "experiment.yaml"), "--out", str(tmp_path / "out")]) == 0
    _edit_csv(table, lambda f: f.assign(slot=["99"] * len(f)))
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    assert "slot 99" in capsys.readouterr().err


@pytest.mark.parametrize("kind", ["control", "standard", "calibrator"])
def test_non_specimen_samples_need_no_wells(config, tmp_path, kind):
    _edit_csv(config / "samples.csv", lambda f: pd.concat(
        [f, pd.DataFrame([{"sample_id": "Pos_extra", "sample_kind": kind}])]))
    assert run(["--quiet", "ingest", str(config / "experiment.yaml"), "--out", str(tmp_path / "out")]) == 0


@pytest.mark.parametrize("break_config, code", [
    (lambda r: (r / "rules.yaml").write_text("{}"), 5),
    (lambda r: _edit_csv(r / "plates.csv", lambda f: pd.concat([f, f])), 3),
])
def test_config_load_failure_leaves_no_earlier_outputs(config, tmp_path, break_config, code):
    args = ["--quiet", "ingest", str(config / "experiment.yaml"), "--out", str(tmp_path / "out")]
    assert run(args) == 0
    break_config(config)
    assert run(args) == code
    assert not list((tmp_path / "out").iterdir())


def _same_slot(frame):
    return frame.assign(slot=["1"] * len(frame))


def _lose_slot(frame):
    return frame.assign(slot=[""] + list(frame.slot[1:]))


def _list_wells(cell: str):
    return lambda f: f.assign(wells=[cell] + [""] * (len(f) - 1))


def _options(text: str):
    return lambda r: _edit_csv(r / "plates.csv", lambda f: f.assign(adapter_options=text))


def _spec(text: str):
    return lambda r: (r / "samples.schema.yaml").write_text(text)


def _overrides(text: str):
    def change(root):
        (root / "overrides.yaml").write_text(text)
        _edit_yaml(root / "experiment.yaml", lambda d: d.update(overrides="overrides.yaml"))
    return change


def _generator(params: dict):
    return lambda r: _edit_yaml(_layout(r), lambda d: d.update(generator={"kind": "target_blocks", "params": params}))


@pytest.mark.parametrize("change, message", [
    (lambda r: _edit_csv(r / "assignment.csv", _same_slot), "is assigned to"),
    (lambda r: _edit_csv(r / "assignment.csv", _list_wells("A1")), "A1 is not a sample well"),
    (lambda r: _edit_csv(r / "assignment.csv", _lose_slot), "neither a slot nor wells"),
    (lambda r: _edit_csv(r / "assignment.csv", lambda f: f.assign(slot=["x"] * len(f))), "slot"),
    (lambda r: _edit_csv(r / "assignment.csv", lambda f: f.assign(role="replicate", replicate_of="Z99")),
     "no primary row"),
    (lambda r: _edit_csv(r / "plates.csv", lambda f: f.assign(adapter="generic_csv")), "not available"),
    (_options('{"sheets": "x"}'), "unknown option 'sheets'"),
    (_options('{"columns": {"omited": "Omit"}}'), "columns.omited"),
    (_options('{"vocabulary": {"amplifed": ["Amp"]}}'), "vocabulary.amplifed"),
    (_options('{"vocabulary": {"amplified": "Amp"}}'), "vocabulary.amplified"),
    (_options('{"vendor_stats": {"slop": "Slope"}}'), "vendor_stats.slop"),
    (_options('{"tasks": {"STD": 1}}'), "tasks.STD"),
    (_options('{"columns": "x"}'), "'columns' must be"),
    (_options('{"required": ["wel"]}'), "names no column"),
    (lambda r: _edit_yaml(r / "rules.yaml", lambda d: d["expectations"].append(
        {**d["expectations"][0], "role": "postive", "target_id": "A"})), "role postive is not declared"),
    (lambda r: _edit_yaml(r / "rules.yaml", lambda d: d["expectations"].append(dict(d["expectations"][0]))),
     "2 rows for"),
    (lambda r: _edit_yaml(r / "experiment.yaml", lambda d: d["design"].update(group_by=["stie"])), "'stie'"),
    (_spec("group_by: [stie]\n"), "'stie'"),
    (_spec("types: {stie: int}\n"), "'stie'"),
    (_spec("requried: [sample_id]\n"), "requried"),
    (_spec("- sample_id\n"), "must be a mapping"),
    (_overrides("override_id: O1\n"), "must be a list"),
    (_overrides("- text\n"), "overrides.yaml[0]"),
    (_overrides("- {override_id: O1, plate_id: [a]}\n"), "overrides.yaml[0]"),
    (lambda r: (r / "config.local.yaml").write_text("- data_root\n"), "must be a mapping"),
    (_generator({"targets": [{"row": 0}], "block_width": 4}), "target_id"),
    (_generator({"targets": [{"target_id": "A"}], "block_width": "4"}), "block_width"),
    (_generator({"targets": [{"target_id": "A"}], "block_width": 4, "names": {}}), "names"),
    (lambda r: _edit_yaml(_layout(r), lambda d: d.update(expected_controls={"ntc": 2})), "expected_controls"),
])
def test_validate_rejects_what_ingest_could_not_use(config, capsys, change, message):
    change(config)
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    assert message in capsys.readouterr().err


def test_listed_wells_may_be_spaced(config, tmp_path):
    exp = load(config / "experiment.yaml")
    table = config / "assignment.csv"
    plate = next(p for p in exp.plates if p.plate_id == pd.read_csv(table).plate[0])
    wells = compile_layout(exp.layouts[plate.layout], plate, internal_controls=_internal(exp)).frame
    listed = ", ".join(sorted(set(wells[(wells.role == "sample") & (wells.slot == 1)].well)))
    _edit_csv(table, _list_wells(f"{listed}, "))
    assert run(["--quiet", "ingest", str(config / "experiment.yaml"), "--out", str(tmp_path / "out")]) == 0


@pytest.mark.parametrize("change, message", [
    (lambda p: p["rules"].update(positive_cq_max=37), "must be below positive_cq_max"),
    (lambda p: p["rules"].update(positive_cq_max=99), "instrument cycles"),
    (lambda p: p["assays"][0].update(reporter="ZZZ"), "not a dye"),
    (lambda p: p["control_expectations"].pop("NTC"), "no expectation row"),
    (lambda p: p.setdefault("design", {}).update(primary={p["plates"][0]["slots"][0]: "G09"}), "is not on plate G09"),
    (lambda p: p.setdefault("design", {}).update(primary={"nobody": p["plates"][0]["plate_id"]}), "nobody"),
    (lambda p: p["standards"].update(levels=2), "levels is 2"),
])
def test_plan_compile_writes_only_sets_that_validate(tmp_path, capsys, change, message):
    code, out = _compile_plan(tmp_path, change)
    assert code == 5 and not out.exists()
    assert message in capsys.readouterr().err


def test_non_specimen_in_a_sample_slot_counts_as_listed(config, tmp_path):
    first = pd.read_csv(config / "assignment.csv")["sample"][0]
    _edit_csv(config / "samples.csv",
              lambda f: f.assign(sample_kind=f.sample_kind.where(f.sample_id != first, "calibrator")))
    assert run(["--quiet", "ingest", str(config / "experiment.yaml"), "--out", str(tmp_path / "out")]) == 0


def test_specimens_are_reconciled_against_the_assignment_without_a_sample_list(config, tmp_path):
    _edit_yaml(config / "experiment.yaml", lambda d: d.pop("samples"))
    assert run(["--quiet", "ingest", str(config / "experiment.yaml"), "--out", str(tmp_path / "out")]) == 0
    rows = read_table("specimen_reconciliation", tmp_path / "out" / "specimen_reconciliation.csv")
    assert set(rows.sample_id) == set(pd.read_csv(config / "assignment.csv")["sample"])
    assert set(rows.status) == {"matched"}


def test_header_only_assignment_is_a_mismatch_not_a_crash(config, tmp_path):
    _edit_csv(config / "assignment.csv", lambda f: f.iloc[0:0])
    exp = str(config / "experiment.yaml")
    assert run(["--quiet", "validate", exp]) == 0
    assert run(["--quiet", "ingest", exp, "--out", str(tmp_path / "out")]) == 6


def test_plan_with_no_named_samples_compiles(tmp_path):
    def change(plan):
        plan.get("design", {}).pop("primary", None)
        for plate in plan["plates"]:
            del plate["slots"]

    code, out = _compile_plan(tmp_path, change)
    assert code == 0
    assert pd.read_csv(out / "assignment.csv").empty


def _bytes_local(root):
    (root / "config.local.yaml").write_bytes(b"data_root: \xff\n")


@pytest.mark.parametrize("change, message", [
    (_bytes_local, "config.local.yaml: not valid YAML"),
    (_spec("types: {sample_id: date}\ndate_format:\n"), "is not a date"),
    (_generator({"targets": [{"target_id": "A"}], "block_width": 4, "standard_replicates": -1}),
     "standard_replicates"),
    (_generator({"targets": [{"target_id": "A"}], "block_width": 4, "sample_slots": -1}), "sample_slots"),
    (_generator({"targets": [{"target_id": "A"}], "block_width": 4, "controls": {"ntc": -1}}), "controls/ntc"),
    (_generator({"targets": [{"target_id": "A"}], "block_width": -1}), "block_width"),
])
def test_validate_exits_cleanly_on_malformed_values(config, capsys, change, message):
    change(config)
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    assert message in capsys.readouterr().err


def _collide_listed(root):
    _edit_csv(root / "samples.csv", lambda f: pd.concat(
        [f, pd.DataFrame([{"sample_id": f.sample_id[0].replace("_", ""), "sample_kind": "control"}])]))


def _collide_assigned(root):
    _edit_csv(root / "assignment.csv",
              lambda f: f.assign(sample=[f["sample"][0], f["sample"][0].replace("_", ""), *f["sample"][2:]]))


def _collide_with_control(root):
    _edit_csv(root / "assignment.csv", lambda f: f.assign(sample=["ntc-a", *f["sample"][1:]]))


@pytest.mark.parametrize("change", [_collide_listed, _collide_assigned, _collide_with_control])
def test_validate_reports_ids_that_collide_under_the_id_rule(config, capsys, change):
    _edit_yaml(config / "experiment.yaml", lambda d: d["design"].update(id_rule="strip_separators"))
    change(config)
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    assert "ids collide" in capsys.readouterr().err


def test_plan_with_overlapping_blocks_is_rejected(tmp_path, capsys):
    code, out = _compile_plan(tmp_path, lambda p: p["assays"][1].update(block_col=p["assays"][0]["block_col"]))
    assert code == 5 and not out.exists()
    assert "well A1 holds" in capsys.readouterr().err


def _as_rows(slots: int):
    def change(plan):
        plan["design"].pop("primary", None)
        plan["layout"].update(kind="target_rows", sample_slots_per_plate=slots, sample_replicates_per_target=2)
        plan["assays"][0].update(block_row=0, block_col=0)
        plan["assays"][1].update(block_row=4, block_col=0)
        first = plan["plates"][0]
        plan["plates"] = [dict(first, replicates=2, slots=first["slots"][:slots])]
    return change


def test_transposed_blocks_take_their_width_from_the_block_rows(tmp_path, capsys):
    code, out = _compile_plan(tmp_path, _as_rows(6))
    assert code == 0
    assert set(_sample_wells(out, pd.read_csv(out / "plates.csv").plate_id[0]).well.str[0]) <= set("ABCD")
    (tmp_path / "over").mkdir()
    assert _compile_plan(tmp_path / "over", _as_rows(8))[0] == 5
    assert "do not fit a block with 12" in capsys.readouterr().err


@pytest.mark.parametrize("role", ["negative_matrix", "positive"])
def test_sample_ipc_outcome_is_rejected_on_a_control(tmp_path, capsys, role):
    outcome = "amplify_le_max_else_invalid_if_analyte_negative"
    code, _ = _compile_plan(tmp_path, lambda p: p["control_expectations"][role].update(internal_control=outcome))
    assert code == 5
    assert "sample IPC rule" in capsys.readouterr().err


def test_positive_stated_as_within_window_gets_the_window(tmp_path):
    code, out = _compile_plan(tmp_path, lambda p: p["control_expectations"]["positive"].update(analyte="within_window"))
    assert code == 0
    rows = yaml.safe_load((out / "rules.yaml").read_text())["expectations"]
    row = next(r for r in rows if (r["role"], r["target_role"]) == ("positive", "analyte"))
    assert row["window"] == {"center": "plate_median", "half_width_cq": 2.0}


@pytest.mark.parametrize("update, message", [
    ({"outcome": "amplify_le_max"}, "'max_cq' is a required"),
    ({"outcome": "within_window"}, "'window' is a required"),
    ({"outcome": "within_window", "window": {"center": "plate_median"}}, "'half_width_cq' is a required"),
    ({"aggregation": "min_fraction"}, "'min_fraction' is a required"),
])
def test_expectation_rows_need_their_parameter(config, capsys, update, message):
    _edit_yaml(config / "rules.yaml", lambda d: d["expectations"][0].update(update))
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    assert message in capsys.readouterr().err


@pytest.mark.parametrize("change, message", [
    (lambda f: f.assign(sample=[*f["sample"][:-1], f["sample"].iloc[0]]), "is primary on plates"),
    (lambda f: f.assign(role=["replicate", *f.role[1:]], replicate_of=""), "needs replicate_of"),
])
def test_assignment_names_one_primary_per_sample(config, capsys, change, message):
    _edit_csv(config / "assignment.csv", change)
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    assert message in capsys.readouterr().err


def test_config_without_plates_is_rejected(config, capsys):
    _edit_csv(config / "plates.csv", lambda f: f.iloc[0:0])
    _edit_yaml(config / "experiment.yaml", lambda d: d["design"].pop("assignment"))
    assert run(["validate", str(config / "experiment.yaml")]) == 5
    assert "no plate rows" in capsys.readouterr().err


def _one_well(*entries: dict) -> list[str]:
    wells = [{"well": "A1", "target_id": t, "role": "sample", "sample_id": "S1", **e}
             for t, e in zip("AB", entries, strict=True)]
    return validate_layout({"layout_id": "L", "rows": 8, "cols": 12, "wells": wells})


@pytest.mark.parametrize("first, second", [({"role": "standard", "quantity": 10.0}, {"role": "ntc"}),
                                           ({"slot": 5}, {})])
def test_a_well_may_differ_in_role_or_omit_a_slot_per_target(first, second):
    assert _one_well(first, second) == []


@pytest.mark.parametrize("second", [{"sample_id": "S2"}, {"slot": 6}])
def test_a_well_holds_one_sample_and_one_slot(second):
    assert "well A1 holds" in _one_well({"slot": 5}, second)[0]


def _ingest_with(config, tmp_path, column: str, value) -> int:
    """Ingest the config set with the first result row's `column` cell replaced in a copy of its first workbook."""
    local = config / "config.local.yaml"
    plates = shutil.copytree(yaml.safe_load(local.read_text())["data_root"], tmp_path / "plates")
    path = plates / pd.read_csv(config / "plates.csv").source_file[0]
    book = openpyxl.load_workbook(path)
    sheet = book["Results"]
    header = next(row for row in sheet.iter_rows() if "Well Position" in [c.value for c in row])
    cell = next(c for c in header if c.value == column)
    sheet.cell(cell.row + 1, cell.column, value)
    book.save(path)
    local.write_text(yaml.safe_dump({"data_root": str(plates)}))
    return run(["--quiet", "ingest", str(config / "experiment.yaml"), "--out", str(tmp_path / "out")])


@pytest.mark.parametrize("value, code, states", [("Yes", 4, None), ("TRUE", 0, 1), (False, 0, 0), (None, 0, 0)])
def test_omit_cell_is_read_or_refused(config, tmp_path, value, code, states):
    assert _ingest_with(config, tmp_path, "Omit", value) == code
    if code == 0:
        observed = read_table("observation", tmp_path / "out" / "observations.csv")
        assert (observed.state == "excluded").sum() == states


def test_overridden_column_must_be_in_the_export(config, capsys):
    _options('{"columns": {"omitted": "Omited"}}')(config)
    assert run(["ingest", str(config / "experiment.yaml"), "--out", str(config / "out")]) == 4
    assert "lacks: Omited" in capsys.readouterr().err


@pytest.mark.parametrize("stamp, code", [("yesterday", 5), ("2026-01-01T00:00:00", 5), ("2026-02-30T00:00:00Z", 5),
                                         ("2026-01-01T00:00:00.5+01:00", 0)])
def test_override_timestamp_must_be_a_date_time(config, capsys, stamp, code):
    target = load(config / "experiment.yaml").targets[0].target_id
    _add_override(config, pd.read_csv(config / "plates.csv").plate_id[0])
    _edit_yaml(config / "overrides.yaml", lambda d: d[0].update(timestamp=stamp, target_id=target))
    assert run(["validate", str(config / "experiment.yaml")]) == code
    assert code == 0 or "timestamp" in capsys.readouterr().err
