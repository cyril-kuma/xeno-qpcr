"""Helpers for the acceptance suite (design 8.3 T-LOW, 3.3): legitimate ways to build gated frames in tests.

The gate helpers are built on the gate, never around it.
"""

from __future__ import annotations

import ast
import tempfile
import tomllib
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Any

from . import __version__, _identity

_GATE_PLATE, _GATE_TARGET, _GATE_WELL, _GATE_SAMPLE = "P1", "T1", "A1", "S1"
_GATE_CHECK, _GATE_RULES_HASH = "ntc_clean", "cqgate.testing"


def passing_verdicts() -> Any:
    """A verdict table in which every check passes, to be fed to the REAL gate."""
    import pandas as pd

    from .model.tables import Verdicts

    return Verdicts.validate(pd.DataFrame([{
        "verdict_id": "pass-1", "check_id": _GATE_CHECK, "status": "pass", "on_fail": "withhold",
        "scope": {"level": "plate_target", "plate_id": _GATE_PLATE, "target_id": _GATE_TARGET},
        "rules_hash": _GATE_RULES_HASH}]))


def gated_frame(cq: float, verdicts: Any) -> Any:
    """A one-row GatedObservations built by running the real plate-map gate and the real gate on `verdicts`."""
    import pandas as pd

    from .model.tables import Observations, WellDesign
    from .model.types import Experiment, PlateRow, Target
    from .qc.gate import apply_gate
    from .qc.plate_map_gate import ReconcilePolicy, reconcile

    key = {"plate_id": _GATE_PLATE, "well": _GATE_WELL, "target_id": _GATE_TARGET}
    observed = Observations.validate(pd.DataFrame([{
        **key, "state": "amplified", "cq": cq, "cq_vendor": cq, "censored_at_cycle": None,
        "sample_name": _GATE_SAMPLE, "task": "unknown"}]))
    design = WellDesign.validate(pd.DataFrame([{**key, "role": "sample", "sample_id": _GATE_SAMPLE}]))
    rules = {"checks": {_GATE_CHECK: {"on_fail": "withhold", "withholds": ["this_target"]}},
             "qc": {"required_checks": [_GATE_CHECK]}, "expectations": []}
    exp = Experiment.model_construct(
        doc={}, rules=rules, samples=None,
        targets=[Target(target_id=_GATE_TARGET, reporter="dye", chemistry="probe", target_role="analyte")],
        plates=[PlateRow(plate_id=_GATE_PLATE, layout="one", plate_class="routine", source_file="-", adapter="-")])
    validated = reconcile(observed, design, ReconcilePolicy({}))
    return apply_gate(validated, verdicts, rules, exp=exp, rules_hash=_GATE_RULES_HASH)[0]


def validated_observations(variant: str) -> Any:
    """ValidatedObservations of a fixture variant (produced by the real plate-map gate)."""
    from .cli.fixture import find_fixture_dir, load_tool
    from .cli.pipeline import ingest, load
    from .config.plan_compile import compile_plan
    from .layout.generate import expand

    fixtures = find_fixture_dir()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        load_tool(fixtures).generate(root / "plates", variants=[variant])
        compile_plan(fixtures / "variants" / variant / "neutral_plan.json", root / "config", expand_layout=expand,
                     load=load)
        exp = load(root / "config" / "experiment.yaml")
        exp = exp.model_copy(update={"data_root": root / "plates" / variant / "plates"})
        return ingest(exp).validated


# Dependency direction of design 3.2: layer -> layers it may import.
ALLOWED_IMPORTS: dict[str, frozenset[str]] = {
    layer: frozenset(deps.split()) for layer, deps in {
        "cli": "report provenance calling quant stats qc io layout config model",
        "report": "stats quant calling qc provenance model",
        "calling": "quant qc model",
        "quant": "qc model",
        "stats": "model",
        "qc": "layout io config model",
        "io": "config model",
        "layout": "config model",
        "config": "model",
        "provenance": "model",
        "model": "",
        "design": "model",
        "relative": "model",
        "cq": "model qc",
    }.items()
}
# Package-root modules outside the layering: constants, errors of the skeleton and test support.
SUPPORT_MODULES = frozenset({"_identity", "_unimplemented", "_version", "exit_codes", "testing", "plugins",
                             "__main__", "__init__"})


@dataclass
class ImportGraph:
    """Internal imports of the package: module name -> imported module names."""

    edges: dict[str, frozenset[str]]

    @staticmethod
    def _layer(module: str) -> str:
        parts = module.split(".")
        return parts[1] if len(parts) > 1 else "__init__"

    def imports_of(self, package: str) -> set[str]:
        """The `cqgate.<layer>` packages that `package` and its modules import, itself and support aside."""
        root = package.split(".")[0]
        found = set()
        for module, targets in self.edges.items():
            if module == package or module.startswith(package + "."):
                found |= {f"{root}.{self._layer(t)}" for t in targets if self._layer(t) not in SUPPORT_MODULES}
        return found - {".".join(package.split(".")[:2])}

    def upward_edges(self) -> list[tuple[str, str]]:
        out = []
        for module, targets in sorted(self.edges.items()):
            layer = self._layer(module)
            if layer in SUPPORT_MODULES:
                continue
            for target in sorted(targets):
                dest = self._layer(target)
                if dest != layer and dest not in SUPPORT_MODULES and dest not in ALLOWED_IMPORTS.get(layer, ()):
                    out.append((module, target))
        return out


def import_graph() -> ImportGraph:
    """AST import graph of the package source (T-GRAPH)."""
    source = Path(__file__).resolve().parent
    package = source.name
    edges = {}
    for path in sorted(source.rglob("*.py")):
        parts = [package, *path.relative_to(source).with_suffix("").parts]
        here = parts[:-1]                              # the package a relative import starts from
        targets: set[str] = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                targets.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                if not node.level:
                    base = node.module or ""
                else:
                    base = ".".join([*here[: len(here) - node.level + 1], *filter(None, [node.module])])
                if base == package:                    # `from .. import x`: the module is in the name list
                    targets.update(f"{package}.{a.name}" for a in node.names)
                else:
                    targets.add(base)
        module = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        edges[module] = frozenset(t for t in targets if t == package or t.startswith(package + "."))
    return ImportGraph(edges)


@dataclass
class MetadataView:
    """What this package declares about itself; None where `pyproject.toml` declares nothing."""

    pyproject_version: str
    package_version: str
    pyproject_license: str | None
    identity_license: str
    pyproject_repository: str | None
    identity_repository: str
    license_files: list[Path]


def metadata_view() -> MetadataView:
    """version / licence / repository of `pyproject.toml`, `_identity` and the installed package (T-META).

    The legacy CITATION.cff and nextflow.config identity are deliberately left out until F9 is resolved.
    """
    root = Path(__file__).resolve().parents[2]
    doc = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    project = doc["project"]
    module, _, attribute = doc["tool"]["setuptools"]["dynamic"]["version"]["attr"].rpartition(".")
    return MetadataView(
        pyproject_version=getattr(import_module(module), attribute),
        package_version=__version__,
        pyproject_license=project.get("license"),
        identity_license=_identity.LICENSE_ID,
        pyproject_repository=project.get("urls", {}).get("Repository"),
        identity_repository=_identity.REPOSITORY_URL,
        license_files=[root / name for name in project.get("license-files", [])],
    )
