"""Curve fit, replicate dispersion, positive-control trend, run_mean_sd window and vendor cross-check (PR-C2).

Three references, none sharing code with the package: the committed oracle expectations, the generator's ground
truth, and hand-computed truth tables. Every limit used here is illustrative.
"""

from __future__ import annotations

import copy
import importlib.util
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from cqgate.cli.pipeline import ingest, load
from cqgate.model import registry
from cqgate.model.tables import write_table
from cqgate.qc.dispersion import evaluate_dispersion
from cqgate.qc.evaluation import context
from cqgate.qc.standard_curve import evaluate_curve_fit, fit
from cqgate.qc.standard_curve import fit_curves as curves_of
from cqgate.qc.student_t import central_probability, critical_value
from cqgate.qc.trend import evaluate_trend, flagged_plates
from cqgate.qc.vendor_crosscheck import evaluate_vendor_crosscheck
from cqgate.qc.verdicts import evaluate as verdict_table
from cqgate.qc.window import run_mean_sd

from ._support import REPO, VARIANTS, assert_curves_match, compile_config, oracle, plates_for

CHECKS = ("curve_fit", "replicate_dispersion", "vendor_crosscheck", "positive_control_trend")
ALL_VARIANTS = sorted(p.name for p in VARIANTS.iterdir() if (p / "variant.json").is_file())


@pytest.fixture(scope="module")
def loaded(tmp_path_factory):
    """(experiment, observations, design) of a variant, compiled and ingested once."""
    held = {}

    def get(variant: str):
        if variant not in held:
            exp = load(compile_config(variant, tmp_path_factory.mktemp("cfg")))
            result = ingest(exp)
            held[variant] = exp, result.validated.frame, result.design.frame
        return held[variant]

    return get


def with_rules(exp, change):
    rules = copy.deepcopy(exp.rules)
    change(rules)
    return exp.model_copy(update={"rules": rules})


def evaluate(exp, obs, design=None, checks=CHECKS) -> list[dict]:
    """The rows of `checks` in the verdict table the engine builds."""
    frame = verdict_table(SimpleNamespace(frame=obs), exp.rules, exp).frame
    return frame[frame.check_id.isin(checks)].to_dict("records")


def fit_curves(exp, obs, design=None) -> pd.DataFrame:
    return curves_of(context(SimpleNamespace(frame=obs), exp.rules, exp))


def only(check: str):
    return lambda exp, obs, design=None: evaluate(exp, obs, checks=(check,))


curve_rows, dispersion_rows = only("curve_fit"), only("replicate_dispersion")
vendor_rows, trend_rows = only("vendor_crosscheck"), only("positive_control_trend")


def table(rows: list[dict]) -> set[tuple]:
    return {(r["scope"].get("plate_id", "*"), r["scope"]["target_id"], r["check_id"], r["status"], r["on_fail"],
             r["reason_code"], ";".join(r["evidence_wells"])) for r in rows}


def expected_table(frame: pd.DataFrame) -> set[tuple]:
    mine = frame[frame.check_id.isin(CHECKS)].astype(object).fillna("")
    return {(r.plate_id, r.target_id, r.check_id, r.status, r.on_fail, r.reason_code, r.evidence_wells)
            for r in mine.itertuples()}


# ------------------------------------------------------------------------------- parity with oracle and truth

@pytest.mark.parametrize("variant", ALL_VARIANTS)
def test_verdicts_and_curves_equal_the_oracle(loaded, variant):
    exp, obs, design = loaded(variant)
    rows = evaluate(exp, obs, design)
    want = expected_table(oracle(variant, "verdicts"))
    assert table(rows) == want
    curves = fit_curves(exp, obs, design)
    if not (oracle(variant, "curve_fits").empty and curves.empty):
        assert_curves_match(curves.astype({"slope": float, "intercept": float, "r2": float,
                                           "efficiency_pct": float}), variant)
        merged = oracle(variant, "curve_fits").merge(curves, on=["plate_id", "target_id"], suffixes=("_want", ""))
        assert len(merged) == len(curves)
        assert (merged.n_points == merged.n_points_want).all()
        for name, within in (("slope", 0.005), ("intercept", 0.05), ("r2", 0.0005), ("efficiency_pct", 0.1)):
            assert ((merged[name].astype(float) - merged[f"{name}_want"]).abs() <= within).all(), name


