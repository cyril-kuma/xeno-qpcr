"""The JSON Schemas of design section 2, as the single source the committed `*.schema.json` files derive from.

JSON Schema 2020-12. Every id derives from `_identity.SCHEMA_PREFIX`, so a rename changes no schema text by
hand. `cqgate schema emit` writes these to `src/cqgate/schemas/`; the committed copies are parity-checked in CI.
"""

from __future__ import annotations

import copy
from typing import Any

from .._identity import SCHEMA_PREFIX
from .states import (
    CALL_STATES,
    CHECK_SCOPES,
    CONSEQUENCES,
    RECONCILE_STATUSES,
    REPLICATE_CALLS,
    SPECIMEN_RESULTS,
    SPECIMEN_STATUSES,
    WITHHOLD_SCOPES,
)

DIALECT = "https://json-schema.org/draft/2020-12/schema"
ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.\-]*$"
# Rows A..Z then AA..AF, columns 1..100: every SBS format up to 1536 wells and rotors of up to 100 positions (1 x N).
WELL_PATTERN = r"^([A-Z]|A[A-F])([1-9][0-9]?|100)$"
_NAME = {"type": "string", "pattern": r"^[a-z][a-z0-9_]*$"}
_ROWS = {"type": "integer", "minimum": 1, "maximum": 32}
_COLS = {"type": "integer", "minimum": 1, "maximum": 100}
_NULLABLE_STR = {"type": ["string", "null"]}
_NULLABLE_NUM = {"type": ["number", "null"]}
_NULLABLE_INT = {"type": ["integer", "null"]}
_NULLABLE_OBJ = {"type": ["object", "null"]}
_ID = {"$ref": "#/$defs/id"}
_STR = {"type": "string"}
_NUM = {"type": "number"}
_INT = {"type": "integer"}
_STRS = {"type": "array", "items": _STR}
_POSITIVE_NUM = {"type": "number", "exclusiveMinimum": 0}
_NONNEG_NUM = {"type": "number", "minimum": 0}
_LEVEL = {"type": "number", "exclusiveMinimum": 0, "exclusiveMaximum": 1}       # a confidence level
# Plate x target pairs a failing verdict closes: a named scope, or every pair sharing one value of a sample attribute.
_WITHHOLD = {"oneOf": [
    {"enum": list(WITHHOLD_SCOPES)},
    {"type": "object", "required": ["group_by"], "additionalProperties": False,
     "properties": {"group_by": {"type": "string", "minLength": 1}}},
]}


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


def _analysis() -> dict[str, Any]:
    """The analyses an experiment runs, by registered name; the engine has no default (`model.registry`)."""
    pipeline = {
        "type": "object",
        "required": ["name", "params"],
        "additionalProperties": False,
        "properties": {"name": _NAME, "params": {"type": "object"}},
    }
    return {"type": "object", "required": ["pipelines"], "additionalProperties": False,
            "properties": {"pipelines": {"type": "array", "minItems": 1, "items": pipeline}}}


