"""Entry point `qpkg`. Implemented: `validate`, `plan compile`, `ingest`, `qc`, `gate`, `override add`,
`schema`, `fixture`.

Every other command of design 7.1 is parsed so `--help` shows the whole surface, then raises
`NotImplementedInPhase` from `main()`; the console wrapper turns that into exit code 1 and a message.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from .._identity import CLI_NAME
from .._unimplemented import NotImplementedInPhase, todo
from ..exit_codes import Exit
from ..model.errors import QpkgError

# command -> (phase that implements it, one-line summary from design 7.1)
PLANNED: dict[str, tuple[int, str]] = {
    "call": (2, "S5-S6: calls, specimen results, detection proportions, replicates"),
    "report": (3, "S7: report.md/html and MIQE checklist"),
    "run": (2, "S0-S7 chained"),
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
    common = argparse.ArgumentParser(add_help=False)          # accepted before or after the command (7.1)
    common.add_argument("--quiet", action="store_true", default=argparse.SUPPRESS, help="suppress informational output")
    common.add_argument("--log-json", action="store_true", default=argparse.SUPPRESS,
                        help="print informational and error messages as JSON lines")
    p = _Parser(prog=CLI_NAME, description="General-purpose qPCR analysis.", parents=[common])
    sub = p.add_subparsers(dest="command", required=True)

    fx = sub.add_parser("fixture", parents=[common], help="seeded synthetic dataset, ground truth and expectations")
    fx.add_argument("action", choices=["generate", "verify"])
    fx.add_argument("--variant", action="append", help="variant id (repeatable); default: all")
    fx.add_argument("--plan", help="plan file; only valid with a single variant that takes one")
    fx.add_argument("--seed", type=int, help="seed override; only valid with a single variant")
    fx.add_argument("--out", help="generate: output directory (required)")

    sc = sub.add_parser("schema", parents=[common], help="write or verify the committed JSON Schemas")
    sc.add_argument("action", choices=["emit", "check"])
    sc.add_argument("--out", help="emit: output directory (default: the committed schema directory)")

    va = sub.add_parser("validate", parents=[common], help="schema + cross-field validation of a config set")
    va.add_argument("experiment", metavar="EXP")

    pl = sub.add_parser("plan", parents=[common], help="plan compile: neutral plan -> config set")
    pl.add_argument("action", choices=["compile"])
    pl.add_argument("plan_file", metavar="PLAN")
    pl.add_argument("--out", required=True)

    ig = sub.add_parser("ingest", parents=[common], help="S1-S2: adapters, well-state, layout join, plate-map gate")
    ig.add_argument("experiment", metavar="EXP")
    ig.add_argument("--out", required=True)

    qc = sub.add_parser("qc", parents=[common], help="S3: verdict table and internal-control flags")
    qc.add_argument("experiment", metavar="EXP")
    qc.add_argument("--in", dest="in_dir", required=True, metavar="DIR", help="the output folder of `ingest`")

    ga = sub.add_parser("gate", parents=[common], help="S4: gate decisions and re-run list")
    ga.add_argument("experiment", metavar="EXP")
    ga.add_argument("--in", dest="source", required=True, metavar="DIR", help="holds observations.csv and verdicts.csv")
    ga.add_argument("--out", required=True)
    ga.add_argument("--overrides", help="override records (default: the file the experiment names)")
    ga.add_argument("--fail-on-closed", action="store_true", help="exit 10 when any plate x target pair is closed")

    ov = sub.add_parser("override", parents=[common], help="override add: validated append of an override record")
    ov.add_argument("action", choices=["add"])
    ov.add_argument("experiment", metavar="EXP")
    ov.add_argument("--in", dest="source", required=True, metavar="DIR", help="holds observations.csv and verdicts.csv")
    ov.add_argument("--plate", required=True)
    ov.add_argument("--target", required=True)
    ov.add_argument("--verdict", action="append", required=True, help="verdict id to waive (repeatable)")
    ov.add_argument("--reason", required=True, help="written reason, at least 30 characters")
    ov.add_argument("--author", required=True)
    ov.add_argument("--id", dest="override_id", help="default: the next free O<n>")
    ov.add_argument("--overrides", help="file to append to (default: the file the experiment names, which must "
                                     "already exist, for example holding [])")

    for name, (phase, summary) in PLANNED.items():
        sp = sub.add_parser(name, help=f"[Phase {phase}] {summary}")
        sp.add_argument("rest", nargs=argparse.REMAINDER)
    return p


def _say(args: argparse.Namespace, message: str) -> None:
    if args.quiet:
        return
    print(json.dumps({"level": "info", "message": message}) if args.log_json else message)


def _warn(args: argparse.Namespace, message: str) -> None:
    print(json.dumps({"level": "warning", "message": message}) if args.log_json
          else f"{CLI_NAME}: warning: {message}", file=sys.stderr)


def _dispatch(args: argparse.Namespace, parser: argparse.ArgumentParser, argv: list[str]) -> int:
    if args.command == "fixture":
        if args.action == "generate" and not args.out:
            parser.error("fixture generate requires --out")
        from . import fixture

        return fixture.run(args)
    if args.command == "schema":
        from ..model.emit import emit, stale

        if args.action == "check":
            problems = stale(Path(args.out) if args.out else None)
            for line in problems:
                print(line, file=sys.stderr)
            if not problems:
                _say(args, "schema check: OK")
            return int(Exit.SCHEMA_VIOLATION if problems else Exit.OK)
        paths = emit(Path(args.out) if args.out else None)
        _say(args, f"wrote {len(paths)} schemas to {paths[0].parent}")
    elif args.command == "validate":
        from .pipeline import load

        load(Path(args.experiment))
        _say(args, f"{args.experiment}: valid")
    elif args.command == "plan":
        from ..config.plan_compile import compile_plan
        from ..layout.generate import expand
        from .pipeline import load

        report, warnings = compile_plan(Path(args.plan_file), Path(args.out), expand_layout=expand, load=load)
        for warning in warnings:
            _warn(args, warning)
        _say(args, f"wrote {len(report['files']) + 1} files to {args.out}")
    elif args.command == "ingest":
        from . import ingest

        ingest.run(Path(args.experiment), Path(args.out), [CLI_NAME, *argv], lambda message: _warn(args, message))
        _say(args, f"ingest complete: {args.out}")
        note = f"{ingest.QC_NOTE}: exit 0 only means the files were read, not that the data passed QC"
        print(json.dumps({"level": "warning", "message": note}) if args.log_json else f"{CLI_NAME}: {note}",
              file=sys.stderr)
    elif args.command == "qc":
        from . import qc

        summary = qc.run(Path(args.experiment), Path(args.in_dir), [CLI_NAME, *argv],
                         lambda message: _warn(args, message))
        _say(args, f"qc complete: {args.in_dir}: {summary}")
    elif args.command == "gate":
        from . import gate

        closed = gate.run(Path(args.experiment), Path(args.source), Path(args.out),
                          Path(args.overrides) if args.overrides else None, [CLI_NAME, *argv],
                          lambda message: _warn(args, message))
        _say(args, f"gate complete: {closed} plate x target pair(s) closed: {args.out}")
        if closed and args.fail_on_closed:
            return int(Exit.CLOSED_PAIRS)
    elif args.command == "override":
        from . import gate

        record, path = gate.add_override(
            Path(args.experiment), Path(args.source), Path(args.overrides) if args.overrides else None,
            {"override_id": args.override_id, "plate_id": args.plate, "target_id": args.target,
             "verdict_ids": args.verdict, "reason": args.reason, "author": args.author},
            lambda message: _warn(args, message))
        _say(args, f"recorded override {record['override_id']} in {path}")
    else:
        phase, summary = PLANNED[args.command]
        return todo(phase, f"`{CLI_NAME} {args.command}` ({summary})")
    return int(Exit.OK)


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    parser = build_parser()
    args = parser.parse_args(argv, argparse.Namespace(quiet=False, log_json=False))
    try:
        return _dispatch(args, parser, argv)
    except QpkgError as exc:
        code = int(exc.exit_code)
        message = json.dumps({"level": "error", "exit_code": code, "message": str(exc)}) \
            if args.log_json else f"{CLI_NAME}: {exc}"
        print(message, file=sys.stderr)
        return code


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
