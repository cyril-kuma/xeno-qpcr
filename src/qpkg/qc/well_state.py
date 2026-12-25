"""The one well-state model (AUDIT S-04; design 2.5). Calling, QC and specificity read only `state` and `cq`."""

from __future__ import annotations

import math

import pandas as pd

from ..io.adapters import quantstudio_xlsx
from ..io.adapters.base import VendorVocabulary
from ..model.errors import UnreadableInput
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


def assign_states(raw: pd.DataFrame, vocab: VendorVocabulary | None, n_cycles: int) -> Observations:
    """Raw rows (plate_id, well, target_id, vendor_flag, cq_vendor, ...) to validated observations."""
    vocab = vocab or quantstudio_xlsx.vocabulary()
    frame = raw.reset_index(drop=True).copy()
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