def _experiment() -> dict[str, Any]:
    return _schema("experiment",
        ["schema", "experiment_id", "instrument_profile", "assays", "layouts", "plates", "rules", "analysis"],
        {
            "schema": {"const": sid("experiment")},
            "experiment_id": _ID,
            "title": _STR,
            "claim": {
                "type": "object",
                "properties": {
                    "purpose": _STR, "analyte_class": _STR, "sample_description": _STR, "statement": _STR,
                    "excludes": _STRS,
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
                "additionalProperties": False,
                "properties": {"assignment": _STR, "group_by": _STRS, "join_key": _STR, "id_rule": _STR,
                               "seed": _NULLABLE_INT},
            },
            "analysis": _analysis(),
        }, additional=False)


def _plate() -> dict[str, Any]:
    return _schema("plate", ["plate_id", "layout", "plate_class", "source_file", "adapter"], {
        "plate_id": _ID,
        "plate_class": _NAME,
        "layout": _ID,
        "source_file": _STR,
        "adapter": _NAME,       # an adapter registry name; `validate` checks it is available
        "adapter_options": {"type": "object"},
        "repeat_of": _NULLABLE_STR,
        "run_date": {"type": "string", "format": "date"},
        "operator": _STR,
        "experiment_name": _STR,        # the name the export's preamble must carry; absent = recorded, not compared
        "instrument_id": _STR,
        "software_version": _STR,
        "calibration_date": _STR,
        "lots": {"type": "object"},
    })


def _instrument() -> dict[str, Any]:
    return _schema("instrument", ["instrument_id", "plate_rows", "plate_cols", "dyes", "n_cycles"], {
        "instrument_id": _ID,
        "plate_rows": _ROWS,
        "plate_cols": _COLS,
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
            "quantity_unit": {"type": "string", "minLength": 1},
            "unit_conversion": {
                "type": "object",
                "required": ["to_unit", "factor"],
                "additionalProperties": False,
                "properties": {"to_unit": {"type": "string", "minLength": 1}, "factor": _POSITIVE_NUM},
            },
            "background": {"type": ["number", "object"]},
            # largest allowed |exported - declared| / |declared| of a standard quantity; absent = ingest error
            "quantity_rel_tolerance": {"type": "number", "minimum": 0},
        },
        "additionalProperties": False,
        "dependentRequired": {"unit_conversion": ["quantity_unit"]},
    }
    target = {
        "type": "object",
        "required": ["target_id", "reporter", "chemistry", "target_role"],
        "additionalProperties": False,
        "properties": {
            "target_id": _ID,
            "reporter": _STR,
            "quencher": _NULLABLE_STR,
            "chemistry": {"type": "string", "minLength": 1},
            "target_role": {"enum": ["analyte", "internal_control", "reference", "calibrator"]},
            "multiplexed_with": _NULLABLE_STR,
            "shared_oligo_group": _NULLABLE_STR,
            "thresholds": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "positive_cq_max": _NUM,
                    "low_level_cq_min_exclusive": _NUM,
                    "provenance": _STR,
                    "curve_fit": _curve_fit_limits(),
                    "replicate_dispersion": _dispersion_limits(),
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
        "well": {"type": "string", "pattern": WELL_PATTERN},
        "target_id": _STR,
        "sample_id": _STR,
        "role": _STR,
        "replicate_group": _STR,
        "replicate_index": {"type": "integer", "minimum": 1},
        "quantity": _NULLABLE_NUM,
        "level_index": _NULLABLE_INT,
        "slot": _NULLABLE_INT,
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
    body = _schema("expectation", ["role", "outcome", "verdict_code"], {
        "role": _STR,
        "target_role": {"enum": ["analyte", "internal_control", "reference", "calibrator", "*"]},
        "target_id": _NULLABLE_STR,
        "outcome": {"enum": ["undetermined", "amplify", "amplify_le_max", "within_window", "shift_le", "any"]},
        "max_cq": _NUM,
        "window": {
            "type": "object",
            "required": ["center"],
            "additionalProperties": False,
            "properties": {
                "center": {"enum": ["plate_median", "run_median", "reference_series", "run_mean_sd"]},
                "half_width_cq": _NUM,
                "k_sd": _POSITIVE_NUM,
            },
            # a fixed-width window states its half width; run_mean_sd states a number of standard deviations
            "allOf": [
                {"if": {"required": ["center"], "properties": {"center": {"const": "run_mean_sd"}}},
                 "then": {"required": ["k_sd"], "not": {"required": ["half_width_cq"]}},
                 "else": {"required": ["half_width_cq"], "not": {"required": ["k_sd"]}}},
            ],
        },
        "shift": {
            "type": "object",
            "required": ["reference_role", "max_shift_cq"],
            "additionalProperties": False,
            "properties": {"reference_role": _STR, "max_shift_cq": {"type": "number", "minimum": 0}},
        },
        "aggregation": {"enum": ["all_wells", "any_well", "min_fraction"], "default": "all_wells"},
        "min_fraction": _NUM,
        "verdict_code": _STR,
        "on_fail": {"enum": list(CONSEQUENCES)},
        "withholds": {"type": "array", "items": _WITHHOLD},
        "corrective_action": _STR,
    }, additional=False)
    body["allOf"] = [
        {"if": {"required": [key], "properties": {key: {"const": value}}}, "then": {"required": [parameter]}}
        for key, value, parameter in (("outcome", "amplify_le_max", "max_cq"), ("outcome", "within_window", "window"),
                                      ("outcome", "shift_le", "shift"), ("aggregation", "min_fraction", "min_fraction"))
    ]
    # the parameters of shift_le are read by no other outcome
    body["allOf"].append({"if": {"required": ["shift"]}, "then": {"properties": {"outcome": {"const": "shift_le"}}}})
    return body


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
                "level": {"enum": list(CHECK_SCOPES)},
                "plate_id": _STR,
                "target_id": _STR,
                "role": _STR,
                # a verdict about a group of samples (for example one extraction batch): the attribute and its value
                "group": {"type": "object", "required": ["attribute", "value"], "additionalProperties": False,
                          "properties": {"attribute": _STR, "value": _STR}},
            },
        },
        "check_id": _STR,
        "status": {"enum": ["pass", "fail", "not_evaluable"]},
        "on_fail": {"enum": list(CONSEQUENCES)},
        "withholds": {"type": "array", "items": {"type": "object"}},
        "observed": {"type": "object"},
        "expected": {"type": "object"},
        "reason_code": _STR,
        "message": _STR,
        "evidence_wells": _STRS,
        "waived_by": _NULLABLE_STR,
        "rules_hash": _STR,
        # the plate x target of the scope as flat columns ("*": every plate or target), and the omitted wells that
        # were not evaluated
        "plate_id": _STR,
        "target_id": _STR,
        "excluded_wells": _STRS,
    })


