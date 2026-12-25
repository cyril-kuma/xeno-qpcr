"""Two-direction plate-map and specimen reconciliation (design 4.2). Validation plates are not exempt."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any, NamedTuple

import pandas as pd

from ..model.errors import PlateMapError
from ..model.ids import normalise
from ..model.tables import Observations, Table, WellDesign

_KEY = ["plate_id", "well", "target_id"]
_TOKEN = object()


class ReconcilePolicy(NamedTuple):
    task_hints: dict[str, str]        # role -> instrument task hint; a role without one is not task-checked
    id_rule: str = "exact"


class ValidatedObservations(Table):
    """Observations that matched their declared design. Only `reconcile` constructs one."""

    schema_name = "observation"

    def __init__(self, frame: pd.DataFrame, validation: list[dict], token: object = None):
        if token is not _TOKEN:
            raise TypeError("ValidatedObservations is produced only by qc.plate_map_gate.reconcile")
        super().__init__(frame)
        self.validation = validation


def _ids(values: list[str], rule: str) -> dict[str, str]:
    """raw -> normalised for the ids of ONE source; two of its ids becoming one aborts."""
    unique = pd.Series(sorted(set(values)), dtype=str)
    return dict(zip(unique, normalise(unique, rule), strict=True))


def reconcile(obs: Observations, design: WellDesign, policy: ReconcilePolicy) -> ValidatedObservations:
    """Join on (plate, well, target); any row that is not `matched` aborts with the full table.

    `obs` carries the export's `sample_name` and `task` beside the observation columns.
    """
    data, plan = obs.frame, design.frame
    exported = _ids(list(data["sample_name"]), policy.id_rule)
    designed = _ids(list(plan["sample_id"]), policy.id_rule)
    observed = {tuple(r[k] for k in _KEY): r for r in data.to_dict("records")}
    if len(observed) != len(data):
        dup = data[data.duplicated(_KEY, keep=False)][_KEY].values.tolist()[:5]
        raise PlateMapError(f"the export holds several rows for one well x target: {dup}")
    expected = {tuple(r[k] for k in _KEY): r for r in plan.to_dict("records")}
    elsewhere = {(r["plate_id"], designed[r["sample_id"]]) for r in plan.to_dict("records") if r["role"] == "sample"}
    rows = []
    for key in sorted(set(observed) | set(expected)):
        got, want = observed.get(key), expected.get(key)
        row = dict(zip(_KEY, key, strict=True), status="matched", detail=None,
                   expected_sample_id=want and want["sample_id"], expected_role=want and want["role"],
                   observed_sample_id=got and got["sample_name"], observed_task=got and got["task"])
        if want is None:
            row.update(status="unexpected", detail="the layout declares nothing here")
        elif got is None:
            row.update(status="absent", detail="declared in the layout, missing from the export")
        else:
            hint = policy.task_hints.get(want["role"])
            if exported[got["sample_name"]] != designed[want["sample_id"]]:
                moved = (key[0], exported[got["sample_name"]]) in elsewhere and want["role"] == "sample"
                row.update(status="wrong_slot" if moved else "misplaced",
                           detail=f"expected {want['sample_id']}, export says {got['sample_name']!r}")
            elif hint is not None and str(got["task"]).casefold() != hint.casefold():
                row.update(status="misplaced", detail=f"design role {want['role']!r} expects instrument task "
                                                      f"{hint!r}, export says {got['task']!r}")
        rows.append(row)
    bad = [r for r in rows if r["status"] != "matched"]
    if bad:
        lines = [f"  {r['plate_id']} {r['well']} {r['target_id']}: {r['status']}: {r['detail']}" for r in bad[:20]]
        more = f"\n  ... and {len(bad) - 20} more" if len(bad) > 20 else ""
        raise PlateMapError(f"plate-map mismatch in {len(bad)} well x target rows:\n" + "\n".join(lines) + more,
                            rows=rows)
    return ValidatedObservations(data.reset_index(drop=True), rows, _TOKEN)


def reconcile_specimens(samples: list[str], assignment: pd.DataFrame, design: pd.DataFrame,
                        id_rule: str = "exact", non_specimens: Collection[str] = ()) -> list[dict[str, Any]]:
    """Both directions: every listed specimen has wells, every sample well belongs to a listed sample.

    A listed sample in `non_specimens` needs no wells.
    """
    wells = design[design["role"] == "sample"]
    listed_ids = _ids(samples, id_rule)
    assigned_ids = _ids(list(assignment["sample"]), id_rule)
    well_ids = _ids(list(wells["sample_id"]), id_rule)
    listed = {key: raw for raw, key in listed_ids.items()}
    spelled = {key: raw for source in (well_ids, assigned_ids) for raw, key in source.items()}
    per: dict[str, pd.DataFrame] = dict(list(wells.groupby(wells["sample_id"].map(well_ids), sort=False)))
    assigned_keys = set(assigned_ids.values())
    rows = []
    for key in sorted(set(listed) | assigned_keys | set(per)):
        mine = per.get(key)
        n_wells = 0 if mine is None else len(mine.drop_duplicates(["plate_id", "well"]))
        status = "unlisted" if key not in listed else ("matched" if n_wells else "no_wells")
        if status == "no_wells" and listed[key] in non_specimens:
            continue
        rows.append(dict(sample_id=listed.get(key) or spelled[key], status=status, listed=key in listed,
                         assigned=key in assigned_keys, n_wells=n_wells,
                         n_plates=0 if mine is None else mine["plate_id"].nunique()))
    bad = [r for r in rows if r["status"] != "matched"]
    if bad:
        raise PlateMapError("specimen reconciliation failed: "
                            + "; ".join(f"{r['sample_id']}: {r['status']}" for r in bad[:20]), specimens=rows)
    return rows
