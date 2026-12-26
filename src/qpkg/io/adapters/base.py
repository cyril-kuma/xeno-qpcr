"""Adapter protocol, capabilities and vendor vocabulary (design 3.3, 3.4)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, NamedTuple, Protocol

import pandas as pd

from ...model.errors import ConfigError

# One row per (well, target) with the vendor's strings preserved; run metadata is in `.attrs`.
RawRun = pd.DataFrame


def unpadded(well: str) -> str:
    """`A01` to `A1`, for one or two row letters."""
    return re.sub(r"^([A-Z]+)0+(?=[0-9])", r"\1", well)


class Capabilities(NamedTuple):
    cq: bool
    flags: bool
    curves: bool
    vendor_curve_stats: bool
    thresholds: bool
    multicomponent: bool


class VendorVocabulary(NamedTuple):
    """Which vendor strings are which well-state evidence; `flags` is False for formats without a status column."""

    amplified: frozenset[str]
    no_amplification: frozenset[str]
    inconclusive: frozenset[str]
    flags: bool = True


class Adapter(Protocol):
    name: str
    capabilities: Capabilities

    def sniff(self, path: Path) -> bool: ...

    def read(self, path: Path, options: dict[str, Any]) -> RawRun: ...

    def vocabulary(self, options: dict[str, Any] | None = None) -> VendorVocabulary: ...


def get_adapter(name: str) -> Adapter:
    from . import quantstudio_xlsx

    adapters = {quantstudio_xlsx.name: quantstudio_xlsx}
    if name not in adapters:
        raise ConfigError(f"adapter {name!r} is not available; available: {', '.join(adapters)}")
    return adapters[name]
