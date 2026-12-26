"""Registry of the fixture variants (design 8.2 and `syn-rtq-rel`): descriptors, specs and derivations.

SYNTHETIC DATA ONLY. Variants are either `core` (the vendored generator), `derived` (a deterministic edit of
a parent variant's exports/ground truth) or `generated` (gen_variant.py from a JSON spec).
"""

from __future__ import annotations

import copy
import json
import shutil
import statistics
from pathlib import Path
from typing import Any

import numpy as np
import openpyxl
import pandas as pd
from gen_variant import block_origin, block_positions

HERE = Path(__file__).resolve().parent
LABEL = "SYNTHETIC - simulated data, never real"
# What every built variant analyses: the neutral plan must name its pipelines (the engine has no default).
ANALYSIS = {"pipelines": [{"name": "detection_calls", "params": {}}]}

RULES: dict[str, Any] = {
    "positive_cq_max": 40,
    "low_level_cq_min_exclusive": 38,
    "ipc_cq_max": 32,
    "positive_window_cq": 2.0,
    "r2_min": 0.99,
    "slope_range": [-3.58, -3.10],
    "efficiency_range_pct": [90, 110],
    "std_range_max": 1.0,
    "sample_range_flag": 1.5,
    "min_std_levels": 5,
    "min_host_negative_wells": 1,
    "min_own_positive_wells": 1,
}
MODEL = {"intercept": 37.6, "slope": -3.33, "ipc_mean": 25.0, "ipc_sd": 1.2}
STANDARDS = {"copies": [3.92e7, 3.92e6, 3.92e5, 3.92e4, 3.92e3, 3.92e2], "replicates": 2}

# The assay design of the multiplexed probe-detection family: control roles, the sample names that carry them, the check
# each one drives, and the internal-control-channel expectation. The generator and the oracle read it; they hold no
# role, target id or control sample name of their own. `behavior` is one of `standards` (a dilution
# series), `window` (must amplify, near the plate median) or `no_signal` (must stay silent below the control cap).
# `slot` names a block position of the generator's plate layout; `ipc` is the expectation on the internal-control channel.
_IPC_SILENT = "no_signal"
DETECTION_DESIGN: dict[str, Any] = {
    "kind": "detection",
    "sample": {"role": "sample", "task": "UNKNOWN"},
    "controls": [
        {"role": "standard", "slot": "std", "name": "{target}_STD_{level}", "pattern": "_STD_", "task": "STANDARD",
         "behavior": "standards", "vendor_stats": True, "ipc": {"check": "standards_complete", "code": "FAIL_ipc_amplified_in_control",
                                          "mode": _IPC_SILENT}},
        {"role": "ntc", "slot": "ctl_a", "name": "NTC_{target}", "pattern": "^NTC_", "task": "NTC",
         "behavior": "no_signal", "check": "ntc_clean", "code": "FAIL_ntc_contamination", "on_fail": "withhold",
         "failure_kind": "ntc_contamination", "vendor_stats": True,
         "ipc": {"check": "ntc_clean", "code": "FAIL_ntc_contamination", "mode": _IPC_SILENT}},
        {"role": "extraction_blank", "slot": "ctl_b", "name": "ExB_{target}", "pattern": "^ExB_", "task": "NTC",
         "behavior": "no_signal", "check": "extraction_blank_clean", "code": "FAIL_extraction_contamination",
         "on_fail": "withhold", "failure_kind": "extraction_contamination",
         "ipc": {"check": "extraction_blank_clean", "code": "FAIL_extraction_contamination", "mode": _IPC_SILENT}},
        {"role": "positive", "slot": "ctl_c", "name": "Pos_{target}", "pattern": "^Pos_", "task": "Positive control",
         "behavior": "window", "check": "positive_control", "on_fail": "withhold", "copies": 3.0e4,
         "ipc": {"check": "positive_control", "code": "FAIL_ipc_amplified_in_control", "mode": _IPC_SILENT}},
        {"role": "negative_matrix", "slot": "ctl_d", "name": "Neg_Ctl", "pattern": "^Neg_Ctl", "task": "NEGATIVE",
         "behavior": "no_signal", "check": "matrix_negative", "code": "FAIL_host_cross_reactivity",
         "on_fail": "withhold",
         "ipc": {"check": "ipc_matrix_control", "code": "FAIL_ipc_matrix_control", "mode": "amplify_le_max"}},
    ],
}

