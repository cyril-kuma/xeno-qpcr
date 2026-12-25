"""Entry-point discovery for adapters, QC checks, calling rules, reporters, exporters, layouts (design 3.4)."""

from __future__ import annotations

from typing import Any

from ._identity import ENTRYPOINT_GROUP_PREFIX
from ._unimplemented import todo

GROUPS = tuple(f"{ENTRYPOINT_GROUP_PREFIX}.{name}" for name in
               ("adapters", "qc_checks", "calling_rules", "reporters", "exporters", "layouts"))


def discover(group: str) -> list[Any]:
    return todo(1, f"plugin discovery for {group}")
