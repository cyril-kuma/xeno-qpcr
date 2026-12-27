"""Independent oracle for the synthetic fixtures (design 8.2, 8.6).

A deliberately simple pandas implementation of the Section 2/4 rules that shares NO code with `cqgate`
(it imports nothing from it). It reads the exported plate workbooks and the variant descriptor, and
produces the expected `calls`, `verdicts`, `gate_decisions`, `curve_fits` and `replicate_pairs`, plus
`relative_expression` for a design with a reference gene.
The package and this oracle must agree, and both must agree with the generator's ground truth.

SYNTHETIC DATA ONLY. Nothing here reads, or may read, real plates.
"""

from __future__ import annotations

import math
import re
from fractions import Fraction
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

HEADER_ROW = 46  # zero-based; the workbooks carry the header on row 47

# The assay design (`descriptor["design"]`) is the only source of control roles, the sample names that carry them, the
# check and reason code each drives, and the expectation on the internal-control channel. Nothing below names a target
# id, a control role or a control sample name: `test_generic_structure.py` checks that renaming them in a design only
# renames them in the outputs.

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


def role_of(sample_name: str, task: str, design: dict[str, Any]) -> str:
    for control in design["controls"]:
        if re.search(control["pattern"], sample_name):
            if task != control["task"]:
                raise ValueError(f"role integrity: {sample_name!r} looks like {control['role']} but task is {task!r}")
            return control["role"]
    if task != design["sample"]["task"]:
        raise ValueError(f"role integrity: {sample_name!r} has no control pattern but task is {task!r}")
    return design["sample"]["role"]


def read_results(path: Path, design: dict[str, Any]) -> pd.DataFrame:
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
    # a well the vendor marks omitted is not evidence: no rule below reads it
    omitted = raw["Omit"].astype(str).str.strip().str.lower().isin(["true", "1", "1.0"]) if "Omit" in raw else False
    keep["state"] = np.where(omitted, "excluded", state)
    keep["cq"] = keep["cq_vendor"].where(keep["state"] == "amplified")
    keep["role"] = [role_of(s, t, design) for s, t in zip(keep["sample"], keep["task"], strict=True)]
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
    wells = df[(df.role == role) & (df.target == target) & (df.state != "excluded")]
    if wells.empty:
        verdicts.append(_verdict(plate, target, check, "not_evaluable", on_fail, "NOT_EVALUABLE_no_wells"))
        return
    bad = wells[(wells.state == "amplified") & (wells.cq <= _control_cap(rules))]
    verdicts.append(_verdict(plate, target, check, "fail" if len(bad) else "pass", on_fail,
                             code if len(bad) else "", sorted(bad.well, key=_well_key)))


def _well_key(w: str) -> tuple[int, int]:
    return (ord(w[0]), int(w[1:]))


def _exact(value) -> Fraction:
    return Fraction(str(value))


def _outside_run(value: float, pool: list[float], k: float) -> bool | None:
    """run_mean_sd: the well against the other pooled wells; None when fewer than two others remain."""
    others = [_exact(v) for v in pool]
    others.remove(_exact(value))
    if len(others) < 2:
        return None
    m = sum(others) / len(others)
    var = sum((v - m) ** 2 for v in others) / (len(others) - 1)
    return (_exact(value) - m) ** 2 > _exact(k) ** 2 * var


def _window_control(df, plate, target, control, rules, verdicts, frames):
    check, on_fail = control["check"], control["on_fail"]
    wells = df[(df.role == control["role"]) & (df.target == target) & (df.state != "excluded")]
    if wells.empty:
        verdicts.append(_verdict(plate, target, check, "not_evaluable", on_fail, "NOT_EVALUABLE_no_wells"))
        return
    amp = wells[wells.state == "amplified"]
    centre = float(amp.cq.median()) if len(amp) else math.nan
    silent = wells[wells.state != "amplified"]
    drifted = amp[(amp.cq - centre).abs() > rules["positive_window_cq"]]
    if "positive_window_k_sd" in rules:
        pool = [v for f in frames.values()
                for v in f[(f.role == control["role"]) & (f.target == target) & (f.state == "amplified")].cq]
        outside = [_outside_run(v, pool, rules["positive_window_k_sd"]) for v in amp.cq]
        if None in outside:
            verdicts.append(_verdict(plate, target, check, "not_evaluable", on_fail, "NOT_EVALUABLE_pool"))
            return
        drifted = amp[np.array(outside, dtype=bool)]
    codes = [f"FAIL_{control['role']}_{kind}" for kind, found in (("no_amplification", silent), ("drift", drifted))
             if len(found)]
    verdicts.append(_verdict(plate, target, check, "fail" if codes else "pass", on_fail,
                             "|".join(codes), sorted([*silent.well, *drifted.well], key=_well_key)))


