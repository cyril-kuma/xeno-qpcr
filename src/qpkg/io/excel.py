"""The single Excel reader with engine fallback (AUDIT B-04).

Phase 1 (design section 9). Phase 0 ships the signature only.
"""

from __future__ import annotations

from typing import Any

from .._unimplemented import todo


def read_workbook(path: Any) -> Any:
    return todo(1, "io.excel.read_workbook")