def _ipc_flag() -> dict[str, Any]:
    return _schema("ipc_flag", ["plate_id", "target_id", "scope", "ipc_wells", "ipc_pass"], {
        "plate_id": _STR,
        "target_id": _STR,
        "scope": {"enum": ["per_well", "per_sample", "per_plate"]},
        "sample_id": _STR,
        "well": _STR,
        "ipc_wells": _STRS,
        "ipc_cq": _NULLABLE_NUM,
        "ipc_pass": {"type": "boolean"},
        "excluded_wells": _STRS,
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
        # samples of this pair that a group-scope verdict withholds (`withholds: {group_by: ...}`)
        "withheld_samples": _STRS,
    })


def _rerun_list() -> dict[str, Any]:
    return _schema("rerun_list", ["section", "plate_id", "target_id", "failing_verdict_ids", "reason_codes",
                                  "corrective_actions", "n_calls_withheld", "suggested_action"], {
        "section": {"enum": ["withheld", "review"]},
        "plate_id": _STR,
        "target_id": _STR,
        "failing_verdict_ids": _STRS,
        "reason_codes": _STRS,
        "corrective_actions": _STRS,
        "n_calls_withheld": _INT,
        "suggested_action": _STR,
        "withheld_samples": _STRS,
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
        "call": {"enum": list(CALL_STATES)},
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
                    "name": {}, "version": {}, "git_revision": {}, "git_dirty": {"type": ["boolean", "null"]},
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


def _curve_fit_limits() -> dict[str, Any]:
    """Standard-curve limits: `qc.curve_fit`, and the per-target override of an assay's `thresholds.curve_fit`."""
    pair = {"type": "array", "items": _NUM, "minItems": 2, "maxItems": 2}
    return {"type": "object", "additionalProperties": False,
            "properties": {"r2_min": _NUM, "slope_range": pair, "efficiency_pct_range": pair,
                           "min_levels": {"type": "integer", "minimum": 1}}}


def _curve_fit_rules() -> dict[str, Any]:
    """`qc.curve_fit`: the limits, the level of the recorded intervals and what a curve is judged on."""
    body = _curve_fit_limits()
    body["properties"]["confidence_level"] = _LEVEL
    body["properties"]["judge_by"] = {"enum": ["point_estimate", "confidence_interval"]}
    return body


def _vendor_tolerances() -> dict[str, Any]:
    """The largest difference from each exported curve statistic that counts as agreement."""
    return {"type": "object", "additionalProperties": False,
            "properties": {k: _NONNEG_NUM for k in ("slope", "intercept", "r2", "efficiency_pct")}}


def _dispersion_limits() -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "properties": {"max_std_replicate_range_cq": _NONNEG_NUM}}


def _specificity_limits() -> dict[str, Any]:
    """The evidence each analyte target needs on a validation plate before `specificity` may pass."""
    count = {"type": "integer", "minimum": 1}       # 0 would let the check pass with nothing tested
    keys = ["host_negative_wells", "own_positive_wells"]
    return {
        "type": "object",
        "required": ["required_evidence"],
        "additionalProperties": False,
        "properties": {"required_evidence": {"type": "object", "required": keys, "additionalProperties": False,
                                             "properties": dict.fromkeys(keys, count)}},
    }


def _composition() -> dict[str, Any]:
    """One row of `composition.csv`: what the sample in a validation well is declared to hold, per probe set."""
    return _schema("composition", ["plate_id", "well", "target_id", "sample_id", "expected"], {
        "plate_id": _ID,
        "well": {"type": "string", "pattern": WELL_PATTERN},
        "target_id": _ID,
        "sample_id": {"type": "string", "minLength": 1},
        "expected": {"enum": ["present", "absent"]},
        "material": {"type": ["string", "null"], "enum": ["host_negative", "target_positive", "other", None]},
    })


def _rules() -> dict[str, Any]:
    consequence = {
        "type": "object",
        "required": ["on_fail", "withholds"],
        "additionalProperties": False,
        "properties": {
            "on_fail": {"enum": list(CONSEQUENCES)},
            "withholds": {"type": "array", "items": _WITHHOLD},
        },
    }
    clause = {
        "type": "object",
        "required": ["call"],
        "additionalProperties": False,
        "properties": {
            "n_amplified": {"type": "integer", "minimum": 1},
            "cq_max": _NUM,
            "cq_min_exclusive": _NUM,
            "call": {"enum": list(REPLICATE_CALLS)},
        },
        "dependentRequired": {"cq_max": ["n_amplified"], "cq_min_exclusive": ["n_amplified"]},
    }
    role = {
        "type": "object",
        "required": ["role"],
        "additionalProperties": False,
        "properties": {"role": _STR, "rdes_type": _STR, "pattern": _STR, "task_hint": _STR},
    }
    return _schema("rules",
        ["schema", "rules_version", "control_roles", "calling", "ipc", "qc", "gate", "checks", "expectations"],
        {
            "schema": {"const": sid("rules")},
            "rules_version": _STR,
            "pinned_before_data": {"type": ["boolean", "null"]},
            "control_roles": {"type": "array", "items": role, "minItems": 1},
            "calling": {
                "type": "object",
                "required": ["positive_cq_max", "replicate_policy", "rules"],
                "additionalProperties": False,
                "properties": {
                    "positive_cq_max": _NUM,
                    "low_level_cq_min_exclusive": _NUM,
                    "replicate_policy": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {"positive_if": {"enum": ["any", "majority", "all"]},
                                       "table": {"type": "array", "minItems": 1, "items": clause},
                                       "max_sample_replicate_range_cq": _NUM},
                        # one way of reducing the replicate wells: the simple policy, or the clause table
                        "oneOf": [{"required": ["positive_if"]}, {"required": ["table"]}],
                    },
                    "rules": _STRS,
                },
            },
            "ipc": {
                "type": "object",
                "required": ["scope"],
                "additionalProperties": False,
                "properties": {"scope": {"enum": ["per_well", "per_sample", "per_plate", "none"]},
                               "ipc_cq_max": _NUM, "provenance": _STR},
            },
            "qc": {
                "type": "object",
                "required": ["required_checks"],
                "additionalProperties": False,
                "properties": {
                    "required_checks": _STRS,
                    "curve_fit": _curve_fit_rules(),
                    "vendor_crosscheck": _vendor_tolerances(),
                    "standards_complete": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {"min_replicates_amplified": _INT,
                                       "routine_levels_required": {"enum": ["all"]}},
                    },
                    "replicate_dispersion": _dispersion_limits(),
                    "positive_control_trend": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {"k_sd": _POSITIVE_NUM},
                    },
                    "control_amplification_cq_max": _NUM,
                    "specificity": _specificity_limits(),
                },
            },
            "gate": {
                "type": "object",
                "additionalProperties": False,
                "properties": {"not_evaluable_as": {"enum": ["fail", "pass"]}, "rerun_list": {"const": True}},
            },
            "checks": {"type": "object", "additionalProperties": consequence},
            "expectations": {"type": "array", "items": {"$ref": "#/$defs/expectation"}},
        }, additional=False, defs={"expectation": {k: v for k, v in _expectation().items()
                                                  if k not in ("$schema", "$id", "title", "$defs")}})


