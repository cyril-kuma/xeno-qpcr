"""Independent oracle for the synthetic fixtures (design 8.2, 8.6).

A deliberately simple pandas implementation of the Section 2/4 rules that shares NO code with `qpkg`
(it imports nothing from it). It reads the exported plate workbooks and the variant descriptor, and
produces the expected `calls`, `verdicts`, `gate_decisions`, `curve_fits` and `replicate_pairs`.
The package and this oracle must agree, and both must agree with the generator's ground truth.

SYNTHETIC DATA ONLY. Nothing here reads, or may read, real plates.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

HEADER_ROW = 46  # zero-based; the workbooks carry the header on row 47

# control-role vocabulary of design 2.6: (role, name pattern, instrument task hint)
ROLE_PATTERNS = [
    ("ntc", re.compile(r"^NTC_"), "NTC"),
    ("extraction_blank", re.compile(r"^ExB_"), "NTC"),      # the instrument calls it NTC (WET 5.1)
    ("standard", re.compile(r"_STD_"), "STANDARD"),
    ("positive", re.compile(r"^Pos_"), "Positive control"),
    ("negative_matrix", re.compile(r"^Neg_Ctl"), "NEGATIVE"),
]

CALL_COLUMNS = ["plate_id", "sample_id", "target_id", "call", "tier", "cq", "n_wells", "n_amplified",
                "replicate_flags", "ipc_pass", "reasons", "withheld_by"]
VERDICT_COLUMNS = ["plate_id", "target_id", "check_id", "status", "on_fail", "reason_code", "evidence_wells",
                   "detail"]
GATE_COLUMNS = ["plate_id", "target_id", "gate", "failing_checks", "review_checks", "rerun_required"]
CURVE_COLUMNS = ["plate_id", "target_id", "n_points", "slope", "intercept", "r2", "efficiency_pct"]
PAIR_COLUMNS = ["sample_id", "target_id", "plate_a", "plate_b", "call_a", "call_b", "status"]
# export column -> (own fit column, tolerance); each tolerance exceeds the export's rounding of that column
VENDOR_STATS = {"Slope": ("slope", 5e-3), "Y-Intercept": ("intercept", 5e-2), "R(superscript 2)": ("r2", 1e-3),
                "Efficiency": ("efficiency_pct", 0.1)}


def role_of(sample_name: str, task: str) -> str:
    for role, pattern, hint in ROLE_PATTERNS:
        if pattern.search(sample_name):
            if task != hint:
                raise ValueError(f"role integrity: {sample_name!r} looks like {role} but task is {task!r}")
            return role
    if task != "UNKNOWN":
        raise ValueError(f"role integrity: {sample_name!r} has no control pattern but task is {task!r}")
    return "sample"


def read_results(path: Path) -> pd.DataFrame:
    raw = pd.read_excel(path, sheet_name="Results", header=HEADER_ROW, engine="openpyxl")
    keep = raw[["Well Position", "Sample Name", "Target Name", "Task", "CT", "Amp Status", "Quantity"]].copy()
    keep.columns = ["well", "sample", "target", "task", "ct", "flag", "quantity"]
    keep = keep.join(raw[[c for c in VENDOR_STATS if c in raw.columns]])
    keep["cq_vendor"] = pd.to_numeric(keep["ct"], errors="coerce")
    # one well-state model, used by every rule below (design 2.5)
    flag = keep["flag"].astype(str).str.strip().str.lower()
    state = np.where((flag == "amp") & keep["cq_vendor"].notna(), "amplified",
             np.where(flag == "no amp", "no_signal",
              np.where(flag == "inconclusive", "inconclusive", "undetermined")))
    keep["state"] = state
    keep["cq"] = keep["cq_vendor"].where(keep["state"] == "amplified")
    keep["role"] = [role_of(s, t) for s, t in zip(keep["sample"], keep["task"], strict=True)]
    return keep.drop(columns=["ct", "flag"])


def _ols(x: np.ndarray, y: np.ndarray) -> tuple[float, float, float]:
    slope, intercept = np.polyfit(x, y, 1)
    r = np.corrcoef(x, y)[0, 1]
    return float(slope), float(intercept), float(r * r)


def _verdict(plate, target, check, status, on_fail, reason="", wells=(), detail=None) -> dict[str, Any]:
    return {"plate_id": plate, "target_id": target, "check_id": check, "status": status, "on_fail": on_fail,
            "reason_code": reason, "evidence_wells": ";".join(wells), "detail": detail or ""}


def _control_cap(rules):
    return rules.get("control_amplification_cq_max", rules["positive_cq_max"])


def _control_check(df, plate, target, role, check, code, rules, verdicts, on_fail="withhold"):
    wells = df[(df.role == role) & (df.target == target)]
    if wells.empty:
        verdicts.append(_verdict(plate, target, check, "not_evaluable", on_fail, "NOT_EVALUABLE_no_wells"))
        return
    bad = wells[(wells.state == "amplified") & (wells.cq <= _control_cap(rules))]
    verdicts.append(_verdict(plate, target, check, "fail" if len(bad) else "pass", on_fail,
                             code if len(bad) else "", sorted(bad.well, key=_well_key)))


def _well_key(w: str) -> tuple[int, int]:
    return (ord(w[0]), int(w[1:]))


def _positive_control(df, plate, target, rules, verdicts):
    wells = df[(df.role == "positive") & (df.target == target)]
    if wells.empty:
        verdicts.append(_verdict(plate, target, "positive_control", "not_evaluable", "withhold",
                                 "NOT_EVALUABLE_no_wells"))
        return
    amp = wells[wells.state == "amplified"]
    centre = float(amp.cq.median()) if len(amp) else math.nan
    silent = wells[wells.state != "amplified"]
    drifted = amp[(amp.cq - centre).abs() > rules["positive_window_cq"]]
    codes = [code for code, found in (("FAIL_positive_no_amplification", silent), ("FAIL_positive_drift", drifted))
             if len(found)]
    verdicts.append(_verdict(plate, target, "positive_control", "fail" if codes else "pass", "withhold",
                             "|".join(codes), sorted([*silent.well, *drifted.well], key=_well_key)))


def _curve(df, plate, target, rules, verdicts, curves):
    std = df[(df.role == "standard") & (df.target == target)].copy()
    std["log_q"] = np.log10(pd.to_numeric(std["quantity"], errors="coerce"))
    amp = std[std.state == "amplified"]
    levels_present = amp.log_q.nunique()
    enough = levels_present >= rules["min_std_levels"]
    complete = enough and levels_present == std.log_q.nunique()
    verdicts.append(_verdict(plate, target, "standards_complete", "pass" if complete else "fail", "withhold",
                             "" if complete else "FAIL_standards_incomplete", (),
                             f"levels_amplified={levels_present}"))
    if len(amp) < 3 or amp.log_q.nunique() < 2:
        verdicts.append(_verdict(plate, target, "curve_fit", "not_evaluable", "withhold", "NOT_EVALUABLE_curve"))
        verdicts.append(_verdict(plate, target, "vendor_crosscheck", "not_evaluable", "review", "NOT_EVALUABLE_curve"))
        return
    slope, icpt, r2 = _ols(amp.log_q.to_numpy(float), amp.cq.to_numpy(float))
    eff = (10 ** (-1 / slope) - 1) * 100
    curves.append({"plate_id": plate, "target_id": target, "n_points": len(amp), "slope": round(slope, 9),
                   "intercept": round(icpt, 9), "r2": round(r2, 9), "efficiency_pct": round(eff, 9)})
    _vendor_crosscheck(std, plate, target, curves[-1], verdicts)
    codes = []
    if r2 < rules["r2_min"]:
        codes.append("FAIL_curve_r2")
    if not (rules["slope_range"][0] <= slope <= rules["slope_range"][1]):
        codes.append("FAIL_curve_slope")
    if not (rules["efficiency_range_pct"][0] <= eff <= rules["efficiency_range_pct"][1]):
        codes.append("FAIL_curve_efficiency")
    status = ("fail" if codes else "pass") if enough else "not_evaluable"
    verdicts.append(_verdict(plate, target, "curve_fit", status, "withhold",
                             "|".join(codes) if enough else "NOT_EVALUABLE_curve", (),
                             f"slope={slope:.4f};r2={r2:.5f};eff={eff:.2f}"))
    # replicate dispersion of the standards (review): evidence = the replicate farthest from the fitted line
    resid = (amp.cq - (slope * amp.log_q + icpt)).abs()
    amp = amp.assign(resid=resid)
    bad_wells = []
    for _, grp in amp.groupby("log_q"):
        if len(grp) >= 2 and grp.cq.max() - grp.cq.min() > rules["std_range_max"]:
            bad_wells.append(grp.sort_values("resid").iloc[-1].well)
    verdicts.append(_verdict(plate, target, "replicate_dispersion", "fail" if bad_wells else "pass", "review",
                             "FAIL_replicate_dispersion" if bad_wells else "", sorted(bad_wells, key=_well_key)))


def _vendor_crosscheck(std, plate, target, fit, verdicts):
    vendor = {own: (std[column].dropna(), tol) for column, (own, tol) in VENDOR_STATS.items() if column in std}
    diffs = {own: float((values - fit[own]).abs().max()) for own, (values, _) in vendor.items() if len(values)}
    bad = [own for own, diff in diffs.items() if diff > vendor[own][1]]
    detail = ";".join(f"diff_{own}={diff:.6f}" for own, diff in diffs.items()) or "vendor=null"
    verdicts.append(_verdict(plate, target, "vendor_crosscheck", "fail" if bad else "pass", "review",
                             "INFO_vendor_mismatch" if bad else "", (), detail))


def _sample_groups(df: pd.DataFrame, target: str) -> pd.core.groupby.DataFrameGroupBy:
    return df[(df.role == "sample") & (df.target == target)].groupby("sample", sort=True)


def _sample_dispersion(df, plate, target, rules, verdicts):
    groups = [(s, g) for s, g in _sample_groups(df, target) if len(g) >= 2]
    if not groups:
        return  # n = 1: dispersion QC does not apply and no verdict row exists (K4)
    bad = []
    for _, g in groups:
        amp = g[g.state == "amplified"]
        if 0 < len(amp) < len(g) or (len(amp) >= 2 and amp.cq.max() - amp.cq.min() > rules["sample_range_flag"]):
            bad.extend(g.well)
    verdicts.append(_verdict(plate, target, "sample_dispersion", "fail" if bad else "pass", "review",
                             "FAIL_sample_dispersion" if bad else "", sorted(bad, key=_well_key)))


def _ipc_checks(df, plate, desc, rules, verdicts):
    ipc = desc["ipc"]
    if ipc["scope"] == "none":
        return
    wells = df[(df.role == "negative_matrix") & (df.target == ipc["target_id"])]
    if wells.empty:
        verdicts.append(_verdict(plate, ipc["target_id"], "ipc_matrix_control", "not_evaluable", "review",
                                 "NOT_EVALUABLE_no_wells"))
        return
    bad = wells[(wells.state != "amplified") | (wells.cq > rules["ipc_cq_max"])]
    verdicts.append(_verdict(plate, ipc["target_id"], "ipc_matrix_control", "fail" if len(bad) else "pass",
                             "review", "FAIL_ipc_matrix_control" if len(bad) else "",
                             sorted(bad.well, key=_well_key)))


def _ipc_channel_controls(df, plate, desc, rules, verdicts):
    ipc = desc["ipc"]
    if ipc["scope"] == "none":
        return
    for role, check, code in (("ntc", "ntc_clean", "FAIL_ntc_contamination"),
                              ("extraction_blank", "extraction_blank_clean", "FAIL_extraction_contamination"),
                              ("standard", "standards_complete", "FAIL_ipc_amplified_in_control"),
                              ("positive", "positive_control", "FAIL_ipc_amplified_in_control")):
        _control_check(df, plate, ipc["target_id"], role, check, code, rules, verdicts, on_fail="review")


def _specificity(df, plate, desc, rules, comp, verdicts):
    targets = [t["id"] for t in desc["targets"]]
    if comp is None:
        verdicts.append(_verdict(plate, "*", "specificity", "not_evaluable", "review", "insufficient_evidence", (),
                                 "missing=composition"))
        return
    c = comp[comp.plate_id == plate]
    host_wells = c[c.material == "host_negative"].well.nunique()
    own_pos = {t: c[(c.target_id == t) & (c.expected == "present")].well.nunique() for t in targets}
    short = [f"{t}:own_positive={own_pos[t]}<{rules['min_own_positive_wells']}" for t in targets
             if own_pos[t] < rules["min_own_positive_wells"]]
    if host_wells < rules["min_host_negative_wells"]:
        short.append(f"host_negative={host_wells}<{rules['min_host_negative_wells']}")
    if short:
        verdicts.append(_verdict(plate, "*", "specificity", "not_evaluable", "review", "insufficient_evidence", (),
                                 ";".join(short)))
        return
    relations: dict[tuple[str, str], list[str]] = {}
    present_by_sample: dict[str, set[str]] = {}
    for row in c[c.expected == "present"].itertuples():
        present_by_sample.setdefault(row.sample_id, set()).add(row.target_id)
    for _, row in c[c.expected == "absent"].iterrows():
        obs = df[(df.well == row.well) & (df.target == row.target_id) & (df.role == "sample")]
        if obs.empty or not ((obs.state == "amplified") & (obs.cq <= _control_cap(rules))).any():
            continue
        sources = sorted(present_by_sample.get(row.sample_id, {"host"}))
        for src in sources:
            relations.setdefault((src, row.target_id), []).append(row.well)
    rel_txt = ";".join(f"{a}>{b}@{'|'.join(sorted(set(w), key=_well_key))}" for (a, b), w in sorted(relations.items()))
    wells = sorted({w for ws in relations.values() for w in ws}, key=_well_key)
    groups = sorted({t["shared_oligo_group"] for t in desc["targets"] if t.get("shared_oligo_group")})
    detail = f"relations={rel_txt};declared_relation={'|'.join(groups)}"
    verdicts.append(_verdict(plate, "*", "specificity", "fail" if relations else "pass", "review",
                             "cross_reactive" if relations else "", wells, detail))


def _calls_for_plate(df, plate, desc, rules, closed, closed_by):
    rows = []
    analytes = [t["id"] for t in desc["targets"]]
    ipc_target = desc["ipc"]["target_id"]
    for target in analytes:
        for sample, g in _sample_groups(df, target):
            amp = g[g.state == "amplified"]
            n_wells, n_amp = len(g), len(amp)
            flags = []
            if n_wells >= 2 and 0 < n_amp < n_wells:
                flags.append("discordant")
            if n_amp >= 2 and amp.cq.max() - amp.cq.min() > rules["sample_range_flag"]:
                flags.append("high_dispersion")
            cq = float(amp.cq.min()) if n_amp else None
            ipc_pass = None
            if desc["ipc"]["scope"] == "per_sample":
                iw = df[(df.target == ipc_target) & (df["sample"] == sample)]
                ipc_pass = bool(len(iw) and (iw.state == "amplified").all() and (iw.cq <= rules["ipc_cq_max"]).all())
            tier, reasons = None, []
            if (plate, target) in closed:
                call, reasons = "withheld", ["gate_closed"]
            elif cq is not None and cq <= rules["positive_cq_max"]:
                call = "positive"
                tier = "low_level" if cq > rules["low_level_cq_min_exclusive"] else "standard"
                reasons = ["cq_le_positive_max"] + (["positive_ipc_fail_stands"] if ipc_pass is False else [])
            elif ipc_pass is False:
                call, reasons = "invalid", ["ipc_fail_negative_invalid"]
            else:
                call = "negative"
                reasons = ["cq_above_cutoff"] if cq is not None else ["no_amplification"]
            rows.append({"plate_id": plate, "sample_id": sample, "target_id": target, "call": call, "tier": tier,
                         "cq": None if cq is None else round(cq, 6), "n_wells": n_wells, "n_amplified": n_amp,
                         "replicate_flags": ";".join(flags),
                         "ipc_pass": "" if ipc_pass is None else str(ipc_pass).lower(),
                         "reasons": ";".join(reasons),
                         "withheld_by": ";".join(closed_by.get((plate, target), []))})
    return rows


def _pairs(calls: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (sample, target), g in calls.groupby(["sample_id", "target_id"]):
        g = g.sort_values("plate_id")
        if len(g) < 2:
            continue
        a, b = g.iloc[0], g.iloc[1]
        if a.call in ("invalid", "withheld") or b.call in ("invalid", "withheld"):
            status = "not_assessable"
        else:
            status = "concordant" if (a.call == "positive") == (b.call == "positive") else "discordant"
        rows.append({"sample_id": sample, "target_id": target, "plate_a": a.plate_id, "plate_b": b.plate_id,
                     "call_a": a.call, "call_b": b.call, "status": status})
    return pd.DataFrame(rows, columns=PAIR_COLUMNS)


def run_oracle(descriptor: dict[str, Any], plates_dir: Path, composition: Path | None = None) -> dict[str, pd.DataFrame]:
    """Compute the expected outputs of one variant from its exported plates and descriptor."""
    rules = descriptor["rules"]
    comp = pd.read_csv(composition) if composition is not None and Path(composition).exists() else None
    verdicts: list[dict] = []
    curves: list[dict] = []
    frames: dict[str, pd.DataFrame] = {}
    analytes = [t["id"] for t in descriptor["targets"]]
    verdicts.append(_verdict("*", "*", "ingest_integrity", "pass", "withhold"))
    for plate in descriptor["plates"]:
        pid = plate["plate_id"]
        df = read_results(Path(plates_dir) / plate["file"])
        frames[pid] = df
        verdicts.append(_verdict(pid, "*", "plate_map_gate", "pass", "withhold"))
        for target in analytes:
            _control_check(df, pid, target, "ntc", "ntc_clean", "FAIL_ntc_contamination", rules, verdicts)
            _control_check(df, pid, target, "extraction_blank", "extraction_blank_clean",
                           "FAIL_extraction_contamination", rules, verdicts)
            _control_check(df, pid, target, "negative_matrix", "matrix_negative", "FAIL_host_cross_reactivity",
                           rules, verdicts)
            _positive_control(df, pid, target, rules, verdicts)
            _curve(df, pid, target, rules, verdicts, curves)
            _sample_dispersion(df, pid, target, rules, verdicts)
        _ipc_checks(df, pid, descriptor, rules, verdicts)
        _ipc_channel_controls(df, pid, descriptor, rules, verdicts)
        if plate["class"] == "validation":
            _specificity(df, pid, descriptor, rules, comp, verdicts)
    vdf = pd.DataFrame(verdicts, columns=VERDICT_COLUMNS)
    gates, closed, closed_by = [], set(), {}
    for plate in descriptor["plates"]:
        for target in analytes:
            v = vdf[(vdf.plate_id == plate["plate_id"]) & (vdf.target_id == target)]
            failing = v[(v.on_fail == "withhold") & v.status.isin(["fail", "not_evaluable"])]
            review = v[(v.on_fail == "review") & (v.status == "fail")]
            if len(failing):
                closed.add((plate["plate_id"], target))
                closed_by[(plate["plate_id"], target)] = sorted(failing.check_id)
            gates.append({"plate_id": plate["plate_id"], "target_id": target,
                          "gate": "closed" if len(failing) else "open",
                          "failing_checks": ";".join(sorted(failing.check_id)),
                          "review_checks": ";".join(sorted(review.check_id)),
                          "rerun_required": str(bool(len(failing))).lower()})
    call_rows = []
    for plate in descriptor["plates"]:
        call_rows += _calls_for_plate(frames[plate["plate_id"]], plate["plate_id"], descriptor, rules, closed, closed_by)
    calls = pd.DataFrame(call_rows, columns=CALL_COLUMNS).sort_values(["plate_id", "sample_id", "target_id"],
                                                                      ignore_index=True)
    return {
        "calls": calls,
        "verdicts": vdf.sort_values(["plate_id", "target_id", "check_id"], ignore_index=True),
        "gate_decisions": pd.DataFrame(gates, columns=GATE_COLUMNS),
        "curve_fits": pd.DataFrame(curves, columns=CURVE_COLUMNS),
        "replicate_pairs": _pairs(calls),
    }


def write_expected(results: dict[str, pd.DataFrame], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, frame in results.items():
        frame.to_csv(out_dir / f"{name}.csv", index=False, lineterminator="\n")
