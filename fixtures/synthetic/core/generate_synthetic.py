#!/usr/bin/env python3
"""SYNTHETIC qPCR dataset generator (xeno-qpcr wet-lab MIQE review).

ALL OUTPUT IS SIMULATED. No real plate, sample identifier or measurement is
read or copied. The *schema* (sheet names, header row 47, Results columns,
Amplification Data columns, target/reporter/task vocabulary) mirrors the
QuantStudio 5 instrument exports (structure only; no value is copied).
Layout follows plate plan v2.1 section 6 (routine 96-well, Pf|Pm|Po blocks)
plus the Cy5 S7 IPC read in the 32 wells of the Pf block (section 5.1).
Usage: python3 -I generate_synthetic.py <outdir> [<plan.json>]

VENDORED from the wet-lab MIQE simulation. Only change from the original: the
optional second argument selects the plan file (default: neutral_plan.json next
to this script), so that `cqgate fixture generate --plan P --seed N` can drive it.
A second change: the OLS fit values written to expected_curve_fits.csv are rounded
to 9 decimals, because the last digits of numpy.polyfit differ between BLAS builds
and the fixture must verify byte-for-byte on every platform. A third change: the seed recorded in
failure_manifest.json and the positive Cq cut-off of the expected calls come from the plan. Nothing else differs.
"""
import sys, json, math
from pathlib import Path
import numpy as np, pandas as pd, openpyxl

OUT = Path(sys.argv[1]); (OUT/"plates").mkdir(parents=True, exist_ok=True)
(OUT/"ground_truth").mkdir(exist_ok=True)
# Parameters come from the PROPOSED neutral plan spec (neutral_plan.json), not from the project plan.
PLAN = json.loads((Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).parent / "neutral_plan.json").read_text())
N_CYC = PLAN["instrument_profile"]["n_cycles"]
STD_COPIES = PLAN["standards"]["copies"]
# target ids T1..T3 are mapped onto the schema's Target Name column; the legacy names keep
# the existing pipeline's role vocabulary working for the scratch run (assay registry order).
_LEG = ["Pf", "Pm", "Po"]
TGT = {_LEG[i]: (a["reporter"], a["block_col"]) for i, a in enumerate([x for x in PLAN["assays"] if x["role"] == "analyte"])}
INTERCEPT, SLOPE = PLAN["synthetic_model"]["intercept"], PLAN["synthetic_model"]["slope"]
IPC_MEAN, IPC_SD = PLAN["synthetic_model"]["ipc_mean"], PLAN["synthetic_model"]["ipc_sd"]
IPC_CT_MAX = float(PLAN["rules"]["ipc_cq_max"])
POSITIVE_CT_MAX = float(PLAN["rules"]["positive_cq_max"])
THRESH = {"FAM": 2.0e5, "VIC": 2.0e5, "NED": 2.0e5, "Cy5": 2.0e5}   # NB real files print 0.2 (unit mismatch)

# ---------------- synthetic specimens ----------------
rng = np.random.default_rng(PLAN["synthetic_model"]["seed"])
N_UNIQUE = 70
spec = []
for i in range(1, N_UNIQUE + 1):
    inf = {"Pf": rng.random() < .28, "Pm": rng.random() < .05, "Po": rng.random() < .07}
    load = {t: (10 ** rng.uniform(0.3, 4.8) if inf[t] else 0.0) for t in inf}
    spec.append({"sample_name": f"SYN_{i:03d}", "sample_code": f"SYN{i:03d}",
                 **{f"true_copies_{t}": load[t] for t in load},
                 "ipc_copies_log10": rng.normal(0, 0.0)})
spec = pd.DataFrame(spec)
# deliberate cases (indexes chosen by hand)
S = spec.set_index("sample_name")
S.loc["SYN_013", ["true_copies_Pf", "true_copies_Pm", "true_copies_Po"]] = [0, 0, 0]   # F01a inhibited NEG -> INVALID
S.loc["SYN_014", ["true_copies_Pf", "true_copies_Pm", "true_copies_Po"]] = [2.0e3, 0, 0] # F01b inhibited POS stands
S.loc["SYN_020", ["true_copies_Pf", "true_copies_Pm", "true_copies_Po"]] = [6.0, 0, 0]   # F03b low copy dropout replicate
S.loc["SYN_031", ["true_copies_Pf", "true_copies_Pm", "true_copies_Po"]] = [5.0e4, 0, 0] # V-style Pf high (mixed-infection ctrl)
S.loc["SYN_032", ["true_copies_Pf", "true_copies_Pm", "true_copies_Po"]] = [3.0e4, 40, 0] # genuine mixed Pf+Pm
spec = S.reset_index()

