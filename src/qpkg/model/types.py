"""Typed configuration objects. Their shape is checked by the JSON Schemas before they are constructed."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
from pydantic import BaseModel, ConfigDict


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", arbitrary_types_allowed=True)


class Instrument(_Frozen):
    instrument_id: str
    plate_rows: int
    plate_cols: int
    dyes: list[str]
    n_cycles: int
    passive_reference: str | None = None


class Target(_Frozen):
    target_id: str
    reporter: str
    chemistry: str
    target_role: str
    multiplexed_with: str | None = None
    shared_oligo_group: str | None = None
    thresholds: dict[str, Any] = {}
    standards: dict[str, Any] | None = None


class PlateRow(_Frozen):
    plate_id: str
    layout: str
    plate_class: str
    source_file: str
    adapter: str
    adapter_options: dict[str, Any] = {}
    experiment_name: str | None = None


class Experiment(_Frozen):
    """A loaded config set. `resolved_sha256` excludes local paths (`data_root`)."""

    path: Path
    data_root: Path
    doc: dict[str, Any]
    instrument: Instrument
    targets: list[Target]
    layouts: dict[str, dict[str, Any]]
    plates: list[PlateRow]
    rules: dict[str, Any]
    rules_path: Path
    samples: pd.DataFrame | None = None
    assignment: pd.DataFrame | None = None
    overrides: list[dict[str, Any]] = []
    composition: pd.DataFrame | None = None     # `composition.csv` beside the experiment file, when there is one
    files: list[Path] = []
    documents: dict[str, Any] = {}
    resolved_sha256: str = ""

    @property
    def root(self) -> Path:
        return self.path.parent

    def source_path(self, plate: PlateRow) -> Path:
        return (self.data_root / plate.source_file).resolve()
