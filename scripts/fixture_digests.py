#!/usr/bin/env python3
"""Print the expected-output digest table recorded in fixtures/CHANGES.md (design 8.6)."""

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic" / "variants"


def digest(variant: Path) -> str:
    h = hashlib.sha256()
    for f in sorted((variant / "expected").glob("*.csv")):
        h.update(f.name.encode() + b"\0" + f.read_bytes())
    return h.hexdigest()


if __name__ == "__main__":
    print("| variant | sha256 of `expected/*.csv` |\n|---|---|")
    for v in sorted(p for p in ROOT.iterdir() if p.is_dir()):
        print(f"| `{v.name}` | {digest(v)} |")
