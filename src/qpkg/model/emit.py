"""Write and compare the committed JSON Schemas (`qpkg schema emit`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .schema_defs import SCHEMA_NAMES, build_schema

SUFFIX = ".schema.json"


def default_schema_dir() -> Path:
    """The committed schema directory inside the package source tree."""
    return Path(__file__).resolve().parent.parent / "schemas"


def render(schema: dict[str, Any]) -> str:
    """Canonical serialisation: stable key order, 2-space indent, trailing newline."""
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"


def emit(out_dir: Path | None = None) -> list[Path]:
    """Write every schema to `out_dir` (default: the committed directory); return the files written."""
    target = Path(out_dir) if out_dir is not None else default_schema_dir()
    target.mkdir(parents=True, exist_ok=True)
    written = []
    for name in SCHEMA_NAMES:
        path = target / f"{name}{SUFFIX}"
        path.write_text(render(build_schema(name)), encoding="utf-8")
        written.append(path)
    return written