# Gene expression with a reference gene (RT-qPCR): no standards, no extraction blank, no matrix negative; a no-RT
# control of the lab's own role (`custom`: the engine declares `control:<role>` for it but cannot execute it yet)
# drives a withholding check. Neutral names throughout.
RELATIVE_DESIGN: dict[str, Any] = {
    "kind": "relative_expression",
    "sample": {"role": "sample", "task": "UNKNOWN"},
    "controls": [
        {"role": "ntc", "slot": "ctl_a", "name": "NTC_{target}", "pattern": "^NTC_", "task": "NTC",
         "behavior": "no_signal", "check": "ntc_clean", "code": "FAIL_ntc_contamination", "on_fail": "withhold",
         "failure_kind": "ntc_contamination"},
        {"role": "no_rt", "slot": "ctl_b", "name": "NoRT_{target}", "pattern": "^NoRT_", "task": "NTC",
         "behavior": "no_signal", "check": "no_rt_clean", "code": "FAIL_no_rt_expectation", "on_fail": "withhold",
         "failure_kind": "no_rt_contamination", "custom": True},
        {"role": "positive", "slot": "ctl_c", "name": "Pos_{target}", "pattern": "^Pos_", "task": "Positive control",
         "behavior": "window", "check": "positive_control", "on_fail": "withhold", "copies": 3.0e4},
    ],
    # ground truth for relative quantification (test data only): the reference gene and the sample-name pattern of the
    # calibrator group; `efficiency` is the per-cycle amplification factor the 2^-ddCq arithmetic assumes
    "relative": {"reference": "REF", "calibrator_pattern": "^CAL_", "efficiency": 2.0},
}

CORE_TARGETS = [
    {"id": "Pf", "reporter": "FAM", "role": "analyte", "shared_oligo_group": "G1"},
    {"id": "Pm", "reporter": "VIC", "role": "analyte", "shared_oligo_group": "G1"},
    {"id": "Po", "reporter": "NED", "role": "analyte", "shared_oligo_group": "G1"},
]
IPC = {"scope": "per_sample", "target_id": "IPC", "reporter": "Cy5"}
CORE_PLATES = [{"plate_id": p, "class": "routine", "file": f"SYNTHETIC_18S_qPCR_{p}.xlsx"}
               for p in ("R01", "R02", "R03", "R04", "R05", "R06")]
CORE_PLATES.append({"plate_id": "V01", "class": "validation", "file": "SYNTHETIC_18S_qPCR_V01.xlsx"})

# id -> (kind, parent, seed). Order matters: parents first.
VARIANTS: dict[str, dict[str, Any]] = {
    "syn-core": {"kind": "core", "seed": 20261225, "purpose": "the existing dataset, vendored with its generator"},
    "syn-core+composition": {"kind": "derived", "parent": "syn-core", "seed": 20261225,
                             "purpose": "specificity needs declared composition (adds composition.csv)"},
    "syn-s02": {"kind": "derived", "parent": "syn-core", "seed": 20261226,
                "purpose": "AUDIT S-02: V01 rebuilt without host-negative and without own-target positive wells"},
    "syn-s03": {"kind": "derived", "parent": "syn-core", "seed": 20261225,
                "purpose": "AUDIT S-03: vendor curve-statistics columns removed from every Results sheet"},
    "syn-s04": {"kind": "derived", "parent": "syn-core", "seed": 20261225,
                "purpose": "AUDIT S-04: one NTC well with CT = 22.71 and Amp Status = No Amp"},
    "syn-384": {"kind": "generated", "seed": 20261227, "purpose": "K8: 384-well plates, four 96-well quadrants"},
    "syn-dup": {"kind": "generated", "seed": 20261228, "purpose": "K4: replicate wells (n = 1, 2, 3)"},
    "syn-v1": {"kind": "generated", "seed": 20261229, "purpose": "K1: shape of the real data, no IPC"},
    "syn-generic": {"kind": "generated", "seed": 31337, "purpose": "AUDIT S-05: organism-free generic-detection example"},
    "syn-rtq-rel": {"kind": "generated", "seed": 20261230,
                    "purpose": "second kind: RT-qPCR gene expression against a reference gene, 384-well, singlicate, "
                               "no-RT control, no standards"},
}


