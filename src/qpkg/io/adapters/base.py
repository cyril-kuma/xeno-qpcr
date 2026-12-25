"""Adapter protocol and capabilities (design 3.3). Types only; concrete adapters arrive in Phase 1."""

from __future__ import annotations

from pathlib import Path
from typing import Any, NamedTuple, Protocol


class Capabilities(NamedTuple):
    cq: bool
    flags: bool
    curves: bool
    vendor_curve_stats: bool
    thresholds: bool
    multicomponent: bool


class Adapter(Protocol):
    name: str
    capabilities: Capabilities

    def sniff(self, path: Path) -> bool: ...

    def read(self, path: Path, options: dict[str, Any]) -> Any: ...

    def vocabulary(self) -> Any: ...
