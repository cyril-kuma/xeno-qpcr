"""The JSON Schemas of design section 2, as the single source the committed `*.schema.json` files derive from.

JSON Schema 2020-12. Every id derives from `_identity.SCHEMA_PREFIX`, so a rename changes no schema text by
hand. `qpkg schema emit` writes these to `src/qpkg/schemas/`; the committed copies are parity-checked in CI.
"""

from __future__ import annotations

import copy
from typing import Any

from .._identity import SCHEMA_PREFIX

DIALECT = "https://json-schema.org/draft/2020-12/schema"
ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.\-]*$"
_NULLABLE_STR = {"type": ["string", "null"]}
_NULLABLE_NUM = {"type": ["number", "null"]}
_NULLABLE_INT = {"type": ["integer", "null"]}
_NULLABLE_OBJ = {"type": ["object", "null"]}
_ID = {"$ref": "#/$defs/id"}
_STR = {"type": "string"}
_NUM = {"type": "number"}
_INT = {"type": "integer"}
_STRS = {"type": "array", "items": _STR}


def sid(name: str, major: int = 1) -> str:
    return f"{SCHEMA_PREFIX}.{name}/{major}"


def _schema(name: str, required: list[str], properties: dict[str, Any], *, additional: bool | None = None,
            defs: dict[str, Any] | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "$schema": DIALECT,
        "$id": sid(name),
        "title": f"{sid(name)}",
        "type": "object",
        "required": required,
    }
    if additional is not None:
        body["additionalProperties"] = additional
    body["properties"] = properties
    all_defs = {"id": {"type": "string", "pattern": ID_PATTERN}}
    all_defs.update(defs or {})
    body["$defs"] = all_defs
    return body


def _experiment() -> dict[str, Any]:
    return _schema("experiment",
        ["schema", "experiment_id", "claim", "instrument_profile", "assays", "layouts", "plates", "rules"],
        {
            "schema": {"const": sid("experiment")},
            "experiment_id": _ID,
            "title": _STR,
            "claim": {
                "type": "object",
                "required": ["analyte_class", "specimen_stage", "statement"],
                "properties": {
                    "analyte_class": _STR, "specimen_stage": _STR, "statement": _STR, "excludes": _STRS,
                },
            },
            "instrument_profile": _STR,
            "assays": {"type": "array", "items": _STR, "minItems": 1},
            "layouts": {"type": "array", "items": _STR, "minItems": 1},
            "plates": _STR,
            "samples": _STR,
            "rules": _STR,
            "lab_metadata": _STR,
            "overrides": _STR,
            "design": {
                "type": "object",
                "properties": {"assignment": _STR, "group_by": _STRS},
            },
        }, additional=False)


def _plate() -> dict[str, Any]:
    return _schema("plate", ["plate_id", "layout", "plate_class", "source_file", "adapter"], {
        "plate_id": _ID,
        "plate_class": {"enum": ["routine", "validation", "calibration", "repeat"]},
        "layout": _ID,
        "source_file": _STR,
        "adapter": {"enum": ["quantstudio_xlsx", "rdml", "rdes", "generic_csv"]},
        "adapter_options": {"type": "object"},
        "repeat_of": _NULLABLE_STR,
        "run_date": {"type": "string", "format": "date"},
        "operator": _STR,
        "instrument_id": _STR,
        "software_version": _STR,
        "calibration_date": _STR,
        "lots": {"type": "object"},
    })


def _instrument() -> dict[str, Any]:
    return _schema("instrument", ["instrument_id", "plate_rows", "plate_cols", "dyes", "n_cycles"], {
        "instrument_id": _ID,
        "plate_rows": {"type": "integer", "enum": [8, 16]},
        "plate_cols": {"type": "integer", "enum": [12, 24]},
        "dyes": _STRS,
        "passive_reference": _NULLABLE_STR,
        "n_cycles": {"type": "integer", "minimum": 1},
        "export_dialect": _STR,
        "calibration_prerequisites": _STRS,
    })


