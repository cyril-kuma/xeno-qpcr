"""Validated pandas-backed tables and the single CSV write and read points (design 2, 3.3).

Every table crossing a module boundary is validated row by row against its schema when written and when read.
Floats are rounded here and nowhere else.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .checks import schema_errors
from .errors import SchemaViolation, UnreadableInput
from .schema_defs import build_schema

FLOAT_DECIMALS = 9


def columns_of(name: str) -> list[str]:
    return list(build_schema(name)["properties"])


def _types(prop: Mapping[str, Any]) -> set[str]:
    declared = prop.get("type", [])
    return {declared} if isinstance(declared, str) else set(declared)


def _plain(value: Any) -> Any:
    """numpy scalars to python, NaN to None, floats rounded."""
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float):
        return None if math.isnan(value) else round(value, FLOAT_DECIMALS)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if value is pd.NA:
        return None
    return value


def records(name: str, frame: pd.DataFrame) -> list[dict[str, Any]]:
    """The rows of `frame` as schema instances: schema columns only, absent optional values omitted."""
    schema = build_schema(name)
    required = set(schema["required"])
    cols = [c for c in schema["properties"] if c in frame.columns]
    out = []
    for values in frame[cols].itertuples(index=False, name=None):
        row = {}
        for col, value in zip(cols, values, strict=True):
            value = _plain(value)
            kinds = _types(schema["properties"][col])
            if value is not None and "integer" in kinds and isinstance(value, float) and value.is_integer():
                value = int(value)
            if value is None and col not in required and "null" not in kinds:
                continue
            row[col] = value
        out.append(row)
    return out


def validate_table(name: str, frame: pd.DataFrame) -> list[dict[str, Any]]:
    rows = records(name, frame)
    problems: list[str] = []
    for i, row in enumerate(rows):
        problems += schema_errors(name, row, f"{name} row {i + 1}")
        if len(problems) >= 20:
            break
    if problems:
        raise SchemaViolation("\n".join(problems))
    return rows


def table_text(name: str, frame: pd.DataFrame) -> str:
    """Validate `frame` against schema `name` and serialise it exactly as `write_table` writes it."""
    rows = validate_table(name, frame)
    cols = columns_of(name)
    cells = [[json.dumps(v, sort_keys=True) if isinstance(v, (dict, list)) else v
              for v in (row.get(c) for c in cols)] for row in rows]
    return pd.DataFrame(cells, columns=cols, dtype=object).to_csv(index=False, lineterminator="\n")


def write_table(name: str, frame: pd.DataFrame, path: Path) -> Path:
    """Validate `frame` against schema `name` and write it as CSV (the only CSV write point)."""
    Path(path).write_bytes(table_text(name, frame).encode("utf-8"))
    return path


def read_csv_text(path: Path) -> pd.DataFrame:
    """A CSV with every cell as text and no NA guessing (ids such as `NA` stay ids)."""
    try:
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    except FileNotFoundError as exc:
        raise UnreadableInput(f"{path}: file not found") from exc
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as exc:
        raise UnreadableInput(f"{path}: {exc}") from exc


def parse_row(name: str, row: Mapping[str, str]) -> dict[str, Any]:
    """Type a text CSV row by the schema; an empty cell is absent (or null where null is allowed)."""
    schema = build_schema(name)
    required = set(schema["required"])
    out: dict[str, Any] = {}
    for col, text in row.items():
        kinds = _types(schema["properties"].get(col, {}))
        if text == "":
            if "null" in kinds:
                out[col] = None
            elif col in required and "string" in kinds:
                out[col] = ""
            continue
        value: Any = text
        try:
            if "integer" in kinds:
                value = int(text)
            elif "number" in kinds:
                value = float(text)
            elif "boolean" in kinds:
                value = {"True": True, "False": False, "true": True, "false": False}.get(text, text)
            elif "object" in kinds or "array" in kinds:
                value = json.loads(text)
        except ValueError:
            pass  # left as text: the schema check names the column
        out[col] = value
    return out


def read_table(name: str, path: Path) -> pd.DataFrame:
    """Read a CSV written by `write_table`, validating every row."""
    frame = read_csv_text(path)
    rows = [parse_row(name, row) for row in frame.to_dict("records")]
    problems = [p for i, row in enumerate(rows) for p in schema_errors(name, row, f"{path.name} row {i + 1}")]
    if problems:
        raise SchemaViolation("\n".join(problems[:20]))
    return pd.DataFrame(rows, columns=list(frame.columns))


class Table:
    """A DataFrame that has passed its schema; attribute access falls through to the frame."""

    schema_name: str = ""

    def __init__(self, frame: pd.DataFrame):
        self.frame = frame

    @classmethod
    def validate(cls, frame: pd.DataFrame | Iterable[Mapping[str, Any]]):
        frame = pd.DataFrame(frame).reset_index(drop=True)
        validate_table(cls.schema_name, frame)
        return cls(frame)

    def __getattr__(self, item: str) -> Any:
        if item == "frame":
            raise AttributeError(item)
        return getattr(self.frame, item)

    def __len__(self) -> int:
        return len(self.frame)


class Observations(Table):
    schema_name = "observation"


class WellDesign(Table):
    schema_name = "well"


class GateDecisions(Table):
    schema_name = "gate_decision"


class Verdicts(Table):
    """The verdict table with the digest of its CSV bytes, which overrides are bound to (design 2.9)."""

    schema_name = "verdict"

    def __init__(self, frame: pd.DataFrame, sha256: str = ""):
        super().__init__(frame)
        self.sha256 = sha256 or hashlib.sha256(table_text(self.schema_name, frame).encode("utf-8")).hexdigest()

    @classmethod
    def read(cls, path: Path) -> Verdicts:
        """A `verdicts.csv`; the digest is that of the file as it is on disk."""
        frame = read_table(cls.schema_name, path)
        return cls(frame, hashlib.sha256(Path(path).read_bytes()).hexdigest())