def _block_template() -> dict[str, Any]:
    """Overrides of the built-in block template; mappings are merged key by key."""
    index = {"type": "integer", "minimum": 0}
    cell = {"type": "array", "items": index, "minItems": 2, "maxItems": 2}
    cells = {"type": "array", "items": cell}
    indexes = {"type": "array", "items": index}
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {"standard_columns": indexes, "standard_rows": indexes, "sample_cells": cells,
                       "fill_rows": indexes, "fill_from_column": index,
                       "controls": {"type": "object", "additionalProperties": cells},
                       "names": {"type": "object", "additionalProperties": _STR}},
    }


def _layout() -> dict[str, Any]:
    well = {
        "type": "object",
        "required": ["well", "role", "sample_id", "target_id"],
        "additionalProperties": False,
        "properties": {
            "well": {"type": "string", "pattern": WELL_PATTERN},
            "role": _STR, "sample_id": _STR, "target_id": _ID, "quantity": _NULLABLE_NUM,
            "level_index": _NULLABLE_INT, "replicate_group": _STR, "replicate_index": {"type": "integer", "minimum": 1},
            "slot": _INT,
        },
    }
    count = {"type": "integer", "minimum": 0}
    counts = {"type": "object", "additionalProperties": count}
    block = {
        "type": "object",
        "required": ["target_id"],
        "additionalProperties": False,
        "properties": {"target_id": _ID, "row": _INT, "col": _INT, "companions": {"type": "array", "items": _ID}},
    }
    params = {
        "type": "object",
        "additionalProperties": False,
        "properties": {"targets": {"type": "array", "items": block}, "block_width": count, "sample_slots": count,
                       "replicates": {"type": "integer", "minimum": 1},
                       "standards": {"type": "array", "items": _NUM}, "standard_replicates": count,
                       "controls": counts, "template": {"$ref": "#/$defs/block_template"}},
    }
    return _schema("layout", ["layout_id", "rows", "cols", "wells"], {
        "schema": {"const": sid("layout")},
        "layout_id": _ID,
        "rows": _ROWS,
        "cols": _COLS,
        "generator": {
            "type": "object",
            "required": ["kind"],
            "properties": {"kind": {"enum": ["target_blocks", "target_rows", "multiplex_wells", "custom"]},
                           "params": params},
        },
        "wells": {"type": "array", "items": well},
        "slots": {"type": "array", "items": {
            "type": "object", "required": ["slot", "wells"],
            "properties": {"slot": _INT, "wells": _STRS}}},
        "expected_controls": {"type": "object", "additionalProperties": counts},
    }, additional=False, defs={"block_template": _block_template()})