def _assay() -> dict[str, Any]:
    standard_series = {
        "type": ["object", "null"],
        "required": ["levels", "replicates"],
        "properties": {
            "material": _STR,
            "derivation": _STR,
            "levels": {"type": "array", "items": _NUM},
            "routine_levels": {"type": "array", "items": _NUM},
            "replicates": {"type": "integer", "minimum": 1},
            "dilution_factor": _NUM,
        },
    }
    target = {
        "type": "object",
        "required": ["target_id", "reporter", "chemistry", "target_role"],
        "properties": {
            "target_id": _ID,
            "reporter": _STR,
            "quencher": _NULLABLE_STR,
            "chemistry": {"enum": ["hydrolysis_probe", "intercalating_dye"]},
            "target_role": {"enum": ["analyte", "internal_control", "reference", "calibrator"]},
            "multiplexed_with": _NULLABLE_STR,
            "shared_oligo_group": _NULLABLE_STR,
            "thresholds": {
                "type": "object",
                "properties": {
                    "positive_cq_max": _NUM,
                    "low_level_cq_min_exclusive": _NUM,
                    "provenance": _STR,
                },
            },
            "oligos": _NULLABLE_OBJ,
            "amplicon": _NULLABLE_OBJ,
            "validation": _NULLABLE_OBJ,
            "standards": {"$ref": "#/$defs/standard_series"},
        },
    }
    return _schema("assay", ["assay_id", "targets"], {
        "assay_id": _ID,
        "targets": {"type": "array", "minItems": 1, "items": target},
    }, defs={"standard_series": standard_series})


def _well() -> dict[str, Any]:
    return _schema("well", ["plate_id", "well", "target_id", "role", "sample_id"], {
        "plate_id": _STR,
        "well": {"type": "string", "pattern": "^[A-P][1-9][0-9]?$"},
        "target_id": _STR,
        "sample_id": _STR,
        "role": _STR,
        "replicate_group": _STR,
        "replicate_index": {"type": "integer", "minimum": 1},
        "quantity": _NULLABLE_NUM,
        "level_index": _NULLABLE_INT,
    })


def _observation() -> dict[str, Any]:
    return _schema("observation", ["plate_id", "well", "target_id", "state", "censored_at_cycle"], {
        "plate_id": _STR,
        "well": _STR,
        "target_id": _STR,
        "cq_vendor": _NULLABLE_NUM,
        "cq": _NULLABLE_NUM,
        "cq_own": _NULLABLE_NUM,
        "state": {"enum": ["amplified", "no_signal", "inconclusive", "undetermined", "excluded"]},
        "state_reason": _STR,
        "vendor_flag": _NULLABLE_STR,
        "cq_confidence": _NULLABLE_NUM,
        "threshold": _NULLABLE_NUM,
        "threshold_mode": {"enum": ["auto", "manual", "unknown"]},
        "baseline_start": _NULLABLE_INT,
        "baseline_end": _NULLABLE_INT,
        "censored_at_cycle": _NULLABLE_INT,
        "vendor_stats": _NULLABLE_OBJ,
    })


def _expectation() -> dict[str, Any]:
    return _schema("expectation", ["role", "outcome", "verdict_code"], {
        "role": _STR,
        "target_role": {"enum": ["analyte", "internal_control", "reference", "calibrator", "*"]},
        "target_id": _NULLABLE_STR,
        "outcome": {"enum": ["undetermined", "amplify", "amplify_le_max", "within_window", "any"]},
        "max_cq": _NUM,
        "window": {
            "type": "object",
            "properties": {
                "center": {"enum": ["plate_median", "run_median", "reference_series"]},
                "half_width_cq": _NUM,
            },
        },
        "aggregation": {"enum": ["all_wells", "any_well", "min_fraction"], "default": "all_wells"},
        "min_fraction": _NUM,
        "verdict_code": _STR,
        "on_fail": {"enum": ["withhold", "review"]},
        "withholds": {"type": "array", "items": {"enum": ["this_target", "dependents", "plate"]}},
        "corrective_action": _STR,
    })


def _sample() -> dict[str, Any]:
    return _schema("sample", ["sample_id"], {
        "sample_id": _STR,
        "sample_kind": {"enum": ["specimen", "standard", "control", "calibrator"]},
        "attributes": {"type": "object"},
    })


def _verdict() -> dict[str, Any]:
    return _schema("verdict", ["verdict_id", "scope", "check_id", "status", "on_fail", "rules_hash"], {
        "verdict_id": _STR,
        "scope": {
            "type": "object",
            "required": ["level"],
            "properties": {
                "level": {"enum": ["well", "plate_target", "plate", "run"]},
                "plate_id": _STR,
                "target_id": _STR,
                "role": _STR,
            },
        },
        "check_id": _STR,
        "status": {"enum": ["pass", "fail", "not_evaluable"]},
        "on_fail": {"enum": ["withhold", "review"]},
        "withholds": {"type": "array", "items": {"type": "object"}},
        "observed": {"type": "object"},
        "expected": {"type": "object"},
        "reason_code": _STR,
        "message": _STR,
        "evidence_wells": _STRS,
        "waived_by": _NULLABLE_STR,
        "rules_hash": _STR,
    })


