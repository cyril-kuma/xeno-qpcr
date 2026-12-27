"""Seeded fault injector of the scenario suite (Phase 2 plan 7.5). SYNTHETIC DATA ONLY.

`scenarios/scenarios.json` is the table: per scenario the injected fault (`fault`, edits of the base variant's
workbooks), the config edits that belong to it (`setup`, applied before ingest), the rules it is judged by (`rules`,
applied before the Phase 2 stages) and the expected outcome per stage with its owning PR. This module only edits
files; it imports nothing from `cqgate`.

The seed decides which wells a fault with `pick` lands on, among wells that are equivalent for the expected outcome,
so one seed always gives the same workbooks.
"""

from __future__ import annotations

import csv
import json
import random
import shutil
from pathlib import Path
from typing import Any

import openpyxl
import yaml

HERE = Path(__file__).resolve().parent
TABLE = HERE / "scenarios" / "scenarios.json"
DIGESTS = HERE / "scenarios" / "digests.json"
HEADER_ROW = 47
IDENTITY = ("Well", "Well Position", "Omit", "Sample Name", "Target Name", "Task", "Reporter", "Quencher")


def table() -> dict[str, Any]:
    return json.loads(TABLE.read_text(encoding="utf-8"))


def scenarios() -> dict[str, dict[str, Any]]:
    return {s["id"]: s for s in table()["scenarios"]}


# ------------------------------------------------------------------ workbooks

def _columns(ws) -> dict[str, int]:
    return {c.value: c.column for c in ws[HEADER_ROW] if c.value}


def _rows(ws, where: dict[str, Any]) -> list[int]:
    columns = _columns(ws)
    return [r for r in range(HEADER_ROW + 1, ws.max_row + 1)
            if ws.cell(r, columns["Well Position"]).value
            and all(ws.cell(r, columns[k]).value == v for k, v in where.items())]


def _matched(ws, op: dict[str, Any], rng: random.Random) -> list[int]:
    found = _rows(ws, op["where"])
    if not found:
        raise ValueError(f"fault {op} matches no row")
    return sorted(rng.sample(found, op["pick"])) if "pick" in op else found


def _set(ws, op, rng) -> None:
    columns = _columns(ws)
    for r in _matched(ws, op, rng):
        for name, value in op["values"].items():
            ws.cell(r, columns[name]).value = value


def _change(ws, op, rng, names: dict[str, Any]) -> None:
    columns = _columns(ws)
    for r in _matched(ws, op, rng):
        for name, fn in names.items():
            cell = ws.cell(r, columns[name])
            if isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                cell.value = fn(cell.value)


def _shift(ws, op, rng) -> None:
    _change(ws, op, rng, {name: lambda v, d=delta: v + d for name, delta in op["shift"].items()})


def _scale(ws, op, rng) -> None:
    _change(ws, op, rng, {op["column"]: lambda v: v * op["factor"]})


def _delete(ws, op, rng) -> None:
    for r in reversed(_matched(ws, op, rng)):
        ws.delete_rows(r)


def _empty_wells(ws, op, rng) -> None:
    columns = _columns(ws)
    used = {ws.cell(r, columns["Well Position"]).value for r in _rows(ws, {})}
    free = [f"{row}{col}" for row in "ABCDEFGH" for col in range(1, 13) if f"{row}{col}" not in used]
    for name in rng.sample(free, op["count"]):
        r = ws.max_row + 1
        ws.cell(r, columns["Well Position"], name)
        ws.cell(r, columns["Omit"], False)
        ws.cell(r, columns["CT"], "Undetermined")


def _swap_names(ws, op, rng) -> None:
    column = _columns(ws)["Sample Name"]
    first, second = op["names"]
    a, b = _rows(ws, {"Sample Name": first}), _rows(ws, {"Sample Name": second})
    for rows, name in ((a, second), (b, first)):
        for r in rows:
            ws.cell(r, column).value = name


def _swap_readings(ws, op, rng) -> None:
    """Exchange everything measured (not the identity of the well) between the two rows matching `where`."""
    first, second = _matched(ws, op, rng)
    for name, column in _columns(ws).items():
        if name not in IDENTITY:
            a, b = ws.cell(first, column), ws.cell(second, column)
            a.value, b.value = b.value, a.value


