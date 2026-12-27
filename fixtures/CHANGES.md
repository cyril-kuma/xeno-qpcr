# Fixture and oracle changes

Every change to a variant's `expected/` (the oracle's output) needs an entry here saying **which rule changed and
why**. The oracle and the package are updated together (design 8.6).
`tests/contract/test_repository_hygiene.py` fails when `expected/` changes without a change to this file.

## Entries

### Phase 2 gate - review items on every pair they are about

Only `gate_decisions.csv` changes. A failing `review` verdict without a target (`specificity`), or on the
internal-control target (`ipc_matrix_control`), is now listed in `review_checks` of every pair of its plate; before,
only a verdict naming the pair's own target was listed, so these appeared nowhere (design 4.5, F06).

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

### Assay design - the generator and oracle read it; second kind `syn-rtq-rel`

No committed `expected/` file of the nine existing variants changes (no file under their `expected/` is in the diff).
`variant.json` of every variant, and `plan.json` of the generated ones, gain a `design` object; no plate workbook, ground
truth or oracle output changes.

- The control roles, the sample names that carry them, the check and reason code each drives, and the internal-control
  channel expectation moved out of `oracle.py` and `gen_variant.py` into the variant's assay design (`variants.py`:
  `DETECTION_DESIGN` for the existing family, `RELATIVE_DESIGN` for the new one). Nothing in the oracle or the generator
  spells a target id, a role or a control sample name any more: renaming them in a design only renames them in the
  generator's ground truth and the oracle's outputs (`tests/oracle/test_generic_structure.py`); the detection family's
  `neutral_plan.json` is the exception (see Known follow-ups). The vendored `core/generate_synthetic.py` keeps its own literals:
  it is the frozen original and is out of that test's scope.
- A failure that makes a withholding control amplify at or below the control cap now closes the plate x target pair in the ground truth as well, so
  the expected withheld set of a new variant comes from its failure injection rather than a hand-written list (the
  existing variants' hand-written lists are unchanged and win).
- New variant `syn-rtq-rel` (seed 20261230): RT-qPCR gene expression, one analyte target and a reference gene, 384-well,
  singlicate sample wells, three plates of 16 samples (8 calibrator, 8 treated, neutral names), no standards, no
  extraction blank, no matrix negative, no internal-control channel. Custom control role `no_rt` (sample names
  `NoRT_<target>`) drives the check `no_rt_clean` (`FAIL_no_rt_expectation`, withhold). Injected: a contaminated NTC
  (Q02 x analyte) and a contaminated no-RT (Q03 x reference); both close their plate x target pair.
- Caveat on engine coverage of the second kind: the tests take `syn-rtq-rel` through the engine only as far as plan
  compile and ingest. Its gates and calls are checked through the oracle. `no_rt_clean` is not in the neutral plan's
  `required_checks`: the engine's contract for it is `control:no_rt`, which it cannot execute yet; that follows with the
  verdict work.
- Relative-quantification ground truth (test data only, no engine behaviour): the generator writes
  `ground_truth/expected_relative_expression.csv` and the latent fold changes; the oracle writes
  `expected/relative_expression.csv` (2^-ddCq against the declared reference gene and calibrator group, efficiency
  stated in the design; `withheld` when either gene's plate pair is closed). The two must agree (`check_oracle`).
- `expected_curve_fits.csv` and `expected/curve_fits.csv` are header-only for a design without standards.

Known follow-ups:

- The detection family's `neutral_plan.json` still takes its control roles, layout counts and control expectations from
  `core/neutral_plan.json`, not from the assay design. A `--plan` override that renames a detection design's roles or
  sample-name patterns therefore yields a neutral plan that does not describe its own workbooks.

### Verdict framework - the no-RT control is `control:no_rt`; the oracle reads omitted wells and `shift_le`

`syn-rtq-rel` only: `expected/verdicts.csv`, `expected/gate_decisions.csv` and `expected/calls.csv` (`withheld_by`)
change, and so do its `variant.json`, `plan.json` and `neutral_plan.json`. No plate workbook or ground truth changes.

- The check of the custom role is now named as the engine names it, `control:no_rt` (rule contract 7), instead of the
  design's placeholder `no_rt_clean`; the neutral plan requires it, so the engine evaluates it. Statuses, reason codes,
  evidence wells and closed pairs are unchanged.

Oracle rules added, none of which changes a committed output of any variant:

- A well the export marks omitted is `excluded`: no rule reads it. A control whose wells are all omitted is
  `not_evaluable`, and so are the standards checks of a series omitted in full. A sample whose wells for a target are
  all omitted gets no call row; what calling reports for it is for PR-E to decide.
- A failing `standards_complete` lists the silent wells of the short levels as evidence, and reads an optional
  `min_replicates_amplified` (1 when a descriptor states none).
- An internal-control expectation may be `shift_le` (`reference_role`, `max_shift_cq`), rule contract 4. With no
  wells of the judged role it is `NOT_EVALUABLE_no_wells`; with no amplified reference well,
  `NOT_EVALUABLE_no_reference`.

### Scenario acceptance suite (Phase 2, PR-S)

No committed `expected/` file changes; no oracle rule, generator or variant changes.

- New `fixtures/synthetic/scenarios/scenarios.json` (Q00-Q12 and the guards L-1 to L-4), the seeded injector
  `faults.py` (seed 20261226) and `scenarios/digests.json` (content digests of the workbooks each fault changes), all
  written for this repository from the software test's list of expected behaviour. The scenarios are built on `syn-dup`.
- A change to `syn-dup` or to the injector changes `digests.json`; `cqgate fixture verify` reports it.

### Specificity - evidence must be observed, and an observed bleed always fails

No committed `expected/` file changes. The oracle's `specificity` rule (contracts section 12) is tightened:

- A declared-`present` well counts as own-positive evidence only when it is detected (amplified at or below the control
  cap), no longer merely because it is declared.
- Host-negative evidence is needed by every analyte target (the fewest of any target is reported), and an
  `inconclusive` well is no evidence.
- A detection in a well declared `absent` fails the check even when other evidence is short, instead of being reported
  as `insufficient_evidence`.

### Phase 2 curve checks - dispersion without evidence, new optional rules

No committed `expected/` file of any variant changes.

- `replicate_dispersion` is now `not_evaluable`, not absent or passed, when the curve cannot be fitted or no standard
  level has two amplified wells, and `NOT_EVALUABLE_no_wells` when a series is omitted in full.
- The standard dispersion range is compared exactly on the stored text.
- New descriptor keys, used by tests only: `trend_k_sd` and `trend_on_fail` (cross-plate positive-control trend),
  `positive_window_k_sd` (`run_mean_sd`), `curve_judge_by` with `curve_confidence_level` (judge on the interval), and
  per-target `targets[].rules`.
