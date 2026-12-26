# Fixture and oracle changes

Every change to a variant's `expected/` (the oracle's output) needs an entry here saying **which rule changed and
why**. The oracle and the package are updated together (design 8.6).
`tests/contract/test_repository_hygiene.py` fails when `expected/` changes without a change to this file.

## Entries

### Phase 0 - initial fixture and oracle

- Vendored the `syn-core` generator and plan (seed 20261225). Two edits: optional plan argument; the OLS fit
  values in `expected_curve_fits.csv` are rounded to 9 decimals so that the fixture verifies byte-for-byte across
  BLAS builds (the unrounded last digits of `numpy.polyfit` differ between platforms).
- Added the variants of design 8.2: `syn-core+composition`, `syn-s02`, `syn-s03`, `syn-s04` (derived from
  `syn-core`), `syn-384`, `syn-dup`, `syn-v1`, `syn-generic` (generated).
- Oracle rules as written in the design: well-state from the status column, control expectation matrix, own OLS curve
  fit with R2 >= 0.99, slope -3.58..-3.10, efficiency 90-110 %, standards dispersion range > 1.0 Cq (review),
  sample range flag 1.5 Cq, positive window +-2 Cq about the plate median, control contamination cap 40,
  IPC <= 32 per sample, positive <= 40 with the `low_level` tier for 38 < Cq <= 40, `any` replicate policy.
  These numeric defaults are design assumptions awaiting bench confirmation (design Q5).
- Checks that fail with `on_fail: withhold` close the plate x target; `replicate_dispersion`,
  `sample_dispersion`, `ipc_matrix_control` and `specificity` are `review` (design Q3, option A).

### Phase 0 - verdict rows aligned with design 2.6 and 4.3

Only `verdicts.csv` changes; calls, gate decisions, curve fits and replicate pairs are unchanged.

- A positive control that amplifies outside the window is `FAIL_positive_drift`; a silent one stays
  `FAIL_positive_no_amplification`.
- New rows: `vendor_crosscheck` (review; `vendor=null` when the export has no statistics), `ingest_integrity` and
  `plate_map_gate`. The design marks the last two `abort`, which the verdict schema does not allow as `on_fail`;
  they carry `withhold`.
- IPC-channel expectations (review) for NTC, extraction-blank, standard and positive wells. The design names no
  check for standard wells on the IPC channel; they are reported under `standards_complete`.
- A plate with no matrix-negative IPC wells gives `ipc_matrix_control` `not_evaluable`.
- The vendored generator now takes the seed recorded in `failure_manifest.json` and the positive Cq cut-off of its
  expected calls from the plan.

### Phase 0 - standards completeness and control cap

No committed `expected/` file changes.

- `standards_complete` needs an amplified well at every standard level on the plate, not only the minimum number of
  levels; `curve_fit` is `not_evaluable` below that minimum (design 4.3).
- The control contamination cap defaults to `positive_cq_max` (design 2.6), so `control_cq_cap` left the default rules
  and therefore `variant.json` and the generated variants' `plan.json`.

The control contamination cap override is now spelled `control_amplification_cq_max` (design 5.3) in the oracle and
variant builder. No committed `expected/` file changes.

### Decoupling - the neutral plan names its acceptance policy

No committed `expected/` file changes; no oracle rule changes.

The engine no longer supplies acceptance values, so each variant's `neutral_plan.json` now names
`"profile": "starter"`, and states the study family's matrix-control verdict code `FAIL_host_cross_reactivity` (the
engine's own code is `FAIL_matrix_negative_amplified`).

### Phase 2 contracts - neutral plans name their analysis

No committed `expected/` file changes; no oracle rule changes (the oracle reads the variant descriptor, not the plan).

Every variant's `neutral_plan.json` gains `"analysis": {"pipelines": [{"name": "detection_calls", "params": {}}]}`,
because `experiment.analysis.pipelines` is now required and the engine has no default. The fixture builder
(`variants.py::ANALYSIS`) writes it; the vendored `core/neutral_plan.json` generator input is unchanged.
