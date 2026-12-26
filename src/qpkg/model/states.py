"""Closed vocabularies of the data model (design 2.5, 2.8, 2.9). Pure constants; no behaviour."""

WELL_STATES = ("amplified", "no_signal", "inconclusive", "undetermined", "excluded")
CALL_STATES = ("positive", "negative", "invalid", "withheld")
GATE_STATES = ("open", "closed", "open_override")
VERDICT_STATUSES = ("pass", "fail", "not_evaluable")
CONSEQUENCES = ("withhold", "review", "none")

# Registered QC check ids (design 4.3). The checks themselves live in `qc`; configuration is validated against
# this list, so it sits in the leaf layer.
CHECK_IDS = ("ntc_clean", "extraction_blank_clean", "positive_control", "matrix_negative", "ipc_matrix_control",
             "standards_complete", "curve_fit", "replicate_dispersion", "specificity", "vendor_crosscheck",
             "ingest_integrity", "plate_map_gate")
RECONCILE_STATUSES = ("matched", "misplaced", "unexpected", "absent", "wrong_slot")
SPECIMEN_STATUSES = ("matched", "no_wells", "unlisted")
