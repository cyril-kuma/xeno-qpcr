"""Write and compare the committed JSON Schemas (`cqgate schema emit`)."""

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


def stale(out_dir: Path | None = None) -> list[str]:
    """The differences between a schema directory (default: the committed one) and the model."""
    target = Path(out_dir) if out_dir is not None else default_schema_dir()
    wanted = {f"{name}{SUFFIX}": render(build_schema(name)) for name in SCHEMA_NAMES}
    found = {p.name for p in target.glob(f"*{SUFFIX}")}
    problems = [f"{name}: not a schema of the model" for name in sorted(found - set(wanted))]
    for name, text in wanted.items():
        if name not in found:
            problems.append(f"{name}: missing")
        elif (target / name).read_text(encoding="utf-8") != text:
            problems.append(f"{name}: differs from the model")
    return problems
