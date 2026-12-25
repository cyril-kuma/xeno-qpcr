"""Public exit-code contract (design 7.1). Phase 0 uses 0 and 1; the rest are reserved for later phases."""

from enum import IntEnum


class Exit(IntEnum):
    OK = 0
    USAGE = 1
    INGEST_INTEGRITY = 2
    DUPLICATE_PLATE_ID = 3
    UNREADABLE_INPUT = 4
    INVALID_CONFIG = 5
    PLATE_MAP_MISMATCH = 6
    INVALID_OVERRIDE = 7
    GATE_VIOLATION = 8
    SCHEMA_VIOLATION = 9
    CLOSED_PAIRS = 10