# plate assignment: R01..R06, 12 slots each = 72 slots = 70 unique + 2 inter-plate replicates
order = list(rng.permutation(spec.sample_name))
for n in ("SYN_013", "SYN_014"): order.remove(n)
for n in ("SYN_020",): order.remove(n)
slots = {}
plates = ["R01", "R02", "R03", "R04", "R05", "R06"]
pool = order[:]
assign = {p: [] for p in plates}
assign["R03"] += ["SYN_013", "SYN_014"]
assign["R01"] += ["SYN_020"]; assign["R05"] += ["SYN_020"]          # inter-plate replicate pair (F03b)
dup2 = pool[0]; assign["R02"].append(dup2); assign["R06"].append(dup2) # clean replicate pair
pool = pool[1:]
for p in plates:
    while len(assign[p]) < 12:
        assign[p].append(pool.pop(0))
assert not pool, len(pool)

S.loc[assign["R05"][3], "true_copies_Pm"] = 300.0   # a real Pm positive on the plate whose Pm curve fails (QC-enforcement probe)
S.loc[assign["R04"][3], "true_copies_Pf"] = 2.0e3    # a real Pf positive on the plate with NTC_Pf contamination
# ---------------- failure injection registry ----------------
FAIL = []   # ground-truth manifest of deliberate faults
def fail(fid, plate, kind, target, where, expected, note):
    FAIL.append(dict(failure_id=fid, plate=plate, kind=kind, target=target, wells=where,
                     expected_pipeline_behaviour=expected, note=note))

# ---------------- plate construction ----------------
ROWS = "ABCDEFGH"
def routine_layout(samples):
    g = {}
    for c0, t in ((0, "Pf"), (4, "Pm"), (8, "Po")):
        for r in range(6):
            g[(r, c0)] = (f"{t}_STD_{r+1}", "STANDARD", t); g[(r, c0+1)] = (f"{t}_STD_{r+1}", "STANDARD", t)
        g[(0, c0+2)] = (f"NTC_{t}", "NTC", t); g[(1, c0+2)] = (f"NTC_{t}", "NTC", t)
        g[(2, c0+2)] = (f"ExB_{t}", "NTC", t); g[(3, c0+2)] = (f"ExB_{t}", "NTC", t)
        g[(6, c0)] = (f"Pos_{t}", "Positive control", t); g[(7, c0)] = (f"Pos_{t}", "Positive control", t)
        g[(6, c0+1)] = ("Neg_Ctl", "NEGATIVE", t); g[(7, c0+1)] = ("Neg_Ctl", "NEGATIVE", t)
        # sample slots: col c0+3 rows 0-7 (slots 5-12), col c0+2 rows 4-7 (slots 1-4)
        for k in range(12):
            if k < 4: pos = (4+k, c0+2)
            else: pos = (k-4, c0+3)
            g[pos] = (samples[k], "UNKNOWN", t)
    return g

def ct_from_copies(c, eff_slope=SLOPE, icpt=INTERCEPT):
    return icpt + eff_slope*math.log10(c)

def detect(c):
    return rng.random() < 1 - math.exp(-c*0.5) if c < 40 else True   # 2uL of 12uL carried; Poisson-ish at low copy

def sample_ct(c, sd=0.18):
    sd = sd + (0.5 if c < 30 else 0)
    return ct_from_copies(max(c, 1e-3)) + rng.normal(0, sd)

