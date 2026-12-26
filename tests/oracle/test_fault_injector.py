"""The scenario table and its seeded fault injector: determinism, only the intended cells change, and each
expected outcome is confirmed by something that is not the package. SYNTHETIC DATA ONLY.
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

REQUIRED = [f"Q{n:02d}" for n in range(13)] + [f"L-{n}" for n in range(1, 5)]
TARGETS = ["T1", "T2", "T3"]


@pytest.fixture(scope="module")
def faults(tool):
    return tool.FAULTS


@pytest.fixture(scope="module")
def base(tool, tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("base")
    return tool.build_variant(tool.FAULTS.table()["base_variant"], root)


@pytest.fixture(scope="module")
def built_scenarios(tool, base, tmp_path_factory) -> tuple[Path, dict]:
    root = tmp_path_factory.mktemp("scenarios")
    return root, tool.build_scenarios(list(tool.FAULTS.scenarios()), root, base.parent)


def _results(path: Path) -> pd.DataFrame:
    return pd.read_excel(path, sheet_name="Results", header=46, engine="openpyxl")


def _changed_cells(before: Path, after: Path) -> set[tuple[str, int, int]]:
    a, b = (openpyxl.load_workbook(p, read_only=True, data_only=True) for p in (before, after))
    changed = set()
    for name in a.sheetnames:
        rows_a, rows_b = list(a[name].iter_rows(values_only=True)), list(b[name].iter_rows(values_only=True))
        for r in range(max(len(rows_a), len(rows_b))):
            x = rows_a[r] if r < len(rows_a) else ()
            y = rows_b[r] if r < len(rows_b) else ()
            for c in range(max(len(x), len(y))):
                if (x[c] if c < len(x) else None) != (y[c] if c < len(y) else None):
                    changed.add((name, r + 1, c + 1))
    return changed


def test_the_table_names_every_scenario_once_with_an_owner_per_outcome(faults):
    ids = [s["id"] for s in faults.table()["scenarios"]]
    assert ids == REQUIRED
    for scenario in faults.scenarios().values():
        assert scenario["title"] and scenario["expect"]
        for row in scenario["expect"]:
            assert row["stage"] in ("ingest", "verdicts", "gate", "calls") and row["owner"] and row["expect"]
            assert isinstance(row["pending"], bool)


def test_every_digest_matches_the_committed_one(faults, built_scenarios):
    assert built_scenarios[1] == json.loads(faults.DIGESTS.read_text())


def test_the_same_seed_gives_the_same_digests_and_the_seed_decides_the_wells(tool, faults, base, tmp_path):
    def digest(seed: int, run: str) -> dict[str, str]:
        out = tmp_path / f"{seed}-{run}"
        changed = faults.build("Q02", base / "plates", out, seed)
        return {name: tool.content_digest(out / "plates" / name) for name in changed}

    assert digest(1, "a") == digest(1, "b")
    assert len({json.dumps(digest(seed, "c")) for seed in range(6)}) == 2     # the two no-template control wells


@pytest.mark.parametrize("scenario_id, plate, n_cells", [
    ("Q02", "D03", 4), ("Q07", "D01", None), ("Q09", "D02", None), ("Q10", "D01", 1), ("Q11", "D01", 1),
    ("Q12", "D01", 1), ("L-3", "D02", 2),
])
def test_only_the_intended_cells_change(base, built_scenarios, scenario_id, plate, n_cells):
    root, digests = built_scenarios
    assert list(digests[scenario_id]) == [f"{plate}.xlsx"]
    changed = _changed_cells(base / "plates" / f"{plate}.xlsx", root / scenario_id / "plates" / f"{plate}.xlsx")
    assert changed and {sheet for sheet, _, _ in changed} == {"Results"}
    if n_cells is not None:
        assert len(changed) == n_cells
    for name in sorted(p.name for p in (base / "plates").glob("*.xlsx") if p.stem != plate):
        assert not _changed_cells(base / "plates" / name, root / scenario_id / "plates" / name)


def test_the_faults_are_in_the_workbooks(built_scenarios):
    root, _ = built_scenarios

    def plate(sid: str, name: str) -> pd.DataFrame:
        return _results(root / sid / "plates" / f"{name}.xlsx")

    ntc = plate("Q02", "D03").query("`Sample Name` == 'NTC_T1' and `Target Name` == 'T1'")
    assert sorted(ntc["Amp Status"]) == ["Amp", "No Amp"] and 33.0 in set(ntc.CT)
    blanks = plate("Q04", "D02").query("`Sample Name`.str.startswith('ExB_') and `Amp Status` == 'Amp'")
    assert sorted(blanks["Target Name"]) == TARGETS
    assert plate("Q09", "D02").CT.pipe(pd.to_numeric, errors="coerce").max() == 43.2
    assert not plate("L-4", "D03").Task.eq("STANDARD").any()
    omitted = plate("L-2", "D02").query("Omit == True")
    assert omitted[["Sample Name", "Target Name", "CT"]].values.tolist() == [["SYN_015", "T2", 30.0]]


# --- expected outcomes, confirmed without the package ------------------------------------------------------------

def _oracle(tool, base: Path, root: Path, scenario_id: str) -> dict[str, pd.DataFrame]:
    desc = json.loads((base / "variant.json").read_text())
    return tool.ORACLE.run_oracle(desc, root / scenario_id / "plates")


@pytest.mark.parametrize("scenario_id", ["Q00", "Q02", "L-4"])
def test_the_oracle_agrees_on_the_control_verdicts(tool, faults, base, built_scenarios, scenario_id):
    scenario = faults.scenarios()[scenario_id]
    required = scenario["rules"][0]["value"]
    verdicts = _oracle(tool, base, built_scenarios[0], scenario_id)["verdicts"]
    verdicts = verdicts[verdicts.check_id.isin(required)]
    failed = verdicts[verdicts.status != "pass"]
    found = set(failed[["check_id", "plate_id", "target_id"]].itertuples(index=False, name=None))
    wanted = set()
    for row in scenario["expect"]:
        expect = row["expect"]
        if row["stage"] == "verdicts":
            wanted |= {(r["check_id"], r["plate_id"], r["target_id"]) for r in expect.get("rows", []) if r["status"] != "pass"}
    assert found == wanted


@pytest.mark.parametrize("scenario_id, built_from", [("L-1", "faulted"), ("L-1", "base"), ("L-2", "base")])
def test_the_replicate_guards_expect_what_the_oracle_calls(tool, faults, base, built_scenarios, scenario_id,
                                                           built_from):
    """L-1: the same call in either replicate order. L-2: the call of the plate before the artefact was added
    (the oracle does not read the Omit column, so it cannot judge the faulted plate)."""
    row = next(r for r in faults.scenarios()[scenario_id]["expect"] if r["stage"] == "calls")["expect"]["rows"][0]
    calls = (_oracle(tool, base, built_scenarios[0], scenario_id)["calls"] if built_from == "faulted"
             else pd.read_csv(base / "expected" / "calls.csv"))
    found = calls[(calls.plate_id == row["plate_id"]) & (calls.sample_id == row["sample_id"])
                  & (calls.target_id == row["target_id"])]
    assert found.call.tolist() == [row["call"]]
    if "replicate_flags" in row:
        assert found.replicate_flags.tolist() == [row["replicate_flags"]]


def test_only_the_drifted_plate_stands_out_from_the_others(faults, built_scenarios):
    """Q03 by hand: the leave-one-plate-out rule of the contract (section 6) on the positive-control means."""
    scenario = faults.scenarios()["Q03"]
    k = next(op["value"]["k_sd"] for op in scenario["rules"] if op["path"] == "qc.positive_control_trend")
    plates = sorted((built_scenarios[0] / "Q03" / "plates").glob("*.xlsx"))
    for target in TARGETS:
        means = {p.stem: statistics.mean(pd.to_numeric(_results(p).query(
            "`Sample Name` == @name and `Target Name` == @target", local_dict={"name": f"Pos_{target}",
                                                                             "target": target}).CT))
            for p in plates}
        flagged = []
        for plate, mean in means.items():
            others = [m for other, m in means.items() if other != plate]
            if abs(mean - statistics.mean(others)) > k * statistics.stdev(others):
                flagged.append(plate)
        assert flagged == scenario["expect"][1]["expect"]["trend"]["flagged"], (target, means)


def test_the_extraction_batch_spans_two_plates_and_spares_one_sample_of_the_contaminated_one(faults, base):
    scenario = faults.scenarios()["Q04"]
    batch = next(op for op in scenario["setup"] if op["op"] == "batches")["members"]["E1"]
    truth = pd.read_csv(base / "ground_truth" / "wells_truth.csv")
    on_plate = {p: set(g.sample_name) for p, g in truth[truth.task == "UNKNOWN"].groupby("plate")}
    expected = next(r for r in scenario["expect"] if r["stage"] == "calls")["expect"]["withheld"]["samples"]
    assert expected == {p: sorted(names & set(batch)) for p, names in on_plate.items() if names & set(batch)}
    assert set(expected) == {"D02", "D03"} and on_plate["D02"] - set(batch)
