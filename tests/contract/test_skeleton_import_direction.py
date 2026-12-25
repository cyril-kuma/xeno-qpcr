"""Import direction of design 3.2, checked with `ast` over src/qpkg for the Phase 0 skeleton.

(The formal T-GRAPH acceptance test stays a strict xfail until Phase 1 provides `qpkg.testing.import_graph`;
this is the same rule applied now so that the skeleton cannot start with an upward edge.)
"""

from __future__ import annotations

import ast
import os
import pkgutil
import subprocess
import sys
from pathlib import Path

import qpkg

SRC = Path(__file__).resolve().parents[2] / "src" / "qpkg"

# module -> modules it may import (design 3.2). `_identity`, `_unimplemented`, `exit_codes`, `testing` are support.
ALLOWED: dict[str, set[str]] = {
    "cli": {"report", "provenance", "calling", "quant", "stats", "qc", "io", "layout", "config", "model"},
    "report": {"stats", "quant", "calling", "qc", "provenance", "model"},
    "calling": {"quant", "qc", "model"},
    "quant": {"qc", "model"},
    "stats": {"model"},
    "qc": {"layout", "io", "config", "model"},
    "io": {"config", "model"},
    "layout": {"config", "model"},
    "config": {"model"},
    "provenance": {"model"},
    "model": set(),
    "design": {"model"},
    "relative": {"model"},
    "cq": {"model", "qc"},
}
SUPPORT = {"_identity", "_unimplemented", "_version", "exit_codes", "testing", "plugins", "__main__", "__init__"}


def _imports(path: Path, package: str) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    parts = path.relative_to(SRC).with_suffix("").parts
    here = ["qpkg", *parts[:-1]] if parts[-1] != "__init__" else ["qpkg", *parts[:-1]]
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                base = here[: len(here) - node.level + 1]
                target = ".".join([*base, *(node.module.split(".") if node.module else [])])
            else:
                target = node.module or ""
            out.add(target)
        elif isinstance(node, ast.Import):
            out.update(alias.name for alias in node.names)
    return {t for t in out if t == "qpkg" or t.startswith("qpkg.")}


def test_no_upward_or_sideways_imports():
    problems = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).parts
        top = rel[0].removesuffix(".py")
        if top in SUPPORT:
            continue
        for target in _imports(path, "qpkg"):
            segs = target.split(".")
            dest = segs[1] if len(segs) > 1 else ""
            if dest in ("", top) or dest in SUPPORT:
                continue
            if dest not in ALLOWED[top]:
                problems.append(f"{path.relative_to(SRC)} imports {target}")
    assert problems == []


def test_provenance_and_model_are_leaves():
    for pkg, allowed in (("provenance", {"model"}), ("model", set())):
        for path in sorted((SRC / pkg).rglob("*.py")):
            deps = {t.split(".")[1] for t in _imports(path, "qpkg") if t.count(".") >= 1}
            assert deps - allowed - {pkg} - SUPPORT == set(), path


def test_argparse_only_in_cli():
    below_cli = [m.name for m in pkgutil.walk_packages(qpkg.__path__, "qpkg.")
                 if m.name.split(".")[1] not in ("cli", "__main__")]
    script = "import importlib, sys\n" + "".join(f"importlib.import_module({n!r})\n" for n in below_cli) + \
             "sys.exit('argparse' in sys.modules)"
    env = dict(os.environ, PYTHONPATH=str(SRC.parent))
    assert subprocess.run([sys.executable, "-c", script], env=env).returncode == 0