def test_the_outlier_and_the_failed_curve_of_syn_core(loaded):
    """T-F03a and T-F04 as far as this stage reaches (the gate and the calls come later)."""
    exp, obs, design = loaded("syn-core")
    rows = {(r["scope"]["plate_id"], r["scope"]["target_id"], r["check_id"]): r for r in evaluate(exp, obs, design)}
    outlier = rows["R02", "Pf", "replicate_dispersion"]
    assert outlier["evidence_wells"] == ["D2"] and outlier["on_fail"] == "review"
    assert outlier["observed"]["max_range_cq"] == pytest.approx(1.925, abs=1e-3)
    assert rows["R02", "Pf", "curve_fit"]["status"] == "pass"
    failed = rows["R05", "Pm", "curve_fit"]
    assert failed["observed"]["slope"] == pytest.approx(-3.9100, abs=0.005)
    assert failed["observed"]["efficiency_pct"] == pytest.approx(80.20, abs=0.1)
    assert failed["observed"]["slope_ci_low"] < failed["observed"]["slope"] < failed["observed"]["slope_ci_high"]


def test_curve_fits_table_is_schema_valid(loaded, tmp_path):
    exp, obs, design = loaded("syn-core")
    curves = fit_curves(exp, obs, design)
    assert len(curves) == 21
    write_table("curve_fit", curves, tmp_path / "curve_fits.csv")


# --------------------------------------------------------------------------------------- hand-computed tables

def test_the_fit_of_a_hand_computed_line():
    # x = 0, 1, 2 (two wells each); Cq = 30, 26.7, 23.4 exactly, +-0.1 within a level
    q = [1, 1, 10, 10, 100, 100]
    cq = [30.1, 29.9, 26.8, 26.6, 23.5, 23.3]
    got = fit(np.array(q), np.array(cq), 0.95)
    assert got["slope"] == pytest.approx(-3.3) and got["intercept"] == pytest.approx(30.0)
    # residuals +-0.1: SSE 0.06 on 4 degrees of freedom; Sxx = 4
    assert got["slope_se"] == pytest.approx((0.06 / 4 / 4) ** 0.5)
    assert got["intercept_se"] == pytest.approx((0.015 * (1 / 6 + 1 / 4)) ** 0.5)
    half = 2.776445 * got["slope_se"]                       # t(0.975, 4)
    assert got["slope_ci_low"] == pytest.approx(-3.3 - half, abs=1e-6)
    assert got["slope_ci_high"] == pytest.approx(-3.3 + half, abs=1e-6)
    assert got["efficiency_ci_low"] < got["efficiency_pct"] < got["efficiency_ci_high"]
    assert got["efficiency_ci_low"] == pytest.approx((10 ** (-1 / got["slope_ci_low"]) - 1) * 100)


def test_fit_needs_two_levels_and_a_residual_degree_of_freedom():
    assert fit(np.array([1, 10]), np.array([30.0, 26.7])) is None
    assert fit(np.array([10, 10, 10]), np.array([30.0, 30.1, 30.2])) is None
    flat = fit(np.array([1, 10, 100]), np.array([30.0, 30.0, 30.0]), 0.95)
    assert flat["r2"] is None and flat["efficiency_pct"] is None and "efficiency_ci_low" not in flat


@pytest.mark.parametrize("level", [0.5, 0.9, 0.95, 0.99])
@pytest.mark.parametrize("df", [1, 2, 3, 4, 9, 10, 30, 101])
def test_critical_value_matches_scipy(level, df):
    t = critical_value(level, df)
    assert t == pytest.approx(stats.t.ppf((1 + level) / 2, df), rel=1e-9)
    assert central_probability(t, df) == pytest.approx(level)


def test_run_mean_sd_worked_example():
    got = run_mean_sd([30.1, 30.3, 30.2, 30.0, 30.1, 33.5], 2)
    assert [w.status for w in got] == ["pass"] * 5 + ["fail"]
    assert (got[5].low, got[5].high) == pytest.approx((29.912, 30.368), abs=1e-3)
    assert (got[3].low, got[3].high) == pytest.approx((27.861, 33.819), abs=1e-3)
    # a plate that drifts as a whole inflates the SD and hides itself
    assert {w.status for w in run_mean_sd([30.1, 30.3, 30.2, 30.0, 33.0, 33.2], 2)} == {"pass"}


