"""`cqgate gate` and `cqgate override add` (design 7.1): S4, over the tables `qc` leaves in a folder.

The plate-map gate is run again on the exports, so the gate only ever sees observations that came through it; the
folder's `observations.csv` must be those same observations, or its verdicts describe other data.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from ..exit_codes import Exit
from ..model.errors import ConfigError, IngestIntegrityError, InvalidOverride, UnreadableInput
from ..model.tables import Verdicts, table_text, write_table
from ..model.types import Experiment
from ..provenance.hashing import sha256_file
from ..provenance.manifest import MANIFEST_NAME, start_run
from ..provenance.overrides import append_override, read_overrides
from ..qc.gate import apply_gate
from ..qc.plate_map_gate import ValidatedObservations
from .ingest import _listed_by_manifest
from .pipeline import ingest, load

# file stem -> schema
OUTPUTS = {"gate_decisions": "gate_decision", "rerun_list": "rerun_list"}


def _inputs(experiment: Path, source: Path,
            warn: Callable[[str], None]) -> tuple[Experiment, ValidatedObservations, Verdicts]:
    exp = load(experiment)
    observations, verdicts = source / "observations.csv", source / "verdicts.csv"
    for path in (observations, verdicts):
        if not path.is_file():
            raise UnreadableInput(f"{path}: file not found")
    validated = ingest(exp, warn).validated
    if observations.read_bytes() != table_text("observation", validated.frame).encode("utf-8"):
        raise IngestIntegrityError(f"{observations} is not what these exports give now, so the verdicts in {source} "
                                   "may describe other data; run the QC again")
    return exp, validated, Verdicts.read(verdicts)


def _refuse_foreign_folder(out: Path) -> None:
    """A manifest in `out` must be an earlier gate run's: another command's record is not ours to replace."""
    path = out / MANIFEST_NAME
    if not path.exists():
        return
    try:
        listed = {o["path"] for o in json.loads(path.read_text(encoding="utf-8"))["outputs"]}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ConfigError(f"{path} cannot be read as a gate manifest; choose another output folder") from exc
    if not listed <= {f"{name}.csv" for name in OUTPUTS}:
        raise ConfigError(f"--out {out} holds another command's results (see {path}); choose another output folder")


def run(experiment: Path, source: Path, out: Path, overrides: Path | None, argv: Sequence[str],
        warn: Callable[[str], None], fail_on_closed: bool = False) -> tuple[int, Exit]:
    """Write the decisions, the re-run list and the manifest; return the closed pair count and the exit code."""
    if out.resolve() == source.resolve():
        raise ConfigError("--out must not be the --in folder: its manifest would be overwritten")
    written = [out / MANIFEST_NAME, *(out / f"{name}.csv" for name in OUTPUTS)]
    _refuse_foreign_folder(out)
    clashes = [str(p) for p in written if p.resolve() in {r.resolve() for r in (experiment, overrides) if r}]
    if clashes:
        raise ConfigError(f"--out {out} would overwrite input file(s): {', '.join(clashes)}; choose another folder")
    # a failed run must not leave an earlier run's open gate behind
    for stale in _listed_by_manifest(out, written):
        stale.unlink(missing_ok=True)
    exp, validated, verdicts = _inputs(experiment, source, warn)
    records = read_overrides(overrides) if overrides else exp.overrides
    _, decisions, rerun = apply_gate(validated, verdicts, exp.rules, records, exp=exp,
                                     rules_hash=sha256_file(exp.rules_path))
    used = {o for ids in decisions.frame["override_ids"] for o in ids}

    read = [*exp.files, *(exp.source_path(p) for p in exp.plates), source / "observations.csv",
            source / "verdicts.csv", *([overrides] if overrides else [])]
    clashes = [str(p) for p in written if p.resolve() in {r.resolve() for r in read}]
    if clashes:
        raise ConfigError(f"--out {out} would overwrite input file(s): {', '.join(clashes)}; choose another folder")
    manifest = start_run(argv, exp)
    manifest.overrides = [r for r in records if r["override_id"] in used]
    for plate in exp.plates:
        manifest.add_input(exp.source_path(plate), "plate", plate.adapter)
    for path, role in ((source / "observations.csv", "observations"), (source / "verdicts.csv", "verdicts"),
                       *([(overrides, "overrides")] if overrides else [])):
        manifest.add_input(path, role)
    out.mkdir(parents=True, exist_ok=True)
    for name, frame in (("gate_decisions", decisions.frame), ("rerun_list", rerun)):
        manifest.add_output(write_table(OUTPUTS[name], frame, out / f"{name}.csv"), OUTPUTS[name])
    closed = int((decisions.frame["gate"] == "closed").sum())
    manifest.gate = {"closed": closed, "open_override": int((decisions.frame["gate"] == "open_override").sum()),
                     "rerun_list": "rerun_list.csv"}
    code = Exit.CLOSED_PAIRS if closed and fail_on_closed else Exit.OK
    manifest.write(out, exit_code=int(code))
    return closed, code


def add_override(experiment: Path, source: Path, path: Path | None, given: Mapping[str, Any],
                 warn: Callable[[str], None]) -> tuple[dict[str, Any], Path]:
    """Append one record, only if the gate accepts it against the verdict table in `source`."""
    exp, validated, verdicts = _inputs(experiment, source, warn)
    if path is None:
        if "overrides" not in exp.doc:
            raise InvalidOverride("the experiment names no overrides file; give one with --overrides")
        path = exp.root / exp.doc["overrides"]
    held = {r.get("override_id") for r in (read_overrides(path) if path.is_file() else [])}
    record = {"override_id": next(f"O{n}" for n in range(1, len(held) + 2) if f"O{n}" not in held), **given}
    record["timestamp"] = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    record["verdict_table_sha256"] = verdicts.sha256
    # earlier records may be bound to an older table, so the new one is judged on its own
    apply_gate(validated, verdicts, exp.rules, [record], exp=exp, rules_hash=sha256_file(exp.rules_path))
    append_override(path, record)
    return record, path
