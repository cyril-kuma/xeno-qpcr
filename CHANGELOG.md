# Changelog

## Unreleased

Renamed: the replacement package is named `cqgate`; it was formerly called `qpkg`. The import name, the
command, the `QPKG_*` environment variables (now `CQGATE_*`), the base error class (now `CqgateError`), the
schema-id prefix and the entry-point group prefix all change with it. No behaviour changes.

The replacement package `cqgate` up to the Phase 2 verdict table, and
documentation corrections; no legacy code changed. The gate, calling and
quantification are not implemented.

- README: banner stating that QC is reported, not enforced and that results
  from the legacy scripts are not reportable; known defects recorded; the
  suite is **75 cases** in 48 test functions (the 1.1.0 entry below says 62);
  the 60 plate exports are git-ignored and not tracked in this repository.
- The 1.1.0 entry below says CI regenerates the fixture; no CI existed then.
  `.github/workflows/ci.yml` is added now with a `legacy-baseline` job that
  runs the 75 legacy cases unchanged.
- New top-level directories `src/`, `fixtures/`, `scripts/`, plus `pyproject.toml`
  and new test sub-directories under `tests/`. See `docs/package-overview.md`.
- `cqgate` Phase 1 (contracts, configuration, ingest, layout): `validate`, `plan compile`, `ingest`, `schema` and
  `fixture` commands, and the `examples/generic-detection` config set. Status and known follow-ups are in
  `docs/package-overview.md`.
- `cqgate` decoupled from the original study: no acceptance value in the engine (plans state them or name the `starter`
  profile), required checks derived from the layouts' control wells, wider geometry, chemistry, claim and plate-class
  schemas, overridable control roles and block template, and the `examples/plasmodium-18s-detection` worked example.
- `cqgate` Phase 2 contracts (no behaviour): call state `indeterminate`, new rule vocabulary, feature, check and
  pipeline registries, required `experiment.analysis.pipelines`. See `docs/phase2-rule-contracts.md`.
- `cqgate gate` and `cqgate override add`: the gate over a verdict table (cascades, group scope, overrides bound to the
  table's hash), writing `gate_decisions.csv` and `rerun_list.csv`; only the gate can construct
  `GatedObservations`. New schema `rerun_list`; `gate_decision` gains `withheld_samples`. `rerun_list.csv` has a
  `section` column: `withheld` rows, then `review` rows for the pairs with review items.
- `cqgate` standard-curve fit with confidence intervals, replicate dispersion, cross-plate positive-control trend,
  `run_mean_sd` window and informational vendor cross-check, run by `cqgate qc`, which also writes `curve_fits.csv` (the
  cross-check runs whether or not it is required); per-target curve and dispersion limits are now accepted. A required `curve_fit` now needs
  `qc.curve_fit.confidence_level` (plan key `curve_confidence_level`; the starter profile states it).
- `cqgate ingest` no longer takes a wrong plate, quantity, reporter or Cq as valid: it aborts (exit 2) when the export's
  experiment name differs from the plates table's optional `experiment_name`, when an exported standard quantity differs
  from the layout beyond the assay's `standards.quantity_rel_tolerance` (a missing tolerance is an error naming that
  key), when a reporter differs from the assay's, when a non-omitted Cq exceeds the declared cycles, or when two plates'
  exports are identical files; two plate rows naming one workbook, an `--out` that would overwrite an input, or one
  holding a `plates.csv` that no earlier manifest lists, is a config error. An undeclared `experiment_name` or a missing
  Quantity or Reporter column is warned on stderr. Empty wells (no sample, target and task) are skipped and listed in
  `ingest_audit.csv`; the plates table (run date, operator, extra columns) is written as `plates.csv`; `primary` is
  unique per (sample, target), internal controls aside; a rotor of up to 100 positions declares as 1 x N; ingest says
  "QC not performed (Phase 2 not run)" in its output and manifest.
- `cqgate qc EXP --in DIR` (Phase 2, PR-C1): per-plate verdicts for every plate x target pair (`verdicts.csv`) and
  internal-control flags (`ipc_flags.csv`) of an ingested run, including `control:<role>` checks and the `shift_le`
  rule; `outcome_shift_le` and `check_control_role` are now executable. Nothing is withheld until the gate lands. See
  `docs/phase2-rule-contracts.md`.