def test_run_mean_sd_boundaries():
    assert {w.status for w in run_mean_sd([30.1, 30.1, 30.1], 2)} == {"pass"}                # s = 0, exactly m
    assert [w.status for w in run_mean_sd([30.1, 30.1, 30.1, 30.101], 2)][-1] == "fail"
    assert [w.status for w in run_mean_sd([30.0, 30.2], 2)] == ["not_evaluable"] * 2
    # others 29, 31: m = 30, s = sqrt(2); at k = 1 a well exactly s away is inside
    assert run_mean_sd([29.0, 31.0, 30.0], 1)[2].status == "pass"


def test_trend_worked_example():
    drift = {"G01": 30.2, "G02": 30.1, "G03": 30.3, "G04": 32.4}
    assert flagged_plates({p: _f(v) for p, v in drift.items()}, 3) == ["G04"]
    assert flagged_plates({p: _f(30.1) for p in drift}, 3) == []                             # s = 0, equal means


def _f(value):
    from cqgate.qc.evaluation import exact

    return exact(value)


# ------------------------------------------------------------------------------ a noisy curve, point against CI

def noisy(exp, obs, design):
    """R01 x Pf of syn-core with alternating +-0.55 Cq on the standards: a poor but centred curve."""
    wells = design[(design.plate_id == "R01") & (design.target_id == "Pf") & (design.role == "standard")]
    x = np.log10(wells.quantity.astype(float))
    cq = 40 - 3.62 * x + np.resize([0.55, -0.55, -0.55, 0.55], len(x))
    out = obs.copy()
    for well, value in zip(wells.well, cq, strict=True):
        row = (out.plate_id == "R01") & (out.target_id == "Pf") & (out.well == well)
        out.loc[row, "cq"] = round(float(value), 3)
    return out


def pf_r01(rows):
    return next(r for r in rows if (r["plate_id"], r["target_id"]) == ("R01", "Pf"))


def test_a_noisy_curve_passes_on_its_point_estimate_with_the_interval_recorded(loaded):
    exp, obs, design = loaded("syn-core")
    obs = noisy(exp, obs, design)
    lenient = with_rules(exp, lambda r: r["qc"]["curve_fit"].update(r2_min=0.9, slope_range=[-3.75, -3.5],
                                                                    efficiency_pct_range=[85, 93]))
    row = pf_r01(curve_rows(lenient, obs, design))
    seen = row["observed"]
    assert row["status"] == "pass" and seen["confidence_level"] == 0.95
    assert seen["slope_ci_low"] < -3.75 and seen["slope_ci_high"] > -3.5       # far wider than the limits

    # the same limits shifted off the estimate but inside the interval: only the opted-in rule passes
    off = {"slope_range": [-3.5, -3.3], "efficiency_pct_range": [93, 100]}
    point = with_rules(lenient, lambda r: r["qc"]["curve_fit"].update(off))
    assert pf_r01(curve_rows(point, obs, design))["reason_code"] == "FAIL_curve_slope|FAIL_curve_efficiency"
    interval = with_rules(point, lambda r: r["qc"]["curve_fit"].update(judge_by="confidence_interval"))
    assert pf_r01(curve_rows(interval, obs, design))["status"] == "pass"
    outside = with_rules(interval, lambda r: r["qc"]["curve_fit"].update(slope_range=[-2.0, -1.9]))
    assert pf_r01(curve_rows(outside, obs, design))["reason_code"] == "FAIL_curve_slope"


# --------------------------------------------------------------------------------- per-target, absent evidence

def test_per_target_limits_override_key_by_key(loaded):
    exp, obs, design = loaded("syn-core")
    targets = [t.model_copy(update={"thresholds": {"provenance": "x", "curve_fit": {"r2_min": 0.995},
                                                   "replicate_dispersion": {"max_std_replicate_range_cq": 2.0}}})
               if t.target_id == "Pf" else t for t in exp.targets]
    own = exp.model_copy(update={"targets": targets})
    rows = {(r["scope"]["plate_id"], r["scope"]["target_id"], r["check_id"]): r for r in evaluate(own, obs, design)}
    assert rows["R02", "Pf", "curve_fit"]["reason_code"] == "FAIL_curve_r2"
    assert rows["R02", "Pf", "curve_fit"]["expected"]["slope_range"] == exp.rules["qc"]["curve_fit"]["slope_range"]
    assert rows["R02", "Pf", "replicate_dispersion"]["status"] == "pass"
    assert rows["R05", "Pm", "replicate_dispersion"]["expected"] == exp.rules["qc"]["replicate_dispersion"]