def curve(ct, reporter, amp=True, plate_noise=1.0):
    cyc = np.arange(1, N_CYC+1)
    base = {"FAM": 1.3e6, "VIC": 2.0e6, "NED": 9.0e5, "Cy5": 5.0e5}[reporter]
    if amp and ct is not None:
        A = rng.uniform(2.0e6, 3.5e6) if reporter != "Cy5" else rng.uniform(1.0e6, 1.8e6)
        s = 1.25
        # logistic whose crossing of THRESH occurs at ct
        c50 = ct + s*math.log(A/THRESH[reporter] - 1)
        d = A/(1+np.exp(-(cyc-c50)/s)) - A/(1+math.exp(c50/s))
    else:
        d = np.cumsum(rng.normal(30, 60, N_CYC))*0.2 + rng.normal(0, 400, N_CYC)
    d = d + rng.normal(0, 250, N_CYC)
    return cyc, base + d, d

def build_plate(pid, samples, klass="routine", edits=None):
    edits = edits or {}
    layout = routine_layout(samples)
    truth_rows, res, amp_rows, setup = [], [], [], []
    wells_ct = {}
    well_index = {}
    for (r, c), _ in sorted(layout.items(), key=lambda kv: (kv[0][1] > -1, kv[0][0], kv[0][1])):
        pass
    # well index runs row-major (A1..A12, B1..) as in the real exports
    for r in range(8):
        for c in range(12):
            well_index[(r, c)] = r*12 + c + 1
    pending = []   # (well pos tuple, target, reporter, sample, task, quantity, ct_true, true_state)
    for (r, c), (name, task, tg) in sorted(layout.items(), key=lambda kv: well_index[kv[0]]):
        rep = TGT[tg][0]; wp = f"{ROWS[r]}{c+1}"
        qty = None; ct = None; state = "NEG"; copies = 0.0
        if task == "STANDARD":
            lvl = int(name.split("_")[-1]); copies = STD_COPIES[lvl-1]; qty = copies
            ct = sample_ct(copies, 0.12); state = "STD"
        elif task == "Positive control":
            copies = 3.0e4; ct = sample_ct(copies, 0.2); state = "POS"
        elif task == "UNKNOWN":
            copies = float(S.loc[name, f"true_copies_{tg}"]) if name in S.index else 0.0
            if copies > 0 and detect(copies): ct = sample_ct(copies); state = "POS"
            elif copies > 0: state = "NEG_dropout"
        # else NTC / NEGATIVE / ExB: no template -> Undetermined
        pending.append(dict(r=r, c=c, wp=wp, name=name, task=task, tg=tg, rep=rep, qty=qty, ct=ct, state=state, copies=copies, ch=rep))
    P = {(d["wp"], d["tg"]): d for d in pending}
    # IPC reading: Pf-block wells, Cy5
    ipc = []
    for d in pending:
        if d["tg"] != "Pf": continue
        nm = d["name"]; ict = None
        if d["task"] == "UNKNOWN" or nm == "Neg_Ctl":
            ict = rng.normal(IPC_MEAN, IPC_SD)
        ipc.append(dict(r=d["r"], c=d["c"], wp=d["wp"], name=nm, task=d["task"], tg="IPC", rep="Cy5", qty=None,
                        ct=ict, state="IPC_POS" if ict else "IPC_NEG", copies=0.0, ch="Cy5"))
    IPC = {d["wp"]: d for d in ipc}
    # ---- apply per-plate edits ----
    for fn in edits.values(): fn(P, IPC)
    # ---- build tables ----
    allw = pending + ipc
    allw.sort(key=lambda d: (well_index[(d["r"], d["c"])], 0 if d["tg"] != "IPC" else 1))
    # fits per target
    fit = {}
    for t in ("Pf", "Pm", "Po"):
        xs, ys = [], []
        for d in pending:
            if d["tg"] == t and d["task"] == "STANDARD" and d["ct"] is not None:
                xs.append(math.log10(d["qty"])); ys.append(d["ct"])
        m, b = np.polyfit(xs, ys, 1)
        r2 = np.corrcoef(xs, ys)[0, 1]**2
        fit[t] = dict(slope=m, icpt=b, r2=r2, eff=(10**(-1/m)-1)*100)
    # replicate means by (sample, target)
    grp = {}
    for d in allw:
        if d["ct"] is not None: grp.setdefault((d["name"], d["tg"]), []).append(d["ct"])
    sample_rows = []
    for d in allw:
        wi = well_index[(d["r"], d["c"])]
        t = d["tg"]; f = fit.get(t)
        if d["ct"] is None:
            ctv, amp = "Undetermined", "No Amp"
        else:
            ctv = d["ct"]; amp = "Amp"
        if d.get("force_status"): amp = d["force_status"]
        if d.get("noamp_with_ct"): ctv = d["noamp_with_ct"]; amp = "No Amp"
        cm = np.mean(grp[(d["name"], t)]) if (d["name"], t) in grp else None
        csd = float(np.std(grp[(d["name"], t)], ddof=1)) if (d["name"], t) in grp and len(grp[(d["name"], t)]) > 1 else None
        std = d["task"] == "STANDARD"
        conf = 0.99 if amp == "Amp" else (0.0 if d.get("noamp_with_ct") else 0)
        res.append([wi, d["wp"], False, d["name"], t, d["task"], d["rep"], "NFQ-MGB", ctv, cm, csd,
                    d["qty"] if std else None, d["qty"] if std else None, 0.1 if std else None,
                    round(f["icpt"], 2) if (f and t != "IPC" and d["task"] in ("STANDARD", "NTC")) else None,
                    round(f["r2"], 3) if (f and d["task"] in ("STANDARD", "NTC")) else None,
                    round(f["slope"], 3) if (f and d["task"] in ("STANDARD", "NTC")) else None,
                    round(f["eff"], 1) if (f and d["task"] in ("STANDARD", "NTC")) else None,
                    True, THRESH[d["rep"]], True, 3, (int(round(ctv)) + 3 if ctv != "Undetermined" else 44), amp, None,
                    conf, "N", "N", "N", "N", "N"])
        setup.append([wi, d["wp"], d["name"], "RGB(0,0,0)", None, None, t, "RGB(0,0,0)", d["task"], d["rep"],
                      "NFQ-MGB", d["qty"] if std else None, None])
        ctn = None if ctv == "Undetermined" else ctv
        cyc, rn, drn = curve(ctn, d["rep"], amp == "Amp" or d.get("noamp_with_ct") is not None)
        for k in range(N_CYC): amp_rows.append([wi, d["wp"], int(cyc[k]), t, float(rn[k]), float(drn[k])])
        truth_rows.append(dict(plate=pid, well=d["wp"], target=t, sample_name=d["name"], task=d["task"],
                               true_copies=d["copies"], true_ct=(None if d["ct"] is None else d["ct"]),
                               truth_state=d["state"], failure_ids=";".join(d.get("fids", []))))
    return dict(res=res, setup=setup, amp=amp_rows, truth=truth_rows, fit=fit)

