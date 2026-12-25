# Software design specification: a general-purpose, FAIR-oriented, MIQE-informed qPCR analysis package

- **Task:** qpcr-package-design (scout; design deliverable only) | **Date:** 2026-12-25
- **Inputs:** `qpcr-lavish-audit/report.md` (cited `AUDIT`), `qpcr-wetlab-miqe-sim/report.md` plus its `simulated/` fixture and ground truth (cited `WET`, `GT`), `qpcr-landscape-rea/report.md` (cited `LAND`), and the captain's recorded decisions (Section 0.2).
- **Companion:** `report.html` (same content, with navigation).
- **Working name:** the package is called **`qpkg`** in this document (import name `qpkg`, CLI `qpkg`). It is a placeholder, not a proposal: the real name is Question Q1, and the rename is mechanical (Section 3.6).
- **Hard constraints observed:** no implementation and no code in the xeno-qpcr project; nothing was run on, and no file was opened in, `data/plates`; no code from any other project was read into or copied into this design (concepts, file-format specifications and vocabularies only); F1 and F9 are not resolved (Section 10.5 shows the design is valid under each option).

## 0 How to read this document

### 0.1 Statement tags

Every normative or factual statement carries one of three tags. Tables carry the tag in a column or in the table caption.

| Tag | Meaning |
|---|---|
| **[E]** | **Existing, verified.** True of the current repository, the synthetic fixture or a cited report, and checked against the cited line, file or number. The source is named. Numbers in `GT` were recomputed in this session from `ground_truth/*.csv` (Appendix A). |
| **[P]** | **Proposed.** A design decision made by this document. Nothing described as [P] exists yet. A builder implements it as written unless a Question in Section 11 says otherwise. |
| **[A]** | **Assumption.** Something this design relies on that could not be verified here (for example a numeric default that needs bench confirmation, or a third-party behaviour). Each [A] names how it is retired. |

### 0.2 Captain decisions this design is built on (all [E] as inputs; their realisation is [P])

| # | Decision (captain, 2026-12-25) | Where it is realised |
|---|---|---|
| K1 | Plates in `data/plates` were run with the older `primers.xlsx`/`.docx` conditions; v2.1 is the planned re-run | 5.6 (two example configs) |
| K2 | Paper claim is abdominal infection prevalence | 2.1 (`claim`), 5.6, 7.4 |
| K3 | Positive cut-off Cq <= 40, with a labelled 38 < Cq <= 40 low-level tier | 4.6, 8.3 (T-LOW) |
| K4 | Singlicate and replicate wells both first-class; dispersion QC when n >= 2 | 2.5, 4.5, 4.6 |
| K5 | Per-(control role, target) expectation matrix, configurable IPC scope | 2.6, 4.4, 5.2 |
| K6 | A failed plate x target withholds calls and lists them for re-run; override only on a written reason | 2.9, 4.5, 4.7 |
| K7 | All ten missing MIQE lab-metadata items supplied by the bench | 6.3, 5.4 |
| K8 | The synthetic dataset becomes the seeded regression fixture, extended with 384-well and duplicate-sample layouts | 8.2 |
| K9 | The neutral plan is the working draft the captain edits | 5.3 (`plan compile`) |
| K10 | Python-first core; R interoperability through RDML/CSV | 1.1, 7.5 |
| K11 | Concepts and specifications only; no code copied from other projects until ownership is resolved | 1.2, 3.5, 10.3 |
| K12 | Detection + standard-curve/absolute quantification + QC are core; relative quantification an optional extra | 1.1, 3.1 |
| K13 | Own Cq estimation is a later-phase cross-check beside vendor Cq | 4.3, 9 (Phase 4) |
| K14 | Read RDML 1.1-1.4 and RDES; write RDES and RDML v1.3 | 7.5 |
| K15 | MIQE 2.0 is the checklist edition | 6.1 (with the access caveat) |
| K16 | rea gets no second look | not used anywhere |

### 0.3 Executive summary

**What this is.** A buildable specification for `qpkg`: a Python package (library first, CLI second, Nextflow optional) that ingests qPCR runs from instrument exports or RDML/RDES, validates them against a declared plate layout, applies a declared control-expectation matrix and curve/dispersion checks, **gates** calls on the resulting verdicts so that a failed plate x target produces *no* positive/negative calls, calls detection with a labelled low-level tier, quantifies against standards, and emits reports, a MIQE-informed evidence checklist and a provenance manifest. The Plasmodium 18S study is two example configurations, not defaults.

**Eight design decisions that matter most.**

1. **QC is consumed, not reported [P].** Calling accepts only a `GatedObservations` object, which only the gate can construct (Section 4.7). The package has **no `flag_only` mode**. The one escape is a per-plate x target, per-check *override record* with a mandatory written reason, author and timestamp, written to the manifest (2.9). Reproducing the legacy numbers is a comparison report, not a policy (7.3).
2. **`withheld` is a call state, not a missing row [P].** Prevalence denominators exclude it, the report lists it, and output contains no `positive`/`negative` row for a withheld plate x target (4.6, T-GATE-1).
3. **One well-state model [P].** `amplified | no_signal | inconclusive | undetermined | excluded`, computed once and consumed by calling, QC and specificity (fixes AUDIT S-04).
4. **Per-check consequence is data, not code [P].** Each check declares `on_fail: withhold | review` in the pinned rules file. Defaults reproduce the fixture's ground truth: control, curve and completeness failures withhold; single-replicate dispersion (F03a) and the IPC matrix-control (F06) are `review` (Q3 asks the captain to confirm).
5. **Expectation matrix keyed `(control role, target role)` with per-target override [P].** This removes the 27 false IPC-channel FAILs the existing scripts produced on clean plates (WET 6.3).
6. **Own standard-curve fit with confidence interval is core [P];** vendor numbers are a cross-check column, never an input (AUDIT S-03).
7. **Provenance is a first-class output [P].** Every run writes `run_manifest.json` with input SHA-256 hashes, resolved-config hash, rules-file hash, package/dependency versions, seeds, override records and the git revision (2.11).
8. **The synthetic fixture is the specification's oracle [P].** All 11 injected failures F01a..F08 and all five audit findings S-01..S-05 become named regression tests with exact expected counts (Section 8), computed from `GT`.

**How a builder starts.** Phase 0 (Section 9) creates the repository skeleton, CI, the vendored fixture and a *red* acceptance suite that encodes Section 8; it does **not** patch the legacy `bin/` scripts (decision D-P0, 9.1). Phase 1 turns the red suite green for the config, schema, ingest, layout and manifest layers. Neither phase depends on F1, F9, the package name or the MIQE 2.0 full text (10.5, 6.1).

**What is not settled and is not pretended to be.** Package name (Q1), licence after F9 (Q2), which checks withhold versus review (Q3), the MIQE 2.0 item list (full text could not be retrieved; Q4), numeric acceptance defaults that need bench confirmation (Q5), and where Phase 0 lives before F9 (Q6). Each has a working default so no builder is blocked.

---

## 1 Design principles, scope and non-goals

### 1.1 Principles [P unless marked]

| # | Principle | Consequence in the design |
|---|---|---|
| P1 | **Evidence before claim.** The software may only assert what its inputs evidence; absence of evidence is `not_evaluable`, never `clean` or `pass`. | `not_evaluable` is a first-class verdict status and gates like `fail` by default (4.5). Fixes AUDIT S-02. |
| P2 | **Gate by dataflow.** Ordering is enforced by types and file contracts, not by convention. [E: preserved from AUDIT s.1, the one genuinely good ordering in the legacy workflow, `main.nf:126-134`] | `GatedObservations`; `calls` CLI refuses ungated input (4.7). |
| P3 | **Domain neutral core.** No organism, specimen, instrument or study term in code, defaults or generic output. | Golden grep test T-S05 (8.4). |
| P4 | **Declared, versioned, hashed rules.** Thresholds, expectations and consequences live in a rules file pinned before data; its hash is in every output. | `rules.yaml` + manifest (5.2, 2.11). |
| P5 | **Flag, never silently drop.** Outliers, trace signal and excluded wells stay in the data with a reason. | `excluded` state requires a reason; overrides require a written reason (2.9). |
| P6 | **Censored, not missing.** A non-detect is a typed observation with the detection ceiling recorded (`censored_at_cycle`), never `NA` and never imputed as 40. (LAND s.9.3 K1, recommendation 4) | Well-state model (2.5). |
| P7 | **n = 1, 2, 3+ are all first-class.** Replicate count is data; dispersion QC is conditional on n >= 2. (K4) | 2.5, 4.6. |
| P8 | **MIQE-informed, never "MIQE-compliant".** The checklist export states per item whether the software evidences it, the bench supplied it, or it is absent. | 6.1-6.3; a test forbids the string "compliant" in generated output (T-WORD). |
| P9 | **Library first.** Pure functions in importable modules; thin CLIs; Nextflow is a wrapper. Fixes AUDIT C-01. | 3.1, 7.1. |
| P10 | **Typed boundaries.** Every artefact crossing a module boundary has a versioned JSON Schema and is validated at write and at read. Fixes AUDIT C-03. | 2, 3.3. |

### 1.2 Scope: in the core [P]

1. Ingest of instrument exports through adapters (QuantStudio xlsx first), RDML 1.1-1.4 and RDES (K14).
2. Declared plate layouts (96, 384, arbitrary), design reconciliation (two-direction), validation of plate maps.
3. Well-state model, control-expectation matrix, replicate dispersion, standard-curve fit with CI, completeness checks, specificity assessment, IPC logic with scope (`per_well | per_sample | per_plate`).
4. Plate x target gate, override records, re-run list.
5. Detection calling with the labelled low-level tier; absolute quantification against the plate's standards (copies per reaction, with uncertainty); specimen-level collapse; inter-plate replicate reconciliation.
6. Prevalence statistics with Wilson intervals and a cluster-aware option; replicate statistics.
7. Reports (Markdown and HTML), plots (extra), MIQE-informed checklist export, run manifest, RDES/RDML export.

### 1.3 Explicit non-goals [P]

| Non-goal | Why / what instead |
|---|---|
| Relative quantification, reference-gene selection, delta-delta-Cq as *core* | Crowded niche (LAND s.7, 9.3 K4/K5); optional `[relative]` extra later (K12). |
| Compliance certification ("MIQE-compliant") | MIQE is a reporting guideline about the whole experiment (AUDIT s.7). The package exports an evidence checklist only. |
| Replacing the instrument's acquisition or analysis software | Vendor Cq is retained beside any own estimate (K13). |
| Digital PCR, melt-curve analysis, SYBR-specific QC | Out of scope for v1; the model carries `chemistry` so extensions are possible. |
| Wet-lab design authoring (plate-plan SOP text, randomisation) in the core | Randomisation/allocation stays an optional `[design]` extra (AUDIT L-04). |
| Running on, or bundling, the real plates | F1 is the captain's; the package reads data from configured paths only (10.5). |
| A GUI or a hosted service | CLI + files + library. |
| Reading R or Python source of other projects | K11. Interop with R is by files (RDML/CSV/Parquet) only. |
| Statistical modelling of non-detects by imputation in v1 | Censoring is carried and reported; imputation methods are a later optional method (LAND K1, clean-room). |

### 1.4 Dependency stance [P]

Core runtime dependencies are limited to well-maintained permissive libraries: `pandas`, `numpy`, `scipy` (curve statistics and t-quantiles only; imported lazily), `pydantic` v2 (typed config objects), `jsonschema`, `pyyaml`, `openpyxl` (xlsx fallback) with `python-calamine` optional, `lxml` or stdlib `xml.etree` (RDML), `jinja2` (templates). Matplotlib is an extra (`[plots]`). GPL/LGPL packages never enter the install graph (LAND 10.2 rule 4, V10). [A: library licences are those declared by each project; not re-verified here.]

---

## 2 Domain-neutral data model

All artefacts carry `schema: "qpkg.<name>/<major>"`. Schemas are JSON Schema 2020-12, written below as YAML for readability and stored as `.schema.json` in the package (3.3). On-disk tables are CSV (canonical, diffable) with optional Parquet; the YAML fragments below describe a **row** of a table where the artefact is tabular. Identifier columns match `^[A-Za-z0-9][A-Za-z0-9_.\-]*$`. All times are ISO-8601 UTC.

### 2.1 Experiment [P]

One experiment = one study dataset analysed together (the unit of a prevalence estimate). File: `experiment.yaml`.

```yaml
$id: qpkg.experiment/1
type: object
required: [schema, experiment_id, claim, instrument_profile, assays, layouts, plates, rules]
additionalProperties: false
properties:
  schema:        {const: "qpkg.experiment/1"}
  experiment_id: {$ref: "#/$defs/id"}
  title:         {type: string}
  claim:                         # K2: what the data may support (controlled + free text)
    type: object
    required: [analyte_class, specimen_stage, statement]
    properties:
      analyte_class:  {type: string}      # e.g. "pathogen_nucleic_acid"
      specimen_stage: {type: string}      # e.g. "abdomen_blood_fed"
      statement:      {type: string}      # e.g. "abdominal infection prevalence"
      excludes:       {type: array, items: {type: string}}   # e.g. ["sporozoite rate"]
  instrument_profile: {type: string}      # path/id of an instrument profile (2.3)
  assays:   {type: array, items: {type: string}, minItems: 1}   # paths/ids of assay records (2.4)
  layouts:  {type: array, items: {type: string}, minItems: 1}
  plates:   {type: string}                # path to plates.csv (2.2)
  samples:  {type: string}                # path to samples.csv (2.7)
  rules:    {type: string}                # path to rules.yaml (2.8, 5.2)
  lab_metadata: {type: string}            # path to lab_metadata.yaml (6.3)
  overrides:    {type: string}            # optional path to overrides.yaml (2.9)
  design:                                 # optional, for design reconciliation (4.2)
    type: object
    properties:
      assignment: {type: string}          # path to assignment.csv: sample, plate, slot|wells, role, replicate_of
      group_by:   {type: array, items: {type: string}}   # cluster/strata columns of samples.csv
```

Example (Plasmodium v2.1 re-run, abridged) [P]:

```yaml
schema: qpkg.experiment/1
experiment_id: plas18s-v21
claim: {analyte_class: pathogen_nucleic_acid, specimen_stage: abdomen_blood_fed,
        statement: "abdominal infection prevalence", excludes: ["sporozoite rate"]}
instrument_profile: instruments/quantstudio5_96.yaml
assays: [assays/plas18s_v21.yaml]
layouts: [layouts/routine_96_blocks.yaml, layouts/validation_96.yaml]
plates: plates.csv
samples: samples.csv
rules: rules.yaml
lab_metadata: lab_metadata.yaml
```

### 2.2 Plate (a run on one physical plate) [P]

One row of `plates.csv`. A plate row is the RDML `run` analogue. Plate identity is data, never a file-name regex (AUDIT L-03); a filename is only a lookup hint via `source_file`.

```yaml
$id: qpkg.plate/1          # one row of plates.csv
type: object
required: [plate_id, layout, plate_class, source_file, adapter]
properties:
  plate_id:     {$ref: "#/$defs/id"}
  plate_class:  {enum: [routine, validation, calibration, repeat]}
  layout:       {$ref: "#/$defs/id"}          # layout id
  source_file:  {type: string}                # relative to data_root (5.1)
  adapter:      {enum: [quantstudio_xlsx, rdml, rdes, generic_csv]}
  adapter_options: {type: object}
  repeat_of:    {type: [string, "null"]}      # plate_id of the failed plate this re-runs
  run_date:     {type: string, format: date}
  operator:     {type: string}                # lab metadata, may be blank until bench supplies (6.3)
  instrument_id: {type: string}
  software_version: {type: string}
  calibration_date: {type: string}
  lots: {type: object}                        # {master_mix: "...", oligo_set: "...", standard_batch: "..."}
```

### 2.3 Instrument profile [P]

```yaml
$id: qpkg.instrument/1
type: object
required: [instrument_id, plate_rows, plate_cols, dyes, n_cycles]
properties:
  instrument_id: {$ref: "#/$defs/id"}
  plate_rows: {type: integer, enum: [8, 16]}    # 96 -> 8x12, 384 -> 16x24
  plate_cols: {type: integer, enum: [12, 24]}
  dyes:       {type: array, items: {type: string}}
  passive_reference: {type: [string, "null"]}
  n_cycles:   {type: integer, minimum: 1}       # the ceiling used for censoring (P6)
  export_dialect: {type: string}
  calibration_prerequisites: {type: array, items: {type: string}}   # declared dependency, not code (WET D4)
```

### 2.4 Assay / target [P]

An *assay record* declares one or more targets. `target_role` is what the expectation matrix keys on (2.6). Oligo and amplicon fields are lab metadata and may be `null` with `lab_supplied: pending` until the bench fills them (6.3).

```yaml
$id: qpkg.assay/1
type: object
required: [assay_id, targets]
properties:
  assay_id: {$ref: "#/$defs/id"}
  targets:
    type: array
    minItems: 1
    items:
      type: object
      required: [target_id, reporter, chemistry, target_role]
      properties:
        target_id:   {$ref: "#/$defs/id"}          # e.g. "Pf", "IPC"
        reporter:    {type: string}                # FAM, VIC, NED, Cy5 ...
        quencher:    {type: [string, "null"]}
        chemistry:   {enum: [hydrolysis_probe, intercalating_dye]}
        target_role: {enum: [analyte, internal_control, reference, calibrator]}
        multiplexed_with: {type: [string, "null"]}    # target_id sharing a well
        shared_oligo_group: {type: [string, "null"]}  # declares co-detection relationships (WET D2)
        thresholds:                                   # per-target (AUDIT T-01); override rules defaults
          type: object
          properties:
            positive_cq_max:     {type: number}
            low_level_cq_min_exclusive: {type: number}
            provenance:          {type: string}       # why this value (derived_from, date)
        oligos:      {type: [object, "null"]}         # sequences, nM, lot, supplier (lab-supplied)
        amplicon:    {type: [object, "null"]}         # length, accession, in-silico specificity record
        validation:  {type: [object, "null"]}         # efficiency, LoD, linear range, source
        standards:   {$ref: "#/$defs/standard_series"}
$defs:
  standard_series:
    type: [object, "null"]
    required: [levels, replicates]
    properties:
      material:  {type: string}
      derivation:{type: string}                       # copy-number derivation (lab metadata item 3)
      levels:    {type: array, items: {type: number}} # copies per reaction, e.g. [3.92e7, ..., 3.92e2]
      routine_levels: {type: array, items: {type: number}}
      replicates:{type: integer, minimum: 1}
      dilution_factor: {type: number}
```

