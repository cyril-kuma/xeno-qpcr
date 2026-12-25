#!/usr/bin/env python3
"""Populate the git-ignored specification cache `tests/_spec_cache/` from a pinned manifest (design 7.4).

    python scripts/fetch_specs.py [--manifest scripts/spec_sources.json] [--cache DIR] [--check]

Each manifest entry pins one file: `{"name", "url", "sha256"}`. A download whose SHA-256 differs is deleted and
fails the run; an entry without a sha256 is refused (nothing unpinned is ever cached). The XSDs of RDML/RDES are
consulted as *specifications* and are not vendored while the licence question (F9) is open; Phase 0 ships an empty
manifest because the pins are chosen in Phase 3. `file://` URLs are accepted so the script is testable offline.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "scripts" / "spec_sources.json"
DEFAULT_CACHE = ROOT / "tests" / "_spec_cache"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch(manifest: Path, cache: Path, check_only: bool = False) -> list[str]:
    entries = json.loads(manifest.read_text(encoding="utf-8")).get("entries", [])
    problems = []
    for entry in entries:
        name, url, want = entry.get("name"), entry.get("url"), entry.get("sha256")
        if not (name and url and want):
            problems.append(f"{name or '<unnamed>'}: entry needs name, url and sha256 (unpinned entries are refused)")
            continue
        if "/" in name or name.startswith("."):
            problems.append(f"{name}: name must be a plain file name")
            continue
        target = cache / name
        if target.exists() and sha256_bytes(target.read_bytes()) == want:
            continue
        if check_only:
            problems.append(f"{name}: missing or stale in {cache}")
            continue
        with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - pinned and hash-verified
            data = response.read()
        if sha256_bytes(data) != want:
            problems.append(f"{name}: sha256 mismatch for {url}; not cached")
            continue
        cache.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    ap.add_argument("--check", action="store_true", help="verify the cache, download nothing")
    args = ap.parse_args(argv)
    problems = fetch(args.manifest, args.cache, args.check)
    for line in problems:
        print(line, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
