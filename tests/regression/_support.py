"""Shared support for the acceptance stubs (design section 8).

Every acceptance test is a strict xfail until the phase named in `acceptance(...)` converts it. A stub fails
for exactly one reason in Phase 0: the package entry point it calls raises `NotImplementedInPhase`. The
`raises=` filter on the xfail mark means any OTHER error (a typo in an assertion, a missing fixture) is a
real failure, so the suite is red for the right reasons only.

`Results` is the adaptor between the package's output directory and the assertions; the Phase 2 builder may
adapt the adaptor (column spelling), not the assertions, which transcribe the exact expectations of 8.3-8.5.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml

from cqgate._unimplemented import NotImplementedInPhase
from cqgate.cli.main import main, run

REPO = Path(__file__).resolve().parents[2]
VARIANTS = REPO / "fixtures" / "synthetic" / "variants"
LATER_ARTIFACTS = {"report.md": 3, "figure_data.csv": 3}


def acceptance(test_id: str, phase: int, *, needs: str = "",
               raises: type[Exception] = NotImplementedError) -> Callable:
    """Mark a test as the executable form of design test id `test_id`, converted in `phase`."""
    def deco(fn):
        fn = pytest.mark.xfail(strict=True, raises=raises,
                               reason=f"{test_id}: converted to a passing test in Phase {phase}"
                                       + (f" (needs {needs})" if needs else ""))(fn)
        fn = pytest.mark.phase(phase)(fn)
        fn.acceptance_id = test_id
        return fn
    return deco


def converted(test_id: str, phase: int) -> Callable:
    """A design test that now passes: keeps its id and phase for the registry, without the xfail."""
    def deco(fn):
        fn = pytest.mark.phase(phase)(fn)
        fn.acceptance_id = test_id
        return fn
    return deco


@dataclass
class CliResult:
    returncode: int
    stderr: str


def cli(*args: str) -> CliResult:
    """Run `cqgate <args>` in-process (so a NotImplementedInPhase surfaces as the stubs expect)."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        code = run(list(args))
    return CliResult(code, err.getvalue())


def codes(cell: Any) -> list[str]:
    """Split a list-valued CSV cell ("a;b", "a|b", "['a', 'b']") into its items."""
    if cell is None or (isinstance(cell, float) and pd.isna(cell)) or cell == "":
        return []
    return [p for p in re.split(r"[;|,\s\[\]'\"]+", str(cell)) if p]


@dataclass
class Results:
    """Lazy view over one `cqgate run` (or `cqgate ingest`) output directory."""
    root: Path

    @property
    def exp(self) -> Path:
        return self.root.parent / "config" / "experiment.yaml"

    def table(self, name: str) -> pd.DataFrame:
        return pd.read_csv(self.root / f"{name}.csv")

    @property
    def calls(self) -> pd.DataFrame:
        return self.table("calls")

    @property
    def verdicts(self) -> pd.DataFrame:
        return self.table("verdicts")

    @property
    def gate(self) -> pd.DataFrame:
        return self.table("gate_decisions")

    @property
    def curves(self) -> pd.DataFrame:
        return self.table("curve_fits")

    @property
    def rerun(self) -> pd.DataFrame:
        frame = self.table("rerun_list")
        return frame[frame.section == "withheld"]

    @property
    def pairs(self) -> pd.DataFrame:
        return self.table("replicate_pairs")

    @property
    def specimens(self) -> pd.DataFrame:
        return self.table("specimen_results")

    @property
    def verdict_table_sha256(self) -> str:
        return hashlib.sha256((self.root / "verdicts.csv").read_bytes()).hexdigest()

    @property
    def manifest(self) -> dict:
        return json.loads((self.root / "run_manifest.json").read_text())

    def text(self, name: str) -> str:
        if name in LATER_ARTIFACTS and not (self.root / name).exists():
            raise NotImplementedInPhase(LATER_ARTIFACTS[name], name)
        return (self.root / name).read_text(encoding="utf-8")

    def all_output_text(self) -> str:
        return "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in sorted(self.root.rglob("*"))
                         if p.is_file())

    def verdict(self, check_id: str, plate: str, target: str, status: str | None = None) -> pd.DataFrame:
        v = self.verdicts
        v = v[(v.check_id == check_id) & (v.plate_id == plate) & (v.target_id == target)]
        return v if status is None else v[v.status == status]

    def gate_of(self, plate: str, target: str) -> str:
        g = self.gate
        return str(g[(g.plate_id == plate) & (g.target_id == target)].gate.iloc[0])


