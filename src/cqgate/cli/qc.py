"""`cqgate qc EXP --in DIR` (design 7.1, S3): the verdict table, the internal-control flags and the standard
curves of an ingested run.

The observations come from DIR, after DIR is shown to be a completed ingest of this very configuration and these
very exports; they then pass the plate-map gate again, its only producer of validated observations.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from pathlib import Path

import pandas as pd

from ..model.coverage import CHECK_NEEDS
from ..model.errors import ConfigError, IngestIntegrityError, UnreadableInput
from ..model.registry import control_check_role
from ..model.tables import Observations, WellDesign, columns_of, read_table, write_table
from ..model.types import Experiment
from ..provenance.hashing import sha256_file
from ..provenance.manifest import MANIFEST_NAME, start_run
from ..qc.evaluation import context
from ..qc.ipc import evaluate_ipc
from ..qc.plate_map_gate import ValidatedObservations, reconcile
from ..qc.standard_curve import fit_curves
from ..qc.verdicts import evaluate
from .ingest import DERIVED, OUTPUTS, _listed_by_manifest
from .pipeline import compile_design, load, reconcile_policy

_NEEDED = ("observations.csv", "plate_map_validation.csv")


def _manifest_of(exp: Experiment, source: Path) -> dict:
    """The manifest of a completed ingest of `exp`, its tables unchanged since."""
    try:
        manifest = json.loads((source / MANIFEST_NAME).read_text(encoding="utf-8"))
        outputs = {o["path"]: o["sha256"] for o in manifest["outputs"]}
        exit_codes = [c["exit_code"] for c in manifest["commands"]]
        config = manifest["config"]["resolved_sha256"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise UnreadableInput(f"{source}: no readable {MANIFEST_NAME}; run `ingest --out {source}` first") from exc
    problems = []
    if any(exit_codes) or not set(_NEEDED) <= set(outputs):
        problems.append("the ingest did not complete")
    if config != exp.resolved_sha256:
        problems.append("the configuration changed since the ingest")
    ours = {f"{name}.csv" for name in OUTPUTS}
    for name, digest in outputs.items():
        if name in ours and (not (source / name).is_file() or sha256_file(source / name) != digest):
            problems.append(f"{name} changed since the ingest")
    ingested = manifest.get("inputs", [])           # one per plate, in plate order
    exports = [(Path(entry["path"]), entry["sha256"]) for entry in ingested]
    exports += [(exp.source_path(plate), entry["sha256"]) for plate, entry in zip(exp.plates, ingested, strict=False)]
    changed = [path.name for path, digest in exports if path.is_file() and sha256_file(path) != digest]
    problems += [f"the export {name} changed since the ingest" for name in dict.fromkeys(changed)]
    if problems:
        raise IngestIntegrityError(f"{source} cannot be used: {'; '.join(problems)}. Run `ingest` again")
    return manifest


def _validated(exp: Experiment, source: Path) -> ValidatedObservations:
    observations = read_table("observation", source / "observations.csv")
    seen = read_table("plate_map_validation", source / "plate_map_validation.csv")
    seen = seen.rename(columns={"observed_sample_id": "sample_name", "observed_task": "task"})
    key = ["plate_id", "well", "target_id"]
    joined = observations.merge(seen[[*key, "sample_name", "task"]], on=key, how="left", validate="one_to_one")
    design: WellDesign = compile_design(exp)
    return reconcile(Observations.validate(joined), design, reconcile_policy(exp))


def _unread(exp: Experiment) -> list[str]:
    """Control roles with wells that no required check reads."""
    required = exp.rules["qc"]["required_checks"]
    read = {CHECK_NEEDS[c][0] for c in required if c in CHECK_NEEDS} | {control_check_role(c) for c in required}
    used = {w["role"] for p in exp.plates for w in exp.layouts[p.layout]["wells"]} - {"sample"}
    return sorted(used - read)


def run(experiment: Path, source: Path, argv: Sequence[str], warn: Callable[[str], None]) -> str:
    written = [source / name for name in DERIVED]
    try:
        exp = load(experiment)
    except Exception:
        for stale in _listed_by_manifest(source, written):
            stale.unlink(missing_ok=True)
        raise
    inputs = {p.resolve() for p in [*exp.files, *(exp.source_path(plate) for plate in exp.plates)]}
    clashes = [str(p) for p in [*written, source / MANIFEST_NAME] if p.resolve() in inputs]
    if clashes:
        raise ConfigError(f"--in {source} would overwrite input file(s) of this experiment: {', '.join(clashes)}")
    for stale in _listed_by_manifest(source, written):
        stale.unlink(missing_ok=True)
    earlier = _manifest_of(exp, source)
    unlisted = [p.name for p in written if p.exists()]
    if unlisted:
        raise ConfigError(f"--in {source} holds {', '.join(unlisted)} that no earlier run's manifest lists; "
                          "move it away first")
    manifest = start_run(argv, exp)
    manifest.inputs = list(earlier["inputs"])        # the exports that were ingested, wherever data_root points now
    validated = _validated(exp, source)
    verdicts = evaluate(validated, exp.rules, exp).frame
    ctx = context(validated, exp.rules, exp)
    flags = evaluate_ipc(ctx)
    curves = fit_curves(ctx)
    for role in _unread(exp):
        warn(f"no required check reads the {role} wells")
    for row in verdicts[verdicts["check_id"] == "plate_map_gate"].to_dict("records"):
        if row["excluded_wells"]:
            warn(f"plate {row['plate_id']}: omitted wells were not evaluated: {', '.join(row['excluded_wells'])}")

    for entry in earlier["outputs"]:                 # one folder, one manifest: it keeps naming the ingest outputs
        name = entry["path"].removesuffix(".csv")
        if name in OUTPUTS:
            manifest.add_output(source / entry["path"], OUTPUTS[name])
    manifest.earlier_commands = earlier["commands"]
    manifest.add_output(write_table("verdict", verdicts, source / "verdicts.csv"), "verdict")
    table = pd.DataFrame(flags, columns=columns_of("ipc_flag"), dtype=object)
    manifest.add_output(write_table("ipc_flag", table, source / "ipc_flags.csv"), "ipc_flag")
    manifest.add_output(write_table("curve_fit", curves, source / "curve_fits.csv"), "curve_fit")
    manifest.notes.append("gate not applied: verdicts withhold nothing until the gate runs")
    manifest.write(source)
    count = verdicts["status"].value_counts()
    return (f"{len(verdicts)} verdicts, {count.get('fail', 0)} fail, {count.get('not_evaluable', 0)} not_evaluable; "
            "the gate has not been applied")