def _samples(prefix: str, lo: int, hi: int) -> list[str]:
    return [f"{prefix}_{i:03d}" for i in range(lo, hi + 1)]


def generated_spec(vid: str) -> dict[str, Any]:
    """The default JSON spec of a generated variant (also the committed `plan.json`)."""
    base: dict[str, Any] = {"label": LABEL, "variant": vid, "seed": VARIANTS[vid]["seed"], "n_cycles": 45,
                            "model": MODEL, "rules": RULES, "standards": STANDARDS, "ipc": IPC, "geometry": "96_blocks",
                            "design": copy.deepcopy(DETECTION_DESIGN)}
    if vid == "syn-384":
        t = [{"id": f"T{i + 1}", "reporter": r, "role": "analyte"} for i, r in enumerate(("FAM", "VIC", "NED", "HEX"))]
        base.update(geometry="384_quadrants", targets=t, samples=_samples("SYN", 1, 48),
                    prevalence={"T1": 0.30, "T2": 0.12, "T3": 0.18, "T4": 0.22}, pinned=[],
                    plates=[
                        {"plate_id": "Q01", "class": "routine", "replicates": 1, "file": "Q01.xlsx",
                         "samples": _samples("SYN", 1, 24),
                         "failures": [{"id": "F03a", "kind": "std_outlier", "target": "T2", "level": 3, "rep": 1,
                                       "delta": 1.8, "where": "STD3 rep 2 (T2)",
                                       "expected": "dispersion review; curve still passes"}]},
                        {"plate_id": "Q02", "class": "routine", "replicates": 1, "file": "Q02.xlsx",
                         "samples": _samples("SYN", 25, 48),
                         "failures": [{"id": "F02a", "kind": "ntc_contamination", "target": "T3", "cq": 33.1,
                                       "where": "NTC_T3", "expected": "plate x T3 closed (NTC contamination)"}]},
                    ],
                    withheld_truth=[{"plate": "Q02", "target": "T3", "reason": "NTC contamination"}])
    elif vid == "syn-dup":
        t = [{"id": f"T{i + 1}", "reporter": r, "role": "analyte"} for i, r in enumerate(("FAM", "VIC", "NED"))]
        base.update(targets=t, samples=_samples("SYN", 1, 28),
                    prevalence={"T1": 0.30, "T2": 0.15, "T3": 0.20},
                    pinned=[{"sample": "SYN_013", "target": "T1", "copies": 5000.0},
                            {"sample": "SYN_019", "target": "T1", "copies": 2000.0}],
                    plates=[
                        {"plate_id": "D01", "class": "routine", "replicates": 1, "file": "D01.xlsx",
                         "samples": _samples("SYN", 1, 12), "failures": []},
                        {"plate_id": "D02", "class": "routine", "replicates": 2, "file": "D02.xlsx",
                         "samples": _samples("SYN", 13, 18),
                         "failures": [{"id": "F-DUP-1", "kind": "replicate_dropout", "target": "T1",
                                       "sample": "SYN_013", "rep": 1, "where": "SYN_013 replicate 2 (T1)",
                                       "expected": "replicate flag discordant; call positive (policy any)"}]},
                        {"plate_id": "D03", "class": "routine", "replicates": 2, "file": "D03.xlsx",
                         "samples": _samples("SYN", 19, 24),
                         "failures": [{"id": "F-DUP-2", "kind": "replicate_dispersion", "target": "T1",
                                       "sample": "SYN_019", "rep": 1, "delta": 2.2, "where": "SYN_019 replicate 2 (T1)",
                                       "expected": "replicate flag high_dispersion; call positive"}]},
                        {"plate_id": "D04", "class": "routine", "replicates": 3, "file": "D04.xlsx",
                         "samples": _samples("SYN", 25, 28),
                         "failures": [{"id": "F-DUP-3", "kind": "std_outlier", "target": "T2", "level": 4, "rep": 1,
                                       "delta": 1.7, "where": "STD4 rep 2 (T2)",
                                       "expected": "standards dispersion review; curve still passes"}]},
                    ], withheld_truth=[])
    elif vid == "syn-v1":
        base.update(targets=copy.deepcopy(CORE_TARGETS), samples=_samples("SYN", 1, 48),
                    prevalence={"Pf": 0.28, "Pm": 0.05, "Po": 0.07}, pinned=[],
                    ipc={"scope": "none", "target_id": "IPC", "reporter": "Cy5"},
                    plates=[
                        {"plate_id": f"W0{i + 1}", "class": "routine", "replicates": 1, "file": f"W0{i + 1}.xlsx",
                         "samples": _samples("SYN", 12 * i + 1, 12 * i + 12),
                         "failures": ([{"id": "F02a", "kind": "ntc_contamination", "target": "Pf", "cq": 35.0,
                                        "where": "NTC_Pf", "expected": "plate x Pf closed (NTC contamination)"}]
                                      if i == 1 else [])} for i in range(4)],
                    withheld_truth=[{"plate": "W02", "target": "Pf", "reason": "NTC contamination"}])
    elif vid == "syn-generic":
        t = [{"id": "A", "reporter": "FAM", "role": "analyte"}, {"id": "B", "reporter": "VIC", "role": "analyte"}]
        g2 = ["S_001"] + _samples("S", 13, 23)
        base.update(targets=t, samples=_samples("S", 1, 23), prevalence={"A": 0.35, "B": 0.15}, pinned=[],
                    plates=[{"plate_id": "G01", "class": "routine", "replicates": 1, "file": "G01.xlsx",
                             "samples": _samples("S", 1, 12), "failures": []},
                            {"plate_id": "G02", "class": "routine", "replicates": 1, "file": "G02.xlsx",
                             "samples": g2, "failures": []}],
                    withheld_truth=[], design_seed=31337)
    elif vid == "syn-rtq-rel":
        t = [{"id": "TGT", "reporter": "FAM", "role": "analyte"}, {"id": "REF", "reporter": "VIC", "role": "reference"}]
        cal, trt = _samples("CAL", 1, 24), _samples("TRT", 1, 24)
        base.update(geometry="384_quadrants", targets=t, design=copy.deepcopy(RELATIVE_DESIGN), standards=None,
                    ipc={"scope": "none", "target_id": "IPC", "reporter": "Cy5"}, samples=cal + trt, prevalence={},
                    pinned=[], withheld_truth=[],
                    expression={"reference_log10_copies": [3.8, 4.4], "log2_fold_range": [-3.0, 3.0],
                                "analyte_to_reference": 0.3},
                    plates=[{"plate_id": f"Q0{i + 1}", "class": "routine", "replicates": 1, "file": f"Q0{i + 1}.xlsx",
                             "samples": cal[8 * i: 8 * i + 8] + trt[8 * i: 8 * i + 8],
                             "failures": ([] if i == 0 else
                                          [{"id": "F02a", "kind": "ntc_contamination", "target": "TGT", "cq": 33.1,
                                            "where": "NTC_TGT", "expected": "plate x TGT closed (NTC contamination)"}]
                                          if i == 1 else
                                          [{"id": "F02c", "kind": "no_rt_contamination", "target": "REF", "cq": 30.2,
                                            "where": "NoRT_REF",
                                            "expected": "plate x REF closed (no-RT contamination)"}])}
                            for i in range(3)])
    else:
        raise KeyError(vid)
    return base