def _curve(df, plate, target, role, rules, verdicts, curves):
    std = df[(df.role == role) & (df.target == target)].copy()
    std["log_q"] = np.log10(pd.to_numeric(std["quantity"], errors="coerce"))
    amp = std[std.state == "amplified"]
    if (std.state == "excluded").all():
        for check, fail in (("standards_complete", "withhold"), ("curve_fit", "withhold"), ("vendor_crosscheck", "review")):
            verdicts.append(_verdict(plate, target, check, "not_evaluable", fail, "NOT_EVALUABLE_no_wells"))
        verdicts.append(_verdict(plate, target, "replicate_dispersion", "not_evaluable", "review",
                                 "NOT_EVALUABLE_no_wells"))
        return
    levels_present = amp.log_q.nunique()
    enough = levels_present >= rules["min_std_levels"]
    # completeness: every declared level has enough amplified replicates, and enough levels remain
    per_level = amp.groupby("log_q").size().reindex(std.log_q.dropna().unique(), fill_value=0)
    short = per_level[per_level < rules.get("min_replicates_amplified", 1)].index
    complete = len(short) == 0 and len(per_level) >= rules["min_std_levels"]
    silent = std[std.log_q.isin(short) & ~std.state.isin(["amplified", "excluded"])]
    verdicts.append(_verdict(plate, target, "standards_complete", "pass" if complete else "fail", "withhold",
                             "" if complete else "FAIL_standards_incomplete", sorted(silent.well, key=_well_key),
                             f"levels_amplified={levels_present}"))
    if len(amp) < 3 or amp.log_q.nunique() < 2:
        verdicts.append(_verdict(plate, target, "curve_fit", "not_evaluable", "withhold", "NOT_EVALUABLE_curve"))
        verdicts.append(_verdict(plate, target, "vendor_crosscheck", "not_evaluable", "review", "NOT_EVALUABLE_curve"))
        verdicts.append(_verdict(plate, target, "replicate_dispersion", "not_evaluable", "review",
                                 "NOT_EVALUABLE_replicates"))
        return
    slope, icpt, r2 = _ols(amp.log_q.to_numpy(float), amp.cq.to_numpy(float))
    eff = (10 ** (-1 / slope) - 1) * 100
    curves.append({"plate_id": plate, "target_id": target, "n_points": len(amp), "slope": round(slope, 9),
                   "intercept": round(icpt, 9), "r2": round(r2, 9), "efficiency_pct": round(eff, 9)})
    _vendor_crosscheck(std, plate, target, curves[-1], verdicts)
    codes = []
    if r2 < rules["r2_min"]:
        codes.append("FAIL_curve_r2")
    slopes, effs = (slope, slope), (eff, eff)
    if rules.get("curve_judge_by") == "confidence_interval":
        from scipy import stats  # test dependency; only a descriptor that judges on the interval needs it

        fit = stats.linregress(amp.log_q.to_numpy(float), amp.cq.to_numpy(float))
        half = stats.t.ppf((1 + rules["curve_confidence_level"]) / 2, len(amp) - 2) * fit.stderr
        slopes = (slope - half, slope + half)
        effs = tuple((10 ** (-1 / s) - 1) * 100 for s in slopes) if slopes[1] < 0 else (math.nan, math.nan)
    if not (slopes[1] >= rules["slope_range"][0] and slopes[0] <= rules["slope_range"][1]):
        codes.append("FAIL_curve_slope")
    if not (effs[1] >= rules["efficiency_range_pct"][0] and effs[0] <= rules["efficiency_range_pct"][1]):
        codes.append("FAIL_curve_efficiency")
    status = ("fail" if codes else "pass") if enough else "not_evaluable"
    verdicts.append(_verdict(plate, target, "curve_fit", status, "withhold",
                             "|".join(codes) if enough else "NOT_EVALUABLE_curve", (),
                             f"slope={slope:.4f};r2={r2:.5f};eff={eff:.2f}"))
    # replicate dispersion of the standards (review): evidence = the replicate farthest from the fitted line
    resid = (amp.cq - (slope * amp.log_q + icpt)).abs()
    amp = amp.assign(resid=resid)
    bad_wells = []
    replicated = [grp for _, grp in amp.groupby("log_q") if len(grp) >= 2]
    if not replicated:
        verdicts.append(_verdict(plate, target, "replicate_dispersion", "not_evaluable", "review",
                                 "NOT_EVALUABLE_replicates"))
        return
    for grp in replicated:
        if _exact(grp.cq.max()) - _exact(grp.cq.min()) > _exact(rules["std_range_max"]):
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


