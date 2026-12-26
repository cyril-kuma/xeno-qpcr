"""The overrides file: reading it and the append behind `override add` (design 2.9).

`validate_overrides` (record and verdict-table binding) lives in `model.overrides`, where the gate can reach it.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

from ..model.errors import InvalidOverride, UnreadableInput
from ..model.overrides import validate_overrides

__all__ = ["append_override", "read_overrides", "validate_overrides"]


def read_overrides(path: Path) -> list[dict[str, Any]]:
    """The records of an overrides file; an empty file holds none."""
    try:
        records = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or []
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
        raise UnreadableInput(f"{path}: {exc}") from exc
    if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        raise InvalidOverride(f"{path}: must be a list of override records")
    # YAML reads an unquoted timestamp as a datetime
    return [{k: v.isoformat() if hasattr(v, "isoformat") else v for k, v in r.items()} for r in records]


def append_override(path: Path, record: Mapping[str, Any]) -> None:
    """Append `record` to the overrides file, leaving the text of the earlier records as it is."""
    path = Path(path)
    held = read_overrides(path) if path.is_file() else []
    if record["override_id"] in {r.get("override_id") for r in held}:
        raise InvalidOverride(f"override {record['override_id']}: the id is already used in {path}")
    text = path.read_text(encoding="utf-8").rstrip() if path.is_file() else ""
    if not held and text == "[]":
        text = ""
    text += ("\n" if text else "") + yaml.safe_dump([dict(record)], sort_keys=False, allow_unicode=True)
    try:
        appended = yaml.safe_load(text)
    except yaml.YAMLError:
        appended = None
    if appended != [*yaml.safe_load(path.read_text(encoding="utf-8") if held else "[]"), dict(record)]:
        raise InvalidOverride(f"{path}: cannot append to this file; keep the records as a block list")
    staged = path.with_name(path.name + ".tmp")
    staged.write_text(text, encoding="utf-8")
    staged.replace(path)
