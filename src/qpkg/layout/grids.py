"""Plate geometry: well names on any grid up to 32 rows (A..Z, AA..AF)."""

from __future__ import annotations

import re

ROW_LETTERS = (*"ABCDEFGHIJKLMNOPQRSTUVWXYZ", *("A" + letter for letter in "ABCDEF"))
_WELL = re.compile(r"^([A-Z]|A[A-F])0*([1-9][0-9]?|100)$")


def well_name(row: int, col: int) -> str:
    """Zero-based (row, col) to `A1`."""
    return f"{ROW_LETTERS[row]}{col + 1}"


def position(well: str) -> tuple[int, int]:
    match = _WELL.match(well)
    if not match:
        raise ValueError(f"not a well name: {well!r}")
    return ROW_LETTERS.index(match[1]), int(match[2]) - 1


def grid(rows: int, cols: int) -> list[str]:
    return [well_name(r, c) for r in range(rows) for c in range(cols)]