def test_oracle_and_package_agree_on_per_target_limits(loaded):
    exp, obs, design = loaded("syn-core")
    descriptor = json.loads((VARIANTS / "syn-core" / "variant.json").read_text())
    next(t for t in descriptor["targets"] if t["id"] == "Pf")["rules"] = {"r2_min": 0.995, "std_range_max": 2.0}
    theirs = oracle_module().run_oracle(descriptor, plates_for("syn-core"))["verdicts"]
    own = {"provenance": "x", "curve_fit": {"r2_min": 0.995},
           "replicate_dispersion": {"max_std_replicate_range_cq": 2.0}}
    targets = [t.model_copy(update={"thresholds": own}) if t.target_id == "Pf" else t for t in exp.targets]
    mine = table(evaluate(exp.model_copy(update={"targets": targets}), obs, design))
    assert mine == expected_table(theirs) != expected_table(oracle("syn-core", "verdicts"))


def test_a_required_check_without_evidence_still_has_its_rows(loaded):
    exp, obs, design = loaded("syn-core")
    silent = obs.copy()
    standards = design[design.role == "standard"][["plate_id", "well", "target_id"]]
    hit = silent.set_index(["plate_id", "well", "target_id"]).index.isin(standards.set_index(list(standards)).index)
    silent.loc[hit, "state"] = "no_signal"
    rows = evaluate(exp, silent, design)
    assert len(rows) == 21 * 3 and {r["status"] for r in rows} == {"not_evaluable"}


def test_nothing_is_evaluated_that_is_not_required(loaded):
    exp, obs, design = loaded("syn-core")
    none = with_rules(exp, lambda r: r["qc"].update(required_checks=[]))
    assert curve_rows(none, obs) == dispersion_rows(none, obs) == []
    assert trend_rows(none, obs) == []


def test_the_vendor_crosscheck_only_reports(loaded):
    exp, obs, design = loaded("syn-core")
    strict = with_rules(exp, lambda r: r["qc"].update(vendor_crosscheck={"slope": 0.0}))
    rows = vendor_rows(strict, obs, design)
    assert {r["on_fail"] for r in rows} == {"review"} and "fail" in {r["status"] for r in rows}
    loose = with_rules(exp, lambda r: r["qc"].pop("vendor_crosscheck"))
    rows = vendor_rows(loose, obs, design)
    assert {r["status"] for r in rows} == {"pass"} and rows[0]["observed"]["not_compared"]
    bare = vendor_rows(exp, obs.assign(vendor_stats=None), design)
    assert {r["status"] for r in bare} == {"pass"} and bare[0]["observed"] == {"vendor": None}
    # the fit is the package's own: the exported numbers never change it
    assert fit_curves(exp, obs.assign(vendor_stats=None), design).equals(fit_curves(exp, obs, design))


def test_group_by_on_a_curve_check_is_never_a_silent_pass(loaded):
    exp, obs, design = loaded("syn-core")
    grouped = with_rules(exp, lambda r: r["checks"].update(
        curve_fit={"on_fail": "withhold", "withholds": [{"group_by": "batch"}]}))
    failed = next(r for r in curve_rows(grouped, obs) if (r["plate_id"], r["target_id"]) == ("R05", "Pm"))
    assert (failed["status"], failed["reason_code"]) == ("not_evaluable", "NOT_EVALUABLE_no_group")
    assert {"scope": "this_target"} in failed["withholds"]


def test_standards_complete_reads_the_targets_own_min_levels(loaded):
    exp, obs, design = loaded("syn-core")
    targets = [t.model_copy(update={"thresholds": {"provenance": "x", "curve_fit": {"min_levels": 99}}})
               if t.target_id == "Pf" else t for t in exp.targets]
    rows = evaluate(exp.model_copy(update={"targets": targets}), obs, checks=("standards_complete",))
    assert {(r["target_id"], r["status"]) for r in rows if r["plate_id"] == "R01"} >= {("Pf", "fail"), ("Pm", "pass")}


