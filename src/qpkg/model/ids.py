"""Identifier normalisation with collision detection (AUDIT G-01)."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from typing import Any

import pandas as pd

from .errors import ConfigError

RULES: dict[str, Callable[[str], str]] = {
    "exact": lambda s: s,
    "strip": str.strip,
    "casefold": lambda s: s.strip().casefold(),
    "strip_separators": lambda s: re.sub(r"[\s_.\-]+", "", s).casefold(),
}


def normalise(series: Any, rule: str = "exact") -> pd.Series:
    """Apply `rule` to every id; abort if two different raw ids become the same id."""
    if rule not in RULES:
        raise ConfigError(f"unknown id rule {rule!r}; known: {', '.join(RULES)}")
    raw = pd.Series(series).astype(str)
    out = raw.map(RULES[rule])
    clashes = pd.DataFrame({"raw": raw, "out": out}).drop_duplicates()
    clashes = clashes[clashes.out.duplicated(keep=False)]
    if len(clashes):
        groups = [" / ".join(sorted(g.raw)) for _, g in clashes.groupby("out", sort=True)]
        raise ConfigError([f"ids collide under rule {rule!r}: {g}" for g in groups])
    return out


def verdict_id(scope: dict[str, Any], check_id: str, rules_hash: str) -> str:
    """The deterministic id of a verdict: sha1(scope|check_id|rules_hash), first 12 hex digits (design 2.8)."""
    text = f"{json.dumps(scope, sort_keys=True)}|{check_id}|{rules_hash}"
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]
