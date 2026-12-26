"""Typed failures, each carrying its public exit code (design 7.1)."""

from __future__ import annotations

from collections.abc import Sequence

from ..exit_codes import Exit


class QpkgError(Exception):
    exit_code: Exit = Exit.USAGE


class ConfigError(QpkgError, ValueError):
    """Invalid configuration. `violations` lists every problem found, not only the first."""

    exit_code = Exit.INVALID_CONFIG

    def __init__(self, violations: str | Sequence[str]):
        self.violations = [violations] if isinstance(violations, str) else list(violations)
        super().__init__("invalid configuration:\n" + "\n".join(f"  - {v}" for v in self.violations))


class IngestIntegrityError(QpkgError):
    """An export that cannot be taken as read; `audit` holds the per-plate audit rows gathered before the abort."""

    exit_code = Exit.INGEST_INTEGRITY
    audit: list[dict] = []


class DuplicatePlateId(QpkgError):
    exit_code = Exit.DUPLICATE_PLATE_ID


class UnreadableInput(QpkgError):
    exit_code = Exit.UNREADABLE_INPUT


class PlateMapError(QpkgError):
    """Plate-map or specimen reconciliation mismatch; `rows` / `specimens` hold the full evidence tables."""

    exit_code = Exit.PLATE_MAP_MISMATCH

    def __init__(self, message: str, rows: list[dict] | None = None, specimens: list[dict] | None = None):
        super().__init__(message)
        self.rows = rows or []
        self.specimens = specimens or []


class SchemaViolation(QpkgError):
    exit_code = Exit.SCHEMA_VIOLATION


class InvalidOverride(QpkgError):
    """An override that names no blocking verdict, has no written reason or was made for another verdict table."""

    exit_code = Exit.INVALID_OVERRIDE


class GateBypassError(QpkgError, RuntimeError):
    """Something other than the gate tried to produce or stand in for gated observations (design 4.7)."""

    exit_code = Exit.GATE_VIOLATION