# ---------------- failure edits ----------------
def tag(d, fid): d.setdefault("fids", []).append(fid)

def ed_R01(P, I):
    for (wp, tg), d in P.items():
        if d["name"] == "SYN_020" and tg == "Pf": tag(d, "F03b")
def ed_R02(P, I):   # F03a outlier standard replicate; Neg_Ctl host cross reactivity Po
    d = P[("D2", "Pf")] if ("D2", "Pf") in P else None
    d = P[("D2", "Pf")]; d["ct"] += 1.9; tag(d, "F03a")
def ed_R03(P, I):   # inhibition on SYN_013 (neg) and SYN_014 (pos); Neg_Ctl IPC dead (F06)
    for wp, d in list(I.items()):
        if d["name"] in ("SYN_013", "SYN_014"):
            d["ct"] = IPC_CT_MAX + 3.5 if d["name"] == "SYN_013" else IPC_CT_MAX + 1.2; tag(d, "F01")
    for (wp, tg), d in P.items():
        if d["name"] == "SYN_014" and tg == "Pf" and d["ct"] is not None: d["ct"] += 2.5; tag(d, "F01b")
        if d["name"] == "SYN_013": tag(d, "F01a")
    for wp, d in I.items():
        if d["name"] == "Neg_Ctl" and wp == "H2": d["ct"] = None; tag(d, "F06")
def ed_R04(P, I):   # F02 contamination: NTC_Pf wells + ExB_Pm
    d = P[("A3", "Pf")]; d["ct"] = 34.2; d["state"] = "CONTAM"; tag(d, "F02a")
    d = P[("C7", "Pm")]; d["ct"] = 36.6; d["state"] = "CONTAM"; tag(d, "F02b")
    for wp in ("A3",):
        pass
