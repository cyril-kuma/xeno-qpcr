"""QuantStudio xlsx results export. Column names, status vocabulary and tasks are data (the .yaml beside this)."""

from __future__ import annotations

import math
import zipfile
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from ...model.errors import ConfigError, IngestIntegrityError, UnreadableInput
from ..excel import read_workbook
from .base import Capabilities, RawRun, VendorVocabulary, unpadded

name = "quantstudio_xlsx"
capabilities = Capabilities(cq=True, flags=True, curves=False, vendor_curve_stats=True, thresholds=True,
                            multicomponent=False)
DIALECT_FILE = Path(__file__).with_suffix(".yaml")


def dialect(options: dict[str, Any] | None = None) -> dict[str, Any]:
    doc = yaml.safe_load(DIALECT_FILE.read_text(encoding="utf-8"))
    for key, value in (options or {}).items():
        if key not in doc:
            raise ConfigError(f"adapter {name}: unknown option {key!r}; known: {', '.join(doc)}")
        _check_option(key, doc[key], value)
        doc[key] = {**doc[key], **value} if isinstance(doc[key], dict) else value
    missing = sorted(set(doc["required"]) - set(doc["columns"]))
    if missing:
        raise ConfigError(f"adapter {name}: required names no column: {', '.join(missing)}")
    return doc


def _check_option(where: str, default: Any, value: Any) -> None:
    """An override has the shape of what it overrides; only `tasks` may gain keys."""
    if type(value) is not type(default) or (isinstance(value, list) and not all(isinstance(v, str) for v in value)):
        raise ConfigError(f"adapter {name}: option {where!r} must be a {type(default).__name__} like the default")
    if isinstance(default, dict):
        for key, item in value.items():
            if key not in default and where != "tasks":
                raise ConfigError(f"adapter {name}: unknown option {where}.{key}; known: {', '.join(default)}")
            _check_option(f"{where}.{key}", default.get(key, next(iter(default.values()))), item)


def vocabulary(options: dict[str, Any] | None = None) -> VendorVocabulary:
    words = dialect(options)["vocabulary"]
    return VendorVocabulary(**{key: frozenset(values) for key, values in words.items()})


def sniff(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as archive:
            return f'name="{dialect()["sheet"]}"' in archive.read("xl/workbook.xml").decode("utf-8", "replace")
    except (OSError, KeyError, zipfile.BadZipFile):
        return False


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip() or None


def _well(value: Any) -> str:
    return unpadded(str(value or "").strip().upper())


class _Coercer:
    """Cells to numbers; a numeric string is accepted and counted, anything else aborts the run."""

    def __init__(self, path: Path, no_cq: set[str]):
        self.path, self.no_cq, self.count = path, no_cq, 0

    def number(self, value: Any, where: str) -> float:
        if value is None or (isinstance(value, str) and (value.strip() == "" or value.strip() in self.no_cq)):
            return math.nan
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        try:
            number = float(str(value))
        except ValueError:
            raise IngestIntegrityError(f"{self.path}: {where}: {value!r} is not a number") from None
        self.count += 1
        return number


def _flag_value(value: Any) -> bool | None:
    text = str(value).strip().lower() if value is not None else ""
    return {"true": True, "1": True, "1.0": True, "false": False, "0": False, "0.0": False}.get(text)


def read(path: Path, options: dict[str, Any]) -> RawRun:
    spec = dialect(options)
    sheets = read_workbook(Path(path))
    if spec["sheet"] not in sheets:
        raise UnreadableInput(f"{path}: no sheet {spec['sheet']!r}; sheets: {', '.join(sheets)}")
    rows = sheets[spec["sheet"]]
    columns, required = spec["columns"], {spec["columns"][k] for k in spec["required"]}
    header_at = next((i for i, row in enumerate(rows) if required <= {_text(v) for v in row}), None)
    if header_at is None:
        raise UnreadableInput(f"{path}: no header row with the columns {', '.join(sorted(required))}")
    header = {_text(v): j for j, v in enumerate(rows[header_at]) if _text(v)}
    header_keys = {key for key, title in columns.items() if title in header}
    absent = sorted(set((options or {}).get("columns", {}).values()) - set(header))
    if absent:
        raise UnreadableInput(f"{path}: adapter_options names columns the export lacks: {', '.join(absent)}")
    coerce = _Coercer(Path(path), set(spec["no_cq"]))
    out, empty = [], []
    for line, row in enumerate(rows[header_at + 1:], start=header_at + 2):
        def cell(title: str, row=row) -> Any:
            j = header.get(title)
            return row[j] if j is not None and j < len(row) else None

        if all(v is None for v in row):
            continue
        task = _text(cell(columns["task"]))
        if not (task or _text(cell(columns["sample_name"])) or _text(cell(columns["target_id"]))):
            empty.append(_well(cell(columns["well"])))       # an empty well of the block: listed, never read
            continue
        stats = {key: coerce.number(cell(title), f"row {line} {title}")
                 for key, title in spec["vendor_stats"].items() if task in spec["tasks"]
                 and spec["tasks"][task] == "standard"}
        stats = {k: v for k, v in stats.items() if not math.isnan(v)}
        auto = _flag_value(cell(columns["threshold_auto"]))
        omit = _text(cell(columns["omitted"]))
        omitted = _flag_value(omit)
        if omit is not None and omitted is None:
            raise UnreadableInput(f"{path}: row {line} {columns['omitted']}: {omit!r} is neither true nor false")
        numbers = {key: coerce.number(cell(columns[key]), f"row {line} {columns[key]}")
                   for key in ("cq_vendor", "cq_confidence", "threshold", "baseline_start", "baseline_end")}
        reporter = _text(cell(columns["reporter"])) if "reporter" in header_keys else None
        out.append({
            "reporter": reporter,
            "quantity": coerce.number(cell(columns["quantity"]), f"row {line} {columns['quantity']}"),
            "well": _well(cell(columns["well"])),
            "sample_name": _text(cell(columns["sample_name"])) or "",
            "target_id": _text(cell(columns["target_id"])) or "",
            "task": spec["tasks"].get(task, task),
            "vendor_flag": _text(cell(columns["vendor_flag"])),
            "omitted": bool(omitted),
            "threshold_mode": "unknown" if auto is None else ("auto" if auto else "manual"),
            "vendor_stats": stats or None,
            **numbers,
        })
    if not out:
        raise UnreadableInput(f"{path}: the {spec['sheet']!r} sheet has no result rows")
    frame = pd.DataFrame(out)
    frame.attrs["coerced_values"] = coerce.count
    frame.attrs["empty_wells"] = empty
    frame.attrs["experiment_name"] = _preamble(rows[:header_at], spec["preamble"]["experiment_name"])
    frame.attrs["has_quantity"] = "quantity" in header_keys
    frame.attrs["has_reporter"] = "reporter" in header_keys
    return frame


def _preamble(rows: list[list[Any]], label: str) -> str | None:
    """The value beside `label` among the lines above the header row."""
    for row in rows:
        if row and _text(row[0]) == label:
            return _text(row[1]) if len(row) > 1 else None
    return None
