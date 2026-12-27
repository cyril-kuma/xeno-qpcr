"""The feature registry: which rule features the engine can already execute (Phase 2 contract, PR-A).

A rule feature is a configuration vocabulary item that the schemas accept before the engine reads it. Every feature
below is `executable=False` until the PR named in `owner` implements it and flips the flag on its own line; until
then configuration validation rejects any configuration that uses it, naming the feature (exit 5). A rule can
therefore never be accepted and silently ignored. The contract test walks the rules, assay and experiment schemas
and fails for any accepted key or enum value that is neither in the frozen baseline of Phase 1 nor covered by a
feature here.

One feature per line of `FEATURES`, so that the PRs that flip them do not edit the same lines.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .registry import CONTROL_CHECK_PREFIX

Rules = Mapping[str, Any]
Targets = Sequence[Mapping[str, Any]]
Detector = Callable[[Rules, Targets], list[str]]


@dataclass(frozen=True)
class Feature:
    feature_id: str
    summary: str
    owner: str                 # the PR (or phase) that makes it executable
    executable: bool           # False: configuration that uses it is rejected
    keys: tuple[str, ...]      # the schema key / enum-value paths it covers (see `schema_paths`)
    detect: Detector           # where a configuration uses it: readable locations, empty when unused
    permanent_until: str = ""  # set when the feature is refused for a stated period, not merely until its PR lands

    def message(self, where: str) -> str:
        if self.permanent_until:
            return (f"{where}: {self.summary} is not supported until {self.permanent_until} "
                    f"(feature {self.feature_id}); remove it")
        return (f"{where}: feature {self.feature_id} ({self.summary}) is declared but not executable yet; "
                f"it becomes available with {self.owner}. Remove it from the configuration until then")


_TABLE = "rules:calling.replicate_policy.table"
_TABLE_KEYS = (_TABLE, *(f"{_TABLE}[].{k}" for k in ("n_amplified", "cq_max", "cq_min_exclusive", "call")),
               *(f"{_TABLE}[].call={c}" for c in ("positive", "negative", "indeterminate")))


def _checks(rules: Rules) -> Iterator[tuple[str, Mapping[str, Any]]]:
    for check, entry in (rules.get("checks") or {}).items():
        yield f"rules.checks.{check}", entry


def _rows(rules: Rules) -> Iterator[tuple[str, Mapping[str, Any]]]:
    for i, row in enumerate(rules.get("expectations") or []):
        yield f"rules.expectations[{i}] ({row.get('role')} x {row.get('target_id') or row.get('target_role')})", row


def _check_ids(rules: Rules) -> list[str]:
    return [*((rules.get("qc") or {}).get("required_checks") or []), *(rules.get("checks") or {})]


def _replicate_table(rules: Rules, _: Targets) -> list[str]:
    policy = (rules.get("calling") or {}).get("replicate_policy") or {}
    return ["rules.calling.replicate_policy.table"] if "table" in policy else []


def _group_by(rules: Rules, _: Targets) -> list[str]:
    return [f"{where}.withholds" for where, entry in (*_checks(rules), *_rows(rules))
            if any(isinstance(w, Mapping) and "group_by" in w for w in entry.get("withholds") or [])]


def _shift(rules: Rules, _: Targets) -> list[str]:
    return [where for where, row in _rows(rules) if row.get("outcome") == "shift_le"]


def _run_mean_sd(rules: Rules, _: Targets) -> list[str]:
    return [f"{where}.window" for where, row in _rows(rules)
            if (row.get("window") or {}).get("center") == "run_mean_sd"]


def _trend(rules: Rules, _: Targets) -> list[str]:
    where = []
    if "positive_control_trend" in ((rules.get("qc") or {}).get("required_checks") or []):
        where.append("rules.qc.required_checks")
    if "positive_control_trend" in (rules.get("checks") or {}):
        where.append("rules.checks.positive_control_trend")
    if "positive_control_trend" in (rules.get("qc") or {}):
        where.append("rules.qc.positive_control_trend")
    return where


def _control_checks(rules: Rules, _: Targets) -> list[str]:
    return [f"rules: check {c}" for c in dict.fromkeys(_check_ids(rules)) if c.startswith(CONTROL_CHECK_PREFIX)]


def _specificity(rules: Rules, _: Targets) -> list[str]:
    return ["rules.qc.specificity"] if "specificity" in (rules.get("qc") or {}) else []


def _qc_keys(section: str, keys: tuple[str, ...]) -> Detector:
    def detect(rules: Rules, _: Targets) -> list[str]:
        return [f"rules.qc.{section}.{k}" for k in keys if k in (rules.get("qc") or {}).get(section, {})]
    return detect


def _per_target(key: str) -> Detector:
    def detect(_: Rules, targets: Targets) -> list[str]:
        return [f"target {t['target_id']} thresholds.{key}" for t in targets if key in (t.get("thresholds") or {})]
    return detect


def _standards(key: str) -> Detector:
    def detect(_: Rules, targets: Targets) -> list[str]:
        return [f"target {t['target_id']} standards.{key}" for t in targets
                if (t.get("standards") or {}).get(key) is not None]
    return detect


FEATURES: dict[str, Feature] = {f.feature_id: f for f in (
    Feature("replicate_policy_table", "ordered replicate-policy clause table", "PR-E (calling)", False,
            _TABLE_KEYS,
            _replicate_table),
    Feature("withholds_group_by", "withholds: {group_by: <sample attribute>}", "PR-C1 and PR-D (controls, gate)",
            True, ("rules:checks.*.withholds[].group_by", "rules:expectations[].withholds[].group_by"), _group_by),
    Feature("outcome_shift_le", "expectation outcome shift_le {reference_role, max_shift_cq}", "PR-C1 (controls)",
            True,
            ("rules:expectations[].outcome=shift_le", "rules:expectations[].shift",
             "rules:expectations[].shift.reference_role", "rules:expectations[].shift.max_shift_cq"), _shift),
    Feature("window_run_mean_sd", "window centre run_mean_sd {k_sd}", "PR-C2 (curve, dispersion, trend)", True,
            ("rules:expectations[].window.center=run_mean_sd", "rules:expectations[].window.k_sd"), _run_mean_sd),
    Feature("check_positive_control_trend", "check positive_control_trend", "PR-C2 (curve, dispersion, trend)", True,
            ("rules:qc.positive_control_trend", "rules:qc.positive_control_trend.k_sd"), _trend),
    Feature("check_specificity", "specificity evidence minimums", "PR-C3 (specificity)", True, tuple(
        f"rules:qc.specificity{p}" for p in ("", ".required_evidence", ".required_evidence.host_negative_wells",
                                             ".required_evidence.own_positive_wells")), _specificity),
    Feature("check_control_role", "check control:<role> for a custom control role", "PR-C1 (controls)", True,
            (), _control_checks),
    Feature("per_target_curve_fit", "per-target curve_fit limits", "PR-C2 (curve, dispersion, trend)", True,
            tuple(f"assay:targets[].thresholds.curve_fit{p}" for p in (
                 "", ".r2_min", ".slope_range", ".efficiency_pct_range", ".min_levels")),
            _per_target("curve_fit")),
    Feature("per_target_replicate_dispersion", "per-target replicate_dispersion limit",
            "PR-C2 (curve, dispersion, trend)", True, ("assay:targets[].thresholds.replicate_dispersion",
             "assay:targets[].thresholds.replicate_dispersion.max_std_replicate_range_cq"),
            _per_target("replicate_dispersion")),
    Feature("curve_fit_interval", "curve_fit confidence_level and judge_by", "PR-C2 (curve, dispersion, trend)", True,
            ("rules:qc.curve_fit.confidence_level", "rules:qc.curve_fit.judge_by",
             "rules:qc.curve_fit.judge_by=point_estimate", "rules:qc.curve_fit.judge_by=confidence_interval"),
            _qc_keys("curve_fit", ("confidence_level", "judge_by"))),
    Feature("vendor_crosscheck_tolerance", "vendor cross-check tolerances", "PR-C2 (curve, dispersion, trend)", True,
            ("rules:qc.vendor_crosscheck", *(f"rules:qc.vendor_crosscheck.{k}"
                                             for k in ("slope", "intercept", "r2", "efficiency_pct"))),
            _qc_keys("vendor_crosscheck", ("slope", "intercept", "r2", "efficiency_pct"))),
    Feature("standards_quantity_unit", "standards quantity_unit", "PR-F (absolute quantification)", False,
            ("assay:targets[].standards.quantity_unit",), _standards("quantity_unit")),
    Feature("standards_unit_conversion", "standards unit_conversion", "PR-F (absolute quantification)", False,
            ("assay:targets[].standards.unit_conversion", "assay:targets[].standards.unit_conversion.to_unit",
             "assay:targets[].standards.unit_conversion.factor"),
            _standards("unit_conversion")),
    Feature("standards_background", "a background of the standard series (per-matrix efficiency)", "Phase 4", False,
            ("assay:targets[].standards.background",), _standards("background"), permanent_until="Phase 4"),
)}


def non_executable(rules: Rules, targets: Targets) -> list[tuple[Feature, str]]:
    """(feature, location) for every use, in `rules` and the assay `targets`, of a feature that cannot run yet."""
    return [(feature, where) for feature in FEATURES.values() if not feature.executable
            for where in feature.detect(rules, targets)]


def covered_paths() -> set[str]:
    """Every schema path the registry classifies (the contract test checks the schemas against it)."""
    return {path for feature in FEATURES.values() for path in feature.keys}