def core_plan() -> dict[str, Any]:
    return json.loads((HERE / "core" / "neutral_plan.json").read_text())


def rules_of(plan_rules: dict[str, Any]) -> dict[str, Any]:
    return {**RULES, **{k: v for k, v in plan_rules.items() if k in RULES or k == "control_amplification_cq_max"}}


def descriptor(vid: str, spec: dict[str, Any] | None = None) -> dict[str, Any]:
    """The variant descriptor consumed by the oracle (and by the package's golden tests)."""
    info = VARIANTS[vid]
    kind = info["kind"]
    d: dict[str, Any] = {"variant": vid, "label": LABEL, "kind": kind, "purpose": info["purpose"],
                         "seed": info["seed"], "parent": info.get("parent")}
    if kind == "generated":
        s = spec or generated_spec(vid)
        d.update(rules=s["rules"], seed=s["seed"], targets=[{"id": t["id"], "reporter": t["reporter"], "role": t["role"],
                                           "shared_oligo_group": t.get("shared_oligo_group")} for t in s["targets"]],
                 ipc=s["ipc"], design=s["design"], geometry=s["geometry"], n_cycles=s["n_cycles"],
                 plates=[{"plate_id": p["plate_id"], "class": p["class"], "file": p["file"],
                          "replicates": p["replicates"]} for p in s["plates"]])
        if "design_seed" in s:
            d["design_seed"] = s["design_seed"]
    else:
        plan = spec or core_plan()
        analytes = [a for a in plan["assays"] if a["role"] == "analyte"]
        d.update(rules=rules_of(plan["rules"]),
                 targets=[dict(t, reporter=a["reporter"], shared_oligo_group=a.get("shared_oligo_group"))
                          for t, a in zip(CORE_TARGETS, analytes, strict=True)],
                 ipc=IPC, design=copy.deepcopy(DETECTION_DESIGN), geometry="96_blocks", n_cycles=plan["instrument_profile"]["n_cycles"],
                 plates=[dict(p, replicates=1) for p in CORE_PLATES])
        if info["kind"] == "core":
            d["seed"] = plan["synthetic_model"]["seed"]
    d["has_composition"] = vid in ("syn-core+composition", "syn-s02")
    return d


