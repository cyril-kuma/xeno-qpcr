"""Expand a layout generator into explicit wells, and validate a layout document (design 5.4)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection
from typing import Any

from ..model.checks import schema_errors
from ..model.errors import ConfigError
from .grids import position, well_name
from .registry import block_template


def _sample_positions(template: dict[str, Any], width: int) -> list[tuple[int, int]]:
    cells = [tuple(c) for c in template["sample_cells"]]
    for col in range(template["fill_from_column"], width):
        cells += [(row, col) for row in template["fill_rows"]]
    return cells


def _template(overrides: dict[str, Any]) -> dict[str, Any]:
    template = block_template()
    for key, value in overrides.items():
        template[key] = {**template[key], **value} if isinstance(value, dict) else value
    return template


def _sample_id(role: str, pattern: str, **fields: Any) -> str:
    try:
        return pattern.format(**fields)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
        allowed = ", ".join(f"{{{field}}}" for field in fields)
        raise ConfigError(f"block_template.names.{role}: {pattern!r} may use only {allowed}") from exc


def _block(template: dict[str, Any], params: dict[str, Any], target: str) -> list[tuple[tuple[int, int], dict]]:
    """(relative position, entry) pairs of one target block."""
    names = template["names"]
    levels, reps = params.get("standards", []), params.get("standard_replicates", 0)
    if len(levels) > len(template["standard_rows"]) or reps > len(template["standard_columns"]):
        raise ConfigError(f"the block template holds {len(template['standard_rows'])} standard levels x "
                          f"{len(template['standard_columns'])} replicates; asked for {len(levels)} x {reps}")
    out = []
    for level, (row, quantity) in enumerate(zip(template["standard_rows"], levels, strict=False), start=1):
        name = _sample_id("standard", names["standard"], target=target, level=level)
        for index, col in enumerate(template["standard_columns"][:reps], start=1):
            out.append(((row, col), dict(role="standard", sample_id=name, quantity=float(quantity),
                                         level_index=level, replicate_index=index)))
    for role, count in params.get("controls", {}).items():
        cells = template["controls"].get(role)
        if cells is None or count > len(cells):
            raise ConfigError(f"the block template cannot hold {count} {role!r} control wells")
        for index, cell in enumerate(cells[:count], start=1):
            name = _sample_id(role, names.get(role, role + "_{target}"), target=target)
            out.append((tuple(cell), dict(role=role, sample_id=name, replicate_index=index)))
    width, slots, n = params["block_width"], params.get("sample_slots", 0), params.get("replicates", 1)
    cells = _sample_positions(template, width)
    if slots * n > len(cells):
        raise ConfigError(f"{slots} slots x {n} replicates do not fit a block with {len(cells)} sample positions")
    for k, cell in enumerate(cells[: slots * n]):
        out.append((cell, dict(role="sample", sample_id="", slot=k // n + 1, replicate_index=k % n + 1)))
    return out


def expand(layout: dict[str, Any], internal_controls: Collection[str] = ()) -> dict[str, Any]:
    """The layout with generator wells made explicit; entries of `wells` override them per (well, target).

    An internal control sharing a standard well has no quantity of its own.
    """
    generator = layout.get("generator")
    if not generator or generator["kind"] == "custom":
        return layout
    errors = schema_errors("layout", {"wells": [], **layout}, f"layout {layout.get('layout_id')}")
    if errors:
        raise ConfigError(errors)
    kind, params = generator["kind"], generator.get("params", {})
    if not params.get("targets") or "block_width" not in params:
        raise ConfigError(f"layout {layout.get('layout_id')}: generator needs targets and block_width")
    template = _template(params.get("template", {}))
    targets = params["targets"]
    wells: dict[tuple[str, str], dict[str, Any]] = {}

    def place(cell: tuple[int, int], origin: tuple[int, int], target: str, entry: dict) -> None:
        row, col = cell
        if kind == "target_rows":
            row, col = col, row
        row, col = row + origin[0], col + origin[1]
        if not (0 <= row < layout["rows"] and 0 <= col < layout["cols"]):
            raise ConfigError(f"layout {layout.get('layout_id')}: block of {target} leaves the plate")
        well = well_name(row, col)
        if (well, target) in wells:
            raise ConfigError(f"layout {layout.get('layout_id')}: {well} x {target} is used twice")
        if target in internal_controls:
            entry = {k: v for k, v in entry.items() if k != "quantity"}
        wells[well, target] = {"well": well, "target_id": target, **entry}

    for block in targets:
        # multiplex_wells: every target is read in the wells of the first block
        anchor = targets[0] if kind == "multiplex_wells" else block
        origin = (anchor.get("row", 0), anchor.get("col", 0))
        name = anchor["target_id"] if kind == "multiplex_wells" else block["target_id"]
        placed = (block["target_id"], *block.get("companions", []))
        only_controls = kind != "multiplex_wells" and all(t in internal_controls for t in placed)
        for cell, entry in _block(template, params, name):
            if only_controls and entry["role"] == "standard":
                continue        # a block holding only internal controls has no standard series
            for target in placed:
                place(cell, origin, target, entry)
    for entry in layout.get("wells", []):
        wells[entry["well"], entry["target_id"]] = dict(entry)
    ordered = sorted(wells.values(), key=lambda w: (position(w["well"]), w["target_id"]))
    return {**layout, "wells": ordered}


def slot_wells(layout: dict[str, Any]) -> dict[int, set[str]]:
    """slot number -> wells, from the explicit `slots` table and the per-well `slot` entries."""
    slots: dict[int, set[str]] = {}
    for entry in layout.get("slots", []):
        slots.setdefault(entry["slot"], set()).update(entry["wells"])
    for entry in layout.get("wells", []):
        if "slot" in entry:
            slots.setdefault(entry["slot"], set()).add(entry["well"])
    return slots


def validate(layout: dict[str, Any], internal_controls: Collection[str] = ()) -> list[str]:
    """Violations of an expanded layout (design 5.4 `layout.validate`)."""
    name = f"layout {layout.get('layout_id')}"
    problems = []
    seen: Counter = Counter()
    samples: dict[str, set] = {}
    held_slots: dict[str, set] = {}
    for entry in layout["wells"]:
        row, col = position(entry["well"])
        if row >= layout["rows"] or col >= layout["cols"]:
            problems.append(f"{name}: well {entry['well']} is outside the {layout['rows']} x {layout['cols']} grid")
        seen[entry["well"], entry["target_id"]] += 1
        samples.setdefault(entry["well"], set()).add(entry["sample_id"])
        if "slot" in entry:
            held_slots.setdefault(entry["well"], set()).add(entry["slot"])
        needs_quantity = entry["role"] == "standard" and entry["target_id"] not in internal_controls
        if needs_quantity and entry.get("quantity") is None:
            problems.append(f"{name}: standard well {entry['well']} x {entry['target_id']} has no quantity")
    problems += [f"{name}: ({well}, {target}) appears {n} times" for (well, target), n in seen.items() if n > 1]
    problems += [f"{name}: well {well} holds more than one sample id or slot"
                 for well, ids in samples.items() if len(ids) > 1 or len(held_slots.get(well, ())) > 1]
    used = {e["well"] for e in layout["wells"]}
    slots = slot_wells(layout)
    for slot, wells in sorted(slots.items()):
        if slot < 1:
            problems.append(f"{name}: slot {slot} is out of range (slots start at 1)")
        problems += [f"{name}: slot {slot} names well {w} that the layout does not use" for w in sorted(wells - used)]
    if "expected_controls" in layout:
        counts = Counter((e["role"], e["target_id"]) for e in layout["wells"] if e["role"] != "sample")
        expected = {(role, t): n for role, per in layout["expected_controls"].items() for t, n in per.items()}
        for key in sorted(set(counts) | set(expected)):
            if counts.get(key, 0) != expected.get(key, 0):
                problems.append(f"{name}: {key[0]} x {key[1]} has {counts.get(key, 0)} wells, "
                                f"expected_controls says {expected.get(key, 0)}")
    return problems
