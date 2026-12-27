"""Run manifest builder (design 2.11). Imports only `model`, so it can be used alone."""

from __future__ import annotations

import datetime as dt
import json
import locale
import platform
import subprocess
import time
import uuid
from collections.abc import Sequence
from importlib import metadata
from pathlib import Path
from typing import Any

from ..model.checks import schema_errors
from ..model.errors import SchemaViolation
from ..model.schema_defs import SCHEMA_NAMES, sid
from ..model.types import Experiment
from .hashing import sha256_file
from .seeds import empty_seeds, record_seed

MANIFEST_NAME = "run_manifest.json"
DEPENDENCIES = ("numpy", "pandas", "openpyxl", "jsonschema", "pyyaml", "pydantic", "python-calamine")


def _now() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _git(*args: str) -> str | None:
    """A git answer about the package's own checkout; None when it is not one."""
    try:
        done = subprocess.run(["git", "-C", str(Path(__file__).resolve().parent), *args], capture_output=True,
                              text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _package() -> dict[str, Any]:
    package = __name__.split(".")[0]
    try:
        version = metadata.version(package)
    except metadata.PackageNotFoundError:
        version = None
    tracked = _git("ls-files", "--error-unmatch", "manifest.py")
    revision = _git("rev-parse", "HEAD") if tracked else None
    status = _git("status", "--porcelain", "--untracked-files=no") if tracked else None
    return {"name": package, "version": version, "git_revision": revision,
            "git_dirty": None if status is None else bool(status),
            "schema_versions": {name: sid(name) for name in SCHEMA_NAMES}}


def _environment() -> dict[str, Any]:
    versions = {}
    for name in DEPENDENCIES:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return {"python": platform.python_version(), "platform": platform.platform(), "dependencies": versions,
            "locale": ".".join(str(part) for part in locale.getlocale() if part) or None,
            "timezone": time.tzname[0]}


class ManifestBuilder:
    def __init__(self, argv: Sequence[str], exp: Experiment):
        self.exp = exp
        self.argv = list(argv)
        self.started = _now()
        self.inputs: list[dict] = []
        self.outputs: list[tuple[Path, str]] = []
        self.earlier_commands: list[dict] = []      # of the runs whose outputs this manifest carries forward
        self.notes: list[str] = []
        self.overrides: list[dict] = list(exp.overrides)     # the gate replaces these with the records it applied
        self.gate: dict[str, Any] | None = None
        self.seeds = record_seed(empty_seeds(), "design", exp.doc.get("design", {}).get("seed"))
        # hashed at load time, so the manifest describes the files that were actually read
        self.config_files = [{"path": p.relative_to(exp.root).as_posix() if p.is_relative_to(exp.root) else str(p),
                              "sha256": sha256_file(p)} for p in exp.files]
        self.rules_sha256 = sha256_file(exp.rules_path)

    def add_input(self, path: Path, role: str, adapter: str | None = None) -> None:
        path = Path(path).resolve()
        self.inputs.append({"path": str(path), "sha256": sha256_file(path), "bytes": path.stat().st_size,
                            "role": role, "adapter": adapter})

    def add_output(self, path: Path, schema: str) -> None:
        self.outputs.append((Path(path), sid(schema)))

    def write(self, directory: Path, exit_code: int = 0) -> Path:
        directory = Path(directory)
        doc = {
            "schema": sid("manifest"),
            "run_id": str(uuid.uuid4()),
            "created": _now(),
            "package": _package(),
            "inputs": self.inputs,
            "config": {"resolved_sha256": self.exp.resolved_sha256, "files": self.config_files},
            "rules": {"sha256": self.rules_sha256, "version": self.exp.rules.get("rules_version"),
                      "pinned_before_data": self.exp.rules.get("pinned_before_data")},
            "environment": _environment(),
            "seeds": self.seeds,
            "commands": [*self.earlier_commands,
                         {"argv": self.argv, "exit_code": exit_code, "started": self.started, "finished": _now()}],
            "overrides": self.overrides,
            "outputs": [{"path": p.relative_to(directory).as_posix(), "sha256": sha256_file(p), "schema": schema}
                        for p, schema in self.outputs],
            "notes": self.notes,
        }
        if self.gate is not None:
            doc["gate"] = self.gate
        errors = schema_errors("manifest", doc)
        if errors:
            raise SchemaViolation("\n".join(errors))
        path = directory / MANIFEST_NAME
        path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        return path


def start_run(argv: Sequence[str], exp: Experiment) -> ManifestBuilder:
    """The rules travel with the experiment (`exp.rules`, `exp.rules_path`)."""
    return ManifestBuilder(argv, exp)
