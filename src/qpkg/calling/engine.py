"""Calling engine: accepts GatedObservations only.

Phase 2 (design section 9). Phase 0 ships the signature only.
"""

from __future__ import annotations

from typing import Any

from .._unimplemented import todo


class GateBypassError(RuntimeError):
    """Raised when calling is handed anything but a gate-constructed GatedObservations (design 4.7, exit 8)."""


def call(gated: Any, rules: Any, curve_fits: Any, exp: Any) -> Any:
    return todo(2, "calling.engine.call")


def collapse_specimens(calls: Any, exp: Any) -> Any:
    return todo(2, "calling.engine.collapse_specimens")
