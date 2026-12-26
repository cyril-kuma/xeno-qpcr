"""Structural test of "generic": no target id, control role or control sample name is spelled in code that must read
the assay design instead. The word-list test in tests/oracle (organism terms) stays; this one is independent of any
word list: the forbidden literals are collected from the committed variants' own assay designs, so a third kind of
assay is covered the day its variant is committed.

Scope: the independent oracle and the generator/driver read `descriptor["design"]`; they hold none of them. The engine
(`src/qpkg`) holds no target id, no control sample name and no lab-specific role (the design's custom roles). Its built-in
control-role vocabulary (`ntc`, `positive`, ...) is the engine's own and is not scanned for; `standard` and `sample` are
structural roles every design has.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
VARIANTS = ROOT / "fixtures" / "synthetic" / "variants"
STRUCTURAL = {"standard", "sample"}
CALL_STATES = {"positive", "negative", "invalid", "withheld"}   # the vocabulary of a call, not of a control role
MIN_ID = 2                                                       # one-letter ids collide with row letters
ORACLE_SIDE = [ROOT / "fixtures" / "synthetic" / n for n in ("oracle.py", "gen_variant.py", "tool.py")]
ENGINE = sorted((ROOT / "src" / "qpkg").rglob("*.py"))
ENGINE_BUILT_IN_ROLES = {"ntc", "extraction_blank", "positive", "negative_matrix"}


def _descriptors() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(VARIANTS.glob("*/variant.json"))]


def _vocabulary() -> tuple[set[str], set[str], set[str]]:
    """(target ids, control roles, control sample-name fragments) over every committed variant."""
    targets, roles, fragments = set(), set(), set()
    for d in _descriptors():
        targets |= {t["id"] for t in d["targets"] if len(t["id"]) >= MIN_ID} | {d["ipc"]["target_id"]}
        for c in d["design"]["controls"]:
            roles.add(c["role"])
            for text in (c["name"], c["pattern"]):
                fragments |= {f for f in re.split(r"\{[^}]*\}|[\^$]", text) if len(f) >= 3}
    return targets, roles - STRUCTURAL - CALL_STATES, fragments


def _literals(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text())
    docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                  if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef))
                  and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    return [(n.lineno, n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]


def test_the_vocabulary_is_collected_from_two_different_kinds():
    targets, roles, fragments = _vocabulary()
    kinds = {d["design"]["kind"] for d in _descriptors()}
    assert kinds >= {"detection", "relative_expression"}
    assert {"Pf", "TGT", "REF", "IPC"} <= targets and {"ntc", "no_rt"} <= roles and "NoRT_" in fragments


@pytest.mark.parametrize("path", ORACLE_SIDE, ids=lambda p: p.name)
def test_oracle_and_generator_hold_no_target_role_or_control_name(path):
    targets, roles, fragments = _vocabulary()
    hits = []
    for line, text in _literals(path):
        if text in targets | roles or any(f in text for f in fragments):
            hits.append((line, text))
    assert hits == [], f"{path.name} spells design values: {hits}"


@pytest.mark.parametrize("path", ENGINE, ids=lambda p: str(p.relative_to(ROOT / "src")))
def test_engine_holds_no_target_id_control_name_or_lab_role(path):
    targets, roles, fragments = _vocabulary()
    forbidden_roles = roles - ENGINE_BUILT_IN_ROLES
    hits = [(line, text) for line, text in _literals(path)
            if text in targets | forbidden_roles or any(f in text for f in fragments)]
    assert hits == [], f"{path.name} spells design values: {hits}"


def test_the_scan_catches_a_literal(tmp_path):
    sample = tmp_path / "x.py"
    sample.write_text('"""doc"""\nROLE = "no_rt"\nNAME = "NTC_x"\nOK = "sample"\n')
    targets, roles, fragments = _vocabulary()
    found = [t for _, t in _literals(sample) if t in targets | roles or any(f in t for f in fragments)]
    assert found == ["no_rt", "NTC_x"]
