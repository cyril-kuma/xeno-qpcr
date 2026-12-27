"""Built-in layout presets and the block template (design 3.4)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from ..model.errors import ConfigError

PRESET_DIR = Path(__file__).resolve().parent / "presets"
PRESETS = ("96_blocks", "96_rows", "384_quadrant")


def block_template() -> dict[str, Any]:
    return yaml.safe_load((PRESET_DIR / "block.yaml").read_text(encoding="utf-8"))


def get_layout(layout_id: str) -> dict[str, Any]:
    """A fresh copy of a built-in layout document."""
    if layout_id not in PRESETS:
        raise ConfigError(f"unknown layout preset {layout_id!r}; known: {', '.join(PRESETS)}")
    return yaml.safe_load((PRESET_DIR / f"{layout_id}.yaml").read_text(encoding="utf-8"))
