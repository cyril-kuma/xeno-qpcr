"""`qpkg qc` against the oracle's committed `expected/verdicts.csv` on every variant (both fixture kinds)."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from qpkg.model.registry import check_spec, is_known_check

from ._support import VARIANTS, Results, assert_curves_match, cli, compile_config

ALL = sorted(p.name for p in VARIANTS.iterdir() if (p / "expected" / "verdicts.csv").is_file())
# Oracle checks with no behaviour: specificity arrives with PR-C3, which removes it here; `sample_dispersion` has no
# declared check id yet. `test_the_excluded_checks_have_no_behaviour_yet` fails until it does.
NOT_YET = {"sample_dispersion", "specificity"}
KEY = ["plate_id", "target_id", "check_id"]
COMPARED = [*KEY, "status", "on_fail", "reason_code", "evidence_wells"]


def qc_results(variant: str, root) -> Results:
    exp = compile_config(variant, root)
    out = root / "out"
    for command in (("ingest", str(exp), "--out", str(out)), ("qc", str(exp), "--in", str(out))):
        done = cli(*command)
        assert done.returncode == 0, done.stderr
    return Results(out)


def comparable(frame: pd.DataFrame) -> list[tuple]:
    frame = frame.fillna("").copy()
    frame["evidence_wells"] = frame["evidence_wells"].map(
        lambda cell: ";".join(c for c in cell.strip("[]").replace('"', "").replace(", ", ";").split(";") if c))
    return sorted(tuple(row) for row in frame[COMPARED].astype(str).itertuples(index=False))


@pytest.fixture(scope="module", params=ALL)
def run_of(request, tmp_path_factory):
    return request.param, qc_results(request.param, tmp_path_factory.mktemp("qc"))


def test_qc_equals_the_oracle_on_every_implemented_check(run_of):
    variant, results = run_of
    expected = pd.read_csv(VARIANTS / variant / "expected" / "verdicts.csv", keep_default_na=False, dtype=str)
    mine = pd.read_csv(results.root / "verdicts.csv", keep_default_na=False, dtype=str)
    assert comparable(mine[~mine.check_id.isin(NOT_YET)]) == comparable(expected[~expected.check_id.isin(NOT_YET)])


def test_a_required_check_without_behaviour_is_not_evaluable_on_every_pair(run_of):
    _, results = run_of
    mine = results.verdicts
    later = mine[mine.check_id.isin(NOT_YET)]
    assert (later.status == "not_evaluable").all()
    assert (later.reason_code == "NOT_EVALUABLE_not_implemented").all()


def test_curve_fits_and_the_vendor_comparison_as_qc_writes_them(run_of):
    variant, results = run_of
    want = pd.read_csv(VARIANTS / variant / "expected" / "curve_fits.csv")
    mine = pd.read_csv(results.root / "curve_fits.csv")
    assert len(mine) == len(want)
    if len(want):
        assert_curves_match(mine, variant)
        merged = want.merge(mine, on=["plate_id", "target_id"], suffixes=("_want", ""))
        assert len(merged) == len(want) and (merged.n_points == merged.n_points_want).all()
        for name, within in (("slope", 0.005), ("intercept", 0.05), ("r2", 0.0005), ("efficiency_pct", 0.1)):
            assert ((merged[name] - merged[f"{name}_want"]).abs() <= within).all(), name
    descriptor = json.loads((VARIANTS / variant / "variant.json").read_text())
    if any(plate.get("vendor_stats") for plate in descriptor["plates"]):        # the statistics survive the CSV
        seen = results.verdicts[results.verdicts.check_id == "vendor_crosscheck"]
        assert seen.observed.astype(str).str.contains("differences").any()


def test_ipc_flags_agree_with_the_oracle_calls(run_of):
    variant, results = run_of
    calls = pd.read_csv(VARIANTS / variant / "expected" / "calls.csv", dtype=str, keep_default_na=False)
    flags = pd.read_csv(results.root / "ipc_flags.csv", dtype=str, keep_default_na=False)
    want = {(r.plate_id, r.sample_id): r.ipc_pass for r in calls.itertuples() if r.ipc_pass}
    got = {(r.plate_id, r.sample_id): r.ipc_pass.lower() for r in flags.itertuples()}
    assert got == want


def test_the_excluded_checks_have_no_behaviour_yet():
    registered = {c for c in NOT_YET if is_known_check(c) and check_spec(c).fn is not None}
    assert registered == set()


def test_kind_two_verdicts_come_from_the_custom_control_role(tmp_path):
    results = qc_results("syn-rtq-rel", tmp_path)
    failed = results.verdicts[results.verdicts.status == "fail"]
    assert set(zip(failed.plate_id, failed.target_id, failed.check_id, strict=True)) == {
        ("Q02", "TGT", "ntc_clean"), ("Q03", "REF", "control:no_rt")}
