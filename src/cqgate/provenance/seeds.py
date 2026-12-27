"""Every RNG seed a run can use; one that was not supplied is recorded as null, never defaulted (AUDIT S-05)."""

from __future__ import annotations

SEED_NAMES = ("design", "bootstrap")


def record_seed(seeds: dict[str, int | None], name: str, value: int | None) -> dict[str, int | None]:
    if name not in SEED_NAMES:
        raise KeyError(f"unknown seed {name!r}")
    seeds[name] = None if value is None else int(value)
    return seeds


def empty_seeds() -> dict[str, int | None]:
    return dict.fromkeys(SEED_NAMES)