### 2.5 Well and observation [P]

Two tables. **`wells`** is the *design* of a plate (what is in each well). **`observations`** is the *measurement* (one row per well x target, because one well may carry several targets, WET D1). They join on `(plate_id, well, target_id)`.

```yaml
$id: qpkg.well/1             # design row, produced by layout compile + sample assignment
required: [plate_id, well, target_id, role, sample_id]
properties:
  plate_id: {type: string}
  well:     {type: string, pattern: "^[A-P][0-9]{1,2}$"}    # normalised: A1 not A01
  target_id: {type: string}
  sample_id: {type: string}                 # sample, standard series id, or control name
  role:                                     # control role (2.6) or "sample"
    type: string
  replicate_group: {type: string}           # wells that are technical replicates of one sample x target
  replicate_index: {type: integer, minimum: 1}
  quantity:   {type: [number, "null"]}      # copies/reaction for standards
  level_index:{type: [integer, "null"]}
```

```yaml
$id: qpkg.observation/1      # measurement row, produced by an adapter then enriched by the well-state model
required: [plate_id, well, target_id, state, censored_at_cycle]
properties:
  plate_id: {type: string}
  well:     {type: string}
  target_id:{type: string}
  cq_vendor:  {type: [number, "null"]}      # exactly as exported (may exist for "No Amp" wells; kept, WET 5.2 quirk 1)
  cq:         {type: [number, "null"]}      # effective Cq: null unless state == amplified
  cq_own:     {type: [number, "null"]}      # later phase (K13); never replaces cq_vendor
  state:      {enum: [amplified, no_signal, inconclusive, undetermined, excluded]}
  state_reason: {type: string}              # machine code; mandatory for excluded
  vendor_flag:{type: [string, "null"]}      # adapter-mapped raw vendor status, kept for audit
  cq_confidence: {type: [number, "null"]}
  threshold:  {type: [number, "null"]}
  threshold_mode: {enum: [auto, manual, unknown]}
  baseline_start: {type: [integer, "null"]}
  baseline_end:   {type: [integer, "null"]}
  censored_at_cycle: {type: [integer, "null"]}   # = n_cycles when state in {no_signal, undetermined}
  vendor_stats: {type: [object, "null"]}    # slope/intercept/r2/efficiency as exported; cross-check only
```

**The well-state rule (S-04 fix) [P].** Computed once, in `qpkg.qc.well_state`, from `vendor_flag`, `cq_vendor`, `cq_confidence` and the adapter's declared vocabulary mapping:

| Adapter evidence | `state` | `cq` |
|---|---|---|
| vendor "amplified" and finite Cq | `amplified` | = `cq_vendor` |
| vendor "no amplification", Cq present or absent | `no_signal` | `null` (`cq_vendor` retained) |
| vendor "inconclusive" | `inconclusive` | `null` |
| no Cq and no flag | `undetermined` | `null` |
| analyst or rule exclusion | `excluded` | `null`, `state_reason` required |

Control QC, calling and specificity read **only** `state` (and `cq` when `amplified`). The documented legacy case (Cq 22.71 with `No Amp`, AUDIT S-04) therefore is `no_signal` for samples *and* controls [E: case documented in AUDIT s.4 S-04; behaviour under `qpkg` is P].

### 2.6 Control role and expectation matrix [P]

Control roles are declared, not hard-coded. The default vocabulary is the RDES sample-type set (LAND 9.1 A3) mapped onto declared roles; users may add roles.

```yaml
# rules.yaml (excerpt): control roles
control_roles:
  - {role: ntc,              rdes_type: ntc,  pattern: "^NTC_",   task_hint: ntc}
  - {role: extraction_blank, rdes_type: nac,  pattern: "^ExB_",   task_hint: ntc}    # instrument calls it NTC (WET 5.1)
  - {role: standard,         rdes_type: std,  pattern: "_STD_",   task_hint: standard}
  - {role: positive,         rdes_type: pos,  pattern: "^Pos_",   task_hint: positive control}
  - {role: negative_matrix,  rdes_type: ntp,  pattern: "^Neg_Ctl", task_hint: negative}
  - {role: sample,           rdes_type: unkn, task_hint: unknown}
```

**Role integrity [E concept, P implementation].** Role comes from the *design* (layout), and the adapter's instrument task must agree with `task_hint`; disagreement aborts (preserves `well_roles.py` design, AUDIT s.1). Pattern matching is only used to *propose* a layout from an existing export, never to assign roles at analysis time.

**Expectation matrix.** Keyed by `(control role, target role)`, with optional more-specific rows `(control role, target_id)` that win. Outcomes are a closed vocabulary.

```yaml
$id: qpkg.expectation/1
type: object
required: [role, outcome, verdict_code]
properties:
  role:        {type: string}                       # control role
  target_role: {enum: [analyte, internal_control, reference, calibrator, "*"]}
  target_id:   {type: [string, "null"]}             # overrides target_role when set
  outcome:     {enum: [undetermined, amplify, amplify_le_max, within_window, any]}
  max_cq:      {type: number}                       # for amplify_le_max
  window:      {type: object, properties: {center: {enum: [plate_median, run_median, reference_series]}, half_width_cq: {type: number}}}
  aggregation: {enum: [all_wells, any_well, min_fraction], default: all_wells}
  min_fraction:{type: number}
  verdict_code: {type: string}                      # e.g. FAIL_ntc_contamination
  on_fail:     {enum: [withhold, review]}           # consequence class (4.5)
  withholds:   {type: array, items: {enum: [this_target, dependents, plate]}}   # default [this_target]
  corrective_action: {type: string}
```

