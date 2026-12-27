"""`cqgate ingest EXP --out DIR` (design 7.1): S1-S2 and the run manifest."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from pathlib import Path

import pandas as pd

from ..model.errors import ConfigError, IngestIntegrityError, PlateMapError
from ..model.tables import columns_of, write_table
from ..provenance.manifest import MANIFEST_NAME, start_run
from .pipeline import ingest, load

QC_NOTE = "QC not performed (Phase 2 not run)"
# file stem -> schema
OUTPUTS = {"observations": "observation", "wells": "well", "ingest_audit": "ingest_audit",
           "plate_map_validation": "plate_map_validation", "specimen_reconciliation": "specimen_reconciliation",
           "plates": "plate"}
# written by `cqgate qc` from the outputs above, so a new ingest makes them stale
DERIVED = ("verdicts.csv", "ipc_flags.csv", "curve_fits.csv")


def _frame(name: str, rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=columns_of(name), dtype=object)


def _plates_table(exp, path: Path) -> Path:
    """The plates table as the user wrote it, every column kept (run date, operator, extra columns)."""
    pd.DataFrame(exp.documents[exp.doc["plates"]], dtype=object).to_csv(path, index=False, lineterminator="\n")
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
        for stale in _listed_by_manifest(out, [*written, *(out / name for name in DERIVED)]):
            stale.unlink(missing_ok=True)
        raise
    inputs = {p.resolve() for p in [*exp.files, *(exp.source_path(plate) for plate in exp.plates)]}
    clashes = [str(p) for p in written if p.resolve() in inputs]
    if clashes:
        raise ConfigError(f"--out {out} would overwrite input file(s) of this experiment: {', '.join(clashes)}; "
                          "choose another output folder")
    plates_out = out / "plates.csv"
    if plates_out.exists() and plates_out not in _listed_by_manifest(out, written):
        raise ConfigError(f"--out {out} holds a plates.csv that no earlier run's manifest lists, so it may be a "
                          "config folder's input; choose another output folder")
    # a re-used directory must not keep tables or a manifest of an earlier run
    for stale in [*_listed_by_manifest(out, [out / name for name in DERIVED]), *written]:
        stale.unlink(missing_ok=True)
    manifest = start_run(argv, exp)
    out.mkdir(parents=True, exist_ok=True)
    for plate in exp.plates:                      # registered first, so an aborted run still names its inputs
        if exp.source_path(plate).is_file():
            manifest.add_input(exp.source_path(plate), "plate", plate.adapter)

    def emit(name: str, frame: pd.DataFrame) -> None:
        manifest.add_output(write_table(OUTPUTS[name], frame, out / f"{name}.csv"), OUTPUTS[name])

    def finish(note: str, exit_code: int = 0) -> None:
        manifest.add_output(_plates_table(exp, plates_out), OUTPUTS["plates"])
        manifest.notes.append(note)
        manifest.write(out, exit_code=exit_code)

    try:
        result = ingest(exp, warn)
    except IngestIntegrityError as exc:
        if exc.audit:
            emit("ingest_audit", _frame("ingest_audit", exc.audit))
        finish("aborted: an export does not agree with the configuration", int(exc.exit_code))
        raise
    except PlateMapError as exc:
        if exc.rows:
            emit("plate_map_validation", _frame("plate_map_validation", exc.rows))
        if exc.specimens:
            emit("specimen_reconciliation", _frame("specimen_reconciliation", exc.specimens))
        finish("aborted: plate-map or specimen reconciliation mismatch", int(exc.exit_code))
        raise
    emit("observations", result.validated.frame)
    emit("wells", result.design.frame)
    emit("ingest_audit", _frame("ingest_audit", result.audit))
    emit("plate_map_validation", _frame("plate_map_validation", result.validated.validation))
    emit("specimen_reconciliation", _frame("specimen_reconciliation", result.specimens))
    finish(QC_NOTE)
    return [out / f"{name}.csv" for name in OUTPUTS]
