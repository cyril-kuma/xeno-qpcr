"""Phase 0 completion criterion (d): every test id of design 8.3-8.5 exists, is collected and is a strict xfail.

The ids are transcribed from the design. A new id appearing in the design must be added here AND as a stub, so
the acceptance suite can never silently shrink.
"""

from __future__ import annotations

import ast
from pathlib import Path

REGRESSION = Path(__file__).resolve().parents[1] / "regression"

REQUIRED_IDS = {
    # 8.3 injected failures
    "T-F01a", "T-F01b", "T-F02a", "T-F02b", "T-F03a", "T-F03b", "T-F04", "T-F05", "T-F06", "T-F07", "T-F05+F07",
    "T-F08",
    # 8.3 aggregate invariants
    "T-GATE-1", "T-GATE-2", "T-CLOSED-SET", "T-INV-1", "T-IPC-0", "T-CURVE", "T-LOW",
    # 8.4 audit findings (+ the two named in its text)
    "T-S01", "T-S02", "T-S03", "T-S04", "T-S05", "T-BYPASS", "T-WORD",
    # 8.5 further tests
    "T-V01", "T-ROLE", "T-DUPID", "T-SLOT", "T-COLL", "T-V02", "T-OVR", "T-RERUN", "T-REPORT", "T-REPLICATE-AMBIG",
    "T-DET", "T-MANIFEST", "T-384", "T-DUP", "T-NOIPC", "T-RDES", "T-RDML", "T-PARITY", "T-GRAPH", "T-META",
    # A.2 export quirks
    "T-QUIRK-1", "T-QUIRK-2", "T-QUIRK-3", "T-QUIRK-4", "T-QUIRK-5",
}


def _stubs() -> list[tuple[str, int, str]]:
    found = []
    for path in sorted(REGRESSION.glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            for deco in node.decorator_list:
                if (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Name) and deco.func.id == "acceptance"):
                    test_id = ast.literal_eval(deco.args[0])
                    phase = ast.literal_eval(deco.args[1] if len(deco.args) > 1 else deco.keywords[0].value)
                    found.append((test_id, phase, node.name))
    return found


def test_every_required_id_has_a_stub():
    present = {test_id for test_id, _, _ in _stubs()}
    assert REQUIRED_IDS - present == set(), "missing acceptance stubs"
    assert present - REQUIRED_IDS == set(), "stub for an id that is not in the design transcription above"


def test_stub_names_are_unique_and_phases_valid():
    stubs = _stubs()
    names = [n for _, _, n in stubs]
    assert len(names) == len(set(names))
    assert all(1 <= phase <= 5 for _, phase, _ in stubs)


def test_xfail_is_strict_by_default(pytestconfig):
    assert pytestconfig.getini("xfail_strict") is True


def test_acceptance_marker_is_strict_and_narrow():
    """`acceptance` must expand to xfail(strict=True, raises=NotImplementedError): red for the right reason only."""
    text = (REGRESSION / "_support.py").read_text(encoding="utf-8")
    assert "strict=True" in text and "raises=NotImplementedError" in text