# ---------------------------------------------------------------- the neutral plan `plan compile` reads (design 5.3)

_EXPECT = {"standards": "amplify", "window": "amplify", "no_signal": "undetermined"}


def _slot_order(desc: dict[str, Any], truth: pd.DataFrame, plate_id: str) -> list[str]:
    """Sample names of a plate in slot order: the first target's sample wells, column by column."""
    wells = truth[(truth.plate == plate_id) & (truth.task == desc["design"]["sample"]["task"])
                  & (truth.target == desc["targets"][0]["id"])]
    ordered = sorted(zip(wells.well, wells.sample_name, strict=True), key=lambda w: (int(w[0][1:]), w[0][0]))
    return list(dict.fromkeys(name for _, name in ordered))


def _instrument_profile(desc: dict[str, Any], base: dict[str, Any], assays: list[dict[str, Any]]) -> dict[str, Any]:
    wide = desc["geometry"] == "384_quadrants"
    return {"id": "generic_384" if wide else "generic_96", "plate_rows": 16 if wide else 8,
            "plate_cols": 24 if wide else 12, "dyes": [a["reporter"] for a in assays], "passive_reference": "ROX",
            "export_dialect": base["instrument_profile"]["export_dialect"], "n_cycles": desc["n_cycles"]}


def _relative_neutral_plan(desc: dict[str, Any], base: dict[str, Any], truth: pd.DataFrame) -> dict[str, Any]:
    """The neutral plan of the gene-expression variant: its controls and their expectations come from its design."""
    design = desc["design"]
    controls = design["controls"]
    targets = desc["targets"]
    wide = desc["geometry"] == "384_quadrants"
    assays = []
    for i, t in enumerate(targets):
        row, col = block_origin(i, wide)
        assay = {"id": t["id"], "reporter": t["reporter"], "chemistry": "hydrolysis_probe", "role": t["role"],
                 "block_col": col}
        if wide:
            assay["block_row"] = row
        assays.append(assay)
    slots = block_positions(0, 0, 0, wide)
    cells = {c["role"]: [list(cell) for cell in slots[c["slot"]]] for c in controls}
    plates = [dict(p, slots=_slot_order(desc, truth, p["plate_id"])) for p in desc["plates"]]
    per_role = {c["role"]: {t["role"]: _EXPECT[c["behavior"]] for t in targets} for c in controls}
    rules = desc["rules"]
    return {
        "_label": LABEL,
        "plan_version": base["plan_version"],
        "profile": "starter",
        "analysis": ANALYSIS,
        "instrument_profile": _instrument_profile(desc, base, assays),
        "assays": assays,
        "layout": {"kind": "target_blocks", "controls_per_target": {role: len(c) for role, c in cells.items()},
                   "sample_slots_per_plate": max(len(p["slots"]) for p in plates),
                   "sample_replicates_per_target": statistics.mode(p["replicates"] for p in plates),
                   "block_template": {"controls": cells, "names": {c["role"]: c["name"] for c in controls}}},
        "control_expectations": {**per_role, "sample": {t["role"]: "any" for t in targets}},
        "control_roles": [{"role": c["role"], "pattern": c["pattern"]} for c in controls],
        # the check of the lab's own role (`no_rt_clean`) is not named here: the engine's contract for it is
        # `control:no_rt`, which it refuses as not executable yet; the oracle and the design carry it
        "required_checks": [c["check"] for c in controls if not c.get("custom")],
        "rules": {k: rules[k] for k in ("positive_cq_max", "control_amplification_cq_max") if k in rules}
                 | {"plate_failure_consequence": "withhold_calls_for_plate_target"},
        "plates": plates,
        "design": {"seed": desc.get("design_seed"), "primary": {}},
    }