# ------------------------------------------------------------------------- the run_mean_sd window, through the table

def run_window(exp, k_sd):
    def change(rules):
        for row in rules["expectations"]:
            if row["outcome"] == "within_window" and row["role"] == "positive":
                row["window"] = {"center": "run_mean_sd", "k_sd": k_sd}

    return with_rules(exp, change)


def positive_rows(exp, obs, targets) -> set[tuple]:
    return {r for r in table(evaluate(exp, obs, checks=("positive_control",))) if r[1] in targets}


@pytest.mark.parametrize("variant", ["syn-core", "syn-s03"])
@pytest.mark.parametrize("k_sd", [0.5, 2.0, 50.0])
def test_the_run_mean_sd_window_equals_the_oracle(loaded, variant, k_sd):
    exp, obs, design = loaded(variant)
    descriptor = json.loads((VARIANTS / variant / "variant.json").read_text())
    descriptor["rules"]["positive_window_k_sd"] = k_sd
    theirs = oracle_module().run_oracle(descriptor, plates_for(variant))["verdicts"]
    targets = {t["id"] for t in descriptor["targets"]}           # the internal control's row is another channel's
    want = theirs[(theirs.check_id == "positive_control") & theirs.target_id.isin(targets)].astype(object).fillna("")
    want = {(r.plate_id, r.target_id, r.check_id, r.status, r.on_fail, r.reason_code, r.evidence_wells)
            for r in want.itertuples()}
    assert positive_rows(run_window(exp, k_sd), obs, targets) == want


def test_the_run_mean_sd_window_k_changes_the_verdicts(loaded):
    exp, obs, design = loaded("syn-core")
    drifted = [sum(r[5] == "FAIL_positive_drift" for r in positive_rows(run_window(exp, k), obs, {"Pf", "Pm"}))
               for k in (0.5, 50.0)]
    assert drifted[0] > drifted[1]


def test_a_silent_well_and_a_short_pool_in_the_run_mean_sd_window(loaded):
    exp, obs, design = loaded("syn-core")
    positive = design[(design.role == "positive") & (design.target_id == "Pf")][["plate_id", "well"]]
    wells = list(positive.itertuples(index=False, name=None))

    def silence(which):
        out = obs.copy()
        for plate, well in which:
            out.loc[(out.plate_id == plate) & (out.well == well) & (out.target_id == "Pf"), "state"] = "no_signal"
        return out

    def pf(observations):
        rows = positive_rows(run_window(exp, 50.0), observations, {"Pf"})
        return {r[0]: (r[3], r[5], r[6]) for r in rows}

    plate, well = wells[0]
    assert pf(silence([wells[0]]))[plate] == ("fail", "FAIL_positive_no_amplification", well)
    short = pf(silence(wells[2:]))                        # two amplified wells: each has one other
    assert short[plate][:2] == ("not_evaluable", "NOT_EVALUABLE_pool")


def test_the_checks_are_registered():
    for check_id, fn in (("curve_fit", evaluate_curve_fit), ("replicate_dispersion", evaluate_dispersion),
                         ("vendor_crosscheck", evaluate_vendor_crosscheck), ("positive_control_trend", evaluate_trend)):
        assert registry.check_spec(check_id).fn is fn


def test_the_vendor_crosscheck_cannot_be_made_to_withhold(tmp_path, capsys):
    from cqgate.cli.main import run

    exp = compile_config("syn-core", tmp_path)
    rules = exp.with_name("rules.yaml")
    rules.write_text(rules.read_text().replace("\nchecks:\n", "\nchecks:\n  vendor_crosscheck: "
                                               "{on_fail: withhold, withholds: [this_target]}\n"))
    assert run(["validate", str(exp)]) == 5
    assert "vendor cross-check is informational" in capsys.readouterr().err


# ------------------------------------------------------------- profile values: oracle and package move together