def _plan() -> dict[str, Any]:
    """The neutral plan `plan compile` reads: neutral-0.1, plus the additive keys of neutral-0.2."""
    assay = {
        "type": "object",
        "required": ["id", "reporter", "chemistry", "role"],
        "additionalProperties": False,
        "properties": {"id": _ID, "reporter": _STR, "chemistry": _STR,
                       "role": {"enum": ["analyte", "internal_control", "reference", "calibrator"]},
                       "block_col": _INT, "block_row": _INT, "shared_oligo_group": _NULLABLE_STR,
                       "multiplexed_with": _NULLABLE_STR, "scope": {"enum": ["per_well", "per_sample", "per_plate"]}},
    }
    positive = {"type": "integer", "minimum": 1}
    plate = {
        "type": "object",
        "required": ["plate_id", "class", "file"],
        "additionalProperties": False,
        "properties": {"plate_id": _ID, "class": _STR, "file": _STR, "replicates": positive,
                       "experiment_name": _STR,
                       "slots": {"type": "array", "items": {"type": "string", "minLength": 1}, "minItems": 1}},
    }
    instrument = dict(_instrument()["properties"])
    instrument = {"id": instrument.pop("instrument_id"), **instrument}
    pair = {"type": "array", "items": _NUM, "minItems": 2, "maxItems": 2}
    consequence = _rules()["properties"]["checks"]["additionalProperties"]
    role = _rules()["properties"]["control_roles"]["items"]
    role = {**role, "properties": {**role["properties"], "task_hint": _NULLABLE_STR}}
    row = {"type": "object", "additionalProperties": False,
           "properties": {"verdict_code": _STR, "on_fail": {"enum": list(CONSEQUENCES)}, "corrective_action": _STR}}
    qc = _rules()["properties"]["qc"]["properties"]
    return _schema("plan",
        ["plan_version", "instrument_profile", "assays", "layout", "control_expectations", "rules", "plates"],
        {
            "plan_version": {"enum": ["neutral-0.1", "neutral-0.2"]},
            "instrument_profile": {"type": "object", "additionalProperties": False, "properties": instrument,
                                   "required": ["id", "plate_rows", "plate_cols", "dyes", "n_cycles"]},
            "assays": {"type": "array", "items": assay, "minItems": 1},
            "standards": {"type": "object", "required": ["copies", "replicates"], "additionalProperties": False,
                          "properties": {"levels": _INT, "copies": {"type": "array", "items": _NUM},
                                         "replicates": positive, "dilution_factor": _NUM,
                                         "quantity_rel_tolerance": {"type": "number", "minimum": 0}}},
            "layout": {"type": "object", "required": ["kind", "controls_per_target"], "additionalProperties": False,
                       "properties": {"kind": {"enum": ["target_blocks", "target_rows", "multiplex_wells"]},
                                      "controls_per_target": {"type": "object", "additionalProperties": _INT},
                                      "sample_slots_per_plate": positive,
                                      "sample_replicates_per_target": positive,
                                      "block_template": {"$ref": "#/$defs/block_template"}}},
            "control_expectations": {"type": "object", "additionalProperties": {
                "type": "object", "additionalProperties": _STR,
                "propertyNames": assay["properties"]["role"]}},
            "rules": {
                "type": "object",
                "required": ["positive_cq_max", "plate_failure_consequence"],
                "additionalProperties": False,
                "properties": {
                    "positive_cq_max": _NUM, "ipc_cq_max": _NUM, "r2_min": _NUM, "slope_range": pair,
                    "efficiency_range_pct": pair,
                    "plate_failure_consequence": {"enum": ["withhold_calls_for_plate_target", "review", "none"]},
                    # added by neutral-0.2
                    "low_level_cq_min_exclusive": _NULLABLE_NUM,          # null: no low-level tier
                    "max_std_replicate_range_cq": _NONNEG_NUM,
                    "control_amplification_cq_max": _NUM,
                },
            },
            "plates": {"type": "array", "items": plate, "minItems": 1},
            "claim": {"type": "object"},
            "analysis": _analysis(),
            "replicate_policy": {"type": "object"},
            # acceptance policy; `profile` names a shipped profile whose keys the plan overrides
            "profile": _ID,
            "positive_window": _expectation()["properties"]["window"],
            "curve_min_levels": {"type": "integer", "minimum": 1},
            "curve_confidence_level": _LEVEL,
            "curve_judge_by": _curve_fit_rules()["properties"]["judge_by"],
            "vendor_crosscheck_tolerance": _vendor_tolerances(),
            "standards_complete": qc["standards_complete"],
            "specificity": qc["specificity"],
            "required_checks": _STRS,
            "checks": {"type": "object", "additionalProperties": consequence},
            "control_roles": {"type": "array", "items": role},
            "expectation_rows": {"type": "object", "additionalProperties": {
                "type": "object", "additionalProperties": row}},
            "design": {"type": "object", "additionalProperties": False,
                       "properties": {"seed": _NULLABLE_INT, "primary": {"type": "object"}}},
            "_label": _STR,
            "synthetic_model": {"type": "object"},      # read by the fixture generator only (5.3)
        }, additional=False, defs={"block_template": _block_template()})


