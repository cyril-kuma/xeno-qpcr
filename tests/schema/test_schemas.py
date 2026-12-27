"""The committed JSON Schemas (design section 2): complete, valid 2020-12, in parity with the model, usable."""

from __future__ import annotations

import json

import jsonschema
import pytest

from cqgate.model import emit as emit_mod
from cqgate.model.schema_defs import SCHEMA_NAMES, build_schema

EXPECTED = {"curve_fit", "experiment", "plate", "instrument", "assay", "well", "observation", "expectation", "sample", "verdict",
            "gate_decision", "rerun_list", "override", "call", "manifest", "rules", "layout", "plan", "assignment", "ingest_audit",
            "plate_map_validation", "specimen_reconciliation", "specimen_result", "plan_compile_report",
            "ipc_flag", "composition"}


def _committed(name: str) -> dict:
    return json.loads((emit_mod.default_schema_dir() / f"{name}.schema.json").read_text(encoding="utf-8"))


def test_every_section_2_schema_is_emitted():
    assert set(SCHEMA_NAMES) == EXPECTED
    assert {p.name.removesuffix(".schema.json") for p in emit_mod.default_schema_dir().glob("*.schema.json")} == EXPECTED


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_schema_is_valid_draft_2020_12_with_the_prefixed_id(name):
    schema = _committed(name)
    jsonschema.Draft202012Validator.check_schema(schema)
    assert schema["$id"] == f"cqgate.{name}/1" and schema["$schema"].endswith("2020-12/schema")


def test_committed_schemas_are_byte_identical_to_a_fresh_emit(tmp_path):
    emit_mod.emit(tmp_path)
    for name in SCHEMA_NAMES:
        fresh = (tmp_path / f"{name}.schema.json").read_bytes()
        assert fresh == (emit_mod.default_schema_dir() / f"{name}.schema.json").read_bytes(), name


def test_emit_via_cli_writes_all_schemas(tmp_path):
    from cqgate.cli.main import run

    assert run(["--quiet", "schema", "emit", "--out", str(tmp_path)]) == 0
    assert len(list(tmp_path.glob("*.schema.json"))) == len(EXPECTED)


def _validator(name: str) -> jsonschema.Draft202012Validator:
    return jsonschema.Draft202012Validator(build_schema(name))


def test_override_requires_a_written_reason_of_30_characters():
    good = {"override_id": "O1", "plate_id": "R06", "target_id": "Po", "verdict_ids": ["abc"], "author": "ab",
            "reason": "x" * 30, "timestamp": "2026-12-25T00:00:00Z"}
    assert _validator("override").is_valid(good)
    assert not _validator("override").is_valid({**good, "reason": "x" * 29})
    assert not _validator("override").is_valid({**good, "verdict_ids": []})


def test_vocabularies_are_closed():
    obs = {"plate_id": "R01", "well": "A1", "target_id": "Pf", "state": "amplified", "censored_at_cycle": None}
    assert _validator("observation").is_valid(obs)
    assert not _validator("observation").is_valid({**obs, "state": "clean"})
    call = {"plate_id": "R01", "sample_id": "S", "target_id": "Pf", "call": "withheld", "reasons": [], "n_wells": 1}
    assert _validator("call").is_valid(call)
    assert not _validator("call").is_valid({**call, "call": "trace"})
    assert not _validator("call").is_valid({**call, "gate": "closed"})          # a closed pair never emits a call


def test_well_names_are_normalised_without_zero_padding():
    well = {"plate_id": "R01", "well": "A1", "target_id": "Pf", "role": "sample", "sample_id": "S1"}
    assert _validator("well").is_valid(well)
    assert _validator("well").is_valid({**well, "well": "P24"})
    assert _validator("well").is_valid({**well, "well": "AF48"})          # 1536-well grid
    for bad in ("A01", "A0", "AG1"):
        assert not _validator("well").is_valid({**well, "well": bad}), bad


def test_manifest_gate_counts_are_typed():
    gate = build_schema("manifest")["properties"]["gate"]
    validator = jsonschema.Draft202012Validator(gate)
    assert validator.is_valid({"closed": 4, "open_override": 0, "rerun_list": "rerun_list.csv"})
    for bad in ({"closed": "none"}, {"open_override": "0"}, {"rerun_list": 4}):
        assert not validator.is_valid(bad), bad


def test_experiment_is_closed_and_manifest_schema_is_versioned():
    exp = {"schema": "cqgate.experiment/1", "experiment_id": "e1", "claim": {"analyte_class": "a", "sample_description": "s",
           "statement": "x"}, "instrument_profile": "i", "assays": ["a"], "layouts": ["l"], "plates": "p", "rules": "r",
           "analysis": {"pipelines": [{"name": "detection_calls", "params": {}}]}}
    assert _validator("experiment").is_valid(exp)
    assert not _validator("experiment").is_valid({k: v for k, v in exp.items() if k != "analysis"})   # no default
    assert not _validator("experiment").is_valid({**exp, "surprise": 1})
    assert not _validator("manifest").is_valid({"schema": "cqgate.manifest/2"})
