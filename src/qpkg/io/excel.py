"""The single Excel reader with engine fallback (AUDIT B-04): python-calamine when installed, else openpyxl."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from ..model.errors import UnreadableInput

ENGINES = ("calamine", "openpyxl")


def default_engine() -> str:
    return "calamine" if importlib.util.find_spec("python_calamine") else "openpyxl"


def _blank(value: Any) -> Any:
    return None if value == "" else value


def read_workbook(path: Path, engine: str | None = None) -> dict[str, list[list[Any]]]:
    """sheet name -> rows of cell values from row 1; empty cells are None."""
    engine = engine or default_engine()
    if not Path(path).is_file():
        raise UnreadableInput(f"{path}: file not found")
    try:
        if engine == "calamine":
            from python_calamine import CalamineWorkbook

            book = CalamineWorkbook.from_path(str(path))
            return {name: [[_blank(v) for v in row]
                           for row in book.get_sheet_by_name(name).to_python(skip_empty_area=False)]
                    for name in book.sheet_names}
        import openpyxl

        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            return {ws.title: [[_blank(v) for v in row] for row in ws.iter_rows(values_only=True)]
                    for ws in book.worksheets}
        finally:
            book.close()
    except UnreadableInput:
        raise
    except Exception as exc:  # engine-specific exception types; every one means "cannot read this file"
        raise UnreadableInput(f"{path}: not a readable workbook ({type(exc).__name__}: {exc})") from exc