def _assignment() -> dict[str, Any]:
    return _schema("assignment", ["sample", "plate", "role"], {
        "sample": _STR,
        "plate": _STR,
        "slot": _NULLABLE_INT,
        "wells": _STR,
        "role": {"enum": ["primary", "replicate"]},
        "replicate_of": _STR,
    })


def _ingest_audit() -> dict[str, Any]:
    return _schema("ingest_audit",
        ["plate_id", "source_file", "adapter", "sha256", "n_rows", "coerced_values", "independent_reread"], {
            "plate_id": _STR,
            "source_file": _STR,
            "adapter": _STR,
            "sha256": _STR,
            "n_rows": _INT,
            "coerced_values": _INT,
            "independent_reread": {"type": "boolean"},
            "status_sha256": _NULLABLE_STR,
            "experiment_name": _NULLABLE_STR,           # as the export's preamble states it
            "experiment_name_declared": _NULLABLE_STR,  # as the plates table states it
            "experiment_name_status": {"enum": ["match", "mismatch", "undeclared"]},
            "quantity_checked": {"type": "boolean"},
            "reporter_checked": {"type": "boolean"},
            "n_empty_wells": _INT,
            "empty_wells": _STR,                        # `;`-joined wells exported with no sample, target or task
        })


def _plate_map_validation() -> dict[str, Any]:
    return _schema("plate_map_validation", ["plate_id", "well", "target_id", "status"], {
        "plate_id": _STR,
        "well": _STR,
        "target_id": _STR,
        "status": {"enum": list(RECONCILE_STATUSES)},
        "expected_sample_id": _NULLABLE_STR,
        "observed_sample_id": _NULLABLE_STR,
        "expected_role": _NULLABLE_STR,
        "observed_task": _NULLABLE_STR,
        "detail": _NULLABLE_STR,
    })


