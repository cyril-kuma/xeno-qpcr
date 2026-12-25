#!/usr/bin/env python3
"""Rename the working package name (design 3.6, question Q1). Mechanical, repeatable, dry-runnable.

    python scripts/rename_package.py NEWNAME [--root DIR] [--dry-run]

The import name appears in `pyproject.toml`, the directory `src/<name>/` and `src/<name>/_identity.py`; every other
occurrence (tests, scripts, workflows, docs, committed schemas) is a derived textual mention and is rewritten too.
Legacy files, LICENSE, CITATION.cff and anything outside the new-package tree are never touched. The CI job
`rename-dry-run` runs this on a copy of the repository and then runs the fast test tiers under the new name.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,30}$")
# Text files that belong to the new package and may mention its name.
INCLUDE = ["pyproject.toml", "CONTRIBUTING.md", "src/**/*", "scripts/*.py", "tests/unit/**/*", "tests/contract/**/*",
           "tests/regression/**/*", "tests/golden/**/*", "tests/schema/**/*", "tests/realdata/**/*",
           "tests/oracle/**/*", "fixtures/synthetic/*.py", "fixtures/synthetic/*.md", "fixtures/CHANGES.md",
           "docs/package-*.md", "examples/**/*", "docs/provenance-of-code.md", ".github/workflows/*.yml"]
SKIP_PARTS = {"__pycache__", ".pytest_cache", "variants"}
TEXT_SUFFIXES = {".py", ".toml", ".md", ".json", ".yml", ".yaml", ".txt", ".cfg", ""}


def current_name(root: Path) -> str:
    ident = next(iter((root / "src").glob("*/_identity.py")), None)
    if ident is None:
        raise SystemExit(f"no src/<name>/_identity.py under {root}")
    return ident.parent.name


def targets(root: Path) -> list[Path]:
    found: set[Path] = set()
    for pattern in INCLUDE:
        for path in root.glob(pattern):
            if path.is_file() and not (set(path.relative_to(root).parts) & SKIP_PARTS) and path.suffix in TEXT_SUFFIXES:
                found.add(path)
    return sorted(found)


def rewrite(text: str, old: str, new: str) -> str:
    def sub(word: str, repl: str, s: str) -> str:
        return re.sub(rf"(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])", repl, s)

    return sub(old.upper(), new.upper(), sub(old, new, text))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("new_name")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    if not NAME_RE.match(args.new_name):
        raise SystemExit(f"invalid name {args.new_name!r}: use lowercase letters, digits and underscores")
    old = current_name(root)
    if args.new_name == old:
        raise SystemExit("new name equals the current name")
    src_old, src_new = root / "src" / old, root / "src" / args.new_name
    if src_new.exists():
        raise SystemExit(f"{src_new} already exists")
    changed = []
    for path in targets(root):
        text = path.read_text(encoding="utf-8")
        new_text = rewrite(text, old, args.new_name)
        if new_text != text:
            changed.append(path)
            if not args.dry_run:
                path.write_text(new_text, encoding="utf-8")
    for path in changed:
        print(("would rewrite " if args.dry_run else "rewrote ") + str(path.relative_to(root)))
    print(f"{'would rename' if args.dry_run else 'renamed'} src/{old} -> src/{args.new_name}")
    if not args.dry_run:
        src_old.rename(src_new)
    return 0


if __name__ == "__main__":
    sys.exit(main())
