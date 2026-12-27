"""Acceptance values stay in profiles (Phase 2 plan 7.4): no threshold literal in the listed engine modules.

Each PR that implements a module under `qc/`, `calling/` or `quant/` appends it to `MODULES`.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "cqgate"
MODULES = ("qc/specificity.py",)
ALLOWED = {0, 1, 2, 10, 100}            # counts and formula constants; `-1` is the unary minus of 1


def literals(source: str) -> list[tuple[int, float]]:
    return [(node.lineno, node.value) for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Constant) and type(node.value) in (int, float) and node.value not in ALLOWED]


@pytest.mark.parametrize("module", MODULES)
def test_no_acceptance_value_is_written_in_the_engine(module):
    assert literals((SRC / module).read_text(encoding="utf-8")) == []


def test_the_scan_sees_a_threshold():
    assert literals("cap = 40\nok = cq <= 38.0\nshort = -1") == [(1, 40), (2, 38.0)]
