"""Experiment loader (design 3.3, 5.1): read every referenced file, schema-check it, cross-check the set."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from ..model.checks import schema_errors
from ..model.errors import ConfigError, DuplicatePlateId
from ..model.tables import parse_row, read_csv_text
from ..model.types import Experiment, Instrument, PlateRow, Target
from .validate import validate_config_set

LOCAL_FILE = "config.local.yaml"
COMPOSITION_FILE = "composition.csv"    # optional, beside the experiment file
SAMPLES_SCHEMA_SUFFIX = ".schema.yaml"


class _Loader:
    def __init__(self, path: Path):
        self.path = path
        self.root = path.parent
        self.problems: list[str] = []
        self.files: list[Path] = []
        self.documents: dict[str, Any] = {}       # every config file as parsed; what the resolved hash covers

    def resolve(self, ref: str) -> Path | None:
        path = self.root / ref
        if not path.is_file():
            self.problems.append(f"{ref}: referenced file not found under {self.root}")
            return None
        self.files.append(path)
        return path

    def yaml(self, ref: str, default: Any = None) -> Any:
        path = self.resolve(ref)
        if path is None:
            return default
        try:
            self.documents[ref] = yaml.safe_load(path.read_text(encoding="utf-8"))
            return self.documents[ref]
        except (yaml.YAMLError, UnicodeDecodeError) as exc:
            self.problems.append(f"{ref}: not valid YAML: {exc}")
            return default

    def text_table(self, ref: str, path: Path) -> pd.DataFrame:
        frame = read_csv_text(path)
        self.documents[ref] = frame.to_dict("records")
        return frame

    def checked(self, schema: str, instance: Any, where: str) -> bool:
        errors = schema_errors(schema, instance, where)
        self.problems += errors
        return not errors

    def table(self, schema: str, ref: str) -> pd.DataFrame | None:
        path = self.resolve(ref)
        if path is None:
            return None
        frame = self.text_table(ref, path)
        rows = [parse_row(schema, r) for r in frame.to_dict("records")]
        for i, row in enumerate(rows):
            self.checked(schema, row, f"{ref} row {i + 1}")
        columns = list(frame.columns)
        missing = [c for c in _required(schema) if c not in columns]
        if missing:
            self.problems.append(f"{ref}: missing column(s) {', '.join(missing)}; available: {', '.join(columns)}")
        return pd.DataFrame(rows, columns=columns, dtype=object)


def _required(schema: str) -> list[str]:
    from ..model.schema_defs import build_schema

    return build_schema(schema)["required"]


def _plate_rows(loader: _Loader, ref: str) -> list[PlateRow]:
    frame = loader.table("plate", ref)
    if frame is None or "plate_id" not in frame.columns:
        return []
    if frame.empty:
        loader.problems.append(f"{ref}: no plate rows")
    duplicates = sorted(k for k, n in Counter(frame["plate_id"]).items() if n > 1)
    if duplicates:
        raise DuplicatePlateId(f"{ref}: duplicate plate_id {', '.join(duplicates)}")
    rows = []
    for record in frame.to_dict("records"):
        record = {k: v for k, v in record.items() if not (v is None or (isinstance(v, float) and pd.isna(v)))}
        if not schema_errors("plate", record):
            rows.append(PlateRow(**record))
    return rows


_TYPES: dict[str, Callable[[str, str], Any]] = {
    "str": lambda v, _: v,
    "int": lambda v, _: int(v),
    "float": lambda v, _: float(v),
    "date": lambda v, fmt: dt.datetime.strptime(v, fmt),
}


_SPEC_KEYS = {"required": list, "types": dict, "date_format": str, "group_by": list}


def _check_samples(loader: _Loader, ref: str, frame: pd.DataFrame, join_key: str) -> None:
    """The sample rows, then the optional study-specific `samples.schema.yaml`."""
    if join_key not in frame.columns:
        loader.problems.append(f"{ref}: join key {join_key!r} is not a column; available columns: "
                               + ", ".join(frame.columns))
        return
    for i, row in enumerate(frame.to_dict("records"), start=1):
        sample = {"sample_id": row.pop(join_key)}
        kind = row.pop("sample_kind", "")
        if kind:
            sample["sample_kind"] = kind
        if not sample["sample_id"]:
            loader.problems.append(f"{ref} row {i}: empty sample id")
        loader.checked("sample", {**sample, "attributes": row}, f"{ref} row {i}")
    schema_ref = str(Path(ref).with_suffix(SAMPLES_SCHEMA_SUFFIX))
    if not (loader.root / schema_ref).is_file():
        return
    spec = loader.yaml(schema_ref, {}) or {}
    if not isinstance(spec, dict):
        loader.problems.append(f"{schema_ref}: must be a mapping of {', '.join(_SPEC_KEYS)}")
        return
    bad = [str(k) for k, v in spec.items()
           if k not in _SPEC_KEYS or not (v is None or isinstance(v, _SPEC_KEYS[k]))
           or (isinstance(v, list) and not all(isinstance(c, str) for c in v))]
    if bad:
        loader.problems.append(f"{schema_ref}: unknown or malformed key(s) {', '.join(bad)}")
        return
    types = spec.get("types") or {}
    for column in [*(spec.get("group_by") or []), *types]:
        if column not in frame.columns:
            loader.problems.append(f"{schema_ref}: {column!r} is not a column of {ref}; available: "
                                   + ", ".join(frame.columns))
    for column in spec.get("required") or []:
        if column not in frame.columns:
            loader.problems.append(f"{ref}: required column {column!r} is missing; available: "
                                   + ", ".join(frame.columns))
        elif (frame[column].fillna("") == "").any():
            loader.problems.append(f"{ref}: column {column!r} has empty values")
    for column, kind in types.items():
        if str(kind) not in _TYPES:
            loader.problems.append(f"{schema_ref}: unknown type {kind!r}; known: {', '.join(_TYPES)}")
            continue
        for i, value in enumerate(frame[column] if column in frame.columns else [], start=1):
            try:
                if value not in (None, ""):
                    _TYPES[kind](str(value), spec.get("date_format") or "%Y-%m-%d")
            except ValueError:
                loader.problems.append(f"{ref} row {i}: {column}={value!r} is not a {kind}")


def _json_safe(value: Any) -> Any:
    """Parsed YAML as JSON can hold it: string keys, dates as ISO text."""
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    if isinstance(value, dt.date):
        return value.isoformat()
    return value if value is None or isinstance(value, (str, int, float)) else str(value)


def resolved_config_hash(exp: Experiment) -> str:
    """sha256 of the canonical JSON of every parsed config document; `config.local.yaml` is not one of them."""
    text = json.dumps(_json_safe(exp.documents), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_experiment(path: Path, *, expand_layout: Callable | None = None, check_layout: Callable | None = None,
                    validators: Sequence[Callable[[Experiment], list[str]]] = ()) -> Experiment:
    """Load and validate a config set; raises `ConfigError` listing every violation.

    `expand_layout` / `check_layout` are `layout.generate.expand` / `validate`, and `validators` the cross-field
    checks of the layers above; all are passed in because `config` sits below them.
    """
    path = Path(path).resolve()
    loader = _Loader(path)
    if not path.is_file():
        raise ConfigError(f"{path}: experiment file not found")
    doc = loader.yaml(path.name, {}) or {}
    if not loader.checked("experiment", doc, path.name):
        raise ConfigError(loader.problems)
    local_path = loader.root / LOCAL_FILE
    try:
        local = (yaml.safe_load(local_path.read_text(encoding="utf-8")) or {}) if local_path.is_file() else {}
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{LOCAL_FILE}: not valid YAML: {exc}") from exc
    if not isinstance(local, dict) or not isinstance(local.get("data_root", "."), str):
        raise ConfigError(f"{LOCAL_FILE}: must be a mapping with a text data_root")
    unknown = sorted(set(local) - {"data_root"})
    if unknown:
        loader.problems.append(f"{LOCAL_FILE}: only local paths belong here; unknown key(s) {', '.join(unknown)}")
    data_root = (loader.root / local.get("data_root", ".")).resolve()

    plates = _plate_rows(loader, doc["plates"])
    instrument = loader.yaml(doc["instrument_profile"], {})
    instrument_ok = loader.checked("instrument", instrument, doc["instrument_profile"])
    targets: list[Target] = []
    for ref in doc["assays"]:
        assay = loader.yaml(ref, {})
        if loader.checked("assay", assay, ref):
            targets += [Target(**{k: v for k, v in t.items() if v is not None}) for t in assay["targets"]]
    internal = frozenset(t.target_id for t in targets if t.target_role == "internal_control")
    layouts: dict[str, dict] = {}
    for ref in doc["layouts"]:
        layout = loader.yaml(ref, {})
        if not loader.checked("layout", layout, ref):
            continue
        if layout.get("generator", {}).get("kind", "custom") != "custom":
            if expand_layout is None:
                loader.problems.append(f"{ref}: a generator layout needs an expander")
                continue
            try:
                layout = expand_layout(layout, internal)
            except ConfigError as exc:
                loader.problems += exc.violations
                continue
        if layout["layout_id"] in layouts:
            loader.problems.append(f"{ref}: duplicate layout_id {layout['layout_id']}")
        layouts[layout["layout_id"]] = layout
        if check_layout is not None:
            loader.problems += check_layout(layout, internal)
    rules_ref = doc["rules"]
    rules = loader.yaml(rules_ref, {})
    rules_ok = loader.checked("rules", rules, rules_ref)

    design = doc.get("design", {})
    join_key = design.get("join_key", "sample_id")
    samples = assignment = None
    if "samples" in doc:
        samples_path = loader.resolve(doc["samples"])
        if samples_path is not None:
            samples = loader.text_table(doc["samples"], samples_path)
            _check_samples(loader, doc["samples"], samples, join_key)
    columns = [] if samples is None else list(samples.columns)
    loader.problems += [f"{path.name}: design.group_by column {c!r} is not a column of the sample list"
                        for c in design.get("group_by", []) if c not in columns]
    if "assignment" in design:
        assignment = loader.table("assignment", design["assignment"])
    composition = None
    if (loader.root / COMPOSITION_FILE).is_file():
        composition = loader.table("composition", COMPOSITION_FILE)
    overrides: list[dict] = []
    if "overrides" in doc:
        records = loader.yaml(doc["overrides"], []) or []
        if not isinstance(records, list):
            loader.problems.append(f"{doc['overrides']}: must be a list of override records")
            records = []
        for i, record in enumerate(records):
            records[i] = record = _json_safe(record)
            if loader.checked("override", record, f"{doc['overrides']}[{i}]"):
                overrides.append(record)
    if "lab_metadata" in doc:
        loader.yaml(doc["lab_metadata"])  # hashed now; its schema arrives with the MIQE checklist

    if not (instrument_ok and rules_ok and targets):
        raise ConfigError(loader.problems or ["no usable assay targets"])
    exp = Experiment(path=path, data_root=data_root, doc=doc, instrument=Instrument(**instrument), targets=targets,
                     layouts=layouts, plates=plates, rules=rules, rules_path=loader.root / rules_ref,
                     samples=samples, assignment=assignment, overrides=overrides, composition=composition,
                     files=loader.files, documents=loader.documents)
    problems = loader.problems + validate_config_set(exp)
    problems += [violation for validator in validators for violation in validator(exp)]
    if problems:
        raise ConfigError(problems)
    return exp.model_copy(update={"resolved_sha256": resolved_config_hash(exp)})
