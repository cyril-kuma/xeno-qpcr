"""Override validation and binding to the verdict table (design 2.9).

Whether the named verdicts block the named plate x target pair is the gate's question (`qc.gate`); this module holds
everything that can be said from the record and the verdict table alone.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from .checks import schema_errors
from .errors import InvalidOverride
from .tables import Verdicts


def validate_overrides(overrides: Sequence[Mapping[str, Any]], verdicts: Verdicts) -> list[dict[str, Any]]:
    """The records, each complete, written and bound to exactly this verdict table; raise on the first fault set.

    The written reason's minimum length is the override schema's; surrounding blanks do not count towards it.
    """
    known = set(verdicts.frame["verdict_id"]) if len(verdicts) else set()
    problems: list[str] = []
    seen: set[str] = set()
    out = []
    for i, given in enumerate(overrides):
        record = {k: v.strip() if k in ("reason", "author") and isinstance(v, str) else v for k, v in given.items()}
        where = f"override {record.get('override_id', i)}"
        errors = schema_errors("override", record, where)
        if errors:
            problems += errors
            continue
        if record["override_id"] in seen:
            problems.append(f"{where}: the id is used twice")
        seen.add(record["override_id"])
        try:
            datetime.fromisoformat(record["timestamp"])
        except ValueError:
            problems.append(f"{where}: timestamp {record['timestamp']!r} is not a date and time")
        unknown = sorted(set(record["verdict_ids"]) - known)
        if unknown:
            problems.append(f"{where}: no such verdict in the verdict table: {', '.join(unknown)}")
        if record.get("verdict_table_sha256") != verdicts.sha256:
            problems.append(f"{where}: verdict_table_sha256 is missing or does not match this verdict table "
                            f"({verdicts.sha256}); review the current verdicts, delete the record with override_id "
                            f"{record['override_id']} from the overrides file, then record it again with "
                            "`override add` if it is still justified")
        out.append(record)
    if problems:
        raise InvalidOverride("invalid override:\n" + "\n".join(f"  - {p}" for p in problems))
    return out