def _trend(frames, target, design, rules, verdicts):
    """Each plate's mean positive-control Cq against the other plates' means (run scope)."""
    roles = [c["role"] for c in design["controls"] if c["behavior"] == "window"]
    means, wells = {}, {}
    for pid, df in frames.items():
        amp = df[df.role.isin(roles) & (df.target == target) & (df.state == "amplified")]
        if len(amp):
            means[pid] = sum(_exact(v) for v in amp.cq) / len(amp)
            wells[pid] = [f"{pid}:{w}" for w in sorted(amp.well, key=_well_key)]
    if len(means) < 3:
        verdicts.append(_verdict("*", target, "positive_control_trend", "not_evaluable",
                                 rules["trend_on_fail"], "NOT_EVALUABLE_plates"))
        return
    bad = []
    for pid, mean in means.items():
        others = [m for p, m in means.items() if p != pid]
        mu = sum(others) / len(others)
        var = sum((m - mu) ** 2 for m in others) / (len(others) - 1)
        if (mean - mu) ** 2 > _exact(rules["trend_k_sd"]) ** 2 * var:
            bad.append(pid)
    verdicts.append(_verdict("*", target, "positive_control_trend", "fail" if bad else "pass", rules["trend_on_fail"],
                             "FAIL_positive_control_trend" if bad else "", [w for p in bad for w in wells[p]]))


def _sample_groups(df: pd.DataFrame, target: str, design: dict[str, Any]) -> pd.core.groupby.DataFrameGroupBy:
    mine = (df.role == design["sample"]["role"]) & (df.target == target) & (df.state != "excluded")
    return df[mine].groupby("sample", sort=True)


def _sample_dispersion(df, plate, target, design, rules, verdicts):
    groups = [(s, g) for s, g in _sample_groups(df, target, design) if len(g) >= 2]
    if not groups:
        return  # n = 1: dispersion QC does not apply and no verdict row exists (K4)
    bad = []
    for _, g in groups:
        amp = g[g.state == "amplified"]
        if 0 < len(amp) < len(g) or (len(amp) >= 2 and amp.cq.max() - amp.cq.min() > rules["sample_range_flag"]):
            bad.extend(g.well)
    verdicts.append(_verdict(plate, target, "sample_dispersion", "fail" if bad else "pass", "review",
                             "FAIL_sample_dispersion" if bad else "", sorted(bad, key=_well_key)))


def _ipc_channel(df, plate, desc, rules, verdicts):
    """What the design expects of each control role on the internal-control channel (review checks)."""
    ipc = desc["ipc"]
    if ipc["scope"] == "none":
        return
    for control in desc["design"]["controls"]:
        expect = control.get("ipc")
        if expect is None:
            continue
        if expect["mode"] == "amplify_le_max":
            wells = df[(df.role == control["role"]) & (df.target == ipc["target_id"]) & (df.state != "excluded")]
            if wells.empty:
                verdicts.append(_verdict(plate, ipc["target_id"], expect["check"], "not_evaluable", "review",
                                         "NOT_EVALUABLE_no_wells"))
                continue
            bad = wells[(wells.state != "amplified") | (wells.cq > rules["ipc_cq_max"])]
            verdicts.append(_verdict(plate, ipc["target_id"], expect["check"], "fail" if len(bad) else "pass",
                                     "review", expect["code"] if len(bad) else "", sorted(bad.well, key=_well_key)))
        elif expect["mode"] == "shift_le":
            _shift_control(df, plate, ipc["target_id"], control["role"], expect, verdicts)
        else:
            _control_check(df, plate, ipc["target_id"], control["role"], expect["check"], expect["code"], rules,
                           verdicts, on_fail="review")