WORKBOOK_OPS = {"set": _set, "shift": _shift, "scale": _scale, "delete": _delete, "empty_wells": _empty_wells,
                "swap_names": _swap_names, "swap_readings": _swap_readings}


def build(scenario_id: str, base_plates: Path, out: Path, seed: int | None = None) -> list[str]:
    """Write `<out>/plates/*.xlsx` (the base plates with the fault) and `<out>/scenario.json`.

    Returns the names of the workbooks whose content the fault changed, in order.
    """
    scenario = scenarios()[scenario_id]
    seed = table()["seed"] if seed is None else seed
    rng = random.Random(f"{seed}:{scenario_id}")
    plates = out / "plates"
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(base_plates, plates)
    books: dict[str, Any] = {}
    changed: set[str] = set()
    for op in scenario["fault"]:
        if op["op"] == "swap_files":
            first, second = (plates / f"{p}.xlsx" for p in op["plates"])
            held = first.read_bytes()
            first.write_bytes(second.read_bytes())
            second.write_bytes(held)
            changed |= {first.name, second.name}
            continue
        name = f"{op['plate']}.xlsx"
        if name not in books:
            books[name] = openpyxl.load_workbook(plates / name)
        WORKBOOK_OPS[op["op"]](books[name]["Results"], op, rng)
        changed.add(name)
    for name, book in books.items():
        book.save(plates / name)
    (out / "scenario.json").write_text(json.dumps(scenario, indent=2) + "\n", encoding="utf-8")
    return sorted(changed)


# ------------------------------------------------------------------ config sets

def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def _write_csv(path: Path, columns: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, columns, restval="", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _read_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _write_yaml(path: Path, doc: Any) -> None:
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


def _yaml(cfg: Path, op) -> None:
    doc = _read_yaml(cfg / op["file"])
    *parents, leaf = op["path"].split(".")
    node = doc
    for key in parents:
        node = node.setdefault(key, {})
    node[leaf] = op["value"]
    _write_yaml(cfg / op["file"], doc)


def _experiment_names(cfg: Path, op) -> None:
    """Declare in the plates table the experiment name the base generator writes into each export."""
    columns, rows = _read_csv(cfg / "plates.csv")
    for row in rows:
        row["experiment_name"] = f"SYNTHETIC_{table()['base_variant']}_{row['plate_id']}"
    _write_csv(cfg / "plates.csv", [*dict.fromkeys([*columns, "experiment_name"])], rows)


def _batches(cfg: Path, op) -> None:
    """A sample attribute in `samples.csv`; control names that need a value are listed with their own kind."""
    columns, rows = _read_csv(cfg / "samples.csv")
    rows += [{"sample_id": s, "sample_kind": kind} for s, kind in op["extra_samples"].items()]
    value = {s: batch for batch, members in op["members"].items() for s in members}
    for row in rows:
        row[op["attribute"]] = value.get(row["sample_id"], op["default"])
    _write_csv(cfg / "samples.csv", [*columns, op["attribute"]], rows)


def _layout_without(cfg: Path, op) -> None:
    """Point one plate at a copy of its layout that declares no wells of `role`."""
    columns, rows = _read_csv(cfg / "plates.csv")
    row = next(r for r in rows if r["plate_id"] == op["plate"])
    layout = _read_yaml(cfg / "layouts" / f"{row['layout']}.yaml")
    layout["layout_id"] = row["layout"] = op["new"]
    layout["wells"] = [w for w in layout["wells"] if w["role"] != op["role"]]
    _write_yaml(cfg / "layouts" / f"{op['new']}.yaml", layout)
    _write_csv(cfg / "plates.csv", columns, rows)
    experiment = _read_yaml(cfg / "experiment.yaml")
    experiment["layouts"].append(f"layouts/{op['new']}.yaml")
    _write_yaml(cfg / "experiment.yaml", experiment)


CONFIG_OPS = {"yaml": _yaml, "experiment_names": _experiment_names, "batches": _batches,
              "layout_without": _layout_without}


def patch_config(scenario_id: str, cfg: Path, part: str = "setup") -> None:
    """Apply the scenario's `setup` or `rules` edits to the config set compiled from the base variant."""
    for op in scenarios()[scenario_id][part]:
        CONFIG_OPS[op["op"]](cfg, op)
