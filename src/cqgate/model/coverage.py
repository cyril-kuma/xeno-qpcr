"""Which control wells each QC check reads, so a required check is never left without them (design 4.3)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from typing import Any

# check id -> (control role it reads, whether it reads internal-control targets). A check not listed needs no
# particular control wells.
CHECK_NEEDS = {
    "ntc_clean": ("ntc", False),
    "extraction_blank_clean": ("extraction_blank", False),
    "positive_control": ("positive", False),
    "matrix_negative": ("negative_matrix", False),
    "ipc_matrix_control": ("negative_matrix", True),
    "standards_complete": ("standard", False),
    "curve_fit": ("standard", False),
    "replicate_dispersion": ("standard", False),
}
BUILTIN_ROLES = frozenset({"sample", *(role for role, _ in CHECK_NEEDS.values())})


def coverage(check: str, layouts: Mapping[str, Mapping[str, Any]], internal_controls: Collection[str],
             min_levels: int = 2, target_min_levels: Mapping[str, int] | None = None) -> tuple[list, list]:
    """The (layout id, target) pairs `check` applies to, split into those with its wells and those without."""
    role, internal = CHECK_NEEDS[check]
    covered, uncovered = [], []
    for layout_id, layout in layouts.items():
        wells: Iterable[Mapping[str, Any]] = layout["wells"]
        for target in sorted({w["target_id"] for w in wells}):
            if (target in internal_controls) != internal:
                continue
            mine = [w for w in wells if w["target_id"] == target and w["role"] == role]
            if check == "replicate_dispersion":
                # dispersion needs two wells of one level
                enough = max(Counter(w.get("quantity") for w in mine).values(), default=0) >= 2
            elif check == "curve_fit":
                # a line needs two levels whatever the limit says
                needed = (target_min_levels or {}).get(target, min_levels)
                enough = len({w.get("quantity") for w in mine}) >= max(needed, 2)
            else:
                enough = bool(mine)
            (covered if enough else uncovered).append((layout_id, target))
    return covered, uncovered