def _specimen_reconciliation() -> dict[str, Any]:
    return _schema("specimen_reconciliation", ["sample_id", "status", "listed", "assigned", "n_plates", "n_wells"], {
        "sample_id": _STR,
        "status": {"enum": list(SPECIMEN_STATUSES)},
        "listed": {"type": "boolean"},
        "assigned": {"type": "boolean"},
        "n_plates": _INT,
        "n_wells": _INT,
    })


def _specimen_result() -> dict[str, Any]:
    """One specimen after collapse over its targets (design 2.10); PR-G adds the columns it needs."""
    return _schema("specimen_result", ["sample_id", "result", "target_calls", "reasons"], {
        "sample_id": _STR,
        "result": {"enum": list(SPECIMEN_RESULTS)},
        "target_calls": {"type": "object", "additionalProperties": {"enum": list(CALL_STATES)}},
        "reasons": _STRS,
    })


def _plan_compile_report() -> dict[str, Any]:
    return _schema("plan_compile_report", ["plan_sha256", "plan_version", "values", "files"], {
        "plan_sha256": _STR,
        "plan_version": _STR,
        "values": {"type": "array", "items": {
            "type": "object", "required": ["key", "value", "source"],
            "properties": {"source": {"enum": ["plan", "profile", "default", "derived"]}}}},
        "files": _STRS,
        "profile": {"type": "object", "required": ["name", "sha256"], "properties": {"name": _STR, "sha256": _STR}},
    })


def _curve_fit_table() -> dict[str, Any]:
    number = ("slope", "intercept", "r2", "efficiency_pct", "slope_se", "intercept_se", "confidence_level",
              "slope_ci_low", "slope_ci_high", "intercept_ci_low", "intercept_ci_high", "efficiency_ci_low",
              "efficiency_ci_high", "residual_sd", "max_abs_residual", "leave_one_out_r2_min")
    counts = ("n_points", "n_levels", "n_wells")
    return _schema("curve_fit", ["plate_id", "target_id", *counts, "slope", "intercept"], {
        "plate_id": _STR, "target_id": _STR, **{k: _INT for k in counts},
        **{k: _NUM if k in ("slope", "intercept") else _NULLABLE_NUM for k in number},
    })


_BUILDERS = {
    "curve_fit": _curve_fit_table,
    "experiment": _experiment,
    "plate": _plate,
    "instrument": _instrument,
    "assay": _assay,
    "well": _well,
    "observation": _observation,
    "expectation": _expectation,
    "sample": _sample,
    "verdict": _verdict,
    "ipc_flag": _ipc_flag,
    "gate_decision": _gate_decision,
    "rerun_list": _rerun_list,
    "override": _override,
    "call": _call,
    "manifest": _manifest,
    "rules": _rules,
    "layout": _layout,
    "plan": _plan,
    "assignment": _assignment,
    "ingest_audit": _ingest_audit,
    "plate_map_validation": _plate_map_validation,
    "composition": _composition,
    "specimen_reconciliation": _specimen_reconciliation,
    "specimen_result": _specimen_result,
    "plan_compile_report": _plan_compile_report,
}

SCHEMA_NAMES: tuple[str, ...] = tuple(_BUILDERS)


def build_schema(name: str) -> dict[str, Any]:
    """Return a fresh copy of the named schema."""
    return copy.deepcopy(_BUILDERS[name]())


def all_schemas() -> dict[str, dict[str, Any]]:
    return {name: build_schema(name) for name in SCHEMA_NAMES}
