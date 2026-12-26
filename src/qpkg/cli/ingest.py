"""`qpkg ingest EXP --out DIR` (design 7.1): S1-S2 and the run manifest."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from pathlib import Path

import pandas as pd

from ..model.checks import schema_errors
from ..model.errors import ConfigError, IngestIntegrityError, PlateMapError, SchemaViolation
from ..model.tables import columns_of, parse_row, write_table
from ..provenance.manifest import MANIFEST_NAME, start_run
from .pipeline import ingest, load

# file stem -> schema
QC_NOTE = "QC not performed (Phase 2 not run)"
OUTPUTS = {"observations": "observation", "wells": "well", "ingest_audit": "ingest_audit",
           "plate_map_validation": "plate_map_validation", "specimen_reconciliation": "specimen_reconciliation",
           "plates": "plate"}


def _frame(name: str, rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=columns_of(name), dtype=object)


def _plates_table(exp, path: Path) -> Path:
    """The plates table as the user wrote it, every column kept (run date, operator, extra columns).

    `write_table` writes only the columns its schema names, so the extra columns need this path; each row is
    still checked against the `plate` schema first.
    """
    rows = exp.documents[exp.doc["plates"]]
    columns = list(rows[0]) if rows else []
    problems = [p for i, row in enumerate(rows) for p in schema_errors("plate", parse_row("plate", row),
                                                                       f"plates row {i + 1}")]
    if problems:
        raise SchemaViolation("\n".join(problems[:20]))
    pd.DataFrame(rows, columns=columns, dtype=object).to_csv(path, index=False, lineterminator="\n")
    return path


def _listed_by_manifest(out: Path, written: list[Path]) -> list[Path]:
    """The manifest of an earlier run in `out` and the files it says that run wrote."""
    try:
        listed = {o["path"] for o in json.loads((out / MANIFEST_NAME).read_text(encoding="utf-8"))["outputs"]}
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return [p for p in written if p.name == MANIFEST_NAME or p.name in listed]


def run(experiment: Path, out: Path, argv: Sequence[str], warn: Callable[[str], None]) -> list[Path]:
    written = [out / MANIFEST_NAME, *(out / f"{name}.csv" for name in OUTPUTS)]
    try:
        exp = load(experiment)
    except Exception:
        for stale in _listed_by_manifest(out, written):
            stale.unlink(missing_ok=True)
        raise
    inputs = {p.resolve() for p in [*exp.files, *(exp.source_path(plate) for plate in exp.plates)]}
    clashes = [str(p) for p in written if p.resolve() in inputs]
    if clashes:
        raise ConfigError(f"--out {out} would overwrite input file(s) of this experiment: {', '.join(clashes)}; "
                          "choose another output folder")
    # a re-used directory must not keep tables or a manifest of an earlier run
    for stale in written:
        stale.unlink(missing_ok=True)
    manifest = start_run(argv, exp)
    out.mkdir(parents=True, exist_ok=True)
    for plate in exp.plates:                      # registered first, so an aborted run still names its inputs
        if exp.source_path(plate).is_file():
            manifest.add_input(exp.source_path(plate), "plate", plate.adapter)

    def emit(name: str, frame: pd.DataFrame) -> None:
        manifest.add_output(write_table(OUTPUTS[name], frame, out / f"{name}.csv"), OUTPUTS[name])

    manifest.add_output(_plates_table(exp, out / "plates.csv"), OUTPUTS["plates"])
    try:
        result = ingest(exp, warn)
    except IngestIntegrityError as exc:
        if exc.audit:
            emit("ingest_audit", _frame("ingest_audit", exc.audit))
        manifest.notes.append("aborted: an export does not agree with the configuration")
        manifest.write(out, exit_code=int(exc.exit_code))
        raise
    except PlateMapError as exc:
        if exc.rows:
            emit("plate_map_validation", _frame("plate_map_validation", exc.rows))
        if exc.specimens:
            emit("specimen_reconciliation", _frame("specimen_reconciliation", exc.specimens))
        manifest.notes.append("aborted: plate-map or specimen reconciliation mismatch")
        manifest.write(out, exit_code=int(exc.exit_code))
        raise
    emit("observations", result.validated.frame)
    emit("wells", result.design.frame)
    emit("ingest_audit", _frame("ingest_audit", result.audit))
    emit("plate_map_validation", _frame("plate_map_validation", result.validated.validation))
    emit("specimen_reconciliation", _frame("specimen_reconciliation", result.specimens))
    manifest.notes.append(QC_NOTE)
    manifest.write(out)
    return [out / f"{name}.csv" for name in OUTPUTS]
