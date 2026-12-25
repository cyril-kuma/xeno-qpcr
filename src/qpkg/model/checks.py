"""Schema validation of one instance against a schema of this package."""

from __future__ import annotations

import datetime as dt
import re
from functools import cache
from typing import Any

import jsonschema

from .schema_defs import build_schema

_RFC3339 = re.compile(r"\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]\d{2}:\d{2})")
_FORMATS = jsonschema.FormatChecker()


@_FORMATS.checks("date-time", raises=ValueError)
def _date_time(value: Any) -> bool:
    if not isinstance(value, str):
        return True
    return bool(_RFC3339.fullmatch(value) and dt.datetime.fromisoformat(value.upper()))


@cache
def _validator(name: str) -> jsonschema.Draft202012Validator:
    return jsonschema.Draft202012Validator(build_schema(name), format_checker=_FORMATS)


def schema_errors(name: str, instance: Any, where: str = "") -> list[str]:
    """Every violation of schema `name`, as readable lines prefixed with `where`."""
    errors = sorted(_validator(name).iter_errors(instance), key=lambda e: [str(p) for p in e.absolute_path])
    prefix = f"{where}: " if where else ""
    return [f"{prefix}{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in errors]