def neutral_plan(desc: dict[str, Any], base: dict[str, Any], standards: dict[str, Any] | None,
                 truth: pd.DataFrame) -> dict[str, Any]:
    """The neutral plan of a built variant, with the target ids of its workbooks."""
    if desc["design"].get("relative"):
        return _relative_neutral_plan(desc, base, truth)
    assert standards is not None
    wide = desc["geometry"] == "384_quadrants"
    targets = desc["targets"]
    ipc = desc["ipc"] if desc["ipc"]["scope"] != "none" else None
    assays = []
    for i, t in enumerate(targets):
        row, col = block_origin(i, wide)
        assay = {"id": t["id"], "reporter": t["reporter"], "chemistry": "hydrolysis_probe", "role": t["role"],
                 "block_col": col}
        if wide:
            assay["block_row"] = row
        if t.get("shared_oligo_group"):
            assay["shared_oligo_group"] = t["shared_oligo_group"]
        assays.append(assay)
    if ipc:
        assays.append({"id": ipc["target_id"], "reporter": ipc["reporter"], "chemistry": "hydrolysis_probe",
                       "role": "internal_control", "multiplexed_with": targets[0]["id"], "scope": ipc["scope"]})
    plates, seen = [], {}
    for p in desc["plates"]:
        slots = _slot_order(desc, truth, p["plate_id"])
        for name in slots:
            seen.setdefault(name, []).append(p["plate_id"])
        plates.append(dict(p, slots=slots))
    rules = desc["rules"]
    profile = _instrument_profile(desc, base, assays)
    layout = dict(base["layout"], sample_slots_per_plate=max(len(p["slots"]) for p in plates),
                  sample_replicates_per_target=statistics.mode(p["replicates"] for p in plates))
    if desc["kind"] != "generated":    # the core family keeps what its plan declares, under the workbooks' ids
        analytes = [a["id"] for a in base["assays"] if a["role"] == "analyte"]
        names = dict(zip(analytes, (t["id"] for t in targets), strict=True))
        assays = [{k: names.get(v, v) if k in ("id", "multiplexed_with") else v for k, v in a.items()}
                  for a in base["assays"]]
        profile, layout = base["instrument_profile"], base["layout"]
    return {
        "_label": LABEL,
        "plan_version": base["plan_version"],
        "profile": "starter",
        "analysis": ANALYSIS,
        # the verdict code the oracle writes for this study family
        "expectation_rows": {c["role"]: {"analyte": {"verdict_code": c["code"]}} for c in desc["design"]["controls"]
                             if c.get("ipc", {}).get("mode") == "amplify_le_max"},
        "instrument_profile": profile,
        "assays": assays,
        "standards": {"levels": len(standards["copies"]), "copies": standards["copies"],
                      "replicates": standards["replicates"], "dilution_factor": 10},
        "layout": layout,
        "control_expectations": base["control_expectations"],
        "rules": {**{k: rules.get(k, v) for k, v in base["rules"].items()},
                  **{k: v for k, v in rules.items() if k == "control_amplification_cq_max"}},
        "plates": plates,
        "design": {"seed": desc.get("design_seed"),
                   "primary": {name: on[0] for name, on in seen.items() if len(on) > 1}},
    }