def ed_R05(P, I):   # F04 failed Pm standard curve (compressed slope + noisy low end)
    for lvl, (wp1, wp2) in enumerate([("A5", "A6"), ("B5", "B6"), ("C5", "C6"), ("D5", "D6"), ("E5", "E6"), ("F5", "F6")]):
        for wp in (wp1, wp2):
            d = P[(wp, "Pm")]
            if lvl >= 2:
                d["ct"] = INTERCEPT + (-2.55)*math.log10(d["qty"]) + (0.4 if lvl >= 4 else 0) + rng.normal(0, 0.55 if lvl >= 4 else 0.2)
            tag(d, "F04")
    for (wp, tg), d in P.items():
        if d["name"] == "SYN_020" and tg == "Pf": d["ct"] = None; d["state"] = "NEG_dropout"; tag(d, "F03b")
def ed_R06(P, I):   # F05 positive control dropout Po; Neg_Ctl cross-reactive Po
    for wp in ("G9", "H9"):
        d = P[(wp, "Po")]
        if wp == "H9": d["ct"] = None; d["state"] = "POS_DROP"; tag(d, "F05")
    P[("G10", "Po")]["ct"] = 37.4; P[("G10", "Po")]["state"] = "HOST_XR"; tag(P[("G10", "Po")], "F07")

edits = {"R01": {"a": ed_R01}, "R02": {"a": ed_R02}, "R03": {"a": ed_R03}, "R04": {"a": ed_R04},
         "R05": {"a": ed_R05}, "R06": {"a": ed_R06}}

def preamble(pid):
    keys = ["Block Type", "Calibration Background performed", "Chemistry", "Experiment Comment", "Experiment Name",
            "Experiment Type", "Instrument Serial Number", "Instrument Type", "Quantification Cycle Method",
            "Signal Smoothing On", "Stage/ Cycle where Ct Analysis is performed", "Passive Reference", "User Name"]
    vals = ["96-Well 0.2-mL Block", "SYNTHETIC", "TAQMAN", "SYNTHETIC DATA - NOT A REAL EXPERIMENT", f"SYNTHETIC_Plas_18S_{pid}",
            "Standard Curve", "SYNTHETIC-000", "QuantStudio(TM) 5 System (SYNTHETIC)", "Ct", "true", "Stage2, Step2", "ROX", "synthetic"]
    return list(zip(keys, vals))

H_SETUP = ["Well", "Well Position", "Sample Name", "Sample Color", "Biogroup Name", "Biogroup Color", "Target Name", "Target Color", "Task", "Reporter", "Quencher", "Quantity", "Comments"]
H_AMP = ["Well", "Well Position", "Cycle", "Target Name", "Rn", "Delta Rn"]
H_RES = ["Well", "Well Position", "Omit", "Sample Name", "Target Name", "Task", "Reporter", "Quencher", "CT", "Ct Mean", "Ct SD", "Quantity", "Quantity Mean", "Quantity SD", "Y-Intercept", "R(superscript 2)", "Slope", "Efficiency", "Automatic Ct Threshold", "Ct Threshold", "Automatic Baseline", "Baseline Start", "Baseline End", "Amp Status", "Comments", "Cq Conf", "HIGHSD", "DRNMIN", "THOLDFAIL", "CQCONF", "EXPFAIL"]

def write_xlsx(pid, pl):
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    for title, hdr, rows in (("Sample Setup", H_SETUP, pl["setup"]), ("Amplification Data", H_AMP, pl["amp"]), ("Results", H_RES, pl["res"])):
        ws = wb.create_sheet(title)
        for i, (k, v) in enumerate(preamble(pid), 1): ws.cell(i, 1, k); ws.cell(i, 2, v)
        for j, h in enumerate(hdr, 1): ws.cell(47, j, h)
        for i, r in enumerate(rows, 48):
            for j, v in enumerate(r, 1):
                if isinstance(v, (np.floating, np.integer)): v = v.item()
                ws.cell(i, j, v)
    wb.save(OUT/"plates"/f"SYNTHETIC_18S_qPCR_{pid}.xlsx")

