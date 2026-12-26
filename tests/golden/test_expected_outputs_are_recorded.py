"""Every committed variant ships the complete set of oracle outputs (design 8.6)."""

from __future__ import annotations

import json
from pathlib import Path

VARIANTS = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic" / "variants"


def test_every_variant_ships_all_oracle_outputs():
    for variant in VARIANTS.iterdir():
        if variant.is_dir():
            names = {p.name for p in (variant / "expected").glob("*.csv")}
            required = {"calls.csv", "verdicts.csv", "gate_decisions.csv", "curve_fits.csv", "replicate_pairs.csv"}
            # a gene-expression design (a declared reference gene) adds its relative-quantification test data
            if json.loads((variant / "variant.json").read_text())["design"].get("relative"):
                required.add("relative_expression.csv")
            assert names == required, variant.name
            assert (variant / "variant.json").exists() and (variant / "ground_truth" / "failure_manifest.json").exists()
