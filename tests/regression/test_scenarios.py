"""Scenario acceptance suite of the software-test datasets (Phase 2 plan 7.5). SYNTHETIC DATA ONLY.

One test per expectation row of `fixtures/synthetic/scenarios/scenarios.json`: the fault is injected, the config set
is compiled and edited as the table says, and the stage the row names is run. A row whose engine PR has not landed
(`pending`) is a strict xfail: it must stop at `NotImplementedInPhase`, any other error is a real failure. The PR
that completes a row's chain sets its `pending` to false. `cqgate run` is never used here.

`Q01`..`Q12` are the package's scenarios; `L-1`..`L-4` guard the new engine against the four silent failures the
software test found in the legacy scripts.
"""

from __future__ import annotations

import dataclasses
import json
import re
import tempfile
from functools import cache
from pathlib import Path

import pandas as pd
import pytest

from cqgate._unimplemented import NotImplementedInPhase
from cqgate.cli.fixture import find_fixture_dir, load_tool

from ._support import cli, compile_config, plates_for, set_data_root

TOOL = load_tool(find_fixture_dir())
FAULTS = TOOL.FAULTS
BASE = FAULTS.table()["base_variant"]
SCENARIOS = FAULTS.scenarios()
NOT_EXECUTABLE = "declared but not executable yet"
_BUILT = tempfile.TemporaryDirectory(prefix="cqgate-scenarios-")


@cache
def scenario_plates(scenario_id: str) -> Path:
    out = Path(_BUILT.name) / scenario_id
    FAULTS.build(scenario_id, plates_for(BASE), out)
    return out / "plates"


def config_for(scenario_id: str, tmp_path: Path, *parts: str) -> Path:
    exp = compile_config(BASE, tmp_path)
    for part in parts:
        FAULTS.patch_config(scenario_id, exp.parent, part)
    set_data_root(exp, scenario_plates(scenario_id))
    return exp


def stage(*args: str) -> None:
    """Run a Phase 2 command; a config that names a rule feature still to land is "not implemented" too."""
    result = cli(*args)
    violations = [line for line in result.stderr.splitlines() if line.startswith("  - ")]
    if result.returncode == 5 and violations and all(NOT_EXECUTABLE in line for line in violations):
        raise NotImplementedInPhase(2, result.stderr)
    assert result.returncode == 0, result.stderr


def run_to(target: str, scenario_id: str, tmp_path: Path) -> Path:
    """Chain ingest -> qc -> gate -> call (design 7.1) up to `target` in one results folder, on one config set."""
    exp = str(config_for(scenario_id, tmp_path, "setup", "rules"))
    out = tmp_path / "results"
    stage("ingest", exp, "--out", str(out))
    stage("qc", exp, "--in", str(out))
    if target in ("gate", "calls"):
        gated = tmp_path / "gated"
        stage("gate", exp, "--in", str(out), "--out", str(gated))
        out = gated
    if target == "calls":
        stage("call", exp, "--gated", str(out), "--out", str(out))
    return out


def read(folder: Path, name: str) -> pd.DataFrame:
    return pd.read_csv(folder / f"{name}.csv", dtype=str, keep_default_na=False)


def keyed(frame: pd.DataFrame, *columns: str) -> set[tuple[str, ...]]:
    return set(frame[list(columns)].itertuples(index=False, name=None))


def check_ingest(expect: dict, scenario_id: str, tmp_path: Path) -> None:
    exp = config_for(scenario_id, tmp_path, "setup")
    out = tmp_path / "ingest"
    result = cli("ingest", str(exp), "--out", str(out))
    assert result.returncode == expect["exit"], result.stderr
    for text in expect.get("stderr", []):
        assert text in result.stderr
    for name in expect.get("absent", []):
        assert not (out / name).exists()
    if "excluded" in expect:
        rows = read(out, "observations").merge(read(out, "wells"), on=["plate_id", "well", "target_id"])
        excluded = rows[rows.state == "excluded"]
        assert keyed(excluded, "plate_id", "sample_id", "target_id") == {tuple(x) for x in expect["excluded"]}
        assert len(excluded) == len(expect["excluded"])
    if "empty_wells" in expect:
        audit = read(out, "ingest_audit").set_index("plate_id")
        for plate, count in expect["empty_wells"].items():
            assert int(audit.loc[plate, "n_empty_wells"]) == count


