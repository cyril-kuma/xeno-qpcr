# Provenance of code

An inventory of every routine of the **legacy xeno-qpcr repository** that the new package reuses, so that the open
ownership question (F9) has a precise list when it is resolved. Code from any other project is never reused (K11).

## Phase 0

**Nothing is reused.** The Phase 0 package code (skeleton, schemas, CLI, fixture tooling, oracle, tests, scripts) is
new. The one vendored file is the synthetic-data generator `fixtures/synthetic/core/generate_synthetic.py` and its plan
`neutral_plan.json`, produced by this project's wet-lab simulation (three small edits are listed in its docstring); it
contains no third-party code.

## Phase 1

**Nothing is reused.** Configuration, layout, adapter, ingest QC, reconciliation and manifest code are written from the
design. The block layout preset describes the plate arrangement of the synthetic fixture.

## Planned reuse (design 3.5; none copied)

| Legacy routine | Package home | Treatment |
|---|---|---|
| `bin/well_roles.py` | `qc/controls`, config control roles | idea kept; patterns become configuration |
| `bin/ingest_plate.py` | `io/adapters/quantstudio_xlsx`, `qc/ingest_guard` | column map becomes data |
| `bin/merge_ingest.py`, `bin/validate_plate_maps.py` | `qc/plate_map_gate` | four mismatch classes and exit codes kept |
| `bin/plate_qc.py` | `qc/controls`, `qc/standard_curve`, `qc/verdicts` | rewrite |
| `bin/cross_reactivity.py` | `qc/specificity` | rewrite |
| `bin/call_targets.py` | `calling/*` | split; study rules move to example config |
| `bin/replicate_concordance.py` | `stats/replicates`, `calling/collapse` | independence test kept |
| `bin/randomise.py`, `bin/randomisation_check.py` | `design/`, `stats/balance` | optional extra |
| `bin/make_report.py` | `report/` | template-driven |
| `bin/import_sample_sheet.py` | `design/`, config samples schema | two-direction reconciliation kept |

Add a row to a "Reused" table here in the same change that copies or adapts any routine.
