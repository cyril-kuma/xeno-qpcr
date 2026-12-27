"""No rule is accepted by the configuration but ignored by the engine (Phase 2 contract, PR-A).

Every key and enum value the rules, assay and experiment schemas accept is either part of the frozen Phase 1
baseline, a registered feature (`model.features`), or a named pipeline parameter. A feature is `executable`, or
configuration that uses it is rejected (probed in `tests/unit/test_phase2_contracts.py`).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from cqgate.model import features, registry
from cqgate.model.schema_defs import build_schema
from cqgate.model.states import BUILTIN_CHECK_SCOPES, CHECK_SCOPES

SCHEMAS = ("rules", "assay", "experiment")
BASELINE = Path(__file__).with_name("rule_key_baseline.txt")
# `analysis.pipelines[]` is checked against the pipeline registry: the name must be registered and `params` must
# satisfy the schema the pipeline declares (none: no parameter is accepted).
PIPELINE_PATHS = {f"experiment:analysis{p}" for p in ("", ".pipelines", ".pipelines[].name",
                                                      ".pipelines[].params")}
# Read by `ingest` already, so neither part of the frozen baseline nor a feature awaiting its engine PR.
INGEST_PATHS = {"assay:targets[].standards.quantity_rel_tolerance"}


def schema_paths(name: str) -> set[str]:
    schema = build_schema(name)
    defs = schema["$defs"]

    def walk(node: Any, path: str) -> Iterator[str]:
        if not isinstance(node, dict):
            return
        if "$ref" in node:
            node = defs[node["$ref"].rsplit("/", 1)[-1]]
        for value in node.get("enum", []):
            yield f"{path}={value}"
        for keyword in ("oneOf", "anyOf"):
            for sub in node.get(keyword, []):
                yield from walk(sub, path)
        for key, sub in node.get("properties", {}).items():
            here = f"{path}.{key}" if path else key
            yield here
            yield from walk(sub, here)
        if isinstance(node.get("additionalProperties"), dict):
            yield from walk(node["additionalProperties"], f"{path}.*")
        if isinstance(node.get("items"), dict):
            yield from walk(node["items"], f"{path}[]")

    return {f"{name}:{p}" for p in walk(schema, "")}


def baseline() -> set[str]:
    return {line for line in BASELINE.read_text().splitlines() if line and not line.startswith("#")}


@pytest.fixture(scope="module")
def accepted() -> set[str]:
    return set().union(*(schema_paths(n) for n in SCHEMAS))


def test_every_accepted_key_is_baseline_a_registered_feature_or_a_pipeline_parameter(accepted):
    classified = baseline() | features.covered_paths() | PIPELINE_PATHS | INGEST_PATHS
    assert sorted(accepted - classified) == [], "register the new rule feature in model/features.py (executable=False)"


def test_the_registry_and_the_baseline_name_only_what_the_schemas_accept(accepted):
    assert sorted(baseline() - accepted) == []              # a key removed from a schema leaves the baseline
    assert sorted(features.covered_paths() - accepted) == []
    assert sorted((PIPELINE_PATHS | INGEST_PATHS) - accepted) == []


def test_a_key_is_classified_once(accepted):
    owners = [p for f in features.FEATURES.values() for p in f.keys]
    assert sorted({p for p in owners if owners.count(p) > 1}) == []
    assert not baseline() & features.covered_paths()
    assert not INGEST_PATHS & (baseline() | features.covered_paths())


def test_a_rule_feature_is_executable_only_once_its_engine_pr_has_landed():
    assert {f for f, feature in features.FEATURES.items() if feature.executable} == {
        "outcome_shift_le", "check_control_role", "check_specificity",                # PR-C1, PR-C3
        "withholds_group_by",                                                      # PR-D
        "window_run_mean_sd", "check_positive_control_trend", "per_target_curve_fit",   # PR-C2
        "per_target_replicate_dispersion", "curve_fit_interval", "vendor_crosscheck_tolerance"}
    assert all(feature.owner for feature in features.FEATURES.values())
    assert features.FEATURES["standards_background"].permanent_until == "Phase 4"


def test_check_ids_are_the_registrys_content():
    assert "positive_control_trend" in registry.check_ids() and registry.check_spec("positive_control_trend").scope == "run"
    assert set(BUILTIN_CHECK_SCOPES.values()) <= set(CHECK_SCOPES)
    assert registry.is_known_check("control:no_rt") and not registry.is_known_check("control:")
    assert registry.control_check_role("control:no_rt") == "no_rt"
    assert registry.control_check_role("ntc_clean") is None
    assert registry.check_spec("control:no_rt").check_id == registry.CONTROL_CHECK_TEMPLATE
    assert "control:*" not in registry.check_ids()