- Synthetic fixture: generator and oracle read control roles, names, checks and reason codes from each variant's assay
  design; new gene-expression variant `syn-rtq-rel` (ten variants).
- Documentation: README now leads with `cqgate` and its status; new `docs/methods.md`; the legacy pipeline's reasoning
  and study results moved from the README to `docs/Workflow.md`.

## 1.1.0

The pipeline now reads one `data/sample_sheet.xlsx` — a `specimens` tab and an
`assignment` tab — in place of `data/metadata/Metadata.csv` and the
11-sheet laboratory tracking workbook. The tracking workbook stays with the
bench: it records what was done, it keeps being edited after an analysis is
frozen, and its hand-transcribed `Results_Entry` sheet was a second source of
truth for numbers the instrument exports already carry.

**Breaking.** `--tracker` and `--metadata` are replaced by `--sample_sheet`,
and `--randomise` now takes `--specimens` (a CSV, or a sample sheet whose
`specimens` tab holds them). Results are unchanged: every number in the 1.0.0
run is reproduced exactly, including the allocation chi-square statistics.

**Two checks replace one that would have become circular.** The 1.0.0 import
cross-checked the workbook's `Plate_Maps` sheet against `Sample_Assignment`,
two independent transcriptions of the same allocation. Generated from a single
source those tabs would validate nothing while still reporting a pass, so the
plate-map tab is gone and `slot_id` is instead checked against the three well
columns, which are typed independently and related by the Layout A mapping.
The specimens and assignment tabs are reconciled in both directions and the
counts reported, with `--max_unmatched_specimens` stopping a run where the
join has broken; `specimen_status` is derived from that reconciliation rather
than hand-maintained. `Balance_Check` is dropped — it was only printed, and
the balance it showed is recomputed from the assignment.

## 1.0.0

First release. The workflow takes raw QuantStudio exports of singleplex 18S
rRNA TaqMan qPCR assays for *Plasmodium falciparum*, *P. malariae* and
*P. ovale* through MIQE quality control to zone-stratified prevalence
estimates, in the order the study was carried out: randomisation, sample
assignment, plate maps, then the analysis of what was run.

**Stages.** `RANDOMISE` (design-time, reached with `--randomise`),
`IMPORT_SAMPLE_SHEET`, `INGEST_PLATE`, `MERGE_WELLS`, `VALIDATE_PLATE_MAPS`,
`PLATE_QC`, `CROSS_REACTIVITY`, `CALL_TARGETS`, `REPLICATE_CONCORDANCE`,
`RANDOMISATION_CHECK`, `REPORT`. Each is a standalone CLI in `bin/`.

**The dataset this release was validated on.** 60 routine plates, 5760 wells,
714 specimens assigned and run, 701 with metadata and analysed. All 2160
specimen wells match the randomised assignment. All 180 plate × target
standard curves pass at R² ≥ 0.99. No control failure in any of the four
classes. Plate ICC of detection 0.000 against 0.755 by collection site and
0.538 by bioclimatic zone, with 0 of 60 plates at 0% or 100% positivity.

**Two findings this release surfaces rather than absorbs.**

- Nine of the eighteen inter-plate replicate comparisons carry identical Cq
  *and* identical Cq-confidence across the two plates, so the second record
  duplicates the first rather than measuring it again. The replicate arm is
  reported as not estimable and does not support a reproducibility claim for
  this dataset.
- The *P. malariae* and *P. ovale* oligonucleotide cells in
  `docs/Assay_design.md` §2 held duplicated text. The duplication is removed
  and the provenance recorded, but the forward/reverse assignment for both
  species still needs verification against Shokoples *et al.* (2009) Table 1,
  because the co-detection exclusion rule cites that table.

**Requirements.** Nextflow 25.10 or later with the strict syntax parser
(`NXF_SYNTAX_PARSER=v2` on 25.04–25.10; the default from 26.04). Python 3.11
with pandas, numpy, scipy, statsmodels, openpyxl, python-calamine and
tabulate; `environment.yml` pins them for the `conda` profile.

**Testing.** 62 pytest regression tests, and a two-plate synthetic fixture the
`test` profile runs the whole workflow on, so CI exercises every stage without
real specimen data. The fixture's generators are in `tests/fixtures/` and CI
regenerates it rather than trusting the committed copy.
