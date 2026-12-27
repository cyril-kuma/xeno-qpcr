"""No acceptance value in the verdict code (Phase 2 plan 7.4): every threshold arrives through the rules.

The only numbers allowed are the counts and formula constants -1, 0, 1, 2, 10 and 100. PR-C2, PR-C3, PR-D, PR-E and
PR-F add their modules to `MODULES`.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[2] / "src" / "cqgate"
MODULES = ("qc/evaluation.py", "qc/controls.py", "qc/standards.py", "qc/ipc.py", "qc/verdicts.py", "cli/qc.py",
           "qc/rows.py", "qc/student_t.py", "qc/standard_curve.py", "qc/dispersion.py", "qc/trend.py", "qc/window.py",
           "qc/vendor_crosscheck.py")
ALLOWED = {-1, 0, 1, 2, 10, 100}


def literals(source: str) -> list[tuple[int, object]]:
    return [(node.lineno, node.value) for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Constant) and type(node.value) in (int, float, complex)
            and node.value not in ALLOWED]


def test_the_check_sees_a_literal():
    assert literals("if cq > 38:\n    x = 1.5") == [(1, 38), (2, 1.5)]


@pytest.mark.parametrize("module", MODULES)
def test_no_numeric_acceptance_literal(module):
    assert literals((SOURCE / module).read_text(encoding="utf-8")) == []
