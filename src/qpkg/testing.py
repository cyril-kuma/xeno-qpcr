"""Helpers for the acceptance suite (design 8.3 T-LOW, 3.3): legitimate ways to build gated frames in tests.

Phase 0 ships the signatures only; Phase 1-2 implement them on top of the real gate (never around it).
"""

from __future__ import annotations

from typing import Any

from ._unimplemented import todo


def passing_verdicts() -> Any:
    """A verdict table in which every check passes, to be fed to the REAL gate."""
    return todo(2, "testing.passing_verdicts")


def gated_frame(cq: float, verdicts: Any) -> Any:
    """A one-row GatedObservations built by running the real gate on `verdicts`."""
    return todo(2, "testing.gated_frame")


def validated_observations(variant: str) -> Any:
    """ValidatedObservations of a fixture variant (produced by the real plate-map gate)."""
    return todo(1, "testing.validated_observations")


def import_graph() -> Any:
    """AST import graph of src/qpkg with `upward_edges()` and `imports_of(module)` (T-GRAPH)."""
    return todo(1, "testing.import_graph")


def metadata_view() -> Any:
    """version / licence / repository / citation as seen by pyproject, CITATION.cff, LICENSE, docs (T-META)."""
    return todo(1, "testing.metadata_view")