def _gate_decision() -> dict[str, Any]:
    return _schema("gate_decision", ["plate_id", "target_id", "gate", "failing_checks", "rules_hash"], {
        "plate_id": _STR,
        "target_id": _STR,
        "gate": {"enum": ["open", "closed", "open_override"]},
        "failing_checks": _STRS,
        "review_checks": _STRS,
        "override_ids": _STRS,
        "rerun_required": {"type": "boolean"},
        "rules_hash": _STR,
    })


def _override() -> dict[str, Any]:
    return _schema("override",
        ["override_id", "plate_id", "target_id", "verdict_ids", "reason", "author", "timestamp"], {
            "override_id": _STR,
            "plate_id": _STR,
            "target_id": _STR,
            "verdict_ids": {"type": "array", "items": _STR, "minItems": 1},
            "reason": {"type": "string", "minLength": 30},
            "author": {"type": "string", "minLength": 2},
            "timestamp": {"type": "string", "format": "date-time"},
            "verdict_table_sha256": _STR,
        })


def _call() -> dict[str, Any]:
    return _schema("call", ["plate_id", "sample_id", "target_id", "call", "reasons", "n_wells"], {
        "plate_id": _STR,
        "sample_id": _STR,
        "target_id": _STR,
        "call": {"enum": ["positive", "negative", "invalid", "withheld"]},
        "tier": {"enum": ["standard", "low_level", None]},
        "cq": _NULLABLE_NUM,
        "quantity": _NULLABLE_NUM,
        "quantity_ci": {"type": ["array", "null"]},
        "n_wells": _INT,
        "n_amplified": _INT,
        "replicate_flags": {"type": "array", "items": {"enum": ["discordant", "high_dispersion"]}},
        "ipc": {"type": "object"},
        "reasons": _STRS,
        "gate": {"enum": ["open", "open_override"]},
        "withheld_by": _STRS,
        "override_ids": _STRS,
        "rule_trace": _STRS,
    })


def _manifest() -> dict[str, Any]:
    return _schema("manifest",
        ["schema", "run_id", "created", "package", "inputs", "config", "rules", "environment", "commands",
         "outputs"], {
            "schema": {"const": sid("manifest")},
            "run_id": _STR,
            "created": {"type": "string", "format": "date-time"},
            "package": {
                "type": "object",
                "properties": {
                    "name": {}, "version": {}, "git_revision": {}, "git_dirty": {"type": "boolean"},
                    "schema_versions": {"type": "object"},
                },
            },
            "inputs": {
                "type": "array",
                "items": {"type": "object", "required": ["path", "sha256", "bytes"],
                          "properties": {"role": {}, "adapter": {}}},
            },
            "config": {"type": "object", "properties": {"resolved_sha256": {}, "files": {"type": "array"}}},
            "rules": {
                "type": "object",
                "properties": {"sha256": {}, "version": {}, "pinned_before_data": {"type": ["boolean", "null"]}},
            },
            "environment": {
                "type": "object",
                "properties": {"python": {}, "platform": {}, "dependencies": {"type": "object"}, "locale": {},
                               "timezone": {}},
            },
            "seeds": {"type": "object"},
            "commands": {"type": "array",
                         "items": {"type": "object",
                                   "properties": {"argv": {}, "exit_code": {}, "started": {}, "finished": {}}}},
            "overrides": {"type": "array"},
            "gate": {"type": "object",
                     "properties": {"closed": _INT, "open_override": _INT, "rerun_list": _STR}},
            "outputs": {"type": "array", "items": {"type": "object", "required": ["path", "sha256", "schema"]}},
            "notes": {"type": "array"},
        })


_BUILDERS = {
    "experiment": _experiment,
    "plate": _plate,
    "instrument": _instrument,
    "assay": _assay,
    "well": _well,
    "observation": _observation,
    "expectation": _expectation,
    "sample": _sample,
    "verdict": _verdict,
    "gate_decision": _gate_decision,
    "override": _override,
    "call": _call,
    "manifest": _manifest,
}

SCHEMA_NAMES: tuple[str, ...] = tuple(_BUILDERS)


def build_schema(name: str) -> dict[str, Any]:
    """Return a fresh copy of the named schema."""
    return copy.deepcopy(_BUILDERS[name]())


def all_schemas() -> dict[str, dict[str, Any]]:
    return {name: build_schema(name) for name in SCHEMA_NAMES}