def _shift_control(df, plate, target, role, expect, verdicts):
    """Each well may be at most `max_shift_cq` later than the mean of the reference role on the same plate."""
    here = df[(df.target == target) & (df.state != "excluded")]
    wells = here[here.role == role]
    reference = here[(here.role == expect["reference_role"]) & (here.state == "amplified")]
    missing = "no_wells" if wells.empty else "no_reference" if reference.empty else ""
    if missing:
        verdicts.append(_verdict(plate, target, expect["check"], "not_evaluable", "review", f"NOT_EVALUABLE_{missing}"))
        return
    shift = (wells.cq - reference.cq.mean()).round(9)
    bad = wells[(wells.state != "amplified") | (shift > expect["max_shift_cq"])]
    verdicts.append(_verdict(plate, target, expect["check"], "fail" if len(bad) else "pass", "review",
                             expect["code"] if len(bad) else "", sorted(bad.well, key=_well_key)))


def _specificity(df, plate, desc, rules, comp, verdicts):
    targets = [t["id"] for t in desc["targets"]]
    if comp is None:
        verdicts.append(_verdict(plate, "*", "specificity", "not_evaluable", "review", "insufficient_evidence", (),
                                 "missing=composition"))
        return
    c = comp[comp.plate_id == plate]
    cap = _control_cap(rules)
    holds: dict[str, set[str]] = {}
    for row in c[c.expected == "present"].itertuples():
        holds.setdefault(row.sample_id, set()).add(row.target_id)
    positives: dict[str, set[str]] = {t: set() for t in targets}
    negatives: dict[str, set[str]] = {t: set() for t in targets}
    relations: dict[tuple[str, str], list[str]] = {}
    for _, row in c.iterrows():
        obs = df[(df.well == row.well) & (df.target == row.target_id) & (df.role == desc["design"]["sample"]["role"])]
        obs = obs[~obs.state.isin(["inconclusive", "excluded"])]      # a well that was not read is no evidence
        if obs.empty:
            continue
        detected = bool(((obs.state == "amplified") & (obs.cq <= cap)).any())
        if row.expected == "present":
            if detected:
                positives[row.target_id].add(row.well)
            continue
        if row.material == "host_negative":
            negatives[row.target_id].add(row.well)
        if detected:
            for src in sorted(holds.get(row.sample_id, {"host"})):
                relations.setdefault((src, row.target_id), []).append(row.well)
    short = [f"{t}:own_positive={len(positives[t])}<{rules['min_own_positive_wells']}" for t in targets
             if len(positives[t]) < rules["min_own_positive_wells"]]
    fewest = min(len(negatives[t]) for t in targets)
    if fewest < rules["min_host_negative_wells"]:
        short.append(f"host_negative={fewest}<{rules['min_host_negative_wells']}")
    if short and not relations:                        # an observed off-target detection fails regardless
        verdicts.append(_verdict(plate, "*", "specificity", "not_evaluable", "review", "insufficient_evidence", (),
                                 ";".join(short)))
        return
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
        for sample, g in _sample_groups(df, target, desc["design"]):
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
                iw = df[(df.target == ipc_target) & (df["sample"] == sample) & (df.state != "excluded")]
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
    design = descriptor["design"]
    verdicts.append(_verdict("*", "*", "ingest_integrity", "pass", "withhold"))
    for plate in descriptor["plates"]:
        frames[plate["plate_id"]] = read_results(Path(plates_dir) / plate["file"], design)
    own = {t["id"]: {**rules, **t.get("rules", {})} for t in descriptor["targets"]}     # per-target limits
    for plate in descriptor["plates"]:
        pid = plate["plate_id"]
        df = frames[pid]
        verdicts.append(_verdict(pid, "*", "plate_map_gate", "pass", "withhold"))
        for target in analytes:
            for control in design["controls"]:
                if control["behavior"] == "no_signal":
                    _control_check(df, pid, target, control["role"], control["check"], control["code"], rules,
                                   verdicts, on_fail=control["on_fail"])
                elif control["behavior"] == "window":
                    _window_control(df, pid, target, control, rules, verdicts, frames)
                else:
                    _curve(df, pid, target, control["role"], own[target], verdicts, curves)
            _sample_dispersion(df, pid, target, design, rules, verdicts)
        _ipc_channel(df, pid, descriptor, rules, verdicts)
        if plate["class"] == "validation":
            _specificity(df, pid, descriptor, rules, comp, verdicts)
    if "trend_k_sd" in rules:
        for target in analytes:
            _trend(frames, target, design, rules, verdicts)
    vdf = pd.DataFrame(verdicts, columns=VERDICT_COLUMNS)
    gates, closed, closed_by = [], set(), {}
    for plate in descriptor["plates"]:
        for target in analytes:
            v = vdf[(vdf.plate_id == plate["plate_id"]) & (vdf.target_id == target)]
            failing = v[(v.on_fail == "withhold") & v.status.isin(["fail", "not_evaluable"])]
            about = [target, "*", descriptor["ipc"].get("target_id", target)]
            review = vdf[vdf.plate_id.isin([plate["plate_id"], "*"]) & vdf.target_id.isin(about)
                         & (vdf.on_fail == "review") & (vdf.status == "fail")]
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
    relative = design.get("relative")
    extra = {} if not relative else {"relative_expression": _relative(frames, calls, closed, design, descriptor)}
    return {
        "calls": calls,
        "verdicts": vdf.sort_values(["plate_id", "target_id", "check_id"], ignore_index=True),
        "gate_decisions": pd.DataFrame(gates, columns=GATE_COLUMNS),
        "curve_fits": pd.DataFrame(curves, columns=CURVE_COLUMNS),
        "replicate_pairs": _pairs(calls),
        **extra,
    }