# ---------------------------------------------------------------- derivations of the core variant

def _composition(truth: pd.DataFrame, plates: tuple[str, ...] = ("V01",), absent_only: bool = False) -> pd.DataFrame:
    rows = []
    sub = truth[(truth.plate.isin(plates)) & (truth.task == "UNKNOWN") & (truth.target != "IPC")]
    for r in sub.itertuples():
        present = (not absent_only) and r.true_copies > 0
        rows.append(dict(plate_id=r.plate, well=r.well, target_id=r.target, sample_id=r.sample_name,
                         expected="present" if present else "absent", material=""))
    comp = pd.DataFrame(rows)
    mat = []
    for r in comp.itertuples():
        if r.sample_id == "VAL_05" and not absent_only:
            mat.append("host_negative")      # the declared host-gDNA-only validation sample
        elif r.expected == "present":
            mat.append("target_positive")
        else:
            mat.append("other")
    comp["material"] = mat
    return comp.sort_values(["plate_id", "well", "target_id"], ignore_index=True)


def derive(vid: str, parent_dir: Path, out: Path) -> None:
    """Build derived variant `vid` into `out` from the already generated parent."""
    shutil.copytree(parent_dir / "ground_truth", out / "ground_truth", dirs_exist_ok=True)
    (out / "plates").mkdir(parents=True, exist_ok=True)
    for f in sorted((parent_dir / "plates").glob("*.xlsx")):
        shutil.copy2(f, out / "plates" / f.name)
    truth = pd.read_csv(out / "ground_truth" / "wells_truth.csv")
    if vid == "syn-core+composition":
        _composition(truth).to_csv(out / "composition.csv", index=False, lineterminator="\n")
    elif vid == "syn-s02":
        _derive_s02(out, truth, VARIANTS[vid]["seed"])
    elif vid == "syn-s03":
        _derive_s03(out)
    elif vid == "syn-s04":
        _derive_s04(out)
    else:
        raise KeyError(vid)


def _headers(ws) -> dict[str, int]:
    return {ws.cell(47, j).value: j for j in range(1, ws.max_column + 1) if ws.cell(47, j).value}


def _edit_results(path: Path, fn) -> None:
    wb = openpyxl.load_workbook(path)
    fn(wb["Results"])
    wb.save(path)


def _derive_s03(out: Path) -> None:
    for f in sorted((out / "plates").glob("*.xlsx")):
        def cut(ws):
            cols = sorted((h[n] for h in [_headers(ws)] for n in ("Y-Intercept", "R(superscript 2)", "Slope", "Efficiency")),
                          reverse=True)
            for c in cols:
                ws.delete_cols(c)
        _edit_results(f, cut)