def oracle_module():
    spec = importlib.util.spec_from_file_location("fixture_oracle", REPO / "fixtures" / "synthetic" / "oracle.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_both(loaded, oracle_rules: dict, change) -> set[tuple]:
    """syn-core through the oracle and the package under one changed profile; they must agree."""
    exp, obs, design = loaded("syn-core")
    descriptor = json.loads((VARIANTS / "syn-core" / "variant.json").read_text())
    descriptor["rules"].update(oracle_rules)
    theirs = oracle_module().run_oracle(descriptor, plates_for("syn-core"))["verdicts"]
    mine = table(evaluate(with_rules(exp, change), obs, design))
    assert mine == expected_table(theirs)
    return mine


def trend_rules(k):
    def change(r):
        r["qc"]["required_checks"].append("positive_control_trend")
        r["qc"]["positive_control_trend"] = {"k_sd": k}
        r["checks"]["positive_control_trend"] = {"on_fail": "review", "withholds": ["this_target"]}
    return change


@pytest.mark.parametrize("oracle_rules, change", [
    ({"r2_min": 0.995}, lambda r: r["qc"]["curve_fit"].update(r2_min=0.995)),
    ({"std_range_max": 0.4}, lambda r: r["qc"]["replicate_dispersion"].update(max_std_replicate_range_cq=0.4)),
    ({"std_range_max": 2.0}, lambda r: r["qc"]["replicate_dispersion"].update(max_std_replicate_range_cq=2.0)),
    ({"slope_range": [-3.33, -3.31]}, lambda r: r["qc"]["curve_fit"].update(slope_range=[-3.33, -3.31])),
    ({"efficiency_range_pct": [99, 101]}, lambda r: r["qc"]["curve_fit"].update(efficiency_pct_range=[99, 101])),
    ({"min_std_levels": 7}, lambda r: r["qc"]["curve_fit"].update(min_levels=7)),
    ({"curve_judge_by": "confidence_interval", "curve_confidence_level": 0.95},
     lambda r: r["qc"]["curve_fit"].update(judge_by="confidence_interval")),
], ids=["r2", "range-tight", "range-loose", "slope", "efficiency", "levels", "interval"])
def test_a_changed_limit_changes_oracle_and_package_alike(loaded, oracle_rules, change):
    baseline = expected_table(oracle("syn-core", "verdicts"))
    assert run_both(loaded, oracle_rules, change) != baseline


@pytest.mark.parametrize("k", [0.5, 50])
def test_trend_parity_with_the_oracle(loaded, k):
    rows = run_both(loaded, {"trend_k_sd": k, "trend_on_fail": "review"}, trend_rules(k))
    statuses = {r[3] for r in rows if r[2] == "positive_control_trend"}
    assert statuses == ({"fail"} if k < 1 else {"pass"})


def test_a_trend_verdict_names_the_flagged_pairs(loaded):
    exp, obs, design = loaded("syn-core")
    drifted = obs.copy()
    wells = design[(design.plate_id == "R03") & (design.target_id == "Pf") & (design.role == "positive")].well
    drifted.loc[(drifted.plate_id == "R03") & (drifted.target_id == "Pf") & drifted.well.isin(wells), "cq"] += 5
    row = next(r for r in trend_rows(with_rules(exp, trend_rules(5)), drifted, design)
               if r["scope"]["target_id"] == "Pf")
    assert row["scope"] == {"level": "run", "target_id": "Pf", "role": "positive"} and row["status"] == "fail"
    assert row["observed"]["flagged_plates"] == ["R03"]
    assert row["withholds"] == []                                                # a review item withholds nothing
    assert row["evidence_wells"] and all(w.startswith("R03:") for w in row["evidence_wells"])
    unscoped = with_rules(exp, trend_rules(5))
    unscoped.rules["checks"]["positive_control_trend"] = {"on_fail": "withhold", "withholds": []}      # names no scope
    held = next(r for r in trend_rows(unscoped, drifted, design) if r["scope"]["target_id"] == "Pf")
    assert held["withholds"] == [{"plate_id": "R03", "target_id": "Pf"}]
    two = with_rules(exp, trend_rules(5)).model_copy(update={"plates": exp.plates[:2]})
    few = trend_rows(two, drifted, design)
    assert {r["status"] for r in few} == {"not_evaluable"}
    closed = trend_rows(unscoped.model_copy(update={"plates": exp.plates[:2]}), drifted)
    pf = next(r for r in closed if r["scope"]["target_id"] == "Pf")
    assert pf["status"] == "not_evaluable"
    assert pf["withholds"] == [{"plate_id": p, "target_id": "Pf"} for p in ("R01", "R02")]