def check_verdicts(expect: dict, scenario_id: str, tmp_path: Path) -> None:
    verdicts = read(run_to("verdicts", scenario_id, tmp_path), "verdicts")
    failed = verdicts[verdicts.status == "fail"]
    for row in expect.get("rows", []):
        found = verdicts
        for column, value in row.items():
            found = found[found[column] == value]
        assert len(found) == 1, row
        if "group" in expect:
            assert all(text in " ".join(found.iloc[0]) for text in expect["group"].values())
    for check in expect.get("only_failing", []):
        wanted = {(r["plate_id"], r["target_id"]) for r in expect["rows"] if r["check_id"] == check}
        assert keyed(failed[failed.check_id == check], "plate_id", "target_id") == wanted
    if "covered" in expect:       # one verdict per required check for every plate x target pair
        plates = sorted(p.stem for p in scenario_plates(scenario_id).glob("*.xlsx"))
        pairs = {(p, t) for p in plates for t in ("T1", "T2", "T3")}
        for check in expect["covered"]:
            assert pairs <= keyed(verdicts[verdicts.check_id == check], "plate_id", "target_id"), check
    if "trend" in expect:         # run scope: one verdict per target that lists the flagged plates
        trend = expect["trend"]
        for target in trend["targets"]:
            found = verdicts[(verdicts.check_id == trend["check_id"]) & (verdicts.target_id == target)]
            assert len(found) == 1 and found.status.iloc[0] == "fail", target
            assert all(plate in " ".join(found.iloc[0]) for plate in trend["flagged"])


def check_gate(expect: dict, scenario_id: str, tmp_path: Path) -> None:
    gate = read(run_to("gate", scenario_id, tmp_path), "gate_decisions")
    verdicts = read(tmp_path / "results", "verdicts")
    check_of = dict(zip(verdicts.verdict_id, verdicts.check_id, strict=True))      # failing_checks holds verdict ids
    closed = {(c["plate_id"], c["target_id"]): c["failing_checks"] for c in expect["closed"]}
    assert keyed(gate[gate.gate != "open"], "plate_id", "target_id") == set(closed)
    assert len(gate) == len(list(scenario_plates(scenario_id).glob("*.xlsx"))) * 3
    for (plate, target), checks in closed.items():
        row = gate[(gate.plate_id == plate) & (gate.target_id == target)].iloc[0]
        assert row.gate == "closed" and set(checks) <= {check_of[i] for i in json.loads(row.failing_checks)}


def check_calls(expect: dict, scenario_id: str, tmp_path: Path) -> None:
    calls = read(run_to("calls", scenario_id, tmp_path), "calls")
    for row in expect.get("rows", []):
        found = calls[(calls.plate_id == row["plate_id"]) & (calls.sample_id == row["sample_id"])
                      & (calls.target_id == row["target_id"])]
        assert len(found) == 1, row
        assert found.call.iloc[0] == row["call"]
        assert row.get("replicate_flags", "") in found.replicate_flags.iloc[0]
    if "withheld" in expect:
        held = expect["withheld"]
        wanted = {(p, s, t) for p, samples in held["samples"].items() for s in samples for t in held["targets"]}
        assert keyed(calls[calls.call == "withheld"], "plate_id", "sample_id", "target_id") == wanted


CHECKERS = {"ingest": check_ingest, "verdicts": check_verdicts, "gate": check_gate, "calls": check_calls}


def _cases():
    cases = []
    for sid, scenario in SCENARIOS.items():
        for row in scenario["expect"]:
            marks = []
            if row["pending"]:
                marks = [pytest.mark.phase(2), pytest.mark.xfail(
                    strict=True, raises=NotImplementedError,
                    reason=f"{sid} {row['stage']}: needs {row['owner']}")]
            cases.append(pytest.param(sid, row, id=f"{sid}-{row['stage']}", marks=marks))
    return cases


@pytest.mark.parametrize("scenario_id, row", _cases())
def test_scenario(scenario_id, row, tmp_path):
    CHECKERS[row["stage"]](row["expect"], scenario_id, tmp_path)


# --- the configs behind the pending rows are sound today ---------------------------------------------------------

@pytest.mark.parametrize("scenario_id, features", [
    ("Q00", []), ("Q02", []), ("L-1", []), ("L-2", []), ("L-4", []),
    ("Q03", ["check_positive_control_trend"]), ("Q04", ["withholds_group_by"]),
])
def test_the_rules_of_a_scenario_are_refused_only_for_features_still_to_land(scenario_id, features, tmp_path,
                                                                             monkeypatch):
    """A feature that has become executable is accepted: the list here is the most that may be refused."""
    from cqgate.model.features import FEATURES

    exp = config_for(scenario_id, tmp_path, "setup", "rules")
    pending = [f for f in features if not FEATURES[f].executable]
    result = cli("validate", str(exp))
    assert result.returncode == (5 if pending else 0), result.stderr
    assert set(re.findall(r"feature (\w+) \(", result.stderr)) == set(pending), result.stderr
    for feature in pending:        # and nothing else is wrong with the config once the feature lands
        monkeypatch.setitem(FEATURES, feature, dataclasses.replace(FEATURES[feature], executable=True))
    result = cli("validate", str(exp))
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("scenario_id", ["Q03", "Q04"])
def test_a_fault_that_needs_qc_loads_clean_today(scenario_id, tmp_path):
    """The silent exit 0 of the software test: until the gate exists, only the notice tells it from a pass."""
    result = cli("ingest", str(config_for(scenario_id, tmp_path, "setup")), "--out", str(tmp_path / "out"))
    assert result.returncode == 0 and "QC not performed" in result.stderr
    manifest = json.loads((tmp_path / "out" / "run_manifest.json").read_text())
    assert "QC not performed" in json.dumps(manifest["notes"])
