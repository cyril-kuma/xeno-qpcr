"""Closed vocabularies of the data model (design 2.5, 2.8, 2.9). Pure constants; no behaviour."""

WELL_STATES = ("amplified", "no_signal", "inconclusive", "undetermined", "excluded")
# `indeterminate` is a replicate-policy outcome (a clause table that cannot decide); the gate never produces it.
CALL_STATES = ("positive", "negative", "indeterminate", "invalid", "withheld")
# What one clause of a replicate-policy table may decide: a call the replicate wells themselves can support.
# `invalid` (internal control) and `withheld` (the gate) are decided elsewhere.
REPLICATE_CALLS = ("positive", "negative", "indeterminate")
# Collapse over the targets of one specimen (design 2.10).
SPECIMEN_RESULTS = ("detected", "not_detected", "indeterminate")
GATE_STATES = ("open", "closed", "open_override")
VERDICT_STATUSES = ("pass", "fail", "not_evaluable")
CONSEQUENCES = ("withhold", "review", "none")
# Where a verdict is recorded (verdict `scope.level`); also the scope a registered check declares.
CHECK_SCOPES = ("well", "plate_target", "plate", "run")
# Plate x target pairs a verdict closes (design 4.5). A mapping `{group_by: <sample attribute>}` is the further form.
WITHHOLD_SCOPES = ("this_target", "dependents", "plate")

# The checks the engine declares (design 4.3), each with the scope of its verdict. `model.registry` seeds the check
# registry from this table and is the source of truth for the ids a configuration may use (`check_ids()`); a
# plugin or a later PR adds an id with `register_check`. Custom control roles add `control:<role>` ids (registry).
BUILTIN_CHECK_SCOPES = {
    "ntc_clean": "plate_target",
    "extraction_blank_clean": "plate_target",
    "positive_control": "plate_target",
    "matrix_negative": "plate_target",
    "ipc_matrix_control": "plate_target",
    "standards_complete": "plate_target",
    "curve_fit": "plate_target",
    "replicate_dispersion": "plate_target",
    "specificity": "plate_target",
    "vendor_crosscheck": "plate_target",
    "ingest_integrity": "run",
    "plate_map_gate": "plate",
    "positive_control_trend": "run",
}
CHECK_IDS = tuple(BUILTIN_CHECK_SCOPES)
RECONCILE_STATUSES = ("matched", "misplaced", "unexpected", "absent", "wrong_slot")
SPECIMEN_STATUSES = ("matched", "no_wells", "unlisted")
