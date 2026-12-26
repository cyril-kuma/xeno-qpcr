"""SYNTHETIC generator for the Phase 0 variants that the vendored core generator cannot express (design 8.2).

ALL OUTPUT IS SIMULATED. Nothing is read from any real plate or sample sheet; only the *schema* of a
QuantStudio-style export (sheet names, header on row 47, Results/Setup/Amplification columns) is mirrored.
Written for this repository; no third-party code.

`generate(spec, out)` turns a JSON-serialisable spec (see `variants.py`) into
  <out>/plates/*.xlsx and <out>/ground_truth/{wells_truth,expected_calls_plan_v21,expected_curve_fits}.csv,
  <out>/ground_truth/failure_manifest.json
The roles, names, tasks and expected behaviour of the control wells come from the variant's assay design
(`spec["design"]`); this module holds no role, target id or control sample name. Gene-expression designs also get a
ground-truth relative-quantification table.
Geometry `96_blocks` tiles one 32-well block per target along the columns; `384_quadrants` gives each target a
96-well quadrant of a 16 x 24 plate. The first target's wells also carry the internal-control (IPC) reading.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

import numpy as np
import openpyxl
import pandas as pd

ROWS = "ABCDEFGHIJKLMNOP"
THRESH = 2.0e5
BASELINE = {"FAM": 1.3e6, "VIC": 2.0e6, "NED": 9.0e5, "Cy5": 5.0e5, "HEX": 1.1e6, "ROX": 8.0e5}
H_SETUP = ["Well", "Well Position", "Sample Name", "Sample Color", "Biogroup Name", "Biogroup Color", "Target Name",
           "Target Color", "Task", "Reporter", "Quencher", "Quantity", "Comments"]
H_AMP = ["Well", "Well Position", "Cycle", "Target Name", "Rn", "Delta Rn"]
H_RES = ["Well", "Well Position", "Omit", "Sample Name", "Target Name", "Task", "Reporter", "Quencher", "CT",
         "Ct Mean", "Ct SD", "Quantity", "Quantity Mean", "Quantity SD", "Y-Intercept", "R(superscript 2)", "Slope",
         "Efficiency", "Automatic Ct Threshold", "Ct Threshold", "Automatic Baseline", "Baseline Start",
         "Baseline End", "Amp Status", "Comments", "Cq Conf", "HIGHSD", "DRNMIN", "THOLDFAIL", "CQCONF", "EXPFAIL"]


def block_positions(r0: int, c0: int, n_sample_positions: int, wide: bool) -> dict[str, list[tuple[int, int]]]:
    """Positions of one 32-well (or 96-well when `wide`) block: standards, control slots (ctl_a-d), sample slots."""
    pos: dict[str, list[tuple[int, int]]] = {
        "std1": [(r0 + r, c0) for r in range(6)], "std2": [(r0 + r, c0 + 1) for r in range(6)],
        "ctl_a": [(r0, c0 + 2), (r0 + 1, c0 + 2)], "ctl_b": [(r0 + 2, c0 + 2), (r0 + 3, c0 + 2)],
        "ctl_c": [(r0 + 6, c0), (r0 + 7, c0)], "ctl_d": [(r0 + 6, c0 + 1), (r0 + 7, c0 + 1)],
    }
    samples = [(r0 + 4 + k, c0 + 2) for k in range(4)]
    last_col = c0 + (11 if wide else 3)
    samples += [(r0 + r, cc) for cc in range(c0 + 3, last_col + 1) for r in range(8)]
    pos["samples"] = samples[:n_sample_positions]
    return pos


def block_origin(index: int, wide: bool) -> tuple[int, int]:
    """Top-left (row, column) of the block of target number `index`."""
    return (8 * (index // 2), 12 * (index % 2)) if wide else (0, 4 * index)


def well_name(r: int, c: int) -> str:
    return f"{ROWS[r]}{c + 1}"


def ct_from(c: float, model: dict) -> float:
    return model["intercept"] + model["slope"] * math.log10(max(c, 1e-3))


def build(spec: dict[str, Any], out: Path, write_plates: bool = True) -> None:
    rng = np.random.default_rng(spec["seed"])
    model, rules = spec["model"], spec["rules"]
    targets = [t["id"] for t in spec["targets"]]
    reporter = {t["id"]: t["reporter"] for t in spec["targets"]}
    design = spec["design"]
    controls = design["controls"]
    std_ctl = next((c for c in controls if c["behavior"] == "standards"), None)
    std_task = std_ctl["task"] if std_ctl else None
    fit_tasks = {c["task"] for c in controls if c.get("vendor_stats")}
    sample_task = design["sample"]["task"]
    ipc_on = spec["ipc"]["scope"] != "none"
    ipc_t = spec["ipc"]["target_id"]
    ipc_rep = spec["ipc"]["reporter"]
    host = targets[0]
    ipc_tasks = {design["sample"]["task"], *(c["task"] for c in controls if c.get("ipc", {}).get("mode") == "amplify_le_max")}
    n_cycles = spec["n_cycles"]
    std_copies = spec["standards"]["copies"] if std_ctl else []
    geometry = spec["geometry"]
    (out / "plates").mkdir(parents=True, exist_ok=True)
    (out / "ground_truth").mkdir(parents=True, exist_ok=True)

    # ---- latent specimen truth: copies per (sample, target) ----
    all_samples = spec["samples"]
    copies = {}
    rel = design.get("relative")
    if rel:      # gene expression: the reference gene is present everywhere, the analyte is a fold of it
        expr = spec["expression"]
        folds = {}
        for name in all_samples:
            ref = float(10 ** rng.uniform(*expr["reference_log10_copies"]))
            fold = 1.0 if re.search(rel["calibrator_pattern"], name) else float(2 ** rng.uniform(*expr["log2_fold_range"]))
            folds[name] = fold
            for t in targets:
                copies[(name, t)] = ref if t == rel["reference"] else ref * expr["analyte_to_reference"] * fold
    else:
        for name in all_samples:
            for t in targets:
                infected = rng.random() < spec["prevalence"][t]
                copies[(name, t)] = float(10 ** rng.uniform(0.5, 4.5)) if infected else 0.0
    for entry in spec.get("pinned", []):
        copies[(entry["sample"], entry["target"])] = float(entry["copies"])

    def detect(c: float) -> bool:
        return bool(rng.random() < 1 - math.exp(-c * 0.5)) if c < 40 else True

    def sample_ct(c: float, sd: float = 0.18) -> float:
        return ct_from(c, model) + float(rng.normal(0, sd + (0.5 if c < 30 else 0)))

    truth_rows, call_inputs, fits, failures = [], {}, [], []
    plate_ids = []
    for plate in spec["plates"]:
        pid, n_rep = plate["plate_id"], plate["replicates"]
        plate_ids.append(pid)
        wide = geometry == "384_quadrants"
        n_slots = len(plate["samples"]) * n_rep
        wells: dict[tuple[int, int], dict[str, Any]] = {}
        for ti, t in enumerate(targets):
            r0, c0 = block_origin(ti, wide)
            pos = block_positions(r0, c0, n_slots, wide)
            for ctl in controls:
                if ctl["behavior"] == "standards":
                    for lvl in range(len(std_copies)):
                        for rep, key in enumerate(("std1", "std2")):
                            r, c = pos[key][lvl]
                            q = std_copies[lvl]
                            wells[(r, c)] = dict(name=ctl["name"].format(target=t, level=lvl + 1), task=ctl["task"],
                                                 target=t, copies=q, qty=q, ct=sample_ct(q, 0.12), state="STD",
                                                 lvl=lvl, rep=rep)
                    continue
                for r, c in pos[ctl["slot"]]:
                    nm = ctl["name"].format(target=t)
                    if ctl["behavior"] == "window":
                        wells[(r, c)] = dict(name=nm, task=ctl["task"], target=t, copies=ctl["copies"], qty=None,
                                             ct=sample_ct(ctl["copies"], 0.2), state="POS")
                    else:
                        wells[(r, c)] = dict(name=nm, task=ctl["task"], target=t, copies=0.0, qty=None, ct=None,
                                             state="NEG")
            for k, (r, c) in enumerate(pos["samples"]):
                sname = plate["samples"][k // n_rep]
                cp = copies[(sname, t)]
                ct, state = None, "NEG"
                if cp > 0:
                    if detect(cp):
                        ct, state = sample_ct(cp), "POS"
                    else:
                        state = "NEG_dropout"
                wells[(r, c)] = dict(name=sname, task=sample_task, target=t, copies=cp, qty=None, ct=ct, state=state,
                                     rep=k % n_rep)
        # IPC readings in the host target's wells (samples and matrix negatives)
        ipc = {}
        if ipc_on:
            for rc, d in wells.items():
                if d["target"] != host:
                    continue
                val = float(rng.normal(model["ipc_mean"], model["ipc_sd"])) if d["task"] in ipc_tasks else None
                ipc[rc] = dict(name=d["name"], task=d["task"], target=ipc_t, copies=0.0, qty=None, ct=val,
                               state="IPC_POS" if val else "IPC_NEG")
        # ---- failure injection ----
        for f in plate.get("failures", []):
            _inject(f, wells, design)
            failures.append({"failure_id": f["id"], "plate": pid, "kind": f["kind"], "target": f.get("target", ""),
                             "wells": f.get("where", ""), "expected_pipeline_behaviour": f["expected"],
                             "note": f.get("note", "")})
        # ---- exported tables ----
        everything = [(rc, d) for rc, d in wells.items()] + [(rc, d) for rc, d in ipc.items()]
        everything.sort(key=lambda kv: (kv[0][0] * 100 + kv[0][1], 0 if kv[1]["target"] != ipc_t else 1))
        fit = {}
        for t in targets if std_ctl else []:
            xs = [math.log10(d["qty"]) for d in wells.values() if d["target"] == t and d["task"] == std_task and d["ct"] is not None]
            ys = [d["ct"] for d in wells.values() if d["target"] == t and d["task"] == std_task and d["ct"] is not None]
            m, b = np.polyfit(xs, ys, 1)
            fit[t] = dict(slope=round(float(m), 9), icpt=round(float(b), 9),
                          r2=round(float(np.corrcoef(xs, ys)[0, 1] ** 2), 9),
                          eff=round(float((10 ** (-1 / m) - 1) * 100), 9))
            fits.append(dict(plate=pid, target=t, **fit[t]))
        res, setup, amp_rows = [], [], []
        group: dict[tuple[str, str], list[float]] = {}
        for _, d in everything:
            if d["ct"] is not None:
                group.setdefault((d["name"], d["target"]), []).append(d["ct"])
        ncols = 24 if wide else 12
        for (r, c), d in everything:
            wi = r * ncols + c + 1
            wp = well_name(r, c)
            t = d["target"]
            rep_name = ipc_rep if t == ipc_t else reporter[t]
            ct = d["ct"]
            ctv, amp = ("Undetermined", "No Amp") if ct is None else (ct, "Amp")
            g = group.get((d["name"], t))
            cmean = float(np.mean(g)) if g else None
            csd = float(np.std(g, ddof=1)) if g and len(g) > 1 else None
            std = d["task"] == std_task
            f = fit.get(t) if t != ipc_t else None
            has_fit = f is not None and d["task"] in fit_tasks
            res.append([wi, wp, False, d["name"], t, d["task"], rep_name, "NFQ-MGB", ctv, cmean, csd,
                        d["qty"] if std else None, d["qty"] if std else None, 0.1 if std else None,
                        round(f["icpt"], 2) if has_fit else None, round(f["r2"], 3) if has_fit else None,
                        round(f["slope"], 3) if has_fit else None, round(f["eff"], 1) if has_fit else None,
                        True, THRESH, True, 3, (int(round(ctv)) + 3 if ct is not None else 44), amp, None,
                        0.99 if amp == "Amp" else 0, "N", "N", "N", "N", "N"])
            setup.append([wi, wp, d["name"], "RGB(0,0,0)", None, None, t, "RGB(0,0,0)", d["task"], rep_name,
                          "NFQ-MGB", d["qty"] if std else None, None])
            if write_plates:
                cyc, rn, drn = _curve(rng, ct, rep_name, n_cycles)
                amp_rows += [[wi, wp, int(cyc[k]), t, float(rn[k]), float(drn[k])] for k in range(n_cycles)]
            truth_rows.append(dict(plate=pid, well=wp, target=t, sample_name=d["name"], task=d["task"],
                                   true_copies=d["copies"], true_ct=ct, truth_state=d["state"],
                                   failure_ids=";".join(d.get("fids", []))))
            if d["task"] == sample_task and t != ipc_t:
                call_inputs.setdefault((pid, d["name"], t), []).append(dict(well=wp, ct=ct, copies=d["copies"],
                                                                         state=d["state"], fids=d.get("fids", [])))
        if write_plates:
            _write_xlsx(out / "plates" / plate["file"], pid, spec, setup, amp_rows, res, wide)
    # ---- ground truth tables ----
    T = pd.DataFrame(truth_rows)
    T.to_csv(out / "ground_truth" / "wells_truth.csv", index=False, lineterminator="\n")
    pd.DataFrame(fits, columns=["plate", "target", "slope", "icpt", "r2", "eff"]).to_csv(out / "ground_truth" / "expected_curve_fits.csv", index=False, lineterminator="\n")
    withhold = {(w["plate"], w["target"]): w["reason"] for w in spec.get("withheld_truth", [])}
    for pair, why in _withheld_by_injection(spec, design).items():   # a failed withholding control closes its pair
        withhold.setdefault(pair, why)
    ipc_by = {}
    for r in truth_rows:
        if r["target"] == ipc_t and ipc_on and r["task"] == sample_task:
            ipc_by.setdefault((r["plate"], r["sample_name"]), []).append(r["true_ct"])
    rows = []
    for (pid, name, t), wl in sorted(call_inputs.items()):
        cts = [w["ct"] for w in wl if w["ct"] is not None]
        ictl = ipc_by.get((pid, name), [])
        ipc_pass = bool(ictl) and all(v is not None and not pd.isna(v) and v <= rules["ipc_cq_max"] for v in ictl) if ipc_on else True
        best = min(cts) if cts else None
        call = "POS" if (best is not None and best <= rules["positive_cq_max"]) else ("NEG" if ipc_pass else "INVALID")
        flags = []
        if len(wl) >= 2 and 0 < len(cts) < len(wl):
            flags.append("discordant")
        if len(cts) >= 2 and max(cts) - min(cts) > rules["sample_range_flag"]:
            flags.append("high_dispersion")
        known = [v for v in ictl if v is not None and not pd.isna(v)]
        rows.append(dict(plate=pid, sample_name=name, target=t, plan_v21_call=call, true_ct=best,
                         ipc_ct=(max(known) if known else None), ipc_pass=ipc_pass,
                         true_copies=max(w["copies"] for w in wl), truth_state=wl[0]["state"],
                         failure_ids=";".join(sorted({f for w in wl for f in w["fids"]})),
                         plate_target_should_be_withheld=withhold.get((pid, t), ""), n_wells=len(wl),
                         n_amplified=len(cts), replicate_flags=";".join(flags)))
    pd.DataFrame(rows).to_csv(out / "ground_truth" / "expected_calls_plan_v21.csv", index=False, lineterminator="\n")
    if rel:
        _relative_truth(T, rel, withhold, sample_task).to_csv(
            out / "ground_truth" / "expected_relative_expression.csv", index=False, lineterminator="\n")
        pd.DataFrame({"sample_name": list(folds), "true_fold": [round(v, 9) for v in folds.values()]}).to_csv(
            out / "ground_truth" / "latent_fold_change.csv", index=False, lineterminator="\n")
    (out / "ground_truth" / "failure_manifest.json").write_text(json.dumps(
        dict(label=spec["label"], seed=spec["seed"], plates=plate_ids, failures=failures), indent=2) + "\n")


def _withheld_by_injection(spec: dict, design: dict) -> dict[tuple[str, str], str]:
    """Plate x target pairs the ground truth closes because a control that withholds was made to fail."""
    kinds = {c["failure_kind"]: c for c in design["controls"] if c.get("failure_kind") and c.get("on_fail") == "withhold"}
    cap = spec["rules"].get("control_amplification_cq_max", spec["rules"]["positive_cq_max"])
    return {(p["plate_id"], f["target"]): f["kind"].replace("_", " ")
            for p in spec["plates"] for f in p.get("failures", []) if f["kind"] in kinds and float(f["cq"]) <= cap}


def _relative_truth(T: pd.DataFrame, rel: dict, withhold: dict, sample_task: str) -> pd.DataFrame:
    """2^-ddCq from the true Cq values (test data only): calibrator group = samples matching `calibrator_pattern`."""
    ref, eff = rel["reference"], rel["efficiency"]
    rows = []
    s = T[T.task == sample_task]
    for pid, g in s.groupby("plate", sort=False):
        cq = g.groupby(["sample_name", "target"]).true_ct.mean().to_dict()
        for tgt in sorted(set(g.target) - {ref}):
            names = sorted(set(g.sample_name))
            closed = (pid, tgt) in withhold or (pid, ref) in withhold
            d = {n: cq[(n, tgt)] - cq[(n, ref)] for n in names
                 if not pd.isna(cq.get((n, tgt))) and not pd.isna(cq.get((n, ref)))}
            cal = [v for n, v in d.items() if re.search(rel["calibrator_pattern"], n)]
            for n in names:
                if closed:
                    status, dcq, ddcq, rq = "withheld", None, None, None
                elif n not in d or not cal:
                    status, dcq, ddcq, rq = "not_quantifiable", None, None, None
                else:
                    dcq, ddcq = d[n], d[n] - sum(cal) / len(cal)
                    status, rq = "quantified", eff ** -ddcq
                rows.append(dict(plate=pid, sample_name=n, target=tgt, reference=ref,
                                 true_dcq=None if dcq is None else round(dcq, 9),
                                 true_ddcq=None if ddcq is None else round(ddcq, 9),
                                 relative_quantity=None if rq is None else round(rq, 9), status=status))
    return pd.DataFrame(rows)


def _inject(f: dict, wells, design: dict) -> None:
    kind, tgt = f["kind"], f.get("target")
    fid = f["id"]
    by_kind = {c["failure_kind"]: c for c in design["controls"] if c.get("failure_kind")}
    std = next((c for c in design["controls"] if c["behavior"] == "standards"), None)

    def named(name, target):
        return sorted(((rc, d) for rc, d in wells.items() if d["name"] == name and d["target"] == target))

    if kind in by_kind:          # a control that must stay silent is given a signal
        rc, d = named(by_kind[kind]["name"].format(target=tgt), tgt)[0]
        d["ct"], d["state"] = float(f["cq"]), "CONTAM"
        d.setdefault("fids", []).append(fid)
    elif kind == "std_outlier":
        cand = [(rc, d) for rc, d in named(std["name"].format(target=tgt, level=f["level"]), tgt) if d["rep"] == f["rep"]]
        rc, d = cand[0]
        d["ct"] += float(f["delta"])
        d.setdefault("fids", []).append(fid)
    elif kind == "replicate_dropout":     # one replicate of a sample loses its signal, the others keep it
        cand = [(rc, d) for rc, d in named(f["sample"], tgt) if d["rep"] == f["rep"]]
        rc, d = cand[0]
        d["ct"], d["state"] = None, "NEG_dropout"
        d.setdefault("fids", []).append(fid)
    elif kind == "replicate_dispersion":  # one replicate drifts later by `delta`
        cand = [(rc, d) for rc, d in named(f["sample"], tgt) if d["rep"] == f["rep"]]
        rc, d = cand[0]
        d["ct"] += float(f["delta"])
        d.setdefault("fids", []).append(fid)
    else:
        raise ValueError(f"unknown failure kind {kind!r}")


def _curve(rng, ct, reporter, n_cycles):
    cyc = np.arange(1, n_cycles + 1)
    base = BASELINE.get(reporter, 1.0e6)
    if ct is not None:
        amp = rng.uniform(2.0e6, 3.5e6) if reporter != "Cy5" else rng.uniform(1.0e6, 1.8e6)
        s = 1.25
        c50 = ct + s * math.log(amp / THRESH - 1)
        d = amp / (1 + np.exp(-(cyc - c50) / s)) - amp / (1 + math.exp(c50 / s))
    else:
        d = np.cumsum(rng.normal(30, 60, n_cycles)) * 0.2 + rng.normal(0, 400, n_cycles)
    d = d + rng.normal(0, 250, n_cycles)
    return cyc, base + d, d


def _preamble(pid: str, spec: dict, wide: bool) -> list[tuple[str, str]]:
    standards = any(c["behavior"] == "standards" for c in spec["design"]["controls"])
    keys = ["Block Type", "Calibration Background performed", "Chemistry", "Experiment Comment", "Experiment Name",
            "Experiment Type", "Instrument Serial Number", "Instrument Type", "Quantification Cycle Method",
            "Signal Smoothing On", "Stage/ Cycle where Ct Analysis is performed", "Passive Reference", "User Name"]
    vals = ["384-Well Block" if wide else "96-Well 0.2-mL Block", "SYNTHETIC", "TAQMAN",
            "SYNTHETIC DATA - NOT A REAL EXPERIMENT", f"SYNTHETIC_{spec['variant']}_{pid}",
            "Standard Curve" if standards else "Comparative Ct",
            "SYNTHETIC-000", "QuantStudio(TM) 5 System (SYNTHETIC)", "Ct", "true", "Stage2, Step2", "ROX", "synthetic"]
    return list(zip(keys, vals, strict=True))


def _write_xlsx(path: Path, pid, spec, setup, amp_rows, res, wide) -> None:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, hdr, rows in (("Sample Setup", H_SETUP, setup), ("Amplification Data", H_AMP, amp_rows),
                             ("Results", H_RES, res)):
        ws = wb.create_sheet(title)
        for i, (k, v) in enumerate(_preamble(pid, spec, wide), 1):
            ws.cell(i, 1, k)
            ws.cell(i, 2, v)
        for j, h in enumerate(hdr, 1):
            ws.cell(47, j, h)
        for i, r in enumerate(rows, 48):
            for j, v in enumerate(r, 1):
                if isinstance(v, (np.floating, np.integer)):
                    v = v.item()
                ws.cell(i, j, v)
    wb.save(path)
