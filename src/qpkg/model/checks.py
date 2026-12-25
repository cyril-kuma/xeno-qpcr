"""Schema validation of one instance against a schema of this package."""

from __future__ import annotations

from functools import cache
from typing import Any

import jsonschema

from .schema_defs import build_schema


@cache
def _validator(name: str) -> jsonschema.Draft202012Validator:
    return jsonschema.Draft202012Validator(build_schema(name),
                                           format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER)


def schema_errors(name: str, instance: Any, where: str = "") -> list[str]:
    """Every violation of schema `name`, as readable lines prefixed with `where`."""
    errors = sorted(_validator(name).iter_errors(instance), key=lambda e: [str(p) for p in e.absolute_path])
    prefix = f"{where}: " if where else ""
    return [f"{prefix}{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in errors]
