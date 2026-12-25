"""Closed vocabularies of the data model (design 2.5, 2.8, 2.9). Pure constants; no behaviour."""

WELL_STATES = ("amplified", "no_signal", "inconclusive", "undetermined", "excluded")
CALL_STATES = ("positive", "negative", "invalid", "withheld")
GATE_STATES = ("open", "closed", "open_override")
VERDICT_STATUSES = ("pass", "fail", "not_evaluable")
CONSEQUENCES = ("withhold", "review")
