"""The one well-state model (AUDIT S-04; design 2.5). Calling, QC and specificity read only `state` and `cq`."""

from __future__ import annotations

import math

import pandas as pd

from ..io.adapters.base import VendorVocabulary
from ..model.errors import IngestIntegrityError, UnreadableInput
from ..model.tables import Observations

CENSORED = ("no_signal", "undetermined")


def _state(flag: str | None, has_cq: bool, omitted: bool, vocab: VendorVocabulary) -> tuple[str, str]:
    if omitted:
        return "excluded", "vendor_omit"
    if not vocab.flags:
        return ("amplified", "") if has_cq else ("undetermined", "no_cq")
    if flag is None:
        return "undetermined", "cq_without_flag" if has_cq else "no_cq_no_flag"
    if flag in vocab.no_amplification:
        return "no_signal", "vendor_no_amplification"
    if flag in vocab.inconclusive:
        return "inconclusive", "vendor_inconclusive"
    if flag in vocab.amplified:
        return ("amplified", "") if has_cq else ("undetermined", "amplified_flag_without_cq")
    raise UnreadableInput(f"vendor status {flag!r} is not in the adapter vocabulary")


def assign_states(raw: pd.DataFrame, vocab: VendorVocabulary, n_cycles: int) -> Observations:
    """Raw rows (plate_id, well, target_id, vendor_flag, cq_vendor, ...) to validated observations."""
    frame = raw.reset_index(drop=True).copy()
    _reject_cq_beyond_cycles(frame, n_cycles)
    states, reasons = [], []
    for row in frame.to_dict("records"):
        flag = row.get("vendor_flag")
        cq = row.get("cq_vendor")
        state, reason = _state(None if pd.isna(flag) else str(flag), cq is not None and math.isfinite(cq),
                               bool(row.get("omitted", False)), vocab)
        states.append(state)
        reasons.append(reason)
    frame["state"], frame["state_reason"] = states, reasons
    frame["cq"] = pd.to_numeric(frame["cq_vendor"]).where(frame["state"] == "amplified")
    frame["censored_at_cycle"] = pd.Series([n_cycles if s in CENSORED else None for s in states], dtype=object)
    return Observations.validate(frame)


def _reject_cq_beyond_cycles(frame: pd.DataFrame, n_cycles: int) -> None:
    """A Cq above the declared cycle count cannot come from this run, so the declaration or the file is wrong."""
    cq = pd.to_numeric(frame["cq_vendor"], errors="coerce")
    beyond = (cq > n_cycles) & ~frame.get("omitted", pd.Series(False, index=frame.index)).fillna(False).astype(bool)
    if beyond.any():
        wells = [f"{r.plate_id} {r.well} {r.target_id}: {r.cq_vendor}" for r in frame[beyond].itertuples()]
        raise IngestIntegrityError(f"{len(wells)} well x target rows hold a Cq above the declared {n_cycles} cycles "
                                   f"(instrument n_cycles): {'; '.join(wells[:10])}"
                                   + (f"; ... and {len(wells) - 10} more" if len(wells) > 10 else ""))
