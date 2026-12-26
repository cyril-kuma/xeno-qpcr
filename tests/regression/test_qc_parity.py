"""`qpkg qc` against the oracle's committed `expected/verdicts.csv` on every variant (both fixture kinds)."""

from __future__ import annotations

import pandas as pd
import pytest

from qpkg.model.registry import check_spec, is_known_check

from ._support import VARIANTS, Results, cli, compile_config

ALL = sorted(p.name for p in VARIANTS.iterdir() if (p / "expected" / "verdicts.csv").is_file())
# Oracle checks whose behaviour arrives with PR-C2 (curve, dispersion, vendor). Each of those
# PRs removes its ids here; `test_the_excluded_checks_have_no_behaviour_yet` fails until it does.
NOT_YET = {"curve_fit", "replicate_dispersion", "sample_dispersion", "vendor_crosscheck"}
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
    skipped = NOT_YET | (set() if "specificity" in set(mine.check_id) else {"specificity"})   # only when required
    assert comparable(mine[~mine.check_id.isin(skipped)]) == comparable(expected[~expected.check_id.isin(skipped)])


def test_a_required_check_without_behaviour_is_not_evaluable_on_every_pair(run_of):
    _, results = run_of
    mine = results.verdicts
    later = mine[mine.check_id.isin(NOT_YET)]
    assert (later.status == "not_evaluable").all()
    assert (later.reason_code == "NOT_EVALUABLE_not_implemented").all()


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
