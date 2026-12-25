"""Entry point `qpkg`. Real commands in Phase 0: `fixture generate|verify` and `schema emit`.

Every other command of design 7.1 is parsed so `--help` shows the whole surface, then raises
`NotImplementedInPhase` from `main()`; the console wrapper turns that into exit code 1 and a message.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from .._identity import CLI_NAME
from .._unimplemented import NotImplementedInPhase, todo
from ..exit_codes import Exit

# command -> (phase that implements it, one-line summary from design 7.1)
PLANNED: dict[str, tuple[int, str]] = {
    "validate": (1, "schema + cross-field validation of a config set"),
    "plan": (1, "plan compile: neutral plan -> config set"),
    "ingest": (1, "S1-S2: adapters, well-state, layout join, plate-map gate"),
    "qc": (2, "S3: verdict table, curve fits"),
    "gate": (2, "S4: gate decisions and re-run list"),
    "call": (2, "S5-S6: calls, specimen results, prevalence, replicates"),
    "report": (3, "S7: report.md/html and MIQE checklist"),
    "run": (2, "S0-S7 chained"),
    "override": (2, "override add: validated append of an override record"),
    "export": (3, "rdes | rdml13 | tables"),
    "import": (3, "create plates.csv rows + observations from RDML/RDES"),
    "compare-legacy": (3, "comparison report against legacy outputs"),
    "miqe": (3, "miqe checklist (alias of report --format miqe)"),
}


class _Parser(argparse.ArgumentParser):
    """argparse exits with 2 on a usage error; in this CLI 2 means ingest-integrity failure, usage is 1 (7.1)."""

    def error(self, message: str):
        self.print_usage(sys.stderr)
        self.exit(int(Exit.USAGE), f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(prog=CLI_NAME, description="General-purpose qPCR analysis (Phase 0 skeleton).")
    p.add_argument("--quiet", action="store_true", help="suppress informational output")
    sub = p.add_subparsers(dest="command", required=True)

    fx = sub.add_parser("fixture", help="seeded synthetic dataset, ground truth and oracle expectations")
    fx.add_argument("action", choices=["generate", "verify"])
    fx.add_argument("--variant", action="append", help="variant id (repeatable); default: all")
    fx.add_argument("--plan", help="plan file; only valid with a single variant that takes one")
    fx.add_argument("--seed", type=int, help="seed override; only valid with a single variant")
    fx.add_argument("--out", help="generate: output directory (required)")
    fx.add_argument("--committed", help="verify: directory holding the committed variants")
    fx.add_argument("--fixtures-dir", help="path to fixtures/synthetic (default: auto-detected)")
    fx.add_argument("--no-plates", action="store_true", help="generate: skip writing plate workbooks")

    sc = sub.add_parser("schema", help="write the committed JSON Schemas")
    sc.add_argument("action", choices=["emit", "check"])
    sc.add_argument("--out", help="emit: output directory (default: the committed schema directory)")

    for name, (phase, summary) in PLANNED.items():
        sp = sub.add_parser(name, help=f"[Phase {phase}] {summary}")
        sp.add_argument("rest", nargs=argparse.REMAINDER)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command == "fixture":
        if args.action == "generate" and not args.out:
            parser.error("fixture generate requires --out")
        from . import fixture

        return fixture.run(args)
    if args.command == "schema":
        if args.action == "check":
            todo(1, "`schema check`")
        from ..model.emit import emit

        paths = emit(Path(args.out) if args.out else None)
        if not args.quiet:
            print(f"wrote {len(paths)} schemas to {paths[0].parent}")
        return int(Exit.OK)
    phase, summary = PLANNED[args.command]
    return todo(phase, f"`{CLI_NAME} {args.command}` ({summary})")


def run(argv: Sequence[str] | None = None) -> int:
    """In-process equivalent of the console script: returns the exit code instead of exiting.

    `NotImplementedInPhase` propagates (the acceptance stubs rely on it); `console()` turns it into exit code 1.
    """
    try:
        return int(main(argv))
    except SystemExit as exc:
        return int(exc.code or 0) if not isinstance(exc.code, str) else int(Exit.USAGE)
    except FileNotFoundError as exc:
        print(f"{CLI_NAME}: {exc}", file=sys.stderr)
        return int(Exit.UNREADABLE_INPUT)


def console() -> None:  # pragma: no cover - thin process wrapper
    try:
        code = run()
    except NotImplementedInPhase as exc:
        print(f"{CLI_NAME}: {exc}", file=sys.stderr)
        code = int(Exit.USAGE)
    sys.exit(code)
