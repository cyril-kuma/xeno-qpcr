"""The ONLY constructor of GatedObservations (design 3.3, 4.7).

Phase 2 (design section 9). Phase 0 ships the signature only.
"""

from __future__ import annotations

from typing import Any

from .._unimplemented import todo


class GatedObservations:
    """Observations that have passed the gate; only `apply_gate` may construct it (design 3.3)."""

    def __init__(self, frame: Any = None, _token: Any = None) -> None:
        todo(2, "qc.gate.GatedObservations")


def apply_gate(validated: Any, verdicts: Any, rules: Any, overrides: Any = ()) -> Any:
    return todo(2, "qc.gate.apply_gate")