Fixture-equivalent matrix (from `neutral_plan.json` `control_expectations`, WET 7; the fixture's own ground truth is built on these semantics) [E: source; P: encoding]:

| role | analyte | internal_control |
|---|---|---|
| ntc | undetermined (`FAIL_ntc_contamination`, withhold) | undetermined (review) |
| extraction_blank | undetermined (`FAIL_extraction_contamination`, withhold) | undetermined (review) |
| standard | amplify (curve checks, 4.5) | undetermined |
| positive | amplify + within_window +-2 Cq (`FAIL_positive_no_amplification`, withhold) | undetermined |
| negative_matrix | undetermined (`FAIL_host_cross_reactivity`, withhold) | amplify_le_max 32 (`FAIL_ipc_matrix_control`, **review**, F06) |
| sample | any | amplify_le_max 32, else the IPC rule (4.6) |

The `undetermined` outcome fails a well when `state == amplified` and `cq <= control_amplification_cq_max` (default: the target's `positive_cq_max`, 40). [A: the cap equals the legacy `ctl_amplification_max=40`, `nextflow.config:47`; a contamination Cq of 41-45 is reported as `observed` in the verdict but does not fail. Confirm in Q5.]

### 2.7 Sample [P]

```yaml
$id: qpkg.sample/1           # one row of samples.csv
required: [sample_id]
properties:
  sample_id:   {type: string}              # the join key; normalisation is one function with collision detection (AUDIT G-01)
  sample_kind: {enum: [specimen, standard, control, calibrator]}
  # everything below is study-specific and declared in experiment.design / a samples schema
  attributes:  {type: object}              # e.g. zone, site, date, method: validated by an optional samples schema
```

Study-specific required columns and types are declared in an optional `samples.schema.yaml` (`required`, `types`, `date_format`, `group_by`), validated at load (AUDIT A-05). The core requires only `sample_id`. The normaliser `ids.normalise(series, rule)` aborts on any post-normalisation collision (`NS_003` vs `NS003`, AUDIT G-01).

### 2.8 QC verdict [P]

One row per evaluated check. The verdict table is the artefact the gate consumes (4.5); it carries RDML-style reason strings *and* a typed status (LAND recommendation 3).

```yaml
$id: qpkg.verdict/1
required: [verdict_id, scope, check_id, status, on_fail, rules_hash]
properties:
  verdict_id: {type: string}                        # deterministic: sha1(scope|check_id|rules_hash)[:12]
  scope:
    type: object
    required: [level]
    properties:
      level:     {enum: [well, plate_target, plate, run]}
      plate_id:  {type: string}
      target_id: {type: string}
      role:      {type: string}
  check_id:  {type: string}      # ntc_clean, extraction_blank_clean, curve_fit, standards_complete,
                                 # replicate_dispersion, positive_control, matrix_negative, ipc_matrix_control,
                                 # specificity, vendor_crosscheck, ingest_integrity, plate_map_gate
  status:    {enum: [pass, fail, not_evaluable]}
  on_fail:   {enum: [withhold, review]}              # copied from rules at evaluation time
  withholds: {type: array, items: {type: object}}    # [{plate_id, target_id}] resolved at evaluation time
  observed:  {type: object}                          # numbers/states, e.g. {slope: -3.91, r2: 0.954, efficiency_pct: 80.2}
  expected:  {type: object}
  reason_code: {type: string}                        # e.g. FAIL_curve_efficiency
  message:   {type: string}
  evidence_wells: {type: array, items: {type: string}}
  waived_by: {type: [string, "null"]}                # override_id when an override applies (2.9)
  rules_hash: {type: string}
```

`not_evaluable` means the required evidence is absent (for example no NTC well on the plate, or a validation plate without host-negative wells). `rules.gate.not_evaluable_as: fail` is the default; the check's `on_fail` then applies. A required check cannot silently disappear (P1).

### 2.9 Gate decision, override, call [P]

**Gate decision** (one row per plate x target; the only way a plate x target becomes callable):

```yaml
$id: qpkg.gate_decision/1
required: [plate_id, target_id, gate, failing_checks, rules_hash]
properties:
  plate_id: {type: string}
  target_id: {type: string}
  gate: {enum: [open, closed, open_override]}
  failing_checks:  {type: array, items: {type: string}}   # verdict_ids with on_fail=withhold and status in {fail, not_evaluable}
  review_checks:   {type: array, items: {type: string}}   # verdict_ids with on_fail=review that failed
  override_ids:    {type: array, items: {type: string}}
  rerun_required:  {type: boolean}                        # true when gate == closed
```

**Override record** (K6: only on a written reason). File `overrides.yaml`, list of records; each waives *named verdicts* on one plate x target, not a whole plate.

```yaml
$id: qpkg.override/1
required: [override_id, plate_id, target_id, verdict_ids, reason, author, timestamp]
properties:
  override_id: {type: string}
  plate_id: {type: string}
  target_id: {type: string}
  verdict_ids: {type: array, items: {type: string}, minItems: 1}   # must exist in the current verdict table
  reason: {type: string, minLength: 30}                            # written reason; free text, stored verbatim
  author: {type: string, minLength: 2}
  timestamp: {type: string, format: date-time}
  verdict_table_sha256: {type: string}   # binds the override to the exact verdicts it saw; stale overrides are rejected
```

An override naming a verdict that does not exist, has no reason, or whose `verdict_table_sha256` no longer matches is a hard error (exit code 7, 7.2). Overridden plate x targets are reported in a dedicated "Overrides" report section and in the manifest. [P]

**Call** (per sample x target x plate, one row; replicate wells are collapsed into it and listed):

```yaml
$id: qpkg.call/1
required: [plate_id, sample_id, target_id, call, reasons, n_wells]
properties:
  plate_id: {type: string}
  sample_id: {type: string}
  target_id: {type: string}
  call:  {enum: [positive, negative, invalid, withheld]}
  tier:  {enum: [standard, low_level, null]}        # only when call == positive
  cq:    {type: [number, "null"]}                   # representative Cq (min across amplified replicate wells)
  quantity: {type: [number, "null"]}                # copies per reaction from the plate's curve (null unless positive and curve open)
  quantity_ci: {type: [array, "null"]}
  n_wells: {type: integer}
  n_amplified: {type: integer}
  replicate_flags: {type: array, items: {enum: [discordant, high_dispersion]}}
  ipc: {type: object}                               # {scope, ipc_wells, ipc_cq, ipc_pass}
  reasons: {type: array, items: {type: string}}     # machine codes: cq_le_positive_max, ipc_fail_negative_invalid, gate_closed, ...
  gate: {enum: [open, open_override]}               # never "closed": closed plate x target produce call == withheld
  withheld_by: {type: array, items: {type: string}} # verdict_ids, set only when call == withheld
  override_ids: {type: array, items: {type: string}}
  rule_trace: {type: array, items: {type: string}}  # ordered rule ids applied (AUDIT FT design: auditable rules)
```

The call-state semantics are fixed: `positive` (Cq <= `positive_cq_max`, tier `low_level` when `low_level_cq_min_exclusive < Cq <= positive_cq_max`, i.e. **38 < Cq <= 40**, so Cq = 38.000 is `standard`); `negative` (no qualifying amplification and the IPC rule is satisfied or not required); `invalid` (negative-looking but protection is absent, 4.6); `withheld` (gate closed). A per-target table may never print an `invalid` or `withheld` row as `negative` (T-INV-1, T-GATE-1).

### 2.10 Specimen-level result [P]

Collapse over targets (replaces the legacy `any_plasmodium_detected`; neutral name `any_analyte_detected`, AUDIT A-02):

| Specimen result | Rule |
|---|---|
| `detected` | at least one analyte target has `call == positive` (withheld targets cannot contribute) |
| `not_detected` | all analyte targets `negative` |
| `indeterminate` | no positive, and at least one analyte target `invalid` or `withheld` |

Inter-plate replicate specimens: the contributing call is chosen by `role == primary` (never by file-name order, AUDIT V-03); the other is recorded as `replicate_of` with a concordance row (4.8).

### 2.11 Provenance manifest [P]

`run_manifest.json`, written into every results directory by every command that writes results.

```yaml
$id: qpkg.manifest/1
required: [schema, run_id, created, package, inputs, config, rules, environment, commands, outputs]
properties:
  schema: {const: "qpkg.manifest/1"}
  run_id: {type: string}                       # uuid4
  created: {type: string, format: date-time}
  package: {type: object, properties: {name: {}, version: {}, git_revision: {}, git_dirty: {type: boolean}, schema_versions: {type: object}}}
  inputs:  {type: array, items: {type: object, required: [path, sha256, bytes], properties: {role: {}, adapter: {}}}}
  config:  {type: object, properties: {resolved_sha256: {}, files: {type: array}}}   # every config file hashed; resolved = canonical JSON of the merged config
  rules:   {type: object, properties: {sha256: {}, version: {}, pinned_before_data: {type: [boolean, "null"]}}}
  environment: {type: object, properties: {python: {}, platform: {}, dependencies: {type: object}, locale: {}, timezone: {}}}
  seeds:   {type: object}                      # every RNG seed used (bootstrap, permutation, design); absent seeds recorded as null
  commands:{type: array, items: {type: object, properties: {argv: {}, exit_code: {}, started: {}, finished: {}}}}
  overrides:{type: array}                      # full copies of override records in force
  gate:    {type: object, properties: {closed: {type: integer}, open_override: {type: integer}, rerun_list: {type: string}}}
  outputs: {type: array, items: {type: object, required: [path, sha256, schema]}}
  notes:   {type: array}
```

`pinned_before_data` is **recorded as the user's assertion, not verified** (`null` when not asserted); the software can only hash the rules, not know when they were frozen [P]. A value that the software cannot know is written as `null`, never defaulted (S-05 fix).


---

## 3 Module architecture and package layout

### 3.1 Layout [P]

```
qpkg/                                   # repository root (xeno-qpcr worktree in Phases 0-1, see Q6)
|-- pyproject.toml                      # PEP 621; console_scripts: qpkg; extras below
|-- src/qpkg/
|   |-- __init__.py                     # __version__ from importlib.metadata only (single source, LAND V8)
|   |-- model/                          # pure typed objects, no I/O: ids.py, states.py, tables.py (schemas as pydantic + jsonschema)
|   |-- schemas/                        # *.schema.json (generated from model, committed, diff-checked in CI)
|   |-- config/                         # loader.py, validate.py (cross-field rules), plan_compile.py (neutral plan -> config set)
|   |-- layout/                         # registry.py, compile.py (rowkey/colkey + per-well override -> wells table), grids.py (96/384), presets/*.yaml
|   |-- io/
|   |   |-- adapters/                   # base.py (Adapter protocol), quantstudio_xlsx.py, rdes.py, rdml.py, generic_csv.py
|   |   |-- excel.py                    # ONE reader with engine fallback (AUDIT B-04)
|   |   `-- export/                     # rdes.py, rdml_v13.py, tables.py
|   |-- qc/
|   |   |-- well_state.py               # the one well-state model (S-04)
|   |   |-- ingest_guard.py             # independent status checksum, drift abort (V-01)
|   |   |-- plate_map_gate.py           # two-direction reconciliation + layout validation
|   |   |-- controls.py                 # expectation matrix evaluation
|   |   |-- standard_curve.py           # OLS fit, CI, completeness, leave-one-out
|   |   |-- dispersion.py               # replicate range/SD, standards and samples
|   |   |-- specificity.py              # evidence-aware verdict (S-02)
|   |   |-- ipc.py                      # scope-aware IPC evaluation
|   |   |-- verdicts.py                 # verdict table construction, check registry
|   |   `-- gate.py                     # the ONLY constructor of GatedObservations
|   |-- calling/
|   |   |-- engine.py                   # accepts GatedObservations only
|   |   |-- rules/                      # builtin: positive_cut, low_level_tier, ipc_protects_negatives, replicate_policy
|   |   |-- collapse.py                 # sample x target -> specimen; inter-plate replicates
|   |   `-- sensitivity.py              # unrestricted-vs-rule comparison (optional rules only)
|   |-- quant/                          # absolute quantification from the plate curve (copies/reaction, uncertainty)
|   |-- cq/                             # later phase: estimator.py (threshold, second-derivative), settings recorded
|   |-- stats/                          # prevalence.py (Wilson; cluster option), replicates.py, balance.py ; [models] extra
|   |-- provenance/                     # manifest.py, hashing.py, seeds.py, overrides.py
|   |-- report/                         # templates/*.j2, markdown.py, html.py, figures.py ([plots]), miqe.py (checklist), rerun.py
|   |-- design/                         # OPTIONAL extra [design]: randomisation + allocation checks (AUDIT L-04)
|   |-- relative/                       # OPTIONAL extra [relative]: later, clean-room (K12)
|   |-- plugins.py                      # entry-point discovery (3.4)
|   `-- cli/                            # main.py + one module per command; no logic beyond argument parsing + calling library
|-- workflows/                          # Nextflow DSL2 wrappers over CLI commands (Phase 5)
|-- examples/
|   |-- plasmodium-18s-v1-legacy/       # K1: conditions of data/plates; 3 targets, no IPC
|   |-- plasmodium-18s-v21/             # re-run: Cy5 IPC in the Pf well, per_sample scope
|   `-- generic-detection/              # neutral two-target example with no organism terms
|-- fixtures/synthetic/                 # K8: generator + seeded datasets + ground truth (8.2)
|-- tests/{unit,contract,regression,golden,schema,realdata}/
|-- docs/                               # concepts, config reference, adapter guide, MIQE mapping, case study
|-- legacy/                             # NOTE: bin/, modules/, main.nf remain where they are in Phases 0-1 (D-P0); moved only in Phase 5
`-- CONTRIBUTING.md, SECURITY.md, CODE_OF_CONDUCT.md, CITATION.cff, CHANGELOG.md, LICENSE (as-is, F9)
```

Extras [P]: `[plots]` (matplotlib), `[models]` (statsmodels), `[rdml-oracle]` (dev/test only, 10.3), `[design]`, `[relative]` (later), `[dev]`.

### 3.2 Dependency direction [P]

Imports flow **down** only; a module may import from any module listed to its right. A CI test (`tests/contract/test_import_graph.py`, using `ast` over `src/qpkg`) fails on any upward import.

```
cli  ->  report, provenance, calling, quant, stats, qc, io, layout, config, model
report -> stats, quant, calling, qc, provenance, model
calling -> quant, qc.gate (type only), model
quant   -> qc.standard_curve (result type only), model
stats   -> model
qc      -> layout, io (types only), config, model
io      -> config, model
layout  -> config, model
config  -> model
provenance -> model                 # no other dependency: it must be importable alone
design, relative, cq -> model, (cq: qc.well_state)         # optional leaves; core never imports them
```

Rules: `model` imports nothing from `qpkg`; `qc.gate` is the only module that may construct `GatedObservations` (3.3); `calling` may import the *type* from `qc.gate` but not the constructor; `cli` is the only layer that touches `argparse`/`sys.exit` and file paths from the user.

### 3.3 Public interfaces [P]

Python signatures (type hints are normative; bodies are for the builder). All functions are pure except those in `io`, `provenance` and `cli`.

```python
# qpkg/model/tables.py
class Observations(pandas-backed):  # validated against qpkg.observation/1; construct via Observations.validate(df)
class WellDesign(pandas-backed):    # qpkg.well/1
class Verdicts(pandas-backed):      # qpkg.verdict/1
class Calls(pandas-backed):         # qpkg.call/1

# qpkg/config/loader.py
def load_experiment(path: Path) -> Experiment: ...           # resolves + validates all referenced files; raises ConfigError listing every violation
def resolved_config_hash(exp: Experiment) -> str: ...        # sha256 of canonical JSON

# qpkg/io/adapters/base.py
class Capabilities(NamedTuple):
    cq: bool; flags: bool; curves: bool; vendor_curve_stats: bool; thresholds: bool; multicomponent: bool
class Adapter(Protocol):
    name: str
    capabilities: Capabilities
    def sniff(self, path: Path) -> bool: ...                          # cheap format test, no side effects
    def read(self, path: Path, options: dict) -> RawRun: ...          # RawRun: observations + curves(optional) + run metadata + ingest audit
    def vocabulary(self) -> VendorVocabulary: ...                     # maps vendor strings -> well-state evidence (data, not code)

# qpkg/qc/well_state.py
def assign_states(raw: pd.DataFrame, vocab: VendorVocabulary, n_cycles: int) -> Observations: ...

# qpkg/layout/compile.py
def compile_layout(layout: Layout, plate: PlateRow, assignment: Assignment | None) -> WellDesign: ...

# qpkg/qc/plate_map_gate.py
def reconcile(obs: Observations, design: WellDesign, policy: ReconcilePolicy) -> ValidatedObservations:
    """Raises PlateMapError (exit 6) on misplaced/unexpected/absent/wrong-slot wells. The only producer of ValidatedObservations."""

# qpkg/qc/verdicts.py
def evaluate(validated: ValidatedObservations, rules: Rules, exp: Experiment) -> Verdicts: ...   # runs every registered check

# qpkg/qc/gate.py
def apply_gate(validated: ValidatedObservations, verdicts: Verdicts, rules: Rules,
               overrides: Sequence[Override] = ()) -> tuple[GatedObservations, GateDecisions]:
    """The ONLY function that returns GatedObservations. Closed plate x target pairs remain in the object
    but are marked; calling.engine yields call == 'withheld' for them (4.7)."""

# qpkg/calling/engine.py
def call(gated: GatedObservations, rules: Rules, curve_fits: CurveFits, exp: Experiment) -> Calls: ...
def collapse_specimens(calls: Calls, exp: Experiment) -> SpecimenResults: ...

# qpkg/quant/absolute.py
def quantify(calls: Calls, fits: CurveFits) -> Calls: ...      # adds quantity, quantity_ci for positive calls on open pairs

# qpkg/provenance/manifest.py
def start_run(argv, exp, rules) -> ManifestBuilder: ...
class ManifestBuilder: def add_input(...); def add_output(...); def write(dir: Path) -> Path: ...
```

**Gate-by-types contract [P].** `RawRun -> Observations -> ValidatedObservations -> (GatedObservations, GateDecisions) -> Calls` are distinct classes. `GatedObservations.__init__` raises unless called with a private module-level token held by `qc.gate`. `calling.engine.call` raises `GateBypassError` if handed anything else (including a `ValidatedObservations` or a DataFrame). At file level the same contract holds: `gated_observations.csv` carries a `gate_manifest_sha256` column that `qpkg call` verifies against `gate_decisions.csv`.

### 3.4 Extension points [P]

Plugins are discovered through Python entry-point groups. Each plugin declares a `plugin_api` integer; the host rejects a plugin whose major differs. A plugin's id, version and (for rule plugins) parameters are written into the manifest.

| Extension point | Entry-point group | Contract | Built-ins (core) |
|---|---|---|---|
| Instrument adapter | `qpkg.adapters` | `Adapter` protocol (3.3). Must declare `Capabilities` and a `VendorVocabulary`. Returns `RawRun`; never assigns well-state. | `quantstudio_xlsx`, `rdes`, `rdml`, `generic_csv` |
| QC check | `qpkg.qc_checks` | `Check` with `id`, `scope_level`, `requires: set[str]` (evidence it needs), `evaluate(ctx) -> list[VerdictRow]`. Missing `requires` evidence must yield `not_evaluable`, never `pass`. | ntc/extraction-blank/positive/matrix via the matrix, `curve_fit`, `standards_complete`, `replicate_dispersion`, `specificity`, `ipc_matrix_control`, `vendor_crosscheck`, `ingest_integrity`, `plate_map_gate` |
| Calling rule | `qpkg.calling_rules` | `Rule` with `id`, `order`, `apply(frame, ctx) -> frame` that may only *set* `call`/`tier`/`reasons`/`rule_trace` columns; may not delete rows. | `positive_cut`, `low_level_tier`, `ipc_protects_negatives`, `replicate_policy`. **Optional (not enabled by default):** `codetection_exclusion(dominant, exclude, evidence_required)` (AUDIT S-06) |
| Reporter | `qpkg.reporters` | `Reporter.render(results_dir) -> list[Path]`; reads only validated artefacts via the schema loaders. | `markdown`, `html`, `miqe_checklist`, `rerun_list`, `figures` (extra) |
| Exporter | `qpkg.exporters` | `Exporter.write(results_dir, dest)`; must validate its output against the target format's schema where one exists. | `rdes`, `rdml_v13`, `tables` |
| Layout preset | `qpkg.layouts` | YAML or Python factory returning a `Layout`. | `96_blocks`, `96_rows`, `384_quadrant`, `custom` |

Rule ordering is explicit: each rule has an integer `order`; rules run in ascending order; `rule_trace` lists the ids that fired. A rule that is enabled but whose evidence precondition is unmet (for example `codetection_exclusion` without a `clean` specificity verdict) is a configuration error, not a silent no-op (the no-op guard idea of `call_targets.py:390-475` generalised, AUDIT s.1).

### 3.5 Reuse of existing code and of other projects [P]

K11 governs. **No code is copied from any other project, and no source of any surveyed package is opened by the implementer** (LAND 10.2 rules 1-3); implementation is from this document, the RDML/RDES specifications and published method papers. Code from the *legacy xeno-qpcr repository* is the owner's own: it may be reused directly (it is the repository this package grows in), but each reused routine is listed in `docs/provenance-of-code.md` so that the F9 question has a precise inventory when it is resolved. [A: that the repository owner may reuse their own legacy code is assumed; F9 is exactly the unresolved question of who that is, so the inventory is the mitigation.]

Legacy-to-package mapping (AUDIT s.5 refined for the decisions above) [P]:

| Legacy | Package home | Treatment |
|---|---|---|
| `bin/well_roles.py` | `qc/controls`, `config` control roles | Idea kept (design role cross-checked vs instrument task); patterns become configuration |
| `bin/ingest_plate.py` | `io/adapters/quantstudio_xlsx`, `qc/ingest_guard` | Column map becomes data; guard gets an independent status checksum (V-01) |
| `bin/merge_ingest.py`, `bin/validate_plate_maps.py` | `qc/plate_map_gate` | Four mismatch classes and distinct exit codes preserved |
| `bin/plate_qc.py` | `qc/controls`, `qc/standard_curve`, `qc/verdicts` | Rewrite: matrix, own fit, verdict table |
| `bin/cross_reactivity.py` | `qc/specificity` | Rewrite: evidence-aware |
| `bin/call_targets.py` | `calling/*` | Split; study rules removed to example config |
| `bin/replicate_concordance.py` | `stats/replicates`, `calling/collapse` | Independence test kept |
| `bin/randomisation_check.py`, `bin/randomise.py` | `stats/balance`, `design/` | Optional extra; seed from input only |
| `bin/make_report.py` | `report/` | Template-driven |
| `bin/import_sample_sheet.py` | `design/`, `config` samples schema | Two-direction reconciliation preserved |
| `main.nf`, `modules/*.nf` | `workflows/` | Thin wrappers (Phase 5) |

### 3.6 Renaming [P]

The import name appears in exactly three places: `pyproject.toml [project].name`, the directory `src/<name>/`, and one constant `qpkg/_identity.py` (`PACKAGE_NAME`, `CLI_NAME`, `SCHEMA_PREFIX`, `ENTRYPOINT_GROUP_PREFIX`). Schemas, entry-point groups and manifest fields derive from these constants. `scripts/rename_package.py <new>` (Phase 0 deliverable) performs the rename and the CI job `rename-dry-run` proves it works, so the answer to Q1 can arrive at any time without schema churn. Schema ids use the prefix constant; a manifest records the prefix it was written with. [A: if the name changes after v0.x outputs exist, a `qpkg.*`-prefixed schema id is accepted as an alias for one major version.]

---

## 4 Processing pipeline and the gate-by-dataflow contract

### 4.1 Stage overview [P]

```
S0 load + validate config  ──►  S1 ingest (adapter)  ──►  S2 well-state + layout join + plate-map gate
                                                                   │  ValidatedObservations
                                                                   ▼
                                  S3 QC evaluation (controls, curve, dispersion, completeness, specificity, IPC matrix)
                                                                   │  Verdicts
                                                                   ▼
                                  S4 GATE (rules + overrides)  ──► GateDecisions + rerun_list.csv
                                                                   │  GatedObservations
                                                                   ▼
                                  S5 calling (+ IPC, low_level tier, replicate policy)  ──►  Calls
                                                                   ▼
                                  S6 quantification, specimen collapse, replicate reconciliation, statistics
                                                                   ▼
                                  S7 reports, MIQE checklist, exports, manifest
```

| Stage | Input artefact | Output artefact | Aborts (exit) | Consumed by |
|---|---|---|---|---|
| S0 | config files | `Experiment` (resolved) | config invalid (5) | all |
| S1 | plate files + `plates.csv` | `RawRun` per plate, `ingest_audit.csv` | drift or independent re-read mismatch (2), duplicate plate id (3), unreadable (4) | S2 |
| S2 | `RawRun`, layout, assignment | `Observations`, `ValidatedObservations`, `plate_map_validation.csv` | plate-map mismatch (6) | S3 |
| S3 | `ValidatedObservations`, rules | `verdicts.csv` | none (verdicts are data) | S4, S7 |
| S4 | `ValidatedObservations`, `Verdicts`, overrides | `GatedObservations`, `gate_decisions.csv`, `rerun_list.csv` | invalid override (7) | S5, S7 |
| S5 | `GatedObservations`, curve fits | `calls.csv` | gate bypass (8, programming error) | S6, S7 |
| S6 | `Calls`, fits | `specimen_results.csv`, `prevalence.csv`, `replicate_pairs.csv`, quantities | none | S7 |
| S7 | all of the above | `report.md/html`, `miqe_checklist.csv/json`, `export/*`, `run_manifest.json` | none | user |

Exit codes are stable public contract (7.2).

### 4.2 S1-S2: ingest, well-state, layout join, plate-map gate [P]

1. Adapter `read()` returns raw rows with the vendor's strings preserved in `vendor_flag`. The `ingest_guard` computes an **engine-independent status checksum**: it re-reads only the status/flag column through a *second* parser path (a different engine or a raw-XML scan of the worksheet) and compares counts and a hash of the column. A mismatch aborts (exit 2, the legacy drift code). This replaces the legacy self-comparison (AUDIT V-01). [A: a second independent parse is feasible for xlsx via `zipfile` + XML; if it is not for some adapter, that adapter must declare `independent_reread: false`, the report then states the weaker guarantee, and T-V01 is marked "n/a" for it.]
2. `assign_states` applies the adapter's vocabulary once (2.5). Every `No Amp` well keeps `cq_vendor` but gets `cq = null`.
3. `compile_layout` produces `WellDesign` from the layout (5.4). `reconcile` joins `Observations` to `WellDesign` on `(plate_id, well, target_id)` and classifies every row as `matched | misplaced | unexpected | absent | wrong_slot`. Any non-matched row aborts with exit 6 and `plate_map_validation.csv` listing them. **Validation and calibration plates are not exempt**: they are reconciled against their own declared layout (AUDIT L-02 fix).
4. Two-direction specimen reconciliation (every specimen in the sample list has wells; every non-control well belongs to a listed specimen) is computed when `design.assignment` is supplied, with the denominator chain written to `specimen_reconciliation.csv` [P, preserving AUDIT s.1 strength].
5. Duplicate `plate_id` across inputs is an error (exit 3); plate class comes from `plates.csv`, not the filename.

### 4.3 S3: QC evaluation [P]

All checks are registered in `qc/verdicts.py`; each run evaluates every registered check that is **required** by the rules file (`rules.qc.required_checks`). A required check whose evidence is absent yields `not_evaluable`. Checks:

| Check id | Scope | Evidence required | Pass condition (parameters in `rules.yaml`) | Reason code on fail | Default `on_fail` |
|---|---|---|---|---|---|
| `ntc_clean` | plate x target | NTC wells | matrix outcome `undetermined` for role `ntc` | `FAIL_ntc_contamination` | withhold |
| `extraction_blank_clean` | plate x target | extraction-blank wells | role `extraction_blank` outcome `undetermined` | `FAIL_extraction_contamination` | withhold |
| `positive_control` | plate x target | positive wells | amplify, and within `plate_median +- 2` Cq [A: window value from PLAN:225 as cited in WET C-table; confirm Q5] | `FAIL_positive_no_amplification` / `FAIL_positive_drift` | withhold |
| `matrix_negative` | plate x target | negative-matrix wells | analyte: `undetermined` | `FAIL_host_cross_reactivity` | withhold |
| `ipc_matrix_control` | plate x IPC | negative-matrix wells on the IPC channel | `amplify_le_max` (32) | `FAIL_ipc_matrix_control` | **review** (F06; Q3) |
| `standards_complete` | plate x target | standard wells | each routine level has >= `min_replicates_amplified` amplified wells; >= `min_levels` levels | `FAIL_standards_incomplete` | withhold |
| `curve_fit` | plate x target | >= `min_levels` levels | own OLS fit of `cq ~ log10(quantity)`: R2 >= 0.99; slope in [-3.58, -3.10]; efficiency 90-110 % (point estimate; CI reported) | `FAIL_curve_r2` / `_slope` / `_efficiency` | withhold |
| `replicate_dispersion` | plate x target | n >= 2 replicate wells | per-level standard replicate range <= `max_std_replicate_range_cq` (default **1.0**) [A, Q5; clean-plate maximum in the fixture is 0.44, F03a is 1.92, `GT` recomputed] | `FAIL_replicate_dispersion` | **review** |
| `specificity` | plate class `validation` | host-negative + own-target positive wells per target (`required_evidence`) | no amplification of a target in a specimen declared absent for it; a declared `shared_oligo_group` annotates the mechanism (`declared_relation`) and never suppresses the verdict | `FAIL_cross_reactive`, or `not_evaluable` with the missing evidence named | withhold (affects dependents, see 4.5) |
| `vendor_crosscheck` | plate x target | vendor statistics present | own fit within tolerance of vendor values | `INFO_vendor_mismatch` | review (informational; absence is `pass` with `observed.vendor=null`) |
| `ingest_integrity`, `plate_map_gate` | run / plate | n/a | produce verdict rows when they pass; failures abort before S3 | n/a | abort |

**Standard-curve fit (core) [P].** OLS of effective `cq` on `log10(quantity)` over wells with `role == standard`, `state == amplified`, per plate x target. Output `curve_fits.csv`: `slope, intercept, r2, efficiency_pct = (10^(-1/slope) - 1) * 100`, `n_levels`, `n_wells`, `slope_se`, `slope_ci95`, `efficiency_ci95` (propagated from the t-based slope interval), `residuals` summary and `leave_one_out_r2_min`. Outliers are flagged by dispersion and leave-one-out influence, **never dropped**. Vendor `r2/slope/efficiency/y_intercept` are read if present into `vendor_stats` and only compared; their absence never raises (AUDIT S-03 fix). [E: the legacy `KeyError` is verified, AUDIT s.3; the behaviour is P.]

**Specificity [P].** For each analyte target a declared `required_evidence: {host_negative_wells: N1, own_positive_wells: N2}` must be present on validation plates. Verdict states: `clean | cross_reactive | not_assessed | insufficient_evidence`. Wells of validation specimens are evaluated against a declared composition table (`composition.csv: sample_id, target_id, expected: present|absent`) so that an inter-assay bleed in a *specimen* well (F08) is detected, not only host/positive control wells (WET 6.3). Channels are taken from the assay config. A cross-reactive verdict names each off-target relation (source target -> responding target, well, Cq) and never cites the IPC channel merely because host DNA amplifies it. Absent evidence is `insufficient_evidence` (status `not_evaluable`), never `clean`.

**IPC evaluation [P].** `ipc.py` produces, per `(plate, sample)` for `scope: per_sample`, per `(plate, well)` for `per_well`, or per plate for `per_plate`, an `ipc_pass` flag: `state == amplified and cq <= ipc_cq_max` (default 32). `ipc_cq_max` is a rules value with `provenance` (the plan derives it from the first five accepted plates, WET D8; the package only stores and hashes it). When `ipc.scope: none` (legacy v1 config) the IPC rule is disabled and the report states "IPC not used".

### 4.4 Control expectation evaluation [P]

For each plate x target, `controls.evaluate`:
1. selects wells by `(role, target_id)` from the design;
2. resolves the most specific matrix row `(role, target_id)` then `(role, target_role)` then `(role, "*")`;
3. evaluates each well's `state/cq` against `outcome`;
4. aggregates by `aggregation` (default `all_wells`: any violating well fails; F05's single dropped duplicate fails the check, matching the manifest's "FAIL no amplification for one Pos_Po well");
5. emits one verdict row with `observed` listing each violating well.

This replaces per-role-uniform rules. On the fixture the matrix yields **0** false FAILs on the IPC channel of clean plates (the legacy scripts produced 27, WET 6.3) and **1** true FAIL for F06 (T-IPC-0, T-F06).

### 4.5 S4: the gate [P]

```
for each plate x target pair T:
    fail_set   = verdicts V for T where V.status in {fail, not_evaluable}
                 (not_evaluable counts only if rules.gate.not_evaluable_as == "fail", default)
    block_set  = {V in fail_set : V.on_fail == "withhold"} ∪ cascade(T)      # cascade: see below
    review_set = {V in fail_set : V.on_fail == "review"}
    apply overrides: remove from block_set every verdict whose id is named in a valid override for T
    gate(T) = "closed"        if block_set non-empty
            = "open_override" if any override was applied and block_set is then empty
            = "open"          otherwise
```

- **Cascade rules (declared per check via `withholds`):** a verdict's `withholds` lists which plate x target pairs it closes. Default `[this_target]`. `plate`-level verdicts (for example `plate_map_gate` is an abort, not a verdict; a plate-wide `calibration_missing` check) close every target on the plate. A `specificity` verdict of `cross_reactive` or `insufficient_evidence` closes `dependents` only if a calling rule that **relies on specificity** (the optional co-detection rule) is enabled; otherwise it is reported and does not withhold ordinary calls. [P]
- **The IPC question (F06) [P, decision D-F06]:** `ipc_matrix_control` is `on_fail: review` with `withholds: []` by default. Rationale: with `scope: per_sample`, every sample's own IPC is direct per-reaction evidence that the IPC chemistry worked on the plate; a dead IPC in the host-negative well shows that the *host stock* is degraded (a control-material fault), not that the assay failed. It is listed in the re-run/review list with severity `review`. The alternative (`withholds: [dependents]`: withhold all `negative` calls of IPC-protected targets on that plate) is one rules line away and is Question Q3; the fixture's ground truth (`plate_target_should_be_withheld` is empty for R03) matches the default.
- **Outputs:** `gate_decisions.csv` (2.9) and `rerun_list.csv`: `plate_id, target_id, failing_verdict_ids, reason_codes, corrective_actions, n_calls_withheld, suggested_action` for every `closed` pair, plus a second section for `review` items. The list is also embedded in the report header.
- **Overrides:** validated against the current verdict table hash. The gate never *infers* an override.

### 4.6 S5: calling [P]

Calling is a pure function of `GatedObservations`, `Rules`, `CurveFits`. Per `(plate, sample, target)`:

1. **Closed pair.** `call = withheld`, `reasons = [gate_closed]`, `withheld_by = failing_verdict_ids`. No Cq-based decision is made or stored (not even for audit: the observation remains in `observations.csv`).
2. **Replicate wells.** The `n` wells of the sample x target (`n >= 1`) are reduced by `replicate_policy` (`positive_if: any | majority | all`, default `any` [A: lab-policy default for detection; Q5]). Flags: `discordant` when wells disagree on amplified/not; `high_dispersion` when amplified-well Cq range > `max_sample_replicate_range_cq` (only when n >= 2).
3. **Well-level decision.** `amplified` and `cq <= positive_cq_max` -> amplified-positive; amplified with `cq > positive_cq_max` (between 40 and the cycle ceiling) -> negative with reason `cq_above_cutoff` (the legacy "trace" band, AUDIT call_targets.py:121-135, is replaced by this explicit reason plus the low-level tier; this is a deliberate change of K3 and is documented in the migration note); `no_signal`, `inconclusive`, `undetermined` -> not positive; `excluded` -> ignored with its reason.
4. **Tier.** For `positive`: `tier = low_level` if `low_level_cq_min_exclusive < cq <= positive_cq_max` (defaults 38 < cq <= 40) else `standard`. `cq` is the minimum Cq among amplified replicate wells. Boundary table (T-LOW): 37.999 -> standard; 38.000 -> standard; 38.001 -> low_level; 40.000 -> low_level; 40.001 -> negative(`cq_above_cutoff`).
5. **IPC rule (asymmetric, IPC protects negatives only).** With `ipc.scope != none` and the target's IPC partner: if the decision is not positive and `ipc_pass` is false for the sample's scope -> `invalid` (reason `ipc_fail_negative_invalid`); if positive, the positive stands regardless of IPC (reason recorded `positive_ipc_fail_stands`). With `scope: per_sample` the IPC found in *any* of the sample's wells applies to all the sample's targets, so F01b yields Pf `positive` and Pm/Po `invalid`.
6. **Quantification.** For `positive` calls on open pairs: `quantity = 10^((cq - intercept)/slope)` copies per reaction with an interval from the fit uncertainty; values outside the standards' range are labelled `extrapolated`. [P] This is "detected, not quantifiable" for low-level calls: calls with `cq` beyond the lowest routine standard are flagged `below_loq_estimate` (the number is shown only with that label).
7. **Output table.** `calls.csv` has one row per `(plate, sample, target)`; INVALID and WITHHELD are explicit values and the per-target summary prints all four states with counts (T-INV-1).

### 4.7 The gate-by-dataflow contract (what "consumed, not merely reported" means) [P]

Five enforceable properties; each has a test (Section 8).

| # | Property | Mechanism | Test |
|---|---|---|---|
| G1 | Calling cannot run on un-gated data | `GatedObservations` has a private constructor; `call()` type- and runtime-checks; CLI `qpkg call` verifies `gate_manifest_sha256` | T-BYPASS |
| G2 | A closed plate x target yields no `positive`/`negative` | Engine step 1 (4.6); a post-condition assertion at the end of `call()` re-checks the invariant over all rows and raises `GateInvariantError` | T-GATE-1 |
| G3 | Withheld state is visible downstream | `withheld` is a value of `call`; statistics exclude it from the denominator and report its count; reports list it with its reason | T-GATE-2 |
| G4 | Verdicts feed the report | Report sections are rendered from `verdicts.csv` and `gate_decisions.csv`; a report whose gate section is empty while a pair is closed is a test failure | T-REPORT |
| G5 | Nothing is withheld silently | Every `withheld` row carries `withheld_by` (verdict ids); the re-run list count equals the number of closed pairs | T-RERUN |

**Orchestrated path.** In the Nextflow wrappers (Phase 5) the same contract holds by dataflow: the `CALL` process's only wells input channel is the output of `GATE`; there is no channel from `INGEST`/`VALIDATE` to `CALL`. Parity between the CLI path and the workflow path is a golden test (T-PARITY).

### 4.8 S6: collapse, replicates, statistics [P]

- **Specimen collapse** as 2.10.
- **Inter-plate replicates** (same specimen on two plates; fixture: SYN_020 on R01 and R05): contributing call chosen by design `role` (`primary` wins); replicate pair table lists `sample_id, plate_a, plate_b, call_a, call_b, concordant, independent`. The independence test (are replicate pairs genuine re-aliquots or copies of one well?) from the legacy `replicate_concordance.py` is kept [E: described AUDIT s.1; P: reimplementation]. A pair involving a withheld call is `not_assessable`, not `discordant`.
- **Prevalence.** Wilson intervals over specimens with result in `{detected, not_detected}` per target and overall; `indeterminate` and withheld specimens are excluded from the denominator and counted beside it. Option `cluster: <column>` reports a design effect and a cluster-bootstrap interval (seed recorded in the manifest). `[models]` adds a mixed-model option (AUDIT T-04, FT-14).
- **Within-plate replicate statistics:** SD/CV/range per sample x target when n >= 2 (AUDIT FT-13).

---

## 5 Configuration design

### 5.1 Config set and resolution [P]

| File | Content | Schema | Hashed |
|---|---|---|---|
| `experiment.yaml` | study, claim, pointers (2.1) | `qpkg.experiment/1` | yes |
| `instruments/*.yaml` | geometry, dyes, cycles, dialect | `qpkg.instrument/1` | yes |
| `assays/*.yaml` | targets, oligos (lab-supplied), standards, per-target thresholds | `qpkg.assay/1` | yes |
| `layouts/*.yaml` | plate layouts (5.4) | `qpkg.layout/1` | yes |
| `plates.csv` | one row per plate run (2.2) | `qpkg.plate/1` | yes |
| `samples.csv`, `samples.schema.yaml` | specimens | `qpkg.sample/1` | yes |
| `rules.yaml` | thresholds, matrix, checks, consequences, IPC, calling rules (5.2) | `qpkg.rules/1` | yes, separately recorded |
| `lab_metadata.yaml` | the ten bench-supplied MIQE items and run record fields (6.3) | `qpkg.labmeta/1` | yes |
| `overrides.yaml` | override records (2.9) | `qpkg.override/1` | yes |
| `config.local.yaml` (not committed) | `data_root`, output dir, worker counts: no scientific parameter | n/a | recorded only as paths |

Resolution order for scalar settings: `assay.targets[].thresholds` > `rules.yaml` > built-in neutral defaults (which are deliberately minimal: no dominant target, no confidence-floor target, no cross-target rule, no organism text; AUDIT A-04). `qpkg validate` loads everything, applies JSON Schema validation, then the cross-field rules below, and prints **every** violation (not the first).

Cross-field rules (each a named, tested validator) [P]: all referenced targets exist; every layout target exists in the assays; every `(role, target_role)` combination used by the layout has an expectation row or an explicit `any`; control-role patterns are mutually exclusive on the layout's well names; `positive_cq_max <= instrument.n_cycles`; `low_level_cq_min_exclusive < positive_cq_max`; `ipc.scope != none` requires an `internal_control` target and its `multiplexed_with` partner on the layout; every `internal_control` target has an `ipc_cq_max`; thresholds carry a `provenance` string when set per target; `overrides` reference existing plate x target pairs; no duplicate ids; `required_checks` all registered.

**Rules file excerpt (fixture-equivalent, abridged) [P]:**

```yaml
schema: qpkg.rules/1
rules_version: "neutral-0.1+r1"
pinned_before_data: null            # user's assertion, recorded not verified (2.11)
calling:
  positive_cq_max: 40               # K3
  low_level_cq_min_exclusive: 38    # K3, labelled tier
  replicate_policy: {positive_if: any, max_sample_replicate_range_cq: 1.5}   # [A] Q5
  rules: [positive_cut, low_level_tier, ipc_protects_negatives, replicate_policy]   # explicit order
ipc:
  scope: per_sample                 # per_well | per_sample | per_plate | none (K5)
  ipc_cq_max: 32
  provenance: "set from first five accepted plates (plan s9); stored and hashed only"
qc:
  required_checks: [ntc_clean, extraction_blank_clean, positive_control, matrix_negative,
                    ipc_matrix_control, standards_complete, curve_fit, replicate_dispersion]
  curve_fit:  {r2_min: 0.99, slope_range: [-3.58, -3.10], efficiency_pct_range: [90, 110], min_levels: 5}
  standards_complete: {min_replicates_amplified: 1, routine_levels_required: all}
  replicate_dispersion: {max_std_replicate_range_cq: 1.0}      # [A] Q5
  control_amplification_cq_max: 40
gate:
  not_evaluable_as: fail
  rerun_list: true                  # not optional; present so the key is explicit in the hash
checks:                             # per-check consequence is DATA (Q3)
  ntc_clean:               {on_fail: withhold, withholds: [this_target]}
  extraction_blank_clean:  {on_fail: withhold, withholds: [this_target]}
  positive_control:        {on_fail: withhold, withholds: [this_target]}
  matrix_negative:         {on_fail: withhold, withholds: [this_target]}
  standards_complete:      {on_fail: withhold, withholds: [this_target]}
  curve_fit:               {on_fail: withhold, withholds: [this_target]}
  replicate_dispersion:    {on_fail: review,   withholds: []}
  ipc_matrix_control:      {on_fail: review,   withholds: []}
  specificity:             {on_fail: withhold, withholds: [dependents]}
expectations: []                    # rows as in 2.6; elided here
```

### 5.2 Why no `flag_only` [P]

AUDIT S-01 recommended a policy switch. The captain's decision K6 supersedes it. The rules file therefore has **no key** that disables the gate; `on_fail: review` is a per-check classification that is itself part of the pinned, hashed rules, shown in every report's "Checks that do not withhold" table. A rules file in which *every* check is `review` is legal but triggers a report banner "This analysis withholds nothing on QC failure" and is recorded in the manifest (`gate.nothing_withholds: true`). The legacy comparison needs no switch (7.3).

### 5.3 The neutral plan maps onto configuration [P]

K9: the captain edits `neutral_plan.json` (`neutral-0.1`, WET 7; [E] file exists at `simulated/neutral_plan.json`). `qpkg plan compile <neutral_plan.json> --out <dir>` writes a config set; the same file feeds the fixture generator, so editing the plan regenerates data and config together.

| Neutral plan key | Compiles to | Notes |
|---|---|---|
| `plan_version` | `rules.rules_version` prefix, manifest note | |
| `instrument_profile` | `instruments/<id>.yaml` | `n_cycles` -> censoring ceiling |
| `assays[]` (`id`, `reporter`, `chemistry`, `role`, `multiplexed_with`, `shared_oligo_group`, `scope`) | `assays/*.yaml` targets; `role -> target_role`; `scope -> ipc.scope` | `block_col` is layout, not assay (goes to the layout) |
| `assays[].block_col` | `layouts/*.yaml` `target_blocks` generator parameters | |
| `standards` | `assays[].standards` (levels, replicates, dilution_factor) | |
| `layout` (`kind`, `controls_per_target`, `sample_slots_per_plate`, `sample_replicates_per_target`) | `layouts/*.yaml` | `sample_replicates_per_target` = 1,2,3 drives K4 |
| `control_expectations` | `rules.expectations[]` | `amplify_le_max_else_invalid_if_analyte_negative` is expanded into the sample IPC rule |
| `rules.positive_cq_max`, `ipc_cq_max`, `r2_min`, `slope_range`, `efficiency_range_pct` | `rules.calling`, `rules.ipc`, `rules.qc.curve_fit` | |
| `rules.plate_failure_consequence: withhold_calls_for_plate_target` | `rules.checks.*.on_fail: withhold` defaults | the only accepted value; any other value is a compile error (5.2) |
| `synthetic_model` | **fixture generator only**, never config | |

Keys the neutral plan does not yet have, needed for a runnable config [P]: `claim`, `low_level_cq_min_exclusive`, `replicate_policy`, `max_std_replicate_range_cq`, `control_amplification_cq_max`, `design`. `plan compile` fills them from documented defaults and writes each into `plan_compile_report.json` with `source: default`, so the captain sees exactly which values the plan did not decide. The plan schema `neutral-0.2` (additive) adds these keys; Phase 1 delivers it with the compiler.

### 5.4 Layout schema [P]

Two layers, following the authoring idea (concept only) of a blank plate crossed with row-key and column-key tables, plus an explicit per-well override layer for irregular designs (LAND 9.2 D1):

```yaml
$id: qpkg.layout/1
required: [layout_id, rows, cols, wells]
properties:
  layout_id: {type: string}
  rows: {type: integer}      # 8 or 16
  cols: {type: integer}      # 12 or 24
  generator:                 # optional; compiles to explicit wells
    type: object
    properties:
      kind: {enum: [target_blocks, target_rows, multiplex_wells, custom]}
      params: {type: object}
  wells:                     # explicit table; always the final authority
    type: array
    items: {required: [well, role, sample_id, target_id], properties:
              {well: {}, role: {}, sample_id: {}, target_id: {}, quantity: {}, level_index: {}, replicate_group: {}, slot: {type: integer}}}
  slots:                     # optional: named sample slots mapping to wells (replaces slot_wells arithmetic, AUDIT L-01)
    type: array
    items: {required: [slot, wells]}
  expected_controls: {type: object}      # counts per role x target, validated against wells
```

`layout.validate`: slot ids in range; well ids inside the grid; one `(well, target)` pair appears once; counts match `expected_controls`; every control well's role has an expectation row. A 384-well layout is the same schema with `rows: 16, cols: 24`; the **384-well fixture** (8.2) uses `generator.kind: target_blocks`-style tiling of four 96-well quadrants.

### 5.5 Replicate structure as data [P]

`sample_replicates_per_target` (layout) and `replicate_group` (well table) define the replicate wells; the engine runs for n = 1, 2, 3+ (K4). For n = 1, `replicate_dispersion` on samples reports `not_applicable` (status `pass`, `observed.n=1`), never `not_evaluable`, because the check's evidence requirement is conditional on n >= 2. Standards and controls keep their declared replicates.

### 5.6 The Plasmodium study as example configurations [P]

Two configurations; both carry `claim: abdominal infection prevalence` (K2) and neither is a package default.

| | `examples/plasmodium-18s-v1-legacy/` (K1) | `examples/plasmodium-18s-v21/` |
|---|---|---|
| Applies to | the conditions under which `data/plates` P01-P60 were run (older `primers.xlsx`/`.docx` conditions) | the planned re-run |
| Targets | `Pf` (FAM), `Pm` (VIC), `Po` (NED); all `target_role: analyte`; shared reverse primer group `G1` declared | same plus `IPC` (Cy5, `internal_control`, `multiplexed_with: Pf`) |
| IPC | `ipc.scope: none` (no Cy5 on any export, WET 5.1) | `ipc.scope: per_sample`, `ipc_cq_max: 32` |
| Oligos / cycling | `oligos: null`, `lab_supplied: pending`; **three contradicting sources exist (WET C1, C2)**, so the config carries a pointer to the lab record to be completed, not a value | same, from the authoritative v2.1 table once the bench confirms |
| Cut-off | `positive_cq_max: 40`, low-level 38 < Cq <= 40 | same |
| Cross-target rule | `codetection_exclusion` **not enabled**; a commented block documents the premise and its unverified status (AUDIT S-06, CHANGELOG:56-60) | same |
| Plate class | `routine` (P01-P60) and `validation` (V-plates) from `plates.csv` | same |
| Data | `plates.csv` points at `${data_root}/plates/*.xlsx` (`data_root` is local config; F1 decides where the data live); **never read in Phases 0-1** | same |
| Purpose | reproduce the study analysis under the new gate; produce a **legacy comparison report** (7.3) | the planned re-run |

The study's constants that sit in the legacy code (`Pf` dominance, `Pm` confidence floor, seed `20261001`, zone/site/year/method strata, 720 slots, 701 specimens) are either removed (rules default to none), moved into these example configs, or are data (`samples.csv`, `design.group_by`). [E: locations AUDIT A-04, A-05, A-07, S-05.]


---

## 6 MIQE 2.0 and FAIR mapping

### 6.1 Edition and the access caveat [A, with a retirement path]

K15 makes MIQE 2.0 (Bustin *et al.*, *Clin Chem* 71(6):634-651, 2025, DOI 10.1093/clinchem/hvaf043) the checklist edition. **The full text could not be retrieved in this session**: Europe PMC lists the article as not open access and its full-text endpoint returned HTTP 500; the publisher page returned HTTP 403 to an automated client (commands in Appendix A). Neither prior report read it either (WET 3, LAND 6). Consequently:

- The MIQE 2.0 *item list* is **not** reproduced from memory anywhere in this design. Item-level statements below use the **2009 item structure that WET scored** as scaffolding and are tagged [A] with respect to MIQE 2.0.
- The checklist is **data, not code** [P]: `src/qpkg/report/miqe_items.yaml` with a top-level `edition: "MIQE 2.0"`, `item_list_verified: false` and one entry per item (`item_id`, `section`, `text`, `essential_2009: E|D|null`, `evidence_class`, `source_key`, `status_rule`). Provisional ids are `M2P-<section>-<nn>`; once the full text is read they are replaced by the paper's own numbering and `item_list_verified` becomes `true`. Every exported checklist row prints `item_list_verified`, so no output can imply the list was checked when it was not.
- Retirement path: Q4 asks the captain/bench for the full text (institutional access) or a signed-off item list. Phase 0 includes the task "reconcile `miqe_items.yaml` with the MIQE 2.0 text"; Phases 0-3 do not depend on it (they emit the provisional list); Phase 4 completion requires it (9).
- What is known from secondary sources and is [A]: MIQE 2.0 emphasises converting Cq to target quantities against a known standard, reporting Cq uncertainty and raw data availability, and addresses multiplex assays (LAND s.6, WET 3). The design already satisfies the *direction* of these points (own curve fit with CI, quantities, RDML raw-data export, manifest); whether specific items are met is not claimed.

### 6.2 Evidence classes [P]

| Class | Meaning | Export status values |
|---|---|---|
| `software` | The package produces the evidence from inputs and writes it to a validated artefact | `evidenced` (artefact present and schema-valid in this run) / `absent` |
| `lab` | Only the bench can supply it; it lives in `lab_metadata.yaml` or `plates.csv` | `supplied` / `supplied_incomplete` (key present, value `pending`/empty) / `absent` |
| `both` | Software evidences part, bench supplies part | `evidenced+supplied` / `partial` / `absent` |
| `not_applicable` | Declared not applicable for this experiment (for example reverse transcription for a DNA target), with a reason | `not_applicable` |

The exporter reports **counts per status** and never a score or a "compliant" label (P8; test T-WORD).

### 6.3 What the software evidences versus what the bench must supply

Items below follow WET s.3 (2009 structure; [E] for the WET scoring and the "needs lab metadata" judgement, [P] for the class and key assignment here, [A] for equivalence to MIQE 2.0 items).

**A. Evidenced by software (class `software` or the software part of `both`) [P]**

| MIQE topic (2009 scaffold) | Evidence in the package | Artefact |
|---|---|---|
| Experimental/control groups, group sizes, replication scheme | layout + design reconciliation + replicate structure | `plate_map_validation.csv`, `specimen_reconciliation.csv`, `wells.csv` |
| Randomisation/blinding (good practice) | allocation seed and inter-plate replicate policy, **only when supplied**; otherwise `not recorded` | `design/` extra, manifest `seeds` |
| Pre-registered analysis rules | rules file hash; `pinned_before_data` as asserted by the user | manifest `rules` |
| NTC and extraction-blank results | matrix verdicts per plate x target | `verdicts.csv` |
| Positive and negative-matrix controls | matrix verdicts | `verdicts.csv` |
| Inhibition testing (IPC) | per-sample IPC outcome and `ipc_matrix_control` | `calls.csv` (`ipc`), `verdicts.csv` |
| Calibration curves: slope, y-intercept, r2 | own fit | `curve_fits.csv` |
| PCR efficiency and its CI | own fit with CI from slope SE | `curve_fits.csv` |
| Linear dynamic range (as the tested range of routine levels) | levels used, `leave_one_out_r2_min` | `curve_fits.csv` |
| Cq variation / repeatability (technical replicates) | dispersion verdicts, replicate statistics | `verdicts.csv`, `replicate_stats.csv` |
| Cq determination method | adapter-reported method, threshold mode and value, baseline; **own Cq settings when Phase 4 is active** | `observations.csv`, manifest |
| Outlier identification and disposition | `replicate_dispersion`, leave-one-out influence, `excluded` reasons, overrides | `verdicts.csv`, manifest `overrides` |
| Statistical methods for uncertainty | Wilson / cluster intervals, design effect | `prevalence.csv`, report method text |
| Analysis software and versions | package, dependencies, python, platform, git revision | manifest |
| Raw data / Cq submission in a standard format | RDES and RDML v1.3 export | `export/` |
| Data quality summary | gate section, integrity section | report |

**B. Must be supplied by the bench (class `lab`) [P]; K7: all ten items.** Each is a key in `lab_metadata.yaml` (schema `qpkg.labmeta/1`); a key may be present with value `pending` (reported as `supplied_incomplete`). The ten items are the list WET 3.10 identified as closing most of the 26 not-met or unverifiable items [E: WET 3.10]:

| # | Lab-metadata item (WET 3.10) | Key | MIQE topics it closes (2009 scaffold) |
|---|---|---|---|
| 1 | Extraction kit/protocol/elution volume | `extraction.{method, kit, modifications, elution_volume_ul, additional_reagents}` | extraction procedure, kit, reagents |
| 2 | Quantification instrument, purity and yield per extraction batch | `nucleic_acid.batches[].{instrument, method, concentration, a260_280, yield, integrity}` | quantification, purity, yield, integrity |
| 3 | Plasmid identity, insert, length, copies/ng derivation behind the top standard | `standards.derivation.{plasmid, insert, length_bp, concentration, copy_number_method, dilution_scheme}` (also `assays[].standards.derivation`) | standard material, calibration validity |
| 4 | Amplicon sequences and in-silico specificity for all assays | `assays[].amplicon.{length_bp, sequence_or_accession, in_silico_specificity}` | amplicon length, accession, BLAST, sequence verification |
| 5 | One authoritative oligo table with lots and supplier | `assays[].oligos[].{sequence, modification, final_nM, supplier, lot, purification}` | primer/probe sequences, modifications, manufacturer, purification, concentration |
| 6 | Cycling profile and master-mix volumes actually run for the plates | `reaction.{volume_ul, template_ul, template_mass_ng, master_mix, cycling[]}` per plate class | complete reaction conditions, thermocycling |
| 7 | Instrument software version, analysis settings, calibration dates | `plates.csv` columns `software_version, calibration_date, instrument_id, operator` + `run_record` | analysis program, Cq method, instrument |
| 8 | V00/V01/V02 validation results | `validation.{ipc_competition, specificity, lod_replicates}` | specificity, multiplex efficiency, LoD evidence |
| 9 | Specimen tissue/dissection and storage duration | `specimen.{tissue, dissection, processing, storage_temp_c, storage_duration}` | sample description, dissection, storage |
| 10 | LoD design decision | `validation.lod.{design, replicates_per_level, estimator}` | LoD, LoQ |

Where the bench has not supplied a value, `qpkg` writes `pending` into the checklist and **never infers it**. Contradictions in existing lab files (WET C1, C2: three different assays and cycling descriptions) are not resolved by the software: the example configs carry pointers to the lab record (5.6).

**C. Both [P]:** assay design (software: record validated and carried; lab: sequences), reaction conditions (software: carried per plate; lab: truth), reference to the claim (software: `claim` echoed; lab/captain: the claim).

**D. Not applicable [E: WET 3.4, 3.5, 3.9]:** reverse transcription (DNA target), exon/intron location, reference-gene justification (presence/absence design): `not_applicable` with a stated reason, configurable per experiment.

### 6.4 FAIR mapping [P unless marked]

| FAIR | Feature of the package | What remains open (F1/F9) |
|---|---|---|
| F1 persistent identifier | Release tags (single-source version), `CITATION.cff` consistent with `pyproject` (CI metadata check, LAND A7/V8); Zenodo software DOI when released; the manifest records package version, git revision and (when present) the release DOI | DOI owner and repository home depend on **F9** |
| F2 rich metadata | experiment, plate, assay, lab-metadata schemas; JSON-LD context for the manifest and results (Phase 5) | none |
| F3 metadata include the identifier | manifest `package.version` + `run_id`; every output row set is listed with hashes | none |
| F4 indexed | out of scope for v1 (optional registry listing after release) [A] | |
| A1 retrievable by standard protocol | outputs are files (CSV/JSON/Markdown/RDES/RDML) in a documented layout | where *plate data* are retrievable depends on **F1** |
| A2 metadata persist | schemas and the manifest are archived with the software release; manifest stays valid when data are not retrievable (hashes remain) | |
| I1 formal shared representation | RDML v1.3 and RDES export; JSON Schemas; versioned table schemas | |
| I2 FAIR vocabularies | control roles mapped to the RDES sample-type vocabulary; `target_role`/`chemistry` closed vocabularies; ontology term mapping for roles/MIQE items deferred (terms to be selected; not verified here) [A] | |
| I3 qualified references | machine-readable assay record (oligos, amplicon, accession) validated at load; citations in `CITATION.cff`/docs | oligo values are lab-supplied (K7) |
| R1.1 clear licence | SPDX identifier in `pyproject`; `LICENSE` file; CI check that they agree | **which licence is F9**; the design is licence-neutral (10.5) |
| R1.2 provenance | `run_manifest.json` (2.11): input hashes, config/rules hashes, versions, seeds, overrides, git revision | |
| R1.3 community standards | RDML/RDES; MIQE-informed checklist (6.2) with the edition caveat | MIQE 2.0 item list verification (Q4) |
| Determinism | sorted row order by declared keys; fixed float formatting; golden-output tests | |

---

## 7 CLI, report outputs, and RDML/RDES design

### 7.1 Command-line interface [P]

One entry point `qpkg`, sub-commands over library functions (P9). Every command that writes results writes `run_manifest.json` into its output directory; every command accepts `--out`, `--quiet`, `--log-json`. No sub-command takes a scientific parameter on the command line: scientific parameters live in the hashed config.

| Command | Does | Reads | Writes |
|---|---|---|---|
| `qpkg validate EXP` | S0: schema + cross-field validation; prints every violation | config set | none (stdout) |
| `qpkg plan compile PLAN --out DIR` | neutral plan -> config set (5.3) | `neutral_plan.json` | config files, `plan_compile_report.json` |
| `qpkg ingest EXP --out DIR` | S1-S2 | plates, layouts | `observations.csv`, `wells.csv`, `ingest_audit.csv`, `plate_map_validation.csv`, `specimen_reconciliation.csv` |
| `qpkg qc EXP --in DIR` | S3 | observations | `verdicts.csv`, `curve_fits.csv`, `specificity.json` |
| `qpkg gate EXP --in DIR [--overrides F] [--fail-on-closed]` | S4 | verdicts, overrides | `gated_observations.csv`, `gate_decisions.csv`, `rerun_list.csv` |
| `qpkg call EXP --gated DIR` | S5-S6 | gated observations (verifies the gate manifest hash) | `calls.csv`, `specimen_results.csv`, `prevalence.csv`, `replicate_pairs.csv`, `replicate_stats.csv` |
| `qpkg report EXP --in DIR [--format md,html,miqe]` | S7 | all result artefacts | `report.md`, `report.html`, `miqe_checklist.{csv,json}` |
| `qpkg run EXP --out DIR` | S0-S7 chained in order; the only chaining command | everything | everything + `run_manifest.json` |
| `qpkg override add ...` | validated append of an override record (`--reason` required, min length 30; author from `--author`, timestamp generated) | verdicts | `overrides.yaml` |
| `qpkg export EXP --in DIR --format rdes\|rdml13\|tables` | exports | results | `export/` |
| `qpkg import FILE --format rdml\|rdes` | creates `plates.csv` rows + observations from an RDML/RDES file | file | `plates.csv`, `observations.csv` |
| `qpkg compare-legacy EXP --legacy DIR` | comparison report with the legacy outputs (7.3) | both | `legacy_comparison.md/csv` |
| `qpkg fixture generate\|verify --plan P --seed N --out DIR` | seeded synthetic dataset + ground truth + oracle expectations (8.2) | plan | fixture directory |
| `qpkg schema emit\|check` | write / verify committed JSON Schemas against the model | | |
| `qpkg miqe checklist EXP` | alias of `report --format miqe` | | |

**Exit codes (public contract) [P]**, chosen to keep the legacy codes where they exist [E: legacy drift = 2, duplicate plate id = 3, plate-map gate = 6, AUDIT s.3]:

| Code | Meaning |
|---|---|
| 0 | success (closed plate x target pairs are **not** errors; they are results) |
| 1 | usage error |
| 2 | ingest integrity failure (drift, independent re-read mismatch) |
| 3 | duplicate plate id |
| 4 | unreadable input / adapter error |
| 5 | invalid configuration |
| 6 | plate-map mismatch (misplaced/unexpected/absent/wrong-slot) |
| 7 | invalid override (unknown verdict id, missing reason, stale hash) |
| 8 | gate bypass or gate invariant violation (programming error) |
| 9 | an artefact failed its own schema |
| 10 | only with `--fail-on-closed`: at least one plate x target is closed |

### 7.2 Report outputs [P]

`report.md` and `report.html` are rendered by Jinja2 templates from validated artefacts only. All narrative text is a template filled with computed values; there is no literal study text in the core templates (S-05 fix). Example-config templates may add an `interpretation` block supplied by the assay record.

| # | Section | Source | Notes |
|---|---|---|---|
| 1 | Run summary and claim | experiment, manifest | states `claim.statement` and `claim.excludes` |
| 2 | Integrity | `ingest_audit.csv`, `plate_map_validation.csv`, `specimen_reconciliation.csv` | denominator chain |
| 3 | **Gate and re-run list** | `gate_decisions.csv`, `rerun_list.csv`, `verdicts.csv` | closed pairs, reason codes, corrective actions, number of calls withheld; section is present even when empty ("no pair closed") |
| 4 | Review items | verdicts with `on_fail: review` | F03a, F06 appear here |
| 5 | Overrides in force | manifest `overrides` | reason, author, timestamp, verdicts waived |
| 6 | Controls | matrix verdicts | per plate x target x role |
| 7 | Standard curves | `curve_fits.csv` | table + figure (extra); vendor cross-check column |
| 8 | Specificity | `specificity.json` | evidence counts shown; `insufficient_evidence` spelled out |
| 9 | Calls | `calls.csv` | four states with counts per target; withheld and invalid never merged into negative |
| 10 | Prevalence | `prevalence.csv` | denominators, excluded counts, intervals, method, design effect |
| 11 | Replicates | `replicate_pairs.csv`, `replicate_stats.csv` | |
| 12 | IPC | `calls.csv` ipc fields | scope stated |
| 13 | Quantification | `calls.csv` quantity | labels `extrapolated`, `below_loq_estimate` |
| 14 | Method statement | config | generated paragraph: instrument, assays, rules version/hash |
| 15 | MIQE evidence summary | `miqe_checklist.csv` | counts per status, edition and `item_list_verified` |
| 16 | Provenance | manifest | versions, hashes, seeds (`not recorded` when null) |

Figures (extra `[plots]`, deterministic given the data): plate heatmap by well-state per plate; standard curves with CI band; Cq distributions by role; control dashboard (per plate x target x check status matrix); prevalence forest plot. Figures are regenerated bit-stably (fixed backend, fixed style, no timestamps in the image) so golden hashes are possible; if a library version changes rendering, the golden compares the underlying plotted data table instead (`figure_data.csv`) [A].

### 7.3 Legacy comparison (replaces any `flag_only` mode) [P]

`qpkg compare-legacy` takes the legacy pipeline's `calls`/`mosquito_level` outputs for the same plates and writes: (a) the per-plate x target list of rows where the new call differs; (b) for every difference the cause class: `gate_closed`, `tier_label` (legacy "trace" vs new `low_level`), `ipc_rule`, `rename`, `other`; (c) prevalence under both. It is read-only and runs on user-supplied outputs; it makes the effect of the gate on the real study **visible** without giving the package a way to publish ungated numbers. It requires the legacy output directory, which the captain/bench runs (not this task).

### 7.4 RDML and RDES design

Authority: the RDML and RDES specifications of the RDML consortium (MIT-licensed schema repository), consulted as **specification** (K11). The XSDs are not vendored while F9 is open; conformance tests read them from a pinned ref into a git-ignored cache (`tests/_spec_cache/`, populated by `scripts/fetch_specs.py`; CI caches it). [P]

**Read side (K14): RDML 1.1, 1.2, 1.3, 1.4 and RDES 1.0 [P].** `io/adapters/rdml.py` selects a version reader from `rdml/@version`. Mapping to the internal model (element names as listed in LAND 5.1, [E: LAND], details to be confirmed against the XSD in Phase 3 [A]):

| RDML element | Internal field |
|---|---|
| `experimenter` | `plates.operator` |
| `dye` | instrument `dyes` / reporter |
| `sample` (id, type, quantity) | `samples`/design `sample_id`, `role` via type vocabulary below, `quantity` for `std` samples |
| `target` (id, type, dyeId, `detectionLimit`, `amplificationEfficiency*`) | assay target; `type` `toi` -> `analyte`, `ref` -> `reference` unless a `qpkg:target_role` marker in the target description says `internal_control` |
| `thermalCyclingConditions` | `reaction.cycling` (lab-metadata record, supplied by the file) |
| `experiment/run/react/data` (`tar`, `cq`, `excl`, `note`, `adp`, `endPt`, ...) | `observations` rows; `cq` -> `cq_vendor`; `excl`/`note` -> `vendor_flag` + `state_reason`; `adp` (amplification data points) -> curves (kept for the Phase 4 estimator) |

RDML sample types `unkn ntc nac std ntp nrt pos opt` map to roles: `unkn -> sample`, `ntc -> ntc`, `nac -> extraction_blank` (default; configurable), `std -> standard`, `ntp -> negative_matrix`, `pos -> positive`, `nrt -> not_applicable (error if layout has no such role)`, `opt -> calibrator`. RDES 1.0 columns `Well, Sample, Sample Type, Target, Target Type, Dye, Cq` + cycle columns map identically; RDES has no `excl`, so well-state falls back to Cq presence/absence and the adapter declares `capabilities.flags=False`, which the report states. [E: vocabularies from LAND 5.1; P: mapping.]

**Capability declaration matters [P].** A file that lacks the flag column cannot support the vendor-flag part of the well-state rule; the adapter sets `capabilities.flags=False` and the well-state model uses `cq`/`undetermined` evidence only. The report prints the adapter capability table so a user can see what evidence the analysis had.

**Write side (K14): RDES and RDML v1.3 only [P].** `export/rdes.py` writes a UTF-8, `\n`, tab-separated, dot-decimal single-run file per plate, with fluorescence as supplied (raw, machine-background corrected only) when curves were ingested, else the cycle columns are omitted and the file states that in a header comment-free way: `qpkg` writes a sidecar `plate.rdes.meta.json` instead of non-standard header lines. `export/rdml_v13.py` writes a zip containing `rdml_data.rdml` with `experimenter`, `dye`, `sample`, `target`, `thermalCyclingConditions`, `experiment/run/react/data`. Verdicts and withheld state travel in the standard reason carriers: `data/excl` carries semicolon-separated machine codes prefixed `qpkg:` (for example `qpkg:withheld:FAIL_ntc_contamination`), and `data/note` carries the call (`qpkg:call=positive;tier=low_level`). Efficiency and quantity use the v1.3 elements that exist (`ampEff`, `ampEffSE`, `N0` as copies per reaction with a `qpkg:` note stating the unit) [A: whether `N0` is the correct v1.3 carrier for copies per reaction must be checked against the 1.3 XSD in Phase 3; v1.4's `Ncopy` is not written because v1.4 is read-only, K14]. v1.4 write is deferred until it is a final recommendation (LAND Q5).

**Conformance [P].** Phase 3 tests: (1) export validates against the v1.3 XSD; (2) round trip `export -> import` reproduces observations, roles and `excl` codes exactly; (3) optional oracle: the `[rdml-oracle]` dev extra may run a third-party validator on exported files in CI, never as a runtime dependency (10.3).

**R interoperability (K10) [P].** R users consume (a) RDML v1.3 files (the R RDML package reads RDML), (b) CSV/Parquet with the published schemas, (c) JSON Schemas for validation. No R code ships in the package; a docs page shows reading `calls.csv` and `curve_fits.csv` in R.

---

## 8 Test strategy built on the synthetic fixture

### 8.1 Tiers [P]

| Tier | Content | Runs on |
|---|---|---|
| unit | pure functions: well-state rule, boundary table, curve fit, id normaliser, layout validator, override validator | every push |
| contract | import graph, gate type contract, schema/commit parity, metadata consistency, no `argparse` outside `cli` | every push |
| regression | one named test per injected failure and per audit finding (8.3, 8.4) on the fixture | every push |
| golden | end-to-end `qpkg run` on the fixture vs committed expected outputs, CLI vs Nextflow parity (Phase 5), generic-example grep | every push (CLI), release (workflow) |
| schema | every example config, fixture table and output validates | every push |
| realdata | optional; skipped when `QPKG_DATA_ROOT` is unset; never in default CI (10.5) | opt-in |
| property (later) | row-order invariance, monotone thresholds | nightly |

### 8.2 The fixture [E existing; P extension]

**Existing [E: `simulated/`, WET s.6]:** generator `generate_synthetic.py` (seed 20261225) reading `neutral_plan.json`; 7 plates (R01-R06 routine, V01 validation; 128 well-target rows each, 896 total in `wells_truth.csv`); 70 specimens in 72 slots; ground truth `wells_truth.csv`, `expected_calls_plan_v21.csv` (252 rows = 7 plates x 12 samples x 3 targets), `expected_curve_fits.csv` (21 plate x target fits), `failure_manifest.json` (F01a, F01b, F02a, F02b, F03a, F03b, F04, F05, F06, F07, F08 = **11** cases). The fixture's own header says everything in it is synthetic [E: `README_SYNTHETIC.md`].

**Recomputed facts used below [E: this session, Appendix A].** `expected_curve_fits.csv` equals an ordinary least-squares fit of `true_ct` on `log10(true_copies)` over all 12 standard wells per plate x target, to within 4e-15 (slope), 8e-16 (R2), 1.2e-13 (efficiency %). Largest duplicate-standard Cq range outside the two injected failures: **0.441** (R02 x Pm, STD5); injected: R02 x Pf STD4 = **1.925** (F03a), R05 x Pm STD5 = **1.919** and STD4 = 0.711 (F04). Ground truth 'withhold' flags (`plate_target_should_be_withheld`) are set for exactly four plate x target pairs, 12 sample calls each.

**Phase 0 extensions [P]**, all seeded, generated by `qpkg fixture generate`, each with its own generated ground truth and an *independent oracle* (`fixtures/synthetic/oracle.py`, a deliberately simple pandas implementation of the rules that shares no code with the package; oracle and package must agree and both must agree with the ground truth):

| Variant id | Purpose | Construction | Seed |
|---|---|---|---|
| `syn-core` | the existing dataset | as-is, vendored with its generator and plan | 20261225 |
| `syn-core+composition` | specificity needs declared composition (4.3) | adds `composition.csv` derived from `wells_truth` (`expected: present` where `true_copies > 0`) | 20261225 |
| `syn-s02` | AUDIT S-02 | `syn-core` with V01 rebuilt without host-negative and without own-target positive wells | 20261226 |
| `syn-s03` | AUDIT S-03 | `syn-core` with `Y-Intercept`, `R(superscript 2)`, `Slope`, `Efficiency` columns removed from every Results sheet | 20261225 (derived) |
| `syn-s04` | AUDIT S-04 | `syn-core` with one NTC well given `CT = 22.71`, `Amp Status = No Amp` (R01, NTC_Pm) | 20261225 (derived) |
| `syn-384` | K8 384-well | plan `layout.kind: target_blocks`, geometry 16 x 24, four 96-well quadrants tiled, 4 analyte targets + IPC | 20261227 |
| `syn-dup` | K4 replicate wells | plan `sample_replicates_per_target: 2` (and a 3-replicate plate); injects one replicate dropout (discordant), one high-dispersion pair, one standard outlier | 20261228 |
| `syn-v1` | K1 shape of the real data | 3 analyte targets, **no IPC**, routine plates only, `ipc.scope: none` | 20261229 |
| `syn-generic` | AUDIT S-05 | `generic-detection` example: 2 targets, renamed organism-free ids, 1 replicate specimen, design seed 31337 | 31337 |

Each variant ships `failure_manifest.json` in the same schema as the original. `qpkg fixture verify` regenerates the data from the plan and seed and asserts byte equality of the ground-truth CSVs (determinism test), so the vendored fixture cannot silently drift from its generator.

### 8.3 The 11 injected failures as regression tests [P; expectations E-derived from `GT`]

Notation: "withheld" = `call == withheld` and **no** `positive`/`negative` row exists for that plate x target. Counts are from `expected_calls_plan_v21.csv` (recomputed, Appendix A). Each test asserts the **specific verdict** for its failure, not only the plate-level gate, because R06 x Po carries two failures (F05 and F07) and R03 carries three (F01a, F01b, F06).

| Test id | Failure | Dataset | Assertions (exact) |
|---|---|---|---|
| T-F01a | Inhibition, no parasite DNA: SYN_013, IPC Cq 35.5 > 32 (R03) | `syn-core` | `calls`: (R03, SYN_013, Pf), (.., Pm), (.., Po) all `invalid`, reason `ipc_fail_negative_invalid`; none `negative`; specimen result `indeterminate` |
| T-F01b | Inhibition with positive: SYN_014 Pf Cq ~29.03, IPC 33.2 (R03) | `syn-core` | Pf `positive`, tier `standard`, reason `positive_ipc_fail_stands`; Pm and Po `invalid`; specimen result `detected` |
| T-F02a | NTC contamination, R04 A3 Cq 34.2 (target Pf) | `syn-core` | verdict `ntc_clean` fail, `reason_code=FAIL_ntc_contamination`, evidence well A3, plate x target (R04, Pf); gate `closed`; **12 calls withheld** (plan truth: 8 POS + 4 NEG); 0 `positive`, 0 `negative` rows for (R04, Pf); `rerun_list.csv` has the row |
| T-F02b | Extraction-blank contamination, R04 C7 Cq 36.6 (target Pm) | `syn-core` | verdict `extraction_blank_clean` fail, `FAIL_extraction_contamination`, evidence C7; (R04, Pm) closed; **12 withheld** (1 POS + 11 NEG in truth); (R04, Po) remains `open` |
| T-F03a | Outlier standard replicate +1.9 Cq, R02 D2 (STD4 rep 2, Pf) | `syn-core` | `curve_fit` verdict **pass** (own fit R2 = 0.99076 >= 0.99, slope -3.3227, efficiency 99.97 %); `replicate_dispersion` verdict **fail**, `on_fail=review`, observed range 1.925 > 1.0, evidence D2; gate (R02, Pf) **open**; calls for (R02, Pf) emitted (12 rows, none withheld); the item appears in report section 4 |
| T-F03b | Inter-plate replicate pair SYN_020, 6 copies: R01 Pf positive (Cq ~35.25), R05 Pf dropout | `syn-core` | `replicate_pairs.csv` has 3 rows for SYN_020: Pf `discordant` (R01 positive, R05 negative); **Pm `not_assessable`** (R05 x Pm is closed by F04); Po `concordant` (both negative) |
| T-F04 | Failed Pm curve R05 (STD3-6 slope ~ -2.55) | `syn-core` | own fit (R05, Pm): slope -3.9100 (+-0.005), R2 0.9536 (+-0.0005), efficiency 80.20 % (+-0.1); `curve_fit` verdict fail with codes `FAIL_curve_r2`, `FAIL_curve_slope`, `FAIL_curve_efficiency`; (R05, Pm) closed; **12 withheld** (2 POS + 10 NEG in truth); (R05, Pf) and (R05, Po) open |
| T-F05 | Positive-control dropout, R06 H9 (Pos_Po rep 2) | `syn-core` | verdict `positive_control` fail, `FAIL_positive_no_amplification`, evidence **H9**, plate x target (R06, Po) |
| T-F06 | Dead IPC in one `Neg_Ctl`, R03 H2 | `syn-core` | verdict `ipc_matrix_control` fail on (R03, IPC), evidence **H2**, `on_fail=review`; R03 x {Pf, Pm, Po} remain `open`; item in report section 4; **no IPC-channel control verdict fails on any other plate** (clean plates give 0 false fails; the legacy scripts gave 27, WET 6.3) |
| T-F07 | Host cross-reactivity R06 G10 (`Neg_Ctl` Po Cq 37.4) | `syn-core` | verdict `matrix_negative` fail, `FAIL_host_cross_reactivity`, evidence **G10**, observed Cq 37.4 (note: >= 37.4 <= 40, so it counts under `control_amplification_cq_max=40`) |
| T-F05+F07 | Overlap on (R06, Po) | `syn-core` | exactly two fail verdicts, both `withhold`; gate closed; **12 withheld** (1 POS + 11 NEG); an override naming only the F05 verdict leaves the gate **closed**; an override naming both verdicts (valid reason, hash bound) gives `open_override`, emits calls with `override_ids` set and lists the override in the report and manifest |
| T-F08 | Inter-assay bleed on V01: VAL_01 Pm Cq 33.5 (Pf high-template specimen) | `syn-core+composition` | `specificity` verdict (V01) status `fail`, verdict `cross_reactive`, **exactly one** off-target relation: Pf -> Pm, evidence well E7; the IPC channel is **not** cited; the shared-oligo group `G1` appears as `declared_relation` annotation but does not suppress the verdict; (V01, *) gate unaffected because no enabled rule depends on specificity |

**Aggregate invariants on `syn-core` (all must hold) [P, numbers E-derived]:**

| Test id | Invariant |
|---|---|
| T-GATE-1 | `calls.csv` has 252 rows; **48** are `withheld` (4 pairs x 12), all other rows are not withheld; no `positive` or `negative` row exists for the pairs (R04,Pf), (R04,Pm), (R05,Pm), (R06,Po) |
| T-GATE-2 | Among the 204 non-withheld rows the counts are `negative` 161, `positive` 30, `invalid` 13 (matches plan truth restricted to the open pairs: NEG 161, POS 30, INVALID 13); none of the 12 plan-POS calls that sit in closed pairs (R04 x Pf 8, R04 x Pm 1, R05 x Pm 2, R06 x Po 1) is emitted |
| T-CLOSED-SET | The set of closed pairs is exactly {(R04,Pf), (R04,Pm), (R05,Pm), (R06,Po)}; the withhold-class fail verdicts are exactly {ntc_clean@R04xPf, extraction_blank_clean@R04xPm, curve_fit@R05xPm, positive_control@R06xPo, matrix_negative@R06xPo}; the review-class fails are exactly {replicate_dispersion@R02xPf, replicate_dispersion@R05xPm, ipc_matrix_control@R03xIPC}; plus the `specificity` fail on V01 |
| T-INV-1 | No `invalid` or `withheld` row is ever printed as `negative` in any per-target output (legacy defect, WET 1 Q3 row "IPC logic"); the call summary prints four states |
| T-IPC-0 | Number of IPC-channel control verdict fails on clean plates = 0; total IPC-channel fails = 1 (F06) |
| T-CURVE | For all 21 plate x target fits, own fit equals `expected_curve_fits.csv` within slope +-0.005, intercept +-0.05, R2 +-0.0005, efficiency +-0.1 percentage points [A: the ground-truth fits are exact OLS over unrounded Cq; exported Cq may be rounded; tolerances to be tightened after the first run] |
| T-LOW | Boundary table on the call rule: Cq 37.999 -> `positive`/`standard`; 38.000 -> `positive`/`standard`; 38.001 -> `positive`/`low_level`; 40.000 -> `positive`/`low_level`; 40.001 -> `negative`, reason `cq_above_cutoff`. On the fixture, the only Cq in (38, 40] is SYN_058 Pf (R04, Cq 38.316), which sits in a **closed** pair, so it is `withheld` by default and, under the valid override of T-F02a, becomes `positive`/`low_level` with `override_ids` set. (The T-LOW unit test therefore runs the call rule on a gated frame built with `qpkg.testing.passing_verdicts`, a legitimate path that runs the real gate on an all-pass verdict table) |

### 8.4 The five audit findings as regression tests [P]

| Test id | Finding (AUDIT) | Dataset | Expected outcome |
|---|---|---|---|
| T-S01 | S-01 QC reported, not enforced | `syn-core` | Legacy reproduced **11** positive calls on failed plate x targets (WET 6.3). The package must emit **0** positive and **0** negative rows for the four closed pairs, 48 `withheld`, the re-run list has 4 closed rows, and the report's section 3 lists all four with reason codes. Also T-BYPASS: calling `call()` with a `ValidatedObservations`, a DataFrame, or a hand-built `GatedObservations` raises `GateBypassError`; `qpkg call` on an edited `gated_observations.csv` (hash mismatch) exits 8 |
| T-S02 | S-02 `clean` with no evidence | `syn-s02` | `specificity` status `not_evaluable`, verdict `insufficient_evidence`, `observed` lists the missing counts per target (host-negative wells 0 < N1, own-positive wells 0 < N2); the string `clean` and the legacy sentence "negative in all three channels" never appear in any output (grep); channels in outputs equal the config's targets (a 2-target config prints two) |
| T-S03 | S-03 curve QC needs vendor stats | `syn-s03` | `qpkg run` exits 0; `curve_fits.csv` has all 21 fits within T-CURVE tolerance; `vendor_crosscheck` verdict `pass` with `observed.vendor = null`; no `KeyError`. With vendor stats present (`syn-core`) the cross-check reports each difference and none exceeds the tolerance |
| T-S04 | S-04 three definitions of "amplified" | `syn-s04` + unit | Unit: row (`Amp Status = No Amp`, `CT = 22.71`) -> `state = no_signal`, `cq = null`, `cq_vendor = 22.71`. Fixture: the planted NTC well gives `ntc_clean` **pass** (no_signal) and no `calls` row treats it as amplified; the same well with `Amp` flips the verdict to fail, so QC follows the same state as calling. Static contract test: `qc/controls.py`, `qc/specificity.py`, `qc/ipc.py` and `calling/engine.py` contain no reference to `cq_vendor` or any vendor status literal (they read only `state`/`cq`) |
| T-S05 | S-05 hardcoded provenance and narrative | `syn-generic` | Golden grep over every output byte (all files, including report and manifest) finds none of: `20261001`, `Six specimens`, `Anopheles`, `Plasmodium`, `mosquito`, `blood meal`, `three channels`. The manifest `seeds.design` equals `31337`; on `syn-core` (no design seed supplied) it is `null` and the report says `not recorded`. The replicate-specimen count sentence equals the computed count (1 for `syn-generic`). Also T-WORD: no output contains "MIQE-compliant" or "compliant" |

### 8.5 Further regression tests [P]

| Id | Source | Expectation |
|---|---|---|
| T-V01 | AUDIT V-01 | Corrupt one status cell in one export (cell-level corruption fixture): ingest exits 2; an adapter declaring `independent_reread: false` shows the weaker guarantee in the report |
| T-ROLE | `well_roles` integrity | Rename one control well in the layout so design role disagrees with the instrument task: abort (exit 6) with the well named |
| T-DUPID | AUDIT merge | Two inputs with the same `plate_id`: exit 3 |
| T-SLOT | AUDIT L-01 | Layout slot 0, slot 13 on a 12-slot layout: `ConfigError` exit 5; no silent wells (legacy returned control wells for slot 0) |
| T-COLL | AUDIT G-01 | Sample ids `NS_003` and `NS003` collide under the declared normaliser: abort listing both |
| T-V02 | AUDIT V-02 | A misspelled join key lists the available columns and exits 5 (legacy silently used the first column) |
| T-OVR | K6 | override with reason shorter than 30 characters, unknown verdict id, or stale verdict-table hash: exit 7, nothing written |
| T-RERUN | G5 | `rerun_list.csv` rows = closed pairs; each lists reason codes and corrective actions; `qpkg gate --fail-on-closed` exits 10 on `syn-core` |
| T-REPORT | G4 | Report section 3 content equals `gate_decisions.csv` (parsed); present when empty |
| T-REPLICATE-AMBIG | AUDIT V-03 | The contributing call for an inter-plate replicate specimen is the design `primary`, independent of plate-file order (shuffle input order: identical output) |
| T-DET | determinism | Two runs with identical inputs produce byte-identical `calls.csv`, `verdicts.csv`, `curve_fits.csv`; manifests differ only in `run_id`, timestamps and `commands` |
| T-MANIFEST | P-05 | Manifest validates; `inputs[].sha256` equals recomputed; `rules.sha256` equals file hash; `seeds` keys present (null allowed) |
| T-384 | K8 | `syn-384`: layout validates, all four analyte targets call, expectation matrix holds per quadrant, outputs equal the oracle; plate heatmap handles 16 x 24 |
| T-DUP | K4 | `syn-dup`: n = 2 and n = 3 sample wells reduce by `replicate_policy`; the injected dropout gives `discordant`; the injected high-dispersion pair gives `high_dispersion`; n = 1 plates give no dispersion verdict row (`not_applicable`); dispersion QC absent for n = 1 |
| T-NOIPC | K1 | `syn-v1`: `ipc.scope: none`: no IPC rule, no `invalid` calls, report says "IPC not used"; per-target negatives are `negative` |
| T-QUIRK-1..5 | WET 5.2 export quirks | see Appendix A.2 |
| T-RDES / T-RDML | K14 | Export -> import round trip identical; export validates against the v1.3 XSD (cached spec); reading 1.1, 1.2, 1.3, 1.4 sample files (spec examples or generated) produces the same observation table |
| T-PARITY | Phase 5 | CLI `qpkg run` and the Nextflow wrapper produce identical results |
| T-GRAPH | 3.2 | Import graph has no upward edge; `qpkg.provenance` imports nothing from `qpkg` except `model` |
| T-META | LAND A7 | version, licence identifier, repository URL, citation agree across `pyproject`, `CITATION.cff`, `LICENSE`, docs (values may be the placeholder `TBD-F9`; consistency is what is tested) |

### 8.6 Expected-output generation [P]

`qpkg fixture generate` writes, beside the plates and truth, `expected/` containing the oracle's expected `calls.csv`, `verdicts.csv` (reason codes only), `gate_decisions.csv`, `curve_fits.csv`, `replicate_pairs.csv`. The regression tier compares the package's artefacts to `expected/` with documented tolerances for floats. Any change to `expected/` in a pull request requires an entry in `fixtures/CHANGES.md` stating which rule changed and why; the oracle and the package must be updated together. Real-data goldens, if F1 permits them, go in the `realdata` tier only.


---

## 9 Revised phased roadmap

Derived from AUDIT s.10 (six phases) and updated for K1-K16. The audit's phases assumed patching the legacy code first and refactoring later; with the captain's decisions (a hard gate, a neutral model, own curve fit, a fixture as oracle) most legacy patches would be thrown away, so the order changes. Mapping from the audit:

| Audit phase | Disposition here |
|---|---|
| 0 Foundation and honesty | Split: documentation honesty + CI + fixture + red acceptance suite = **Phase 0**; the behavioural fixes (S-01..S-05) are delivered by the new package as regression tests in **Phase 2/3**, not as legacy patches (D-P0) |
| 1 Package skeleton and contracts | **Phase 1** (now also carries ingest, layout and well-state, because the package starts neutral) |
| 2 Domain neutrality | Absorbed: neutral from the first commit; Plasmodium examples in **Phase 3** |
| 3 Instruments and curve-level QC | Own curve fit and well-state move to **Phase 1-2**; RDML/RDES to **Phase 3**; Cq estimator to **Phase 4** (K13) |
| 4 Statistics, MIQE evidence, reporting | Reports and checklist to **Phase 3**; curve/LoD/cluster models to **Phase 4** |
| 5 FAIR packaging and release | **Phase 5** (depends on F1, F9) |

### 9.1 Decision D-P0: Phase 0 does not patch the legacy `bin/` scripts [P]

**Decision.** Phase 0 builds the package skeleton, CI, the vendored fixture, the independent oracle and a red acceptance suite. It makes **documentation-only** changes to the legacy tree (a README banner stating that QC is reported not enforced and that results from the legacy scripts are not reportable; correction of the stale test count, CI and plate-shipping claims that do not depend on F1; the seed/prose findings recorded as known defects). It does **not** modify `bin/*.py`, `modules/*.nf` or `main.nf`.

**Why.** (1) K6 replaces the audit's `flag_only` default, so a legacy S-01 patch would implement a policy the captain rejected; (2) the legacy scripts cannot express the `(role, target)` matrix without the rewrite that *is* the package; (3) every defect is covered by a regression test that the package must pass (8.3-8.4), so nothing is lost; (4) the captain's goal is to run the **package** on the real plates. **Fallback if the captain wants the legacy safe in the interim (Q7):** four small patches, each with a failing-then-passing test taken from AUDIT s.12: S-01 prominent warning, S-02 `not_assessed`, S-05 seed/prose from inputs, V-02 abort on missing key.

### 9.2 Phase 0: Foundation and oracle (independent of F1, F9, the name, MIQE 2.0)

- **Objective.** A builder can run `pytest`, see the acceptance suite red for the right reasons, and see the fixture and oracle verified.
- **Components.** `pyproject.toml` (working name `qpkg`; `license-files = ["LICENSE"]` untouched, TBD-F9); `src/qpkg` skeleton with `_identity.py`; `model/` schemas generated and committed (`qpkg schema emit`); GitHub Actions: lint (ruff), unit/contract tests (Python matrix 3.11 and the newest stable), `legacy-baseline` job running the legacy 75 tests unchanged (E: 75 pass, AUDIT s.3), `rename-dry-run`; `fixtures/synthetic/` with the vendored generator and plan, the Phase 0 variants of 8.2, `oracle.py`, `qpkg fixture generate|verify` (these two commands are the only real code in Phase 0 beyond the skeleton); `tests/regression/` containing every test id of 8.3-8.5 as `xfail(strict=True)` stubs with the assertions written; `scripts/rename_package.py`; `scripts/fetch_specs.py`; `docs/provenance-of-code.md`; `miqe_items.yaml` scaffold (`item_list_verified: false`); legacy README banner and the doc corrections above; `CONTRIBUTING.md`.
- **Dependencies.** None. No plate data is read. The legacy `data/sample_sheet.xlsx` is not used by any package test.
- **Deliverables.** Merged skeleton; fixture verified; CI green.
- **Completion criteria.** (a) CI green on all jobs. (b) `qpkg fixture verify` regenerates all variants byte-identically. (c) The oracle's expected `calls.csv` on `syn-core` equals `expected_calls_plan_v21.csv` after the documented mapping (252 rows; withheld 48, negative 161, positive 30, invalid 13), proving the oracle encodes the rules. (d) Every test id of 8.3-8.5 exists, is collected and fails as `xfail(strict)`; a strict xfail that starts passing breaks CI so the stubs are converted deliberately. (e) The legacy 75 tests still pass. (f) `rename-dry-run` passes. (g) `git grep 20261001` finds the literal only in the fixture generator/plan and legacy files.

### 9.3 Phase 1: Contracts, configuration, ingest, layout (needs Phase 0)

- **Objective.** From a config set and plate files to validated `Observations` and a manifest, with every boundary schema-checked.
- **Components.** `config/` loader + cross-field validators + `plan compile` (and plan schema `neutral-0.2`); `layout/` registry, compiler, validator (96 and 384, slots, per-well overrides); `io/excel.py`; `io/adapters/quantstudio_xlsx` with declared vocabulary and capabilities; `qc/well_state`; `qc/ingest_guard` (independent re-read); `qc/plate_map_gate` (two-direction reconciliation, validation plates included); `ids.normalise` with collision abort; `provenance/manifest` + hashing; CLI `validate`, `plan compile`, `ingest`, `schema`, `fixture`; the example `generic-detection` config.
- **Dependencies.** Phase 0. The decisions needed (schema tooling = JSON Schema + pydantic, layout schema, exit codes) are made in this document.
- **Completion criteria.** The following convert from xfail to pass: T-V01, T-ROLE, T-DUPID, T-SLOT, T-COLL, T-V02, T-MANIFEST, T-META, T-GRAPH, T-DET (ingest outputs), the well-state half of T-S04, the layout half of T-384. `qpkg ingest` on `syn-core`, `syn-384` and `syn-v1` produces zero reconciliation mismatches; every example config and every produced table validates against its schema; quirks 1-5 of WET 5.2 are exercised by `T-QUIRK` (8.5 addendum) on the synthetic exports.

### 9.4 Phase 2: QC, gate, calling, quantification (needs Phase 1)

- **Objective.** The core scientific contract: verdicts gate calls; no false assurance.
- **Components.** `qc/controls` (matrix), `qc/standard_curve` (fit, CI, completeness), `qc/dispersion`, `qc/specificity`, `qc/ipc`, `qc/verdicts`, `qc/gate`, overrides (validate, bind to verdict hash), re-run list, `calling/engine` + built-in rules (positive cut, low-level tier, IPC asymmetry, replicate policy), `quant/absolute`, specimen collapse, inter-plate replicate pairs and independence test, Wilson prevalence, `qpkg.testing` helpers; CLI `qc`, `gate`, `call`, `override add`, `run`.
- **Dependencies.** Phase 1.
- **Completion criteria.** All of T-F01a..T-F08 and the aggregates T-GATE-1, T-GATE-2, T-CLOSED-SET, T-INV-1, T-IPC-0, T-CURVE, T-LOW, T-S01, T-S02, T-S03, T-S04, T-BYPASS, T-OVR, T-RERUN, T-DUP, T-NOIPC pass on the fixture variants; `qpkg run` on `syn-core` equals `expected/`; package output equals the oracle on every variant.

### 9.5 Phase 3: Reports, MIQE evidence, interchange, examples (needs Phase 2)

- **Objective.** Everything a person reads or exchanges.
- **Components.** `report/` templates (16 sections, 7.2) with computed narrative; figures (`[plots]`); `miqe_checklist` exporter over `miqe_items.yaml` and `lab_metadata.yaml` (provisional list, edition caveat printed); RDES import/export; RDML read 1.1-1.4, write v1.3; `compare-legacy`; examples `plasmodium-18s-v1-legacy`, `plasmodium-18s-v21`; lab-metadata schema and a blank, fully commented `lab_metadata.template.yaml` listing the ten items (K7) for the bench; docs: concepts, config reference, adapter guide.
- **Dependencies.** Phase 2; sample RDML files for 1.1-1.4 (spec examples or generated, [A]: availability of real instrument RDML is not required but is a risk, R7); the cached specifications.
- **Completion criteria.** T-S05 (including T-WORD), T-REPORT, T-RDES/T-RDML pass; both Plasmodium examples validate and run end to end on their fixture counterparts (`syn-core` for v21, `syn-v1` for v1-legacy); `compare-legacy` runs against the legacy outputs already produced on synthetic data (`simulated/scratch_run/`) and classifies every difference (the 11 legacy positives on failed pairs appear as `gate_closed`).
- **Milestone M-REAL (not a phase; the captain's "run on the real plates").** May start only when: Phases 0-3 are complete; the Plasmodium v1-legacy example has had its `lab_metadata.yaml` filled for the ten items or has them explicitly `pending` (K7); Q5 values are confirmed and `rules.yaml` is frozen, its hash recorded, and `pinned_before_data` asserted by the person who froze it **before any plate is opened**; Q3 is answered; F1 has been decided (so `data_root` is known) or the captain supplies `data_root` locally (design is valid either way, 10.5). The first real run writes a full manifest and the comparison report; nothing about a real plate is entered into the repository without the F1 decision.

### 9.6 Phase 4: Curve-level evidence and uncertainty (needs Phase 3)

- **Objective.** K13 and the MIQE uncertainty topics.
- **Components.** Curve ingestion (QuantStudio `Amplification Data`, RDML `adp`); `cq/estimator` (threshold; second-derivative maximum), settings recorded, vendor Cq retained, never replaced; `qc` check `cq_crosscheck` (informational); LoD/LoQ estimation from low-copy dilution data; cutoff advisor (NTC-relative margin concept); cluster-aware prevalence (design effect, cluster bootstrap) and a mixed-model option in `[models]`; outlier influence statistics; **reconciliation of `miqe_items.yaml` with the MIQE 2.0 text** (Q4).
- **Dependencies.** Phase 3; curve data (present in the fixture and exports); Q4 for the checklist part.
- **Completion criteria.** Own Cq vs vendor Cq on `syn-core` curves within a tolerance stated from the generator's noise model (to be set when the estimator exists [A]); estimator settings appear in the manifest; the checklist prints `item_list_verified: true` with the MIQE 2.0 ids, or the phase is recorded as incomplete for that item (no silent pass).

### 9.7 Phase 5: Orchestration and FAIR release (needs F1, F9)

- **Components.** Nextflow DSL2 wrappers that keep the gate-by-dataflow channel structure (4.7) and T-PARITY; container built from source in CI; release workflow (tag-driven; PyPI trusted publishing if chosen); Zenodo DOI; JSON-LD/RO-Crate export of a run; docs site; `CODE_OF_CONDUCT.md`, `SECURITY.md`, issue and PR templates; relocation of legacy code to `legacy/` or its removal (decision after Phase 3's comparison evidence); data policy implemented per F1; repository identity and LICENSE per F9; `[relative]` extra scoped separately if wanted (K12).
- **Completion criteria.** A stranger can install, run `generic-detection`, reproduce the fixture goldens, retrieve the real data per the F1 policy (or read the documented supply instruction), and cite a DOI that resolves.

### 9.8 Dependency summary

```
Phase 0 ─► Phase 1 ─► Phase 2 ─► Phase 3 ─► Phase 4
                         │           │
                         │           └─► M-REAL  (needs Q3, Q5, K7 items or pending, rules frozen, F1 data_root)
                         └────────────────────────► Phase 5 (needs F1, F9; Phase 3 evidence)
Independent of F1, F9, Q1, Q4:  Phases 0, 1, 2, 3.     Needs Q4: Phase 4 checklist item only.   Needs Q1: before Phase 3 docs/CITATION (placeholder allowed until then).
```

---

## 10 Risks, trade-offs and rejected alternatives

### 10.1 Risks [A unless stated; mitigation is P]

| ID | Risk | Likelihood / impact | Mitigation |
|---|---|---|---|
| R1 | MIQE 2.0 item list unverified; checklist might mis-state an item | certain until Q4 / medium | `item_list_verified` printed on every export; provisional ids; never a score; Phase 4 criterion |
| R2 | Numeric defaults (dispersion 1.0 Ct, +-2 Cq window, replicate policy `any`, cap 40 for contamination) are assumptions | high / medium | all in `rules.yaml` with `provenance`; Q5 before M-REAL; fixture noise supports the dispersion default (0.44 vs 1.92) but real noise may differ |
| R3 | Over-withholding on real data (one NTC well at Cq 39 closes 12 sample calls) | medium / high operational | the report shows consequences and counts; overrides exist (written reason); `control_amplification_cq_max` is configurable; comparison report quantifies the effect before anything is published |
| R4 | Override abuse (a 30-character reason is a weak control) | low-medium / medium | author and timestamp required; overrides listed in the report header and manifest; hash-bound to the verdicts; a later optional `countersign` field is possible [not specified here] |
| R5 | Oracle and package share an author's misreading | medium / high | oracle written first and independent of package code; third source: generator ground truth; three-way agreement required |
| R6 | Real QuantStudio exports differ from the synthetic ones (structure was read from the real files, values were not) | medium / medium | quirks 1-5 (WET 5.2) are reproduced and tested; adapter declares vocabulary as data; first real run is reconciliation-only until zero mismatches; ingest guard with an independent re-read |
| R7 | RDML v1.3 write semantics (where copies per reaction go; IPC target typing) not verified against the XSD here | medium / medium | Phase 3 reads the XSD as a specification; round-trip and XSD-validation tests; if a field has no home, the value goes in a `qpkg:`-prefixed note and the report says so |
| R8 | RDML `rdmlpython` PyPI (1.7.2) lags its repository (2.0.x, RDML 1.4) [E: LAND 3.2] | n/a: no dependency | own reader/writer from the spec; the library, if used at all, is a dev-only oracle with a pinned git ref |
| R9 | Two execution paths (CLI and Nextflow) diverge | medium / medium | T-PARITY; the workflow is generated from the CLI command list, not hand-maintained |
| R10 | Ownership/licence unresolved (F9) while code accumulates | certain / medium | no third-party code (K11); `provenance-of-code.md` inventories reuse of legacy code; dependencies permissive only; metadata isolated (10.5) |
| R11 | Scope creep into relative quantification | medium / medium | explicit non-goal; `[relative]` is a separate extra after Phase 5 |
| R12 | Excel reading fragility (the legacy claim that 57/60 exports break openpyxl was not reproduced, WET 5.2 item 6) | low / low | one reader with engine fallback; the adapter declares which engines it tried; T-V01 independent re-read |
| R13 | Gate semantics surprise users who expect numbers from every plate | medium / low | the re-run list and report section 3 lead the report; documentation states "a closed pair is a result, not an error" |
| R14 | Name change late in the project | medium / low | `_identity.py`, rename script, schema-id alias for one major version |

### 10.2 Trade-offs taken [P]

| Choice | Gain | Cost |
|---|---|---|
| Hard gate with per-check `withhold|review` as data | cannot publish numbers from failed plate x targets; consequences are inspectable and hashed | flexible policy is restricted to reviewing the rules file; requires Q3 to be settled |
| Own OLS curve fit as the source of truth, vendor stats as cross-check | works on any instrument/format; reportable CI | must be maintained; the fit may differ slightly from vendor numbers (reported, not hidden) |
| Own RDML/RDES I/O from the specification | no dependency lag, no licence question, controlled error handling | more code than depending on a library; mitigated by a conformance oracle in CI |
| Long (well x target) observation table | multiplex wells, IPC and 384-well need no special case | one more join than a wide per-sample table; specimen-level wide tables are *derived* outputs |
| CSV canonical, Parquet optional | diffable, R-friendly | larger files for curves; curves are stored per plate in a separate optional table |
| JSON Schema + pydantic | one definition drives validation, docs and R/other-language use | two representations to keep in sync; CI `schema check` enforces parity |
| `not_evaluable` gates like `fail` by default | no silent pass on missing evidence | more closed pairs when a plate lacks a required control; configurable via `rules.qc.required_checks` |
| Replace the legacy "trace" band by reason `cq_above_cutoff` + `low_level` tier | one explicit rule; K3 honoured | a documented change from legacy numbers; `compare-legacy` classifies it |

### 10.3 Rejected alternatives

| Alternative | Why rejected |
|---|---|
| `flag_only` policy mode (AUDIT S-01) | Superseded by K6; a switch that disables the gate invites ungated publication. Legacy comparison is a report instead |
| Patch the legacy scripts first (AUDIT Phase 0 as written) | Implements a rejected policy; throwaway work; D-P0 |
| Refactor in place, Nextflow-first (AUDIT Option A) | Keeps scripts non-importable and CSV contracts untyped (AUDIT C-01, C-03) |
| nf-core scaffolding (AUDIT Option C) | Heavy for the scope; does not fix library structure; borrow only CI-on-fixtures and schema ideas |
| R-first or two parallel implementations (LAND Q1 B, C) | K10; R peers are mostly unmaintained or copyleft (LAND 3.2); R users interoperate by files |
| Depend on `rdmlpython` at runtime | PyPI lags the repository; couples release cadence; the spec is small enough to implement; kept as a dev oracle only |
| Vendor RDML XSDs now | Would copy third-party files before F9; read at test time from a pinned ref instead |
| Copy or port code from tidyqpcr, qpcR, chipPCR, pcr, HTqPCR etc. | K11 and licence mix (LAND 10.1); ideas used, not text |
| Per-role-uniform control rules | Produced 27 false IPC FAILs on clean plates (WET 6.3); the matrix keyed by `(role, target role)` replaces them |
| Non-detects as `NA` or as 40 | Loses censoring; LAND V1; P6 |
| A single "MIQE compliance score" | MIQE is a reporting guideline for the whole experiment; counts per status only |
| Embedding the real plates in the repository | F1 is the captain's; the package reads `data_root` |
| Layout by slot arithmetic (`slot_wells`) | Hardcoded and unbounded (AUDIT L-01); explicit well tables and validated generators |
| Study constants as package defaults | AUDIT A-04; neutral defaults and example configs only |
| Running a hypothetical rea analysis | K16 |

### 10.4 What would invalidate this design

Evidence that real exports lack the per-well state evidence the model relies on (no vendor flag and no Cq presence signal); evidence that `ipc.scope: per_sample` is wrong for the planned plates (for example Cy5 present in every well, which `per_well` already covers); a captain answer to Q3 that changes which checks withhold (a one-line rules change, but it changes the expected outputs in 8.3).

### 10.5 Validity under each open decision (F1 and F9 are not resolved here)

**F1: how plate data ship [E: open, AUDIT s.1, s.12].**

| Aspect | (a) in the repository | (b) archived externally with DOI | (c) supplied separately |
|---|---|---|---|
| Synthetic fixture (always in repo) | unchanged | unchanged | unchanged |
| `plates.csv` source paths | relative, under the repo | `${data_root}` pointing at the fetched archive; `scripts/fetch_data.py` downloads by DOI and verifies the SHA-256 list in `plates.csv` | `${data_root}` set locally by the user |
| `realdata` test tier | runs in CI | runs in release CI after fetch; skipped otherwise | skipped unless `QPKG_DATA_ROOT` is set |
| Real-data goldens | can be committed (AUDIT P-01 privacy review first) | committed as hashes only; values live in the archive | not committed |
| Reproducibility claim in docs | "clone and run" | "install, fetch by DOI, run" | "obtain the data from the lab, place under `data_root`, run; the manifest hashes prove you used the same files" |
| `.gitignore` / README policy | data not ignored; privacy review first | `data/` ignored; DOI documented | `data/` ignored; supply instruction documented |
| Phases 0-3 | no dependency | no dependency | no dependency |
| What the design guarantees under all three | the manifest records the input SHA-256 values, so reproducibility is checkable **without** the repository holding the data; no package code path assumes the data are present |

**F9: repository home and ownership lineage [E: open, AUDIT s.1, P-02].**

| Aspect | Home/owner X | Home/owner Y | Lineage must be recorded |
|---|---|---|---|
| Package name, import name | independent: `_identity.py` | independent | independent |
| `[project.urls]`, `CITATION.cff` repository, container reference, DOI owner | edit one metadata set; `T-META` verifies they agree | same | same |
| LICENSE | `LICENSE` file untouched in Phases 0-1; `license-files` points at it; when F9 resolves, replace the file and the SPDX id together (`T-META`) | same | add a NOTICE/lineage statement |
| Code provenance | package contains only new code and the owner's legacy code, inventoried in `provenance-of-code.md`; **no third-party code** (K11) | same | the inventory is what a lineage statement needs |
| Dependencies | permissive only (1.4); a relicence to any common open licence is compatible | same | same |
| Where Phases 0-1 live | Q6 default: this repository on a branch; moving the tree to another home later is a metadata edit plus a history decision | same | same |
| Phases 0-4 | no dependency | no dependency | no dependency |


---

## 11 Questions for the captain

Only choices the design cannot settle itself. Each has a recommendation and a **working default**, so no builder is blocked: Phases 0-3 can proceed on the defaults. F1 and F9 are **not** asked here: they stay open and Section 10.5 shows the design is valid under each option.

### Q1. Package name

- **Context.** The design uses the placeholder `qpkg`. The audit proposed eight names (Cyclewright, Assayscope, Wellspring, Fluorlog, Threshline, Curvekeep, Amplitrace, Quorumq; AUDIT s.11) and explicitly performed **no** availability, trademark, registry or domain search. None has been cleared.
- **Options.** A. Choose from the audit's list (or another) and have a maintainer run clearance (PyPI, GitHub, trademarks, domains) before the choice is final. B. A plainly descriptive name. C. Defer: keep `qpkg` until Phase 3.
- **Recommendation: A, decided by the end of Phase 2.** Reason: the name must exist before documentation, citation metadata and the first public release (Phase 3 onward), and the rename is mechanical until then (3.6).
- **Working default.** `qpkg`; no work blocked.

### Q2. Licence (only once F9 is settled)

- **Context.** `LICENSE` today is MIT with copyright holder "Cyril Kuma" (AUDIT P-02, [E]); metadata files name a different owner. F9 decides home and lineage. This question is conditional on F9 and is **not** an attempt to resolve it.
- **Options.** A. MIT (status quo of the LICENSE text; widest reuse; compatible with the permissive dependency set). B. Apache-2.0 (adds an explicit patent grant and NOTICE handling; the licence of the most relevant plate-design package, LAND 3.2). C. A copyleft licence (GPL-3.0 or AGPL-3.0): compatible with every dependency listed in 1.4, but would be incompatible with later permissive redistribution and should be a deliberate choice.
- **Recommendation: A or B once F9 is decided;** keep A if no patent concern arises, choose B if patent protection for users matters to the owner. (Not legal advice, A: not verified with counsel.)
- **Working default.** Existing `LICENSE` untouched; `T-META` enforces that the SPDX id and file agree whatever is chosen.

### Q3. Which QC checks withhold calls and which are listed for review

- **Context.** K6 fixes the principle (a failed plate x target withholds calls; override only on a written reason). Two failure types in the fixture are not obviously "failed plate x target": F03a (one outlier standard replicate; the curve still passes at R2 0.9908) and F06 (a dead IPC in one host-negative well; every sample's own IPC passed). The fixture ground truth withholds neither (only four pairs are flagged), which is also the design default.
- **Options.** A. **Default:** `replicate_dispersion` and `ipc_matrix_control` are `review` (listed in the re-run/review section, calls emitted); `specificity` withholds only calls that depend on it (none unless the co-detection rule is enabled). B. All QC failures withhold: F03a would withhold 12 calls on (R02, Pf); F06 would withhold the negative calls of the IPC-protected targets on R03. The fixture ground truth and the expected counts in 8.3 would change. C. Captain sets each check individually.
- **Recommendation: A.** The curve passes its own acceptance criteria and per-sample IPC is direct evidence; both items are surfaced prominently. Choose B if the lab's SOP is "any control or standard anomaly means re-run" (the plan text PLAN:230 "re-run in full", WET Q6, speaks of failed plates).
- **Working default.** A. Changing it is a rules-file edit plus regenerating `expected/`.

### Q4. MIQE 2.0 full text

- **Context.** K15 fixes the edition, but the full text could not be retrieved (Section 6.1); no item list from memory is used.
- **Options.** A. The captain/bench supplies the article text (institutional access) or a signed-off item list, before Phase 4. B. Accept the provisional 2009-scaffold ids permanently until a maintainer reads the text. C. Use the 2009 list only (contradicts K15).
- **Recommendation: A.** It is a short task for someone with access and removes the only unverified normative input.
- **Working default.** `item_list_verified: false`, printed on every export; Phases 0-3 unaffected; Phase 4's checklist criterion stays open until A is done.

### Q5. Numeric acceptance defaults that need bench confirmation

- **Context.** The design carries these defaults, all editable in `rules.yaml` with a `provenance` string; none was derived from real data (real data were not opened). Values are [A].

| Parameter | Default | Basis |
|---|---|---|
| max duplicate-standard Cq range | 1.0 Cq | fixture noise: clean-plate maximum 0.441, injected outlier 1.925 (synthetic only) |
| positive-control window | +-2 Cq about the plate median (a historical-reference series is supported and preferred if the lab keeps one) | plan's +-2 Ct window as cited in WET; legacy used the run median, the design document specified a historical mean (AUDIT T-03) |
| control contamination cap (`control_amplification_cq_max`) | 40 | legacy `ctl_amplification_max=40` |
| sample replicate policy and range | `positive_if: any`; range flag 1.5 Cq | detection-assay convention [A] |
| standards: minimum amplified replicates per level / minimum levels | 1 / 5 | design document asks 6 levels in duplicate; 5 allows one level to drop out before the fit fails [A] |
| `ipc_cq_max` | 32 | plan sets it from the first five accepted plates; the package only stores and hashes it |
| curve acceptance | R2 >= 0.99; slope -3.58..-3.10; efficiency 90-110 % | laboratory criteria from the design document, not MIQE requirements (AUDIT s.7) |

- **Options.** A. The bench confirms or edits the table before `rules.yaml` is frozen for the first real run (M-REAL). B. Accept the defaults and record `provenance: package default` in the manifest.
- **Recommendation: A.** It is the point at which the "pinned before data" assertion becomes meaningful.
- **Working default.** The table; blocks nothing until M-REAL.

### Q6. Where Phases 0-1 are built

- **Context.** F9 (repository home) is unresolved; the package grows out of the xeno-qpcr repository.
- **Options.** A. This repository, on a branch, in new top-level directories (`src/`, `fixtures/`, `tests/`), legacy files untouched apart from docs (D-P0). B. A new empty repository seeded only with the fixture. C. Wait for F9.
- **Recommendation: A.** It keeps history and the legacy comparison tooling in one place and every identity detail is isolated in metadata (10.5). Choose B if the captain wants no legacy-code lineage question to arise at all; then legacy reuse becomes a fresh-write decision.
- **Working default.** A.

### Q7. Fix the legacy scripts in the interim, or freeze them

- **Context.** D-P0 freezes `bin/` and adds only documentation warnings, because the package replaces it. If the legacy pipeline will keep being used for any reportable result before the package reaches Phase 2, S-01/S-02/S-05/V-02 remain live defects there.
- **Options.** A. Freeze legacy with the warning banner (D-P0). B. Also apply the four small patches in 9.1, each with a failing-then-passing test.
- **Recommendation: A**, provided no legacy result is reported before Phase 2 completes. If any is, choose B.
- **Working default.** A.

---

## Appendix A Evidence, commands and uncertainty

### A.1 What was done in this session

| Item | Detail | Tag |
|---|---|---|
| Inputs read in full | `qpcr-lavish-audit/report.md` (965 lines), `qpcr-wetlab-miqe-sim/report.md` (428 lines), `qpcr-landscape-rea/report.md` (463 lines), `simulated/neutral_plan.json`, `README_SYNTHETIC.md`, `failure_manifest.json`, headers of the ground-truth CSVs | E |
| Ground truth recomputed (pandas, `python3 -I`, read-only on `simulated/ground_truth/`) | Row counts: `expected_calls_plan_v21.csv` 252 rows (NEG 197, POS 42, INVALID 13); `wells_truth.csv` 896 rows (128 per plate x 7). Withhold flags: R04 x Pf (NTC contamination, 12 calls: 8 POS, 4 NEG), R04 x Pm (extraction-blank contamination, 12: 1 POS, 11 NEG), R05 x Pm (failed standard curve, 12: 2 POS, 10 NEG), R06 x Po (positive-control dropout + host cross-reactivity, 12: 1 POS, 11 NEG); 48 calls; the 204 other rows: NEG 161, POS 30, INVALID 13. INVALID rows: R03 SYN_013 x3, SYN_014 x2, and 8 on V01. Only Cq in (38, 40]: SYN_058 Pf on R04 = 38.3159 (inside a closed pair). OLS of `true_ct` on `log10(true_copies)` over standard wells reproduces all 21 rows of `expected_curve_fits.csv` (max |slope diff| 3.1e-15, |R2 diff| 7.8e-16, |efficiency diff| 1.1e-13 %). Duplicate-standard ranges: clean maximum 0.441 (R02 Pm STD5); R02 Pf STD4 = 1.925 (F03a); R05 Pm STD5 = 1.919 and STD4 = 0.711 (F04). | E |
| MIQE 2.0 retrieval attempts | Europe PMC search by DOI: found, `isOpenAccess: N`; `fullTextXML` endpoint: HTTP 500; `doi.org/10.1093/clinchem/hvaf043`: redirected to the publisher page, HTTP 403. No item list was obtained | E |
| Not done | No code was written or run in the xeno-qpcr project; `data/plates` was not opened; no real sample identifier or value appears here; no third-party package source was read; no web claim about RDML/RDES beyond what LAND cites was verified (the XSDs were not fetched) | E |

### A.2 T-QUIRK addendum to 8.5 [P]

| Id | Quirk (WET 5.2, [E]) | Expectation |
|---|---|---|
| T-QUIRK-1 | Cq reported for `No Amp` wells | `state = no_signal`, `cq = null`, `cq_vendor` kept |
| T-QUIRK-2 | `Ct Mean`/`Ct SD` populated for undetermined wells | ignored for every statistic; own dispersion is computed from `cq` only |
| T-QUIRK-3 | Threshold unit mismatch (`0.2` float/string/blank vs Delta Rn scale ~1e6) | `threshold` stored as reported with `threshold_mode`; never used to re-derive Cq in Phases 0-3; report states the threshold units are not comparable |
| T-QUIRK-4 | Fit statistics repeated on STANDARD and NTC rows, absent on UNKNOWN | only standard rows feed `vendor_stats` cross-check |
| T-QUIRK-5 | Numeric values stored as strings in amplification data | adapter coerces with a counted audit entry; failures abort (exit 2) |

### A.3 Uncertainty register

| Statement | Tag | Why / retirement |
|---|---|---|
| MIQE 2.0 item content and numbering | A | Full text not retrieved; Q4 |
| RDML v1.3 element placement for copies per reaction (`N0`), IPC target typing, `excl`/`note` carriers | A | Spec not read here; Phase 3 reads the XSD, round-trip tests |
| Numeric defaults in Q5 | A | Bench confirmation before M-REAL |
| Exported Cq precision vs the exact OLS in the ground truth; the curve tolerances in T-CURVE | A | Tighten after the first fixture run |
| Independent second parse of the status column is feasible for xlsx via raw XML | A | Phase 1; adapters that cannot do it declare `independent_reread: false` |
| Figure bit-stability across matplotlib versions | A | fall back to `figure_data.csv` golden |
| Reuse of the owner's own legacy code is permissible | A | F9; inventory in `provenance-of-code.md` |
| Licence compatibility statements (dependencies, Q2 options) | A | not verified with counsel |
| All statements tagged [E] about the legacy repository and the real exports | E (cited) | verified by the prior reports at the cited lines; re-verified here only where Appendix A.1 says so |
| `compare-legacy` needs legacy output on the real plates | A | produced by the captain/bench at M-REAL; synthetic legacy output already exists in `simulated/scratch_run/` |

### A.4 Statement-tag ledger by section (for reviewers)

Sections 1-5, 7-10 are predominantly **[P]** (proposed design); every [E] in them cites the prior report line, file or recomputed number; every [A] names its retirement path. Section 6 is [A] for MIQE 2.0 equivalence and [E] for the WET scoring it builds on. Section 8's expected numbers are **[E-derived]** from the ground truth (A.1) and the *tests* are [P].
