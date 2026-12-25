"""`qpkg fixture generate|verify`: thin wrapper over `fixtures/synthetic/tool.py`.

The fixture tooling (generators, derivations, independent oracle) deliberately lives outside the package and
shares no code with it, so that oracle and package can later be compared as two independent implementations.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType


def find_fixture_dir() -> Path:
    for parent in (Path.cwd(), *Path(__file__).resolve().parents):
        cand = parent / "fixtures" / "synthetic"
        if (cand / "tool.py").is_file():
            return cand.resolve()
    raise FileNotFoundError("fixtures/synthetic/tool.py not found; run from a source checkout")


def load_tool(fixture_dir: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("_synthetic_fixture_tool", fixture_dir / "tool.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def run(args) -> int:
    tool = load_tool(find_fixture_dir())
    variants = None if not args.variant or args.variant == ["all"] else args.variant
    if args.action == "generate":
        out = Path(args.out)
        tool.generate(out, variants=variants, plan=args.plan, seed=args.seed, plates=not args.no_plates)
        return 0
    problems = tool.verify(variants=variants, plan=args.plan, seed=args.seed)
    for line in problems:
        print(line, file=sys.stderr)
    if not args.quiet:
        print("fixture verify: OK" if not problems else f"fixture verify: {len(problems)} problem(s)")
    return 0 if not problems else 1