_PLATES = tempfile.TemporaryDirectory(prefix="cqgate-fixture-plates-")


def plates_for(variant: str) -> Path:
    """Build (once per session) the plate workbooks of `variant` with the real `fixture generate` tooling."""
    root = Path(_PLATES.name)
    if not (root / variant / "plates").exists():
        from cqgate.cli.fixture import find_fixture_dir, load_tool

        load_tool(find_fixture_dir()).generate(root, variants=[variant])
    return root / variant / "plates"


def compile_config(variant: str, out: Path) -> Path:
    """`cqgate plan compile` the variant's neutral plan into a config set; returns the experiment.yaml path (Phase 1)."""
    cfg = out / "config"
    main(["plan", "compile", str(VARIANTS / variant / "neutral_plan.json"), "--out", str(cfg)])
    exp = cfg / "experiment.yaml"
    set_data_root(exp, plates_for(variant))
    composition = VARIANTS / variant / "composition.csv"
    if composition.exists():
        shutil.copy(composition, cfg)
    return exp


def set_data_root(exp: Path, root: Path) -> None:
    exp.with_name("config.local.yaml").write_text(yaml.safe_dump({"data_root": str(root)}))


def run_config(exp: Path, results: Path) -> Results:
    main(["run", str(exp), "--out", str(results)])
    return Results(results)


def run_package(variant: str, out: Path, *, overrides: Path | None = None) -> Results:
    """compile the variant's plan into a config set, then `cqgate run` it (Phase 2)."""
    exp = compile_config(variant, out)
    if overrides is not None:
        doc = yaml.safe_load(exp.read_text())
        exp.write_text(yaml.safe_dump(dict(doc, overrides=str(overrides))))
    return run_config(exp, out / "results")


def ingest_package(variant: str, out: Path) -> Results:
    """compile the variant's plan into a config set, then `cqgate ingest` it (Phase 1)."""
    results = out / "ingest"
    main(["ingest", str(compile_config(variant, out)), "--out", str(results)])
    return Results(results)


def edit_workbook(variant: str, plate_file: str, tmp_path: Path, edit) -> Path:
    """Copy the plates of `variant` to tmp_path and apply `edit(Results worksheet)` to one workbook."""
    import openpyxl

    root = tmp_path / "plates"
    shutil.copytree(plates_for(variant), root)
    path = root / plate_file
    wb = openpyxl.load_workbook(path)
    edit(wb["Results"])
    wb.save(path)
    return root


def assert_curves_match(curves: pd.DataFrame, variant: str) -> None:
    """The T-CURVE tolerances of design 8.3 against the variant's ground-truth fits."""
    expected = truth(variant, "expected_curve_fits").rename(columns={"plate": "plate_id", "target": "target_id"})
    merged = expected.merge(curves, on=["plate_id", "target_id"], suffixes=("_gt", ""))
    assert len(merged) == len(expected) == len(curves)
    assert ((merged.slope - merged.slope_gt).abs() <= 0.005).all()
    assert ((merged.intercept - merged.icpt).abs() <= 0.05).all()
    assert ((merged.r2 - merged.r2_gt).abs() <= 0.0005).all()
    assert ((merged.efficiency_pct - merged.eff).abs() <= 0.1).all()


def oracle(variant: str, name: str) -> pd.DataFrame:
    """The committed oracle expectation `expected/<name>.csv` of a variant."""
    return pd.read_csv(VARIANTS / variant / "expected" / f"{name}.csv")


def truth(variant: str, name: str) -> pd.DataFrame:
    return pd.read_csv(VARIANTS / variant / "ground_truth" / f"{name}.csv")


CLOSED_PAIRS = {("R04", "Pf"), ("R04", "Pm"), ("R05", "Pm"), ("R06", "Po")}
