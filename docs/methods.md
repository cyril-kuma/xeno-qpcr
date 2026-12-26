# Methods: how `qpkg` analyses qPCR data

This describes the analysis method of `qpkg` (working name). Only part of it runs today. Each stage is labelled:

- **Implemented**: the code on `main` does this.
- **Specified (Phase n)**: written down, not executable. The command raises "not implemented yet", or `qpkg validate`
  refuses the configuration that asks for it.

Sources of the specified parts: the [design specification](project-record/package-design/report.md) (sections 2 and
4; a dated record) and the [Phase 2 rule contracts](phase2-rule-contracts.md), which refine it. Where the two differ,
the rule contracts and the current code win. The design states some numeric defaults; the engine has none (see
[Configuration](#configuration-s0-implemented)).

## Scope

The method covers qPCR assays for any organism, assay and specimen type. Targets, plate layouts, controls, acceptance
values and the claim the data may support are all configuration. The *Plasmodium* study appears only as a
[worked example](#worked-example-plasmodium-18s-synthetic).

The central rule of the design: **QC is consumed, not reported.** Calling will accept only observations that have
passed a gate, so a failed plate x target yields `withheld` calls and a re-run list, never `positive` or `negative`.
The gate is not built yet, so `qpkg` produces no calls at all today.

## Stages

| Stage | What it does | Status | Owner |
|---|---|---|---|
| S0 | load and validate the configuration | Implemented | `config/` |
| S1 | read instrument exports and check their integrity | Implemented (QuantStudio xlsx only) | `io/adapters/`, `qc/ingest_guard.py`, `qc/export_checks.py` |
| S2 | well states, layout join, plate-map gate | Implemented | `qc/well_state.py`, `layout/`, `qc/plate_map_gate.py` |
| S3 | QC checks and verdicts | Partly implemented (`qpkg qc`) | `qc/`; design 4.3-4.4, rule contracts 3-9 and 12 |
| S4 | gate and re-run list | Specified (Phase 2) | design 4.5, `qc/gate.py` (signature only) |
| S5 | calling | Specified (Phase 2) | design 4.6, rule contracts 1-2, `calling/` (signatures only) |
| S6 | quantification, specimen results, replicates, proportions | Specified (Phase 2) | design 4.6 and 4.8, rule contracts 1 and 9 |
| S7 | report, MIQE checklist, exports | Specified (Phase 3) | design 6 and 7 |

The run manifest is written by `ingest` and extended by `qc`. Module paths are relative to `src/qpkg/`.

## Inputs

**Instrument exports.** One file per plate. The only working adapter is `quantstudio_xlsx`; its sheet name, column
headers, status words and task names are data (`src/qpkg/io/adapters/quantstudio_xlsx.yaml`) and can be overridden per
plate. `rdml`, `rdes` and `generic_csv` are not built.

**Configuration set.** Either written directly or compiled from one neutral plan with `qpkg plan compile`.

| File | Holds |
|---|---|
| `experiment.yaml` | the claim, the files below, the design (assignment, join key, seed), `analysis.pipelines` |
| instrument profile | plate geometry, dyes, number of cycles |
| assay file(s) | targets: reporter, chemistry, target role (analyte, internal control, reference, calibrator), thresholds, standard series |
| layout file(s) | what each well holds: sample slot or control, target, standard quantity |
| `plates.csv` | one row per plate: layout, class, export file, adapter, optional `experiment_name` and run record columns |
| `samples.csv`, `assignment.csv` | the specimens, and the plate and slot each was run in |
| `rules.yaml` | control roles, expectations, calling rules, QC limits, consequences of failed checks |
| `config.local.yaml` | `data_root`, the local folder of the exports; not part of the configuration hash |

## Configuration (S0, implemented)

`qpkg validate` checks every file against its JSON Schema, then cross-checks the set and lists every violation: known
targets and layouts, unique ids and plate ids, reporters the instrument has, an expectation for every control well,
consistent thresholds and internal-control settings, control wells for every required check, and no refused feature.
Invalid configuration exits 5 (duplicate plate id: 3).

Rules that are not run yet fall into two groups:

- **Accepted but not run:** `specificity` (a required one gets a `not_evaluable` verdict), gate and calling settings,
  `detection_calls` and `absolute_quantification`.
- **Refused (exit 5):** the replicate clause table, `withholds: {group_by}`, `quantity_unit`, `unit_conversion` and a
  standard-series `background`; also the `relative_quantification` pipeline.

**No acceptance value lives in the engine.** A plan states the values or names a shipped profile
(`"profile": "starter"`, `src/qpkg/config/profile_starter.yaml`: example values to be confirmed per assay); a value the
plan states wins. `plan_compile_report.json` records the source of each value.

Passing validation means the configuration is consistent. No QC or calling rule has run at that point.

*MIQE topics served:* analysis rules fixed and traceable (the rules file is hashed into the manifest).

## Ingest integrity (S1, implemented)

`qpkg ingest` aborts, writing no observations, when:

- the status column read by the adapter differs from a second, independent read of the worksheet XML (exit 2);
- the export's experiment name differs from the plate's declared `experiment_name` (exit 2);
- an exported standard quantity differs from the layout by more than the assay's `standards.quantity_rel_tolerance`,
  or a tolerance is missing (exit 2);
- an exported reporter differs from the assay's (exit 2);
- a non-omitted Cq exceeds the instrument's number of cycles (exit 2);
- two plates' export files are identical (exit 2);
- a file cannot be read, or holds a status word outside the adapter's vocabulary (exit 4).

A missing `experiment_name`, or an export without a Quantity or Reporter column, is warned about and recorded in
`ingest_audit.csv`; that comparison is then not made. Empty wells are skipped and listed.

## Well state and layout (S2, implemented)

Each well x target gets one state, computed once. All later stages are to read only `state` and `cq`.

| Export evidence | State | Effective `cq` |
|---|---|---|
| omitted by the analyst | `excluded` | none |
| "amplified" with a Cq | `amplified` | the vendor Cq |
| "no amplification", with or without a Cq | `no_signal` | none (the vendor Cq is kept in `cq_vendor`) |
| "inconclusive" | `inconclusive` | none |
| no status, or "amplified" without a Cq | `undetermined` | none |

The layout says what each well should hold; control roles come from this design, not from the instrument. The
plate-map gate joins the export to it on (plate, well, target). A misplaced, wrong-slot, unexpected or absent well
aborts with exit 6. When an assignment is supplied, so does a listed specimen with no wells or a sample well of an
unlisted specimen. Validation plates
are not exempt. Where a control role declares a task hint, the instrument's task must agree with it.

Outputs: `observations.csv`, `wells.csv`, `ingest_audit.csv`, `plate_map_validation.csv`,
`specimen_reconciliation.csv`, `plates.csv` and `run_manifest.json` (input, configuration and rules hashes, software
and dependency versions, seeds). **Exit 0 means the files were read and match the design. It is not a QC pass.**

*MIQE topics served:* experimental and control groups, group sizes and replication scheme (reconciliation tables);
Cq determination settings as exported (threshold, threshold mode, baseline); allocation seed when supplied; analysis
software and versions (manifest).

## QC checks (S3, partly implemented)

`qpkg qc EXP --in DIR` reads the output folder of a completed `ingest`. It refuses the folder if the configuration,
the ingest tables or the exports have changed since, and runs the plate-map gate again. It then writes `pass`, `fail`
or `not_evaluable` verdicts for each check named in `rules.qc.required_checks`, on each plate and target it applies to
(once per target across the run for `positive_control_trend`), plus `vendor_crosscheck`, required or not, and the
records of the ingest integrity and plate-map checks. A `not_evaluable` verdict means the
evidence is absent or the check is not built; it is never a pass. Control wells are judged by an expectation row per
(control role, target role or target), and omitted wells are listed but not evaluated.

| Check | Passes when | Status |
|---|---|---|
| `ntc_clean`, `extraction_blank_clean` | the control shows no amplification at or below the control cap | Implemented |
| `positive_control` | the control amplifies, within the configured window (plate median, run median or run mean +/- k SD) | Implemented |
| `matrix_negative` | no analyte amplifies in the matrix-only control | Implemented |
| `ipc_matrix_control` | the internal control meets its expectation row in the matrix control | Implemented |
| `control:<role>` | a custom control role meets its expectation row | Implemented |
| `standards_complete` | every routine level has at least `min_replicates_amplified` amplified wells, and at least `curve_fit.min_levels` levels do | Implemented |
| `curve_fit` | R2, slope and efficiency of Cq against log10(quantity) are within limits | Implemented |
| `replicate_dispersion` | standard replicate Cq range is within the limit | Implemented |
| `specificity` | validation plates show no off-target amplification; missing evidence is never "clean" | Phase 2: `not_evaluable` |
| `vendor_crosscheck` | the package's own fit agrees with the vendor's (informational) | Implemented |
| `positive_control_trend` | no plate's positive-control mean drifts from the other plates' | Implemented |

The expectation outcome `shift_le` (a bounded Cq delay against a reference control) is implemented. A positive-control
window centred on `reference_series` has no data source and is always `not_evaluable`.

`qc` also writes `ipc_flags.csv`: whether the internal control worked, per sample, well or plate according to
`ipc.scope`. The flags are inputs to calling and withhold nothing themselves. The standard-curve fits go to
`curve_fits.csv`; the fit, dispersion and cross-check definitions are in
[rule contracts 12](phase2-rule-contracts.md#12-curve-fit-dispersion-and-vendor-cross-check).

**Verdicts are recorded, not yet enforced.** Without the gate, a failed check withholds nothing.

*MIQE topics served:* NTC, extraction-blank, positive and matrix controls; inhibition testing; calibration curve slope,
intercept and r2; PCR efficiency and its confidence interval; repeatability of the standards. Not yet: tested linear
range; outlier handling.

## Gate (S4, specified, Phase 2)

A plate x target is `closed` when any verdict that withholds it is `fail` or `not_evaluable`; `not_evaluable` does not
close when `gate.not_evaluable_as` is `pass` (default `fail`). `review` verdicts are listed but do not close. A verdict
can withhold its own target, dependent targets, the whole plate, or (rule contracts 3) every sample sharing a sample
attribute with the failing control; this last form is refused today. A written override can waive named verdicts,
giving `open_override`. Closed pairs go to a re-run list with reason codes. A `specificity` verdict that is `fail`, or
`not_evaluable` under the same setting, closes dependents only when a calling rule relies on specificity.

*MIQE topics served (once built):* data quality summary; disposition of outliers and overrides.

## Calling (S5, specified, Phase 2)

For each plate, sample and target:

1. A closed pair is `withheld`. No Cq decision is made.
2. A well is positive when `amplified` with Cq at or below `positive_cq_max` (inclusive). Later amplification is
   `negative` with the reason recorded. `no_signal`, `inconclusive` and `undetermined` wells are not positive, so an
   inconclusive well can end in a `negative` call; `excluded` wells are ignored.
3. Replicate wells are combined by the replicate policy: `any`, `majority` or `all`, or an ordered clause table that
   may also return `indeterminate` (rule contracts 2; the table is refused today). Disagreeing or widely spread replicates are flagged.
4. A positive with Cq above `low_level_cq_min_exclusive` is labelled `low_level`.
5. The internal positive control protects negatives only: a `negative` with a failing internal control becomes
   `invalid`; a `positive` or `indeterminate` stands.

Call states are `positive`, `negative`, `indeterminate`, `invalid` and `withheld`; only `negative` is ever reported as
negative.

*MIQE topics served (once built):* inhibition testing, as the per-sample internal-control outcome.

## Quantification and summaries (S6, specified, Phase 2)

- **Curve.** The S3 fit ([rule contracts 12](phase2-rule-contracts.md#12-curve-fit-dispersion-and-vendor-cross-check));
  efficiency (%) = (10^(-1/slope) - 1) x 100.
- **Quantity.** For positives on open pairs, 10^((Cq - intercept) / slope) with an interval. Values outside the
  standards' range are labelled.
- **Specimen result.** `detected` if any analyte is positive; `not_detected` if all analytes are negative; otherwise
  `indeterminate`.
- **Proportions.** Wilson intervals over `detected` and `not_detected` specimens; the excluded count is reported
  beside them.
- **Replicate plates.** The design's primary plate supplies the call; pairs are compared for concordance.

Relative quantification is a registered name only and is refused.

*MIQE topics served (once built):* statistical methods for uncertainty.

## Reports and exports (S7, specified, Phase 3)

Report (Markdown, HTML), MIQE-informed evidence checklist, and RDES / RDML v1.3 export. None exists yet.

*MIQE topics served (once built):* raw data and Cq in a standard format; data quality summary.

## Units

| Quantity | Unit and convention |
|---|---|
| Cq | cycles; `cq_max` bounds are inclusive, `cq_min_exclusive` bounds exclusive |
| standard quantity | the unit of the assay's `standards.levels` (copies per reaction in the examples) |
| efficiency | percent; slope in cycles per log10 of quantity |
| `quantity_rel_tolerance` | fraction of the declared quantity |
| wells | row letter and column without padding (`A1`) |

`standards.quantity_unit` and `unit_conversion` (reported value = declared quantity x factor) are specified in rule
contracts 9 and refused today. A standard-series `background` is refused until Phase 4.

## MIQE and FAIR: what is claimed

No compliance is claimed. The MIQE topics named above follow the design's 2009-structure scaffold (design 6.3). The
full MIQE 2.0 item list has not been verified, `src/qpkg/miqe_items.yaml` is empty, and no checklist is produced yet.
Many MIQE items (extraction, oligo sequences and lots, reaction conditions) can only be supplied by the laboratory.

On FAIR (design 6.4), the package has plain CSV tables, versioned JSON Schemas and a provenance manifest today.
Standard-format export is not built, and the licence, repository home, persistent identifier and data distribution are
open decisions ([decision record](project-record/DECISIONS.md), F1 and F9).

## Worked example: *Plasmodium* 18S (synthetic)

[`examples/plasmodium-18s-detection`](../examples/plasmodium-18s-detection/README.md): *P. falciparum* (FAM),
*P. malariae* (VIC), *P. ovale* (NED) and an internal control (Cy5, multiplexed with Pf) in synthetic *Anopheles
gambiae* abdomen extracts, on six routine plates and one validation plate. The claim is abdominal infection
prevalence, not a sporozoite rate. These are not the legacy study's plates or rules.

Values stated by the plan:

| Setting | Value |
|---|---|
| positive cut-off; low-level tier | Cq <= 40; 38 < Cq <= 40 |
| internal-control limit | Cq <= 32 |
| curve acceptance | R2 >= 0.99; slope -3.58 to -3.10; efficiency 90-110 %; at least 5 levels |
| standard replicate range | <= 1.0 Cq |
| replicate policy | `positive_if: any`, sample replicate range <= 1.5 Cq |
| positive-control window | plate median +/- 2 Cq |

The plan also states the consequence of a plate failure (withhold the plate x target), which the other required checks
take on the analyte targets. From the `starter` profile: the standard-quantity tolerance (0.01), control sample names,
corrective actions, and the exceptions (replicate dispersion goes to review, and so does a failure on the internal
control in any control, including the matrix control). The profile also configures a specificity failure to withhold
dependents, but that is inactive here: `specificity` is not a required check and no calling rule relies on it.

**What runs today:** `plan compile`, `validate`, `ingest` and `qc` on generated exports. On this dataset `qc` writes
211 verdicts: 203 `pass` and 8 `fail` (five control checks, one curve fit, two replicate dispersions).
**What does not:** the gate, calling and everything after them. The expected results for this dataset (252 calls: 48
withheld, 161 negative, 30 positive, 13 invalid) come from the fixture's ground truth and from an independent oracle
(`fixtures/synthetic/oracle.py`) that shares no code with the package. They are the target for Phase 2, not package
output.
