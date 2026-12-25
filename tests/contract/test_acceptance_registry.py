"""Phase 0 completion criterion (d): every test id of design 8.3-8.5 exists, is collected and is a strict xfail.

The ids are transcribed from the design. A new id appearing in the design must be added here AND as a stub, so
the acceptance suite can never silently shrink.
"""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest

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


@pytest.fixture(autouse=True)
def _regression_importable(monkeypatch):
    monkeypatch.syspath_prepend(str(REGRESSION.parent))


def _stubs() -> list[tuple[str, int, str]]:
    found = []
    for path in sorted(REGRESSION.glob("test_*.py")):
        module = importlib.import_module(f"regression.{path.stem}")
        for name, fn in vars(module).items():
            if name.startswith("test_") and hasattr(fn, "acceptance_id"):
                phase = next(m.args[0] for m in fn.pytestmark if m.name == "phase")
                found.append((fn.acceptance_id, phase, name))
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
    acceptance = importlib.import_module("regression._support").acceptance

    def stub():
        pass

    marks = {m.name: m for m in acceptance("T-X", 2)(stub).pytestmark}
    assert marks["xfail"].kwargs["strict"] is True and marks["xfail"].kwargs["raises"] is NotImplementedError
    assert marks["phase"].args == (2,)


@pytest.mark.parametrize("artifact", ["report.md", "figure_data.csv"])
def test_absent_later_phase_artifact_keeps_a_stub_xfailing(artifact, tmp_path):
    results = importlib.import_module("regression._support").Results(tmp_path)
    with pytest.raises(NotImplementedError) as err:
        results.text(artifact)
    assert (err.value.phase, err.value.what) == (3, artifact)
