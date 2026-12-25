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
import io
import json
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from qpkg.cli.main import main, run

REPO = Path(__file__).resolve().parents[2]
VARIANTS = REPO / "fixtures" / "synthetic" / "variants"


def acceptance(test_id: str, phase: int) -> Callable:
    """Mark a test as the executable form of design test id `test_id`, converted in `phase`."""
    def deco(fn):
        fn = pytest.mark.xfail(strict=True, raises=NotImplementedError,
                               reason=f"{test_id}: converted to a passing test in Phase {phase}")(fn)
        fn = pytest.mark.phase(phase)(fn)
        fn.acceptance_id = test_id
        return fn
    return deco


@dataclass
class CliResult:
    returncode: int
    stderr: str


def cli(*args: str) -> CliResult:
    """Run `qpkg <args>` in-process (so a NotImplementedInPhase surfaces as the stubs expect)."""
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
    """Lazy view over one `qpkg run` output directory."""
    root: Path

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
        return self.table("rerun_list")

    @property
    def pairs(self) -> pd.DataFrame:
        return self.table("replicate_pairs")

    @property
    def specimens(self) -> pd.DataFrame:
        return self.table("specimen_results")

    @property
    def manifest(self) -> dict:
        return json.loads((self.root / "run_manifest.json").read_text())

    def text(self, name: str) -> str:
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


_PLATES = tempfile.TemporaryDirectory(prefix="qpkg-fixture-plates-")


def plates_for(variant: str) -> Path:
    """Build (once per session) the plate workbooks of `variant` with the real `fixture generate` tooling."""
    root = Path(_PLATES.name)
    if not (root / variant / "plates").exists():
        from qpkg.cli.fixture import find_fixture_dir, load_tool

        load_tool(find_fixture_dir()).generate(root, variants=[variant])
    return root / variant / "plates"


def compile_config(variant: str, out: Path) -> Path:
    """`qpkg plan compile` the variant's plan into a config set; returns the experiment.yaml path (Phase 1)."""
    cfg = out / "config"
    root = Path(_PLATES.name) / variant / "plates"      # built lazily by `plates_for`, after compile succeeds
    main(["plan", "compile", str(VARIANTS / variant / "plan.json"), "--out", str(cfg), "--data-root", str(root)])
    plates_for(variant)
    return cfg / "experiment.yaml"


def run_package(variant: str, out: Path, *, overrides: Path | None = None, extra: tuple[str, ...] = ()) -> Results:
    """compile the variant's plan into a config set, then `qpkg run` it (Phase 1+ commands)."""
    results = out / "results"
    args = ["run", str(compile_config(variant, out)), "--out", str(results), *extra]
    if overrides is not None:
        args += ["--overrides", str(overrides)]
    main(args)
    return Results(results)


def oracle(variant: str, name: str) -> pd.DataFrame:
    """The committed oracle expectation `expected/<name>.csv` of a variant."""
    return pd.read_csv(VARIANTS / variant / "expected" / f"{name}.csv")


def truth(variant: str, name: str) -> pd.DataFrame:
    return pd.read_csv(VARIANTS / variant / "ground_truth" / f"{name}.csv")


CLOSED_PAIRS = {("R04", "Pf"), ("R04", "Pm"), ("R05", "Pm"), ("R06", "Po")}
