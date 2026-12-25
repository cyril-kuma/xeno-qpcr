# Fixture and oracle changes

Every change to a variant's `expected/` (the oracle's output) needs an entry here saying **which rule changed and
why**, and a refreshed digest table below. The oracle and the package are updated together
(design 8.6). `tests/golden/test_expected_outputs_are_recorded.py` fails when the table is stale.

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

## Expected-output digests

| variant | sha256 of `expected/*.csv` |
|---|---|
| `syn-384` | c49da4a34f15c62336f8f52acfe2a4a488161c614bc49160532d8d6c3cc17516 |
| `syn-core` | 46ef2fd7d8bb5791812355dde2d5f065fa08200681578bee7794d128066ffb0f |
| `syn-core+composition` | ca2ad59a16527906247f695a44a32122e44322207756a1d05f4a8054782168a2 |
| `syn-dup` | 92964bc2edb8dee5de7da01f14736f86b01b487eeb5dda265572fb662138601e |
| `syn-generic` | de4e924a666154e51b338a909635bc582b736cf99d7191103965b701ab0ba439 |
| `syn-s02` | c4c4c742afcfb6be0cf77ea8d31eb91510a384af433d946a14f7fabc427c7809 |
| `syn-s03` | 46ef2fd7d8bb5791812355dde2d5f065fa08200681578bee7794d128066ffb0f |
| `syn-s04` | 46ef2fd7d8bb5791812355dde2d5f065fa08200681578bee7794d128066ffb0f |
| `syn-v1` | cf9e12160c9b2d111914625701ff8605948c08576450a5ec662497f8f6571e23 |