alltruth, fits = [], []
for pid in plates:
    pl = build_plate(pid, assign[pid], edits=edits[pid]); write_xlsx(pid, pl)
    alltruth += pl["truth"]
    for t, f in pl["fit"].items(): fits.append(dict(plate=pid, target=t, **{k: round(float(v), 9) for k, v in f.items()}))

# ---------------- V01 specificity plate: same routine layout, sample slots = defined templates ----------------
V = {"V01_s1": ("Pf gDNA high (1e5)", dict(Pf=1e5)), "V01_s2": ("Pf in mosquito gDNA (1e3)", dict(Pf=1e3)),
     "V01_s3": ("Pm gDNA", dict(Pm=3e4)), "V01_s4": ("Po gDNA", dict(Po=3e4)), "V01_s5": ("human gDNA", {})}
vs = []
for k, (lab, d) in V.items():
    nm = k.replace("V01_s", "VAL_0"); vs.append(nm)
    S.loc[nm, ["true_copies_Pf", "true_copies_Pm", "true_copies_Po"]] = [d.get("Pf", 0), d.get("Pm", 0), d.get("Po", 0)]
vs += ["VAL_06"] + [f"VAL_{i:02d}" for i in range(7, 13)]
for n in vs:
    if n not in S.index: S.loc[n, ["true_copies_Pf", "true_copies_Pm", "true_copies_Po"]] = [0, 0, 0]
def ed_V01(P, I):   # F08 Pf->Pm VIC bleed in the high-Pf wells
    for wp in P:
        pass
    for (wp, tg), d in P.items():
        if tg == "Pm" and d["name"] in ("VAL_01", "VAL_02"):
            d["ct"] = 33.5 if d["name"] == "VAL_01" else None; d["state"] = "BLEED" if d["ct"] else "NEG"; tag(d, "F08")
    for wp, d in I.items():
        if d["name"] == "VAL_05" and wp: pass
    for wp, d in I.items():
        if d["name"] in ("VAL_01", "VAL_03", "VAL_04", "VAL_05") : d["ct"] = None
pl = build_plate("V01", vs[:12], klass="validation", edits={"a": ed_V01}); write_xlsx("V01", pl)
alltruth += pl["truth"]
for t, f in pl["fit"].items(): fits.append(dict(plate="V01", target=t, **{k: round(float(v), 9) for k, v in f.items()}))

# ---------------- manifests ----------------
T = pd.DataFrame(alltruth)
T.to_csv(OUT/"ground_truth"/"wells_truth.csv", index=False)
pd.DataFrame(fits).to_csv(OUT/"ground_truth"/"expected_curve_fits.csv", index=False)
# expected sample-level calls under plan v2.1 s9 (POS Ct<=40 regardless of IPC; NEG needs IPC pass; INVALID otherwise)
rows = []
for (pid, nm), g in T[(T.task == "UNKNOWN") | (T.sample_name.str.startswith("VAL_"))].groupby(["plate", "sample_name"]):
    ipc = g[g.target == "IPC"].true_ct.iloc[0] if (g.target == "IPC").any() else None
    ipc_pass = ipc is not None and not pd.isna(ipc) and ipc <= IPC_CT_MAX
    for tg in ("Pf", "Pm", "Po"):
        w = g[g.target == tg].iloc[0]
        pos = not pd.isna(w.true_ct) and w.true_ct <= POSITIVE_CT_MAX
        call = "POS" if pos else ("NEG" if ipc_pass else "INVALID")
        rows.append(dict(plate=pid, sample_name=nm, target=tg, plan_v21_call=call, true_ct=w.true_ct,
                         ipc_ct=ipc, ipc_pass=ipc_pass, true_copies=w.true_copies, truth_state=w.truth_state,
                         failure_ids=";".join(sorted(set(f for f in ";".join(g.failure_ids).split(";") if f)))))
