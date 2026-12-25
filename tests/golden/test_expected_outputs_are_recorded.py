"""Design 8.6: any change to a variant's `expected/` needs an entry in fixtures/CHANGES.md.

Enforced mechanically: CHANGES.md carries the sha256 of every variant's expected outputs; a change to the oracle's
expectations without updating that table (and saying why, in the entry above it) fails here.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
VARIANTS = ROOT / "fixtures" / "synthetic" / "variants"
CHANGES = ROOT / "fixtures" / "CHANGES.md"


def expected_digest(variant: Path) -> str:
    h = hashlib.sha256()
    for f in sorted((variant / "expected").glob("*.csv")):
        h.update(f.name.encode() + b"\0" + f.read_bytes())
    return h.hexdigest()


@pytest.mark.parametrize("variant", sorted(p.name for p in VARIANTS.iterdir() if p.is_dir()))
def test_expected_digest_is_recorded_in_changes_md(variant):
    text = CHANGES.read_text(encoding="utf-8")
    assert f"`{variant}`" in text and expected_digest(VARIANTS / variant) in text, (
        f"fixtures/CHANGES.md must record the current expected-output digest of {variant}; "
        "explain which rule changed and why, then update the table")


def test_every_variant_ships_all_oracle_outputs():
    for variant in VARIANTS.iterdir():
        if variant.is_dir():
            names = {p.name for p in (variant / "expected").glob("*.csv")}
            assert names == {"calls.csv", "verdicts.csv", "gate_decisions.csv", "curve_fits.csv",
                             "replicate_pairs.csv"}, variant.name
            assert (variant / "variant.json").exists() and (variant / "ground_truth" / "failure_manifest.json").exists()
