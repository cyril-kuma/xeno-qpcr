"""Independent status checksum and drift abort (AUDIT V-01).

The status column is read a second time straight from the worksheet XML, without `io.excel` or either of its
engines, and compared well by well with what the adapter returned.
"""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from ..io.adapters.base import RawRun, unpadded
from ..model.errors import IngestIntegrityError, UnreadableInput

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_REF = re.compile(r"([A-Z]+)([0-9]+)")


def _string(node: ElementTree.Element) -> str:
    return "".join(t.text or "" for t in node.iter(f"{_NS}t"))


def _sheet_rows(path: Path, sheet: str):
    """Yield {column letters: text} per worksheet row."""
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            shared = [_string(si) for si in ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))]
        book = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        rel_id = next(s.get(_REL_ID) for s in book.iter(f"{_NS}sheet") if s.get("name") == sheet)
        rels = ElementTree.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        target = next(r.get("Target") for r in rels if r.get("Id") == rel_id)
        member = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
        for row in ElementTree.fromstring(archive.read(member)).iter(f"{_NS}row"):
            cells = {}
            for cell in row.iter(f"{_NS}c"):
                kind, value = cell.get("t"), cell.find(f"{_NS}v")
                if kind == "inlineStr":
                    text = _string(cell)
                elif value is None:
                    continue
                elif kind == "s":
                    text = shared[int(value.text)]
                else:
                    text = value.text or ""
                cells[_REF.match(cell.get("r"))[1]] = text.strip()
            yield cells


def _status_column(path: Path, spec: dict[str, Any]) -> list[tuple[str, str, str]]:
    titles = [spec["columns"][k] for k in ("well", "target_id", "vendor_flag", "sample_name", "task")]
    letters: list[str] | None = None
    out = []
    try:
        for cells in _sheet_rows(path, spec["sheet"]):
            if letters is None:
                found = {text: col for col, text in cells.items()}
                if all(t in found for t in titles):
                    letters = [found[t] for t in titles]
                continue
            well, target, flag, sample, task = (cells.get(c, "") for c in letters)
            if well and (sample or target or task):          # an empty well is skipped, as the adapter skips it
                out.append((unpadded(well.upper()), target, flag))
    except (OSError, KeyError, StopIteration, IndexError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
        raise UnreadableInput(f"{path}: independent re-read failed ({type(exc).__name__}: {exc})") from exc
    if letters is None:
        raise IngestIntegrityError(f"{path}: independent re-read found no header row with {', '.join(titles)}")
    return sorted(out)


def guard(raw_run: RawRun, path: Path, spec: dict[str, Any]) -> dict[str, Any]:
    """Audit fields of one plate; raises when the two reads disagree.

    A dialect with `independent_reread: false` gets the weaker guarantee, recorded as such.
    """
    if not spec.get("independent_reread", True):
        return {"independent_reread": False, "status_sha256": None}
    mine = sorted((str(r.well), str(r.target_id), r.vendor_flag if isinstance(r.vendor_flag, str) else "")
                  for r in raw_run.itertuples())
    other = _status_column(Path(path), spec)
    if mine != other:
        differing = sorted(set(mine) ^ set(other))[:5]
        raise IngestIntegrityError(f"{path}: status column drift: adapter read {len(mine)} rows, the independent "
                                   f"re-read {len(other)}; differing (well, target, status): {differing}")
    return {"independent_reread": True,
            "status_sha256": hashlib.sha256(json.dumps(other).encode("utf-8")).hexdigest()}
