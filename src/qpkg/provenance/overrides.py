"""Override validation and verdict-hash binding.

Phase 2 (design section 9). Phase 0 ships the signature only.
"""

from __future__ import annotations

from typing import Any

from .._unimplemented import todo


def validate_overrides(overrides: Any, verdicts: Any) -> Any:
    return todo(2, "provenance.overrides")