ec = pd.DataFrame(rows)
WITHHOLD = {("R05", "Pm"): "failed standard curve", ("R04", "Pf"): "NTC contamination", ("R04", "Pm"): "extraction-blank contamination", ("R06", "Po"): "positive-control dropout + host cross-reactivity"}
ec["plate_target_should_be_withheld"] = [WITHHOLD.get((a, b), "") for a, b in zip(ec.plate, ec.target)]
ec.to_csv(OUT/"ground_truth"/"expected_calls_plan_v21.csv", index=False)
pd.DataFrame({"sample_name": spec.sample_name, "sample_code": spec.sample_code}).to_csv(OUT/"ground_truth"/"synthetic_specimen_ids.csv", index=False)
# synthetic metadata sheet in the schema of tests/data/metadata.csv
meta = pd.DataFrame({"sample_code": [n.replace("_", "") for n in S.index], "specimen_id": [f"SYN{i:05d}" for i in range(len(S))]})
meta["sample_id"] = meta.sample_code + meta.specimen_id
meta["bioclimatic_zone"] = rng.choice(["Forest", "Coastal_Savannah", "Northern_Savannah"], len(S))
meta["collection_location"] = rng.choice(["SiteA", "SiteB", "SiteC"], len(S))
meta["collection_date"] = "05/05/2024"; meta["collection_method"] = rng.choice(["LTC", "PSC"], len(S))
meta["sibling_species"] = "Anopheles_coluzzii"; meta["region"] = "SynRegion"
meta.to_csv(OUT/"ground_truth"/"synthetic_metadata.csv", index=False)
FAIL += [
 dict(failure_id="F01a", plate="R03", kind="inhibition", target="all", wells="SYN_013 (Pf block IPC)", expected_pipeline_behaviour="all three targets INVALID (negative + IPC fail)", note="IPC Ct 35.5 > 32; no parasite DNA"),
 dict(failure_id="F01b", plate="R03", kind="inhibition", target="Pf", wells="SYN_014", expected_pipeline_behaviour="Pf POS stands despite IPC fail; Pm/Po INVALID", note="Pf Ct delayed 2.5; IPC 33.2"),
 dict(failure_id="F02a", plate="R04", kind="contamination", target="Pf", wells="A3 (NTC_Pf)", expected_pipeline_behaviour="plate x Pf FAIL_pcr_reagent_contamination", note="Ct 34.2"),
 dict(failure_id="F02b", plate="R04", kind="contamination", target="Pm", wells="C7 (ExB_Pm)", expected_pipeline_behaviour="plate x Pm FAIL_extraction_contamination", note="Ct 36.6"),
 dict(failure_id="F03a", plate="R02", kind="outlier replicate", target="Pf", wells="D2 (STD4 rep2)", expected_pipeline_behaviour="curve R2/eff degrade or flagged by replicate SD; ideally flagged", note="+1.9 Ct"),
 dict(failure_id="F03b", plate="R01+R05", kind="inter-plate replicate discordance", target="Pf", wells="SYN_020", expected_pipeline_behaviour="replicate_concordance reports a POS/NEG discordant pair", note="6 copies: Poisson dropout on one plate"),
 dict(failure_id="F04", plate="R05", kind="failed standard curve", target="Pm", wells="STD3-6", expected_pipeline_behaviour="plate x Pm curve FAIL (slope/efficiency/R2); calls from this plate must be withheld", note="slope -2.55"),
 dict(failure_id="F05", plate="R06", kind="positive control dropout", target="Po", wells="H9", expected_pipeline_behaviour="FAIL_no_amplification for one Pos_Po well", note="one of two duplicates"),
 dict(failure_id="F06", plate="R03", kind="host stock degraded", target="IPC", wells="H2 (Neg_Ctl Cy5)", expected_pipeline_behaviour="IPC Neg_Ctl criterion fails", note="plan s8 criterion; pipeline has no IPC control check"),
 dict(failure_id="F07", plate="R06", kind="host cross-reactivity", target="Po", wells="G10 (Neg_Ctl Po)", expected_pipeline_behaviour="FAIL_host_cross_reactivity", note="Ct 37.4"),
 dict(failure_id="F08", plate="V01", kind="inter-assay bleed", target="Pm", wells="VAL_01 VIC", expected_pipeline_behaviour="cross_reactivity verdict not clean", note="Pf high template gives VIC Ct 33.5"),
]
(OUT/"ground_truth"/"failure_manifest.json").write_text(json.dumps(
    dict(label="SYNTHETIC - simulated data, never real", seed=PLAN["synthetic_model"]["seed"], plates=plates+["V01"], failures=FAIL), indent=2))
print("written", len(T), "well-target rows;", len(list((OUT/"plates").glob("*.xlsx"))), "plates")
