"""Import direction of design 3.2 (the rule itself lives in `cqgate.testing`, also used by T-GRAPH)."""

from __future__ import annotations

import os
import pkgutil
import subprocess
import sys
from pathlib import Path

import cqgate
from cqgate.testing import import_graph

SRC = Path(__file__).resolve().parents[2] / "src" / "cqgate"


def test_no_upward_or_sideways_imports():
    assert import_graph().upward_edges() == []


def test_provenance_and_model_are_leaves():
    graph = import_graph()
    assert graph.imports_of("cqgate.provenance") <= {"cqgate.model"}
    assert graph.imports_of("cqgate.model") == set()


def test_argparse_only_in_cli():
    below_cli = [m.name for m in pkgutil.walk_packages(cqgate.__path__, "cqgate.")
                 if m.name.split(".")[1] not in ("cli", "__main__")]
    script = "import importlib, sys\n" + "".join(f"importlib.import_module({n!r})\n" for n in below_cli) + \
             "sys.exit('argparse' in sys.modules)"
    env = dict(os.environ, PYTHONPATH=str(SRC.parent))
    assert subprocess.run([sys.executable, "-c", script], env=env).returncode == 0