RELATIVE_COLUMNS = ["plate_id", "sample_id", "target_id", "reference_id", "dcq", "ddcq", "relative_quantity", "status"]


def _relative(frames, calls, closed, design, desc) -> pd.DataFrame:
    """Test data only: 2^-ddCq against the declared reference gene and calibrator group (no engine behaviour)."""
    rel = design["relative"]
    reference = rel["reference"]
    rows = []
    for plate in desc["plates"]:
        pid = plate["plate_id"]
        df = frames[pid]
        cq = df[(df.role == design["sample"]["role"]) & (df.state == "amplified")].groupby(["sample", "target"]).cq.mean()
        names = sorted(df[df.role == design["sample"]["role"]]["sample"].unique())
        for target in (t["id"] for t in desc["targets"] if t["id"] != reference):
            shut = (pid, target) in closed or (pid, reference) in closed
            d = {n: cq[(n, target)] - cq[(n, reference)] for n in names if (n, target) in cq and (n, reference) in cq}
            cal = [v for n, v in d.items() if re.search(rel["calibrator_pattern"], n)]
            for n in names:
                if shut:
                    out = ("withheld", None, None, None)
                elif n not in d or not cal:
                    out = ("not_quantifiable", None, None, None)
                else:
                    dcq, ddcq = d[n], d[n] - sum(cal) / len(cal)
                    out = ("quantified", round(float(dcq), 9), round(float(ddcq), 9),
                           round(float(rel["efficiency"] ** -ddcq), 9))
                rows.append({"plate_id": pid, "sample_id": n, "target_id": target, "reference_id": reference,
                             "dcq": out[1], "ddcq": out[2], "relative_quantity": out[3], "status": out[0]})
    return pd.DataFrame(rows, columns=RELATIVE_COLUMNS).sort_values(["plate_id", "sample_id", "target_id"],
                                                                     ignore_index=True)


def write_expected(results: dict[str, pd.DataFrame], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, frame in results.items():
        frame.to_csv(out_dir / f"{name}.csv", index=False, lineterminator="\n")