def _derive_s04(out: Path) -> None:
    def plant(ws):
        h = _headers(ws)
        for r in range(48, ws.max_row + 1):
            if ws.cell(r, h["Well Position"]).value == "A7" and ws.cell(r, h["Sample Name"]).value == "NTC_Pm" \
                    and ws.cell(r, h["Target Name"]).value == "Pm":
                ws.cell(r, h["CT"], 22.71)
                ws.cell(r, h["Amp Status"], "No Amp")
                return
        raise RuntimeError("planted NTC well not found")
    _edit_results(out / "plates" / "SYNTHETIC_18S_qPCR_R01.xlsx", plant)


def _derive_s02(out: Path, truth: pd.DataFrame, seed: int) -> None:
    rng = np.random.default_rng(seed)
    names = sorted(truth[(truth.plate == "V01") & (truth.task == "UNKNOWN")].sample_name.unique())
    ipc_ct = {n: round(float(rng.normal(25.0, 1.2)), 9) for n in names}
    analytes = {"Pf", "Pm", "Po"}

    def rebuild(ws):
        h = _headers(ws)
        for r in range(48, ws.max_row + 1):
            if ws.cell(r, h["Task"]).value != "UNKNOWN":
                continue
            nm, tg = ws.cell(r, h["Sample Name"]).value, ws.cell(r, h["Target Name"]).value
            if tg in analytes:
                for col, val in (("CT", "Undetermined"), ("Ct Mean", None), ("Ct SD", None), ("Amp Status", "No Amp"),
                                 ("Baseline End", 44), ("Cq Conf", 0)):
                    ws.cell(r, h[col], val)
            elif tg == "IPC":
                for col, val in (("CT", ipc_ct[nm]), ("Ct Mean", ipc_ct[nm]), ("Ct SD", None), ("Amp Status", "Amp"),
                                 ("Baseline End", int(round(ipc_ct[nm])) + 3), ("Cq Conf", 0.99)):
                    ws.cell(r, h[col], val)
    _edit_results(out / "plates" / "SYNTHETIC_18S_qPCR_V01.xlsx", rebuild)

    v = (truth.plate == "V01") & (truth.task == "UNKNOWN")
    a = v & truth.target.isin(analytes)
    truth.loc[a, ["true_copies"]] = 0.0
    truth.loc[a, ["true_ct"]] = np.nan
    truth.loc[a, ["truth_state"]] = "NEG"
    truth.loc[a, ["failure_ids"]] = np.nan
    i = v & (truth.target == "IPC")
    truth.loc[i, "true_ct"] = truth.loc[i, "sample_name"].map(ipc_ct)
    truth.loc[i, "truth_state"] = "IPC_POS"
    truth.to_csv(out / "ground_truth" / "wells_truth.csv", index=False, lineterminator="\n")

    calls = pd.read_csv(out / "ground_truth" / "expected_calls_plan_v21.csv")
    m = calls.plate == "V01"
    calls.loc[m, "plan_v21_call"] = "NEG"
    calls.loc[m, "true_ct"] = np.nan
    calls.loc[m, "true_copies"] = 0.0
    calls.loc[m, "truth_state"] = "NEG"
    calls.loc[m, "failure_ids"] = np.nan
    calls.loc[m, "ipc_ct"] = calls.loc[m, "sample_name"].map(ipc_ct)
    calls.loc[m, "ipc_pass"] = True
    calls.to_csv(out / "ground_truth" / "expected_calls_plan_v21.csv", index=False, lineterminator="\n")

    fm = json.loads((out / "ground_truth" / "failure_manifest.json").read_text())
    fm["failures"] = [f for f in fm["failures"] if f["failure_id"] != "F08"]
    fm["seed"] = seed
    (out / "ground_truth" / "failure_manifest.json").write_text(json.dumps(fm, indent=2) + "\n")
    _composition(truth, absent_only=True).to_csv(out / "composition.csv", index=False, lineterminator="\n")
