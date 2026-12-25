# xeno-qpcr: technical audit for a general-purpose qPCR package

- **Task:** qpcr-lavish-audit (scout, assessment only) | **Date:** 2026-12-24
- **Repository audited:** xeno-qpcr v1.1.0 @ 20d9b62 (two commits, detached HEAD, clean tree)
- **Status:** read-only. No tracked or untracked-visible file in the repository was created, modified, deleted or renamed by this task (Section 9 gives the evidence and discloses two ignored `.pyc` files written inside a leftover env directory), and no code is claimed to have been changed. Every 'proposed' item is a recommendation.
- **Companion:** `report.html` (Lavish review board) carries the same content with diagrams.
- **Evidence tags:** V verified by reading cited lines | X verified by executing code in a scratch copy | C cited from a prior record, not re-run | A assumption.
- **Priority:** P0 Critical (changes what results mean / false assurance) | P1 High | P2 Medium | P3 Low.

---

## 1 Executive summary

**Question.** Is `xeno-qpcr` a sound foundation for a general-purpose, modular, extensible, reproducible, FAIR-oriented, MIQE-informed open-source qPCR analysis package? This is an assessment only: no tracked file in the repository was modified (the only writes were two ignored `.pyc` files in a leftover env directory, disclosed in Section 9), and no code was changed, written or proposed as a patch. Every `proposed` item below is a recommendation, not an implementation.

### Verdict

> **Suitable as a seed, not as a base to rename.** The scientific *design philosophy* is unusually strong and worth preserving: gate-by-dataflow stage ordering, role assignment from sample names cross-checked against instrument task, four separately gated control classes, trace-is-not-positive calling, two-directional specimen reconciliation, and replicate-independence testing. The *implementation* is a study-specific script collection: a 3-target singleplex Plasmodium/mosquito schema, one QuantStudio export dialect, one plate layout, one specimen-metadata shape, and study constants are woven through nearly every file. Generalisation is a re-architecture around a domain-neutral core, not a find-and-replace.

### Headline numbers (verified this session)

| Figure | Meaning | Evidence |
|---|---|---|
| **41 files** | tracked; 5,007 lines in scripts, workflow, tests, docs and metadata (README's 581 lines excluded) | V |
| **75 / 75** | pytest cases pass (48 test functions); README and CHANGELOG say 62 | X |
| **7 of 11** | stage scripts have no `main()` and run argparse plus analysis at import time | V |
| **0** | plotting code, packaging metadata, CI, Dockerfile, RDML support, run manifest | V |

### Five findings that change what the package may claim

1. **QC is reported, not enforced (S-01).** `PLATE_QC` feeds only `REPORT` (`main.nf:130,149-152`); `CALL_TARGETS` never receives `target_qc.csv`/`control_qc.csv` and `plate_qc.py` has no failing exit path. Prevalence is computed from plates whose standard curve or controls failed. The README says the controls are 'gated'.
2. **The specificity check can report `clean` with no evidence (S-02, executed).** `cross_reactivity.py` returned `clean` for a validation plate holding zero negative-host and zero positive-control wells, and its text asserts host DNA was 'negative in all three channels'.
3. **Standard-curve QC cannot run without instrument-computed statistics (S-03, executed).** `plate_qc.py` raises `KeyError` when `r2/slope/efficiency/y_intercept` columns are absent; the package never fits a curve from quantity vs Cq, so MIQE efficiency reporting depends on the vendor.
4. **Three different definitions of 'amplified' (S-04).** Calling treats `Amp Status` as authoritative (`call_targets.py:121-135`, README:247-250); control QC (`plate_qc.py:60`) and cross-reactivity (`cross_reactivity.py:64`) use Cq alone, so a well like the documented R39 A4 (Cq 22.71, `No Amp`) would count as amplified in a control.
5. **Hardcoded provenance and prose misstate runs (S-05, executed).** The batch diagnostic emits `randomisation_seed_recorded = 20261001` for any allocation and the report prints 'Six specimens were aliquoted onto a second plate' while the fixture has one replicate specimen (`n_replicate_specimens = 1`).

### Open captain decisions (presented, not resolved)

- **OPEN DECISION F1 - How plate data ships for reproducibility.** The 60 QuantStudio exports named in `conf/params.yaml:3` are not in the repository (`data/` tracks only `sample_sheet.xlsx`; `.gitignore:2` ignores `data/plates`). README:181, 506 and 526-530 say they ship. Options recorded by the 2026-12-18 audit: (a) ship in-repo, (b) archive externally with a DOI and document retrieval, (c) document that data is supplied separately. This audit takes no position; the choice gates the FAIR data track and the golden-output test strategy.
- **OPEN DECISION F9 - Canonical repository home / ownership lineage.** `nextflow.config:3,8,110` and `CITATION.cff:8,12` name `stephenatetteh/xeno-qpcr`; `LICENSE` names 'Cyril Kuma'; `git log` shows two squashed commits by Cyril Kuma. The 2026-12-18 audit recorded the former URL as 404 and the latter as reachable (C: not re-run). This audit takes no position; the choice gates every citation/metadata/container fix and the package's identity.

### Recommended direction in one paragraph

Build a Python-first package with a domain-neutral core (instrument adapters, declarative assay/plate/control configuration, a calling-rule engine, a local standard-curve fitter, a QC verdict model that downstream stages must consume, a provenance manifest, report/plot layers), and keep Nextflow as a thin optional orchestrator. Ship the Plasmodium 18S study as an *example configuration plus fixtures*, not as defaults. Treat 'MIQE-informed' as a checklist the software can partially evidence and partially require from lab metadata; never label output 'MIQE-compliant'. Section 10 gives a six-phase roadmap; Phase 0 (honest docs, enforce QC, fix the false-assurance bugs, CI) is small and independent of the two open decisions.

## 2 Existing codebase overview

### What the repository is

A Nextflow DSL2 workflow plus 12 standalone Python CLIs that take QuantStudio Excel exports of three singleplex 18S rRNA TaqMan assays (*P. falciparum* FAM, *P. malariae* VIC, *P. ovale* NED) run on 60 plates of blood-fed *Anopheles gambiae* s.l., reconcile them against a randomised sample-to-plate assignment, QC the standards and controls, call detection per target, collapse to per-mosquito results, diagnose plate effects, and write a Markdown report with Wilson-interval prevalence by bioclimatic zone. (`README.md:3-9`, `CHANGELOG.md:31-35`)

| Area | Contents | Size / note |
|---|---|---|
| Workflow | `main.nf` (entry, `--randomise` dispatch), `modules/{design,ingest,qc,analysis}.nf`, `nextflow.config`, `conf/params.yaml` | main.nf 188, modules 287, nextflow.config 133, params.yaml 67 lines; strict-syntax Nextflow >=25.10 |
| Stage scripts | `bin/`: ingest_plate, merge_ingest, validate_plate_maps, plate_qc, cross_reactivity, call_targets, replicate_concordance, randomisation_check, make_report, import_sample_sheet, randomise, well_roles | 2,376 lines; call_targets.py is the largest (489) |
| Docs | `README.md` (581), `docs/Workflow.md` (236), `docs/Assay_design.md` (416), `CHANGELOG.md`, `CITATION.cff` | Assay_design.md is the laboratory plate plan + MIQE table |
| Tests | `tests/test_{calls,plate_maps,qc,roles,sample_sheet}.py`, `tests/fixtures/make_{plates,sample_sheet}.py`, `tests/data/` (2 synthetic plates + sheet) | 48 functions -> 75 cases, all passing (X) |
| Environment | `environment.yml` (python 3.11, pandas 2.2, numpy 1.26, scipy 1.13, statsmodels 0.14, openpyxl, python-calamine, tabulate, pytest) | No pyproject, no lockfile, no Dockerfile |
| Data | `data/sample_sheet.xlsx` tracked (specimens + assignment tabs). `data/plates/*.xlsx` absent | Differs from the 12-21 record, which found the sheet deleted in that clone; present here (V) |

### What it does well (to preserve)

- **Gate by dataflow.** `VALIDATE_PLATE_MAPS` emits the only well table later stages read (`main.nf:126-134`, `modules/ingest.nf`), so a mis-set plate cannot be analysed by accident. Four mismatch classes with distinct exit codes (`validate_plate_maps.py:49-126`, `docs/Workflow.md:9-16`).
- **Roles from names, cross-checked against task.** `well_roles.py:55-70, 82-116` separates NTC from extraction blank, which the instrument's `Task` cannot.
- **Control classes gated separately with distinct failure meanings** (`well_roles.py:41-48`, `plate_qc.py:64-67`).
- **Trace is not positive; no silent absorption of marginal wells** (`call_targets.py:121-135`); guardband computed on pre-exclusion calls with a no-op guard (`:390-475`).
- **Honest uncertainty reporting**: reconciliation denominator chain (`import_sample_sheet.py:180-252`), IPC-absent undetermined count (`call_targets.py:371-376`), replicate-independence test reporting 'not estimable' rather than fabricated concordance (`replicate_concordance.py:95-108, 151-159`).
- **Regression-driven culture**: each guard cites the incident that motivated it (`ingest_plate.py:6-16`, README s.9) and the suite locks them (C: tests mapped in the 12-18 audit; V: counts re-verified).

### What it is not (current scope boundaries)

- A qPCR *detection and prevalence* pipeline. There is **no** relative or absolute quantification, **no** normalisation (reference gene, inter-run calibrator), **no** amplification-curve handling, **no** Cq re-estimation, **no** plotting (`grep` for matplotlib/seaborn/plotly/`plt.` across `bin/` and `environment.yml`: none) (V).
- Not instrument-agnostic: it consumes one vendor's Excel export dialect (`ingest_plate.py:44-51`).
- Not an installable library: logic lives in script bodies and cross-imports by sibling module name (`from well_roles import ...`).

## 3 Repository architecture and analytical workflow

### Stage trace (ingestion to reporting)

| Stage | Nextflow process | Script / functions | Reads -> writes | What happens | Notes |
|---|---|---|---|---|---|
| Design interpretation (design-time, optional) | `RANDOMISE` (`modules/design.nf`) | `bin/randomise.py`: `main`, `slot_wells` (78-84) | specimens CSV/xlsx -> `sample_assignment_new.csv`, `allocation_balance.csv` | Stratified systematic allocation over zone x site x year x method (`:128-135`), replicates fill spare slots (`:170-185`), seed required (`:101`); balance chi-square (`:221-222`). | Reached only with `--randomise` (`main.nf:97,171`). Imports scipy at module load (`:57`). |
| Design interpretation (analysis-time) | `IMPORT_SAMPLE_SHEET` | `bin/import_sample_sheet.py`: `read_tab`, `require`, `norm`, `main` | `sample_sheet.xlsx` (specimens + assignment tabs) -> `specimens.csv`, `sample_assignment.csv`, `plate_map_expected.csv`, `specimen_reconciliation.csv` | Header detection in first 4 rows (`:69-86`); required columns (`:59-63`); slot-vs-well check against Layout A (`:146-166`); one-specimen-per-well (`:168-178`); two-direction reconciliation (`:180-252`). | calamine-only reader (`:72,86`). Imports `slot_wells` from `randomise.py` (`:55`). |
| Ingestion | `INGEST_PLATE` (one per plate) | `bin/ingest_plate.py`: `read_sheet`, `find_header`, `plate_id_from_path`, `main` | QuantStudio `.xlsx` -> `wells_<id>.csv`, `audit_<id>.json` | Engine fallback calamine->openpyxl (`:73-82`); header row auto-detect (`:85-91`); column rename (`:44-51`); 'Undetermined'->NaN (`:123-127`); roles (`:134-139`); drift counts (`:160-163`). | Plate id from file name regex (`:57`). Channel tuple key in `main.nf:113` uses a different rule (`tokenize('_').last()`). |
| Validation | `MERGE_WELLS`, `VALIDATE_PLATE_MAPS` | `bin/merge_ingest.py` (module-level), `bin/validate_plate_maps.py` (module-level) | per-plate wells + audits -> `wells_merged.csv`, `ingest_audit.csv`; then `wells.csv`, `plate_map_validation.csv` | Duplicate plate ids abort exit 3 (`merge_ingest.py:37-42`); any drift aborts exit 2 (`:44-48`); plate-map gate on (plate,well,target) with misplaced/unexpected/absent/wrong_slot (`validate_plate_maps.py:49-126`, exit 6). | Validation plates are exempt from the gate (`:49`). |
| Preprocessing | (inside ingest/call) | `ingest_plate.py:121-158`, `call_targets.py:56-66` | - | Numeric coercion; string strip; join key = Sample Name minus `_`, upper-cased (`ingest_plate.py:156-157`). | Key normaliser exists in 5 places (see G-01). |
| QC | `PLATE_QC`, `CROSS_REACTIVITY` | `bin/plate_qc.py` (module-level), `bin/cross_reactivity.py` (module-level) | `wells.csv` -> `target_qc.csv`, `control_qc.csv`; `cross_reactivity.json/.csv` | Control verdicts per class (`plate_qc.py:58-67`); positive-control drift vs run median (`:69-77`); standard-curve acceptance on instrument-computed r2/slope/efficiency (`:90-131`); specificity verdict from validation plates (`cross_reactivity.py:46-117`). | **Outputs reach only `REPORT`** (`main.nf:130-131,149-152`): nothing downstream consumes `curve_ok` or control verdicts (S-01). |
| Cq processing | `CALL_TARGETS` | `bin/call_targets.py`: `base_call`, `apply_codetection_exclusion`, `apply_guardband`, `apply_ipc`, `main` | `wells.csv`, `specimens.csv`, `cross_reactivity.json` -> `target_calls.csv`, `mosquito_level.csv`, `crossamp_sensitivity.csv`, `ipc_summary.csv` | Well call from `Amp Status` + Cq + optional Cq-confidence (`:121-135`); wide per-specimen table (`:326-339`); IPC routing (`:346-376`); co-detection exclusion (`:396-398`); guardband arm (`:438-453`). | Cq is whatever the instrument exported; no baseline/threshold access. |
| Quantification | - | - | - | **Not implemented.** The `quantity` column is carried (`ingest_plate.py:47`) and only counted as `n_levels` (`plate_qc.py:94`); no copy-number estimate, no LOD/LOQ. | Detection-only by design (README s.10). |
| Normalisation | - | - | - | **Not implemented.** No reference gene, no inter-plate calibrator; plate effects are diagnosed only (`randomisation_check.py`). | Possibly out of scope for detection; needs a scope decision. |
| Statistics | `REPLICATE_CONCORDANCE`, `RANDOMISATION_CHECK` | `replicate_concordance.py` (module-level), `randomisation_check.py`: `icc_oneway` (67-88) | calls, assignment, wells -> `replicate_pairs/summary.csv`; `batch_diagnostic.csv`, `plate_positivity.csv`, `allocation_balance.csv` | Replicate pairs + independence test (`replicate_concordance.py:95-108`); plate x stratum chi-square (`randomisation_check.py:119-127`); permutation test and ICC (`:138-158`). | Wilson CIs in `make_report.py:46-49` ignore clustering (see T-04). |
| Visualisation | - | - | - | **None.** No figure is produced anywhere; the only visual artefacts are Nextflow's own `report/timeline/trace/dag` (`nextflow.config:130-133`). |  |
| Reporting | `REPORT` | `bin/make_report.py` (module-level) | 12 inputs -> `analysis_report.md`, `prevalence_by_zone.csv` | Wilson prevalence overall/by zone/by target (`:52-74`); Markdown report with integrity, controls, cross-reactivity, prevalence, sensitivity, balance, plate structure, replicates, IPC (`:93-176`). | Narrative text partly hardcoded (`:159-163`, `:172-176`). |

*(Figure: workflow with the QC dead-end highlighted - see report.html for the drawing.)*

### Observations from the trace

- The dataflow genuinely enforces *one* ordering constraint (nothing runs on un-validated wells) but not the QC constraint: `PLATE_QC` and `CROSS_REACTIVITY` run in parallel with, not ahead of, `CALL_TARGETS` (`main.nf:130-134`).
- `RANDOMISATION_CHECK` and `REPLICATE_CONCORDANCE` re-derive study-design facts (replicate role strings, plate ids) from text conventions rather than typed fields (S-10).
- The workflow is an *audit-grade analysis of one frozen study*, not a general run model: there is no run/experiment object, run-level metadata file, or per-run manifest. Provenance rests on Nextflow's trace/report/timeline/dag (`nextflow.config:130-133`) plus the report header version string (`modules/analysis.nf` `--version`).

### Runtime evidence

| Check | Command / method | Result | Tag |
|---|---|---|---|
| Test suite | `pytest -p no:cacheprovider tests -q` in a `git archive` copy under the scratchpad, using the pre-existing conda env from the 12-18 run (pandas 2.2.3) | 75 passed in 21.2 s (48 `def test_` across 5 files) | X |
| End-to-end fixture | `NXF_SYNTAX_PARSER=v2 nextflow run main.nf -profile test` in the scratch copy with that env's `bin/` on PATH (Nextflow 26.04.1 build 12112) | `[SUCCESS] completed=11 failed=0`; all stage outputs present | X |
| Param merging | `... -profile test --randomise --n_plates 3 --randomisation_seed 1` | Completed; output under the profile's `results_test/randomise`: CLI params merged with the profile per key. README:578-581 says the opposite (see D-04) | X |
| Seed / prose defects | Read fixture outputs | `batch_diagnostic.csv`: `randomisation_seed_recorded,20261001`; `analysis_report.md:126` 'Six specimens...' with `n_replicate_specimens,1` | X |
| `slot_wells` | Direct call | `slot_wells(12)` -> `('H4','H8','H12')`; `slot_wells(13)` -> `IndexError`; `slot_wells(0)` -> `('D3','D7','D11')` (silently wrong) | X |
| `cross_reactivity.py` | Synthetic validation plate with only sample + standard wells | Verdict `clean`, detail asserts host gDNA 'negative in all three channels' | X |
| `plate_qc.py` | Well table with `r2/slope/efficiency/y_intercept` dropped | `KeyError: Column(s) ['efficiency','r2','slope','y_intercept'] do not exist` | X |
| Bare-host `-profile test` failure, reportable-run failure, GHCR denial, 404 on the old repo URL | Not re-run | Cited from the 2026-12-18 audit (experiments 3, 5, 10) | C |

> **Method note.** Execution happened only in a `git archive HEAD` copy under the session scratchpad. No tracked or visible file in the audited worktree was written by this task; the only writes were two ignored bytecode files inside a leftover conda env directory, disclosed with the `git status` evidence in Section 9. An earlier `python -I` attempt failed with `ModuleNotFoundError: well_roles` because isolated mode drops the script directory from `sys.path`; that traceback is a harness artefact, not evidence of a defect, and is not counted as a finding.

## 4 Codebase audit: research-specific assumptions

Each finding lists component, current implementation, limitation, scientific implications, recommendation, proposed solution (a design sketch, not code) and priority. Findings are grouped by theme; IDs are stable for the roadmap.

### S - Scientific validity and false assurance

#### S-01 - QC gating (`PLATE_QC` -> `CALL_TARGETS`)  `P0 Critical` `evidence V`

- **Component:** QC gating (`PLATE_QC` -> `CALL_TARGETS`)
- **Current implementation:** `PLATE_QC` outputs feed only `REPORT` (`main.nf:130,149-152`). `CALL_TARGETS` takes wells, specimens and the cross-reactivity verdict only (`modules/analysis.nf:5-8`). `plate_qc.py` prints counts and ends (`:133-140`) with no failing exit.
- **Limitation:** A plate whose standard curve fails, or whose NTC/extraction blank/positive control fails, still contributes calls to prevalence. README:206-215 and the `plate_qc.py` docstring speak of controls being 'gated'.
- **Scientific implications:** Prevalence can silently include contaminated or failed plates; the report prints pass counts beside estimates that did not depend on them. For a MIQE-informed tool this inverts the purpose of QC. Scope of the risk: `CHANGELOG.md:42-47` reports all 180 plate x target curves passing and no control failure in the study (C, data absent), so this gap did not change the study's published numbers as far as can be told from the repository; the exposure is to every other dataset.
- **Recommendation:** Make QC verdicts a typed input to calling and reporting with a configurable policy: `fail_run`, `exclude_documented`, or `flag_only`. Package default: `exclude_documented` (failing plate-targets are excluded from estimates and listed in the report with the failed check), which is consistent with the laboratory policy in `docs/Assay_design.md` s.9 (flag, re-run where possible, document; never drop wells undocumented). `flag_only` stays available, and the Plasmodium example config would set it to reproduce legacy numbers.
- **Proposed solution (not implemented):** A `QCVerdict` table (plate, target, check, status, reason) produced by the QC layer and joined into the calling stage; excluded plate-targets are listed in the report with the rule that excluded them. In the existing repository (Phase 0) the default stays `flag_only` for backward compatibility, but the report must print a prominent warning whenever any check failed and results were not adjusted.
- **Priority:** P0 (Critical)

#### S-02 - Specificity verdict (`cross_reactivity.py`)  `P0 Critical` `evidence X`

- **Component:** Specificity verdict (`cross_reactivity.py`)
- **Current implementation:** Verdict `clean` whenever any validation plate exists and no host/off-target well amplified (`:87-110`); the `clean` text asserts host gDNA was 'negative in all three channels' and every positive control amplified only in its channel.
- **Limitation:** No check that the plate contains any `negative_host` or positive-control wells, nor that each target channel was actually tested. Executed: a validation plate with zero such wells returned `clean` (X). 'three channels' is hardcoded. The docstring defines `clean` as every assay negative on material lacking that species, but no known-composition metadata exists, so the code never compares validation specimens with their expected content; it looks only at host and positive-control wells.
- **Scientific implications:** Absence of evidence is reported as evidence of absence, and that verdict is carried into every output row (`call_targets.py:378-388`) and the report. It supports the co-detection exclusion rule's scientific premise.
- **Recommendation:** Return `not_assessed` (with the missing evidence named) unless every configured target has >=N interpretable host-negative and own-target positive-control wells on the validation plates; generate the channel list from configuration.
- **Proposed solution (not implemented):** Add `required_evidence` counts to the verdict JSON; verdict states `clean | cross_reactive | not_assessed | insufficient_evidence`; add a regression test reproducing the executed case.
- **Priority:** P0 (Critical)

#### S-03 - Standard-curve QC (`plate_qc.py:90-131`)  `P1 High` `evidence X`

- **Component:** Standard-curve QC (`plate_qc.py:90-131`)
- **Current implementation:** Per plate x target, takes the *median of instrument-exported* `r2`, `slope`, `efficiency`, `y_intercept` across standard wells and applies thresholds. Never regresses Cq on log10 quantity. `n_levels` is computed (`:94`) but not gated.
- **Limitation:** Needs the vendor columns to exist: removing them raises `KeyError` (X). Cannot audit, reproduce or report confidence intervals for the fit; cannot be used on instruments/exports that do not compute these.
- **Scientific implications:** MIQE asks for efficiency, linearity and dynamic range to be *reported with how they were obtained*. A median of vendor numbers is not reproducible from the data in the repository and fails entirely on other platforms.
- **Recommendation:** Fit the standard curve in the package from `quantity` and `cq`; keep vendor values as a cross-check column; gate on replicate count and number of levels.
- **Proposed solution (not implemented):** `qc.standard_curve.fit(cq, log10_q)` -> slope, intercept, R2, efficiency with CI, residuals, points used; `required_levels`/`min_replicates` in config; outliers flagged not dropped.
- **Priority:** P1 (High)

#### S-04 - Definition of 'amplified' / 'positive'  `P1 High` `evidence V`

- **Component:** Definition of 'amplified' / 'positive'
- **Current implementation:** Calling: `Amp Status` is authoritative, `No Amp` -> negative even with a Cq (`call_targets.py:121-135`; test cited by README:247-250). Control QC: `amplified = cq.notna() & cq <= ctl_amplification_max` (`plate_qc.py:60`). Cross-reactivity: `cq <= cq_positive_max` (`cross_reactivity.py:64`).
- **Limitation:** Three rules, three vocabularies, none shared. The documented R39 A4 case (Cq 22.71 with `No Amp`) would be a negative call for a specimen but an *amplified* NTC or host control.
- **Scientific implications:** A contaminated control could be reported as failing (or a failing one as passing) depending on which stage you ask; verdicts are not mutually consistent.
- **Recommendation:** One well-state model computed once (`amplified`, `no_signal`, `trace`, `invalid`) and consumed by calling, QC and cross-reactivity.
- **Proposed solution (not implemented):** `calling.well_state(row, rule)` returning an enum; QC and specificity read the state column rather than re-testing Cq.
- **Priority:** P1 (High)

#### S-05 - Hardcoded provenance and narrative  `P0 Critical` `evidence X`

- **Component:** Hardcoded provenance and narrative
- **Current implementation:** `randomisation_check.py:177` emits `randomisation_seed_recorded = 20261001` unconditionally; `make_report.py:159-163` writes 'Six specimens were aliquoted onto a second plate'; `make_report.py:172-176` states a whole-mosquito disclaimer for every dataset.
- **Limitation:** Values belong to the frozen study, not to the run being reported. Executed on the fixture: seed `20261001` and 'Six specimens' printed with `n_replicate_specimens = 1` (X).
- **Scientific implications:** The report asserts facts about the allocation and replicate design that the data contradict. In a package this would make a clean-looking report wrong for every other user.
- **Recommendation:** Provenance values must come from run inputs or be recorded as `not recorded`; narrative must come from a template fed by run metadata and computed counts.
- **Proposed solution (not implemented):** Add `allocation.seed` to the sample-sheet/run metadata schema; report templates with computed fields; golden test asserting no literal study constants in generic output.
- **Priority:** P0 (Critical)

#### S-06 - Co-detection exclusion as the *primary* rule (`apply_codetection_exclusion`)  `P1 High` `evidence V`

- **Component:** Co-detection exclusion as the *primary* rule (`apply_codetection_exclusion`)
- **Current implementation:** Targets in `codetection_exclude` (default `Po`) cannot be positive when the dominant target (`Pf`) is positive (`call_targets.py:138-160`, `:396-398`). Rationale in the docstring and `conf/params.yaml:6-13` cites a shared reverse primer and '92.6% co-occur at +3.1 cycles'.
- **Limitation:** The rationale is a dataset-derived empirical claim plus an oligo orientation the repo itself marks unverified (`docs/Assay_design.md` provenance note; `CHANGELOG.md:56-60`; README:521-523). Baked into the default calling path, not an optional rule.
- **Scientific implications:** Excluding a real co-infection and excluding cross-amplification are indistinguishable once applied; prevalence of the excluded target is conditional on the rule being correct. A general package must not ship an unverified assay-specific suppression as a default.
- **Recommendation:** Make cross-target rules declarative, optional, off by default, and gated on evidence (specificity verdict), with the unrestricted result always reported alongside.
- **Proposed solution (not implemented):** `calling.rules` plugin: `codetection_exclusion(dominant, exclude, evidence_required=...)`; example config for the Plasmodium assay documents the premise and its verification status. (Scientific verification of the oligo orientation is a lab/author task, not resolved here.)
- **Priority:** P1 (High)

### A - Plasmodium / mosquito-specific logic

#### A-01 - Target vocabulary `Pf/Pm/Po`  `P1 High` `evidence V`

- **Component:** Target vocabulary `Pf/Pm/Po`
- **Current implementation:** Literal in `import_sample_sheet.py:57`, `randomise.py:59`, `well_roles.py:60,129`, `call_targets.py:205-206,209,214`, `cross_reactivity.py:40`, `replicate_concordance.py:48`, `nextflow.config:36-37`; plus fixed columns `well_Pf/well_Pm/well_Po` (`import_sample_sheet.py:62-63`, `randomise.py:193,199`).
- **Limitation:** Number and names of targets, and the 'three wells per specimen' structure, are code. Adding a fourth target or a single-target study requires editing six scripts.
- **Scientific implications:** Prevents any other pathogen, host gene, reference gene or multiplex-of-N study from being analysed.
- **Recommendation:** Targets become first-class configuration objects; wells per specimen derived from the layout, not a column pattern.
- **Proposed solution (not implemented):** `assay.targets: [{name, channel, role: detection|reference|ipc, ...}]`; long-format assignment table (plate, well, target, specimen).
- **Priority:** P1 (High)

#### A-02 - Species names in the data schema  `P1 High` `evidence V`

- **Component:** Species names in the data schema
- **Current implementation:** Output column `any_plasmodium_detected` (`call_targets.py:410,412,481`; `randomisation_check.py:134,140`; `make_report.py:69`); file `mosquito_level.csv` and `--out-mosquito/--mosquito` (`modules/analysis.nf:13`).
- **Limitation:** Entity ('mosquito') and organism ('plasmodium') are part of the public output contract.
- **Scientific implications:** Downstream users in other domains get misleading column names; renaming later is a breaking schema change.
- **Recommendation:** Neutral names: `any_target_detected`, `specimen_level.csv`; entity noun configurable for display only.
- **Proposed solution (not implemented):** Ship a versioned output schema; provide `--output-schema v1` alias for the study names during one deprecation cycle.
- **Priority:** P1 (High)

#### A-03 - Domain prose in generated outputs  `P2 Medium` `evidence V`

- **Component:** Domain prose in generated outputs
- **Current implementation:** 'uninfected Anopheles genome' (`call_targets.py:379-382`, `cross_reactivity.py:56-59,80`), 'Plasmodium DNA' disclaimer (`make_report.py:172-176`), 'blood meal' text, title `xeno-qpcr run report` (`:93`).
- **Limitation:** Biology is asserted in code paths that run on any data.
- **Scientific implications:** False scientific statements in other studies' reports.
- **Recommendation:** Narrative lives in report templates keyed to the assay configuration.
- **Proposed solution (not implemented):** `report/templates/*.md.j2` (or equivalent) with assay-supplied interpretation blocks; default template contains no organism terms.
- **Priority:** P2 (Medium)

#### A-04 - Calling-rule defaults encode the study  `P1 High` `evidence V`

- **Component:** Calling-rule defaults encode the study
- **Current implementation:** `--dominant Pf`, `--cqconf-targets Pm`, `--codetection-exclude Po` default in `call_targets.py:205-216` and in `nextflow.config:36-37,48,52`; Cq-confidence floor applied only to `Pm`.
- **Limitation:** Default behaviour on a new assay silently applies Pf-dominance and Pm confidence rules or errors out because those targets are absent.
- **Scientific implications:** Wrong calls (or hard failure) for any other target set; no neutral baseline.
- **Recommendation:** Package defaults neutral/empty; study rules only in an example config.
- **Proposed solution (not implemented):** `conf/examples/plasmodium-18s.yaml`; core defaults: no dominant target, no confidence-floor targets, no exclusions.
- **Priority:** P1 (High)

#### A-05 - Field-survey specimen schema  `P1 High` `evidence V`

- **Component:** Field-survey specimen schema
- **Current implementation:** Required specimen columns `sample_code, specimen_id, bioclimatic_zone, collection_location, collection_method, collection_date` (`import_sample_sheet.py:59-61`); stratum string built from four named fields and `year = collection_date.str[-4:]` (`randomise.py:131-135`, `randomisation_check.py:109-110`); report grouped by `bioclimatic_zone` (`make_report.py:26`); `balance_strata`/`icc_groups` defaults (`nextflow.config:84-85`).
- **Limitation:** A specific ecological sampling design is the only supported experiment shape; the year parser assumes a trailing four-digit year in a string.
- **Scientific implications:** Clinical, environmental or lab-validation datasets cannot be loaded; date formats other than `...YYYY` silently yield wrong strata.
- **Recommendation:** Required columns declared per study; grouping variables are configuration; dates parsed with an explicit format.
- **Proposed solution (not implemented):** Sample-sheet schema (JSON Schema/pydantic) with `required`, `types`, `group_by`, `date_format` fields.
- **Priority:** P1 (High)

#### A-06 - Host-negative control semantics  `P2 Medium` `evidence V`

- **Component:** Host-negative control semantics
- **Current implementation:** Role `negative_host` and `Neg_Ctl` pattern (`well_roles.py:37,59,119-126`); verdict `FAIL_host_cross_reactivity`; docstring 'uninfected Anopheles'.
- **Limitation:** Control classes are ontology-specific; a general tool needs a generic 'matrix/host negative' class and user-defined classes.
- **Scientific implications:** Other assays cannot name their controls without editing source.
- **Recommendation:** Declarative control classes: name, regex, expectation (amplify / not), verdict label, corrective-action text.
- **Proposed solution (not implemented):** `controls: [{role, pattern, expect, verdict, applies_to: per_target|shared}]`.
- **Priority:** P2 (Medium)

#### A-07 - Study constants in docstrings and docs  `P2 Medium` `evidence V`

- **Component:** Study constants in docstrings and docs
- **Current implementation:** `import_sample_sheet.py:14-15` ('720 slots ... 701 specimens'), `randomise.py:40`, `conf/params.yaml:11-13,36-39`, README numbers (2160, 165 of 701, 29 vs 69).
- **Limitation:** Study-specific numbers sit beside generic code and can be mistaken for behaviour.
- **Scientific implications:** Readers cannot tell what the software guarantees from what one dataset showed; numbers are unverifiable here because plates are absent (F1).
- **Recommendation:** Separate 'method' docs from 'case study' docs; move numbers to a case-study page that cites the archive.
- **Proposed solution (not implemented):** `docs/case-study-plasmodium.md` with provenance of each figure once data policy (F1) is decided.
- **Priority:** P2 (Medium)

### B - Hardcoded assay and instrument assumptions

#### B-01 - QuantStudio export dialect  `P1 High` `evidence V`

- **Component:** QuantStudio export dialect
- **Current implementation:** Column renames `RENAME` (`ingest_plate.py:44-51`: `Well Position`, `Sample Name`, `Target Name`, `CT`, `Cq Conf`, `Amp Status`, `R(superscript 2)`...); sheet `Results`, header marker `Well` + `Target Name` within 150 rows else row 46 (`:85-91`, `nextflow.config:34-35`).
- **Limitation:** One vendor/software version's headers are code. Missing columns surface as raw `KeyError` (e.g. `raw["Well"]` at `:114`, `Amp Status` at `:118`).
- **Scientific implications:** No other instrument, software version, or RDML export can be ingested; failures are not actionable.
- **Recommendation:** Instrument adapters with a declared column map and a capability declaration (which fields are available).
- **Proposed solution (not implemented):** `io.adapters.quantstudio_xlsx` (map as data), `io.adapters.rdml`, `io.adapters.generic_csv`; adapter output validated against the internal well schema.
- **Priority:** P1 (High)

#### B-02 - Amplification-status and task vocabularies  `P1 High` `evidence V`

- **Component:** Amplification-status and task vocabularies
- **Current implementation:** `'Amp'`, `'No Amp'`, `'Inconclusive'` (`call_targets.py:53,122-127`); `'Undetermined'` (`ingest_plate.py:126`); Task values `unknown/standard/ntc/positive control/negative` (`well_roles.py:64-70`).
- **Limitation:** Instrument semantics are used directly as internal states.
- **Scientific implications:** Every adapter would have to impersonate QuantStudio strings.
- **Recommendation:** Neutral internal vocabulary; adapters translate.
- **Proposed solution (not implemented):** `WellFlag` enum: `amplified | no_signal | inconclusive | undetermined`, with adapter-supplied mapping.
- **Priority:** P1 (High)

#### B-03 - Cq determination is delegated to the instrument  `P2 Medium` `evidence V`

- **Component:** Cq determination is delegated to the instrument
- **Current implementation:** `cq` and `amp_status` are exported values; the package never sees fluorescence, baseline or threshold. Positive-call authority rests on vendor `Amp Status` (README:247-250).
- **Limitation:** Cq can be neither re-derived nor audited; vendor auto-threshold behaviour is invisible; cross-instrument comparability is unknowable.
- **Scientific implications:** MIQE asks to report how Cq was determined (threshold, baseline, algorithm). The package can currently report nothing about it.
- **Recommendation:** Import amplification curves (RDML or raw export) and offer optional re-calling with recorded settings, retaining vendor Cq as a column.
- **Proposed solution (not implemented):** `cq.estimate(curve, method, baseline, threshold)` recording parameters in the manifest; start with threshold-based, add second-derivative-maximum later.
- **Priority:** P2 (Medium)

#### B-04 - Excel reading inconsistency  `P3 Low` `evidence V`

- **Component:** Excel reading inconsistency
- **Current implementation:** `ingest_plate.py:73-82` tries calamine then openpyxl; `import_sample_sheet.py:72,86` and `randomise.py:67,74` use calamine only. `environment.yml` comment justifies calamine by malformed `workbookView` on 57/60 plates (C).
- **Limitation:** One reader helper is implemented once (in ingest) and bypassed elsewhere; engines differ in dtype behaviour.
- **Scientific implications:** Fragile hard dependency; inconsistent dtype/NaN semantics between plate and sheet readers.
- **Recommendation:** Single `read_excel` utility with documented fallback order.
- **Proposed solution (not implemented):** `io.excel.read_sheet(path, sheet, header, engines=(...))` used by every reader.
- **Priority:** P3 (Low)

### L - Plate layouts and design stage

#### L-01 - Layout A hardcoded and unbounded  `P1 High` `evidence X`

- **Component:** Layout A hardcoded and unbounded
- **Current implementation:** `slot_wells` (`randomise.py:78-84`) maps slots 1-4 to rows E-H col 3 and 5-12 to rows A-H col 4; offsets +4 and +8 give the other blocks. `--slots-per-plate` is exposed (`nextflow.config:30`, `main.nf` help). No bounds check.
- **Limitation:** Executed: slot 13 -> `IndexError`; slot 0 -> `('D3','D7','D11')`, which are the extraction-blank wells in Layout A (`docs/Assay_design.md` s.6). The exposed `slots_per_plate` parameter cannot be honoured above 12.
- **Scientific implications:** A mistyped `slot_id=0` row passes the slot-vs-wells check (`import_sample_sheet.py:146-166`) and is only caught later by the plate-map gate. The parameter misleads users into expecting configurable capacity.
- **Recommendation:** Declarative layout registry; validate slot range; remove or enforce `slots_per_plate`.
- **Proposed solution (not implemented):** `layouts/<name>.yaml` (grid size, block definitions, slot->well map, control wells); `layout.validate(slot)`; ship Layout A and B as examples.
- **Priority:** P1 (High)

#### L-02 - 96-well, 3-block assumption; no Layout B support  `P2 Medium` `evidence V`

- **Component:** 96-well, 3-block assumption; no Layout B support
- **Current implementation:** Assay_design.md s.6 defines Layout A (routine) and Layout B (validation, triplicate standards, 5 samples). Code supports only Layout A positions; validation plates are merely exempted from the gate (`validate_plate_maps.py:49`) and identified by file-name regex (`nextflow.config:40`).
- **Limitation:** No 384-well, no arbitrary blocks, no positional QC (edge effects) possible; validation plate wells are 'carried through unchecked' (`validate_plate_maps.py:127-130`).
- **Scientific implications:** The very plates that establish specificity are the least validated.
- **Recommendation:** Layout registry covers both layouts; validation-plate content checked against a declared layout.
- **Proposed solution (not implemented):** Layout schema includes expected roles per well; gate applies to any plate with a declared layout.
- **Priority:** P2 (Medium)

#### L-03 - Plate identity from file names  `P2 Medium` `evidence V`

- **Component:** Plate identity from file names
- **Current implementation:** Python regex `([A-Za-z]+\d+(?:-\d+)?)$` (`ingest_plate.py:57`) vs Nextflow `f.baseName.tokenize('_').last()` (`main.nf:113`); plate class from `^V` regex (`nextflow.config:40`).
- **Limitation:** Two independent id derivations; plate class and identity are encoded in file names rather than metadata.
- **Scientific implications:** File renaming changes scientific class; FAIR metadata cannot attach to the plate.
- **Recommendation:** Plate manifest (id, class, run date, instrument, operator, lots) supplied or generated once and carried as data.
- **Proposed solution (not implemented):** `plates.csv`/`run.yaml` plate table validated against files; file name used only as a hint.
- **Priority:** P2 (Medium)

#### L-04 - Design-time stage coupled to analysis; stringly-typed replicate role  `P2 Medium` `evidence V`

- **Component:** Design-time stage coupled to analysis; stringly-typed replicate role
- **Current implementation:** `RANDOMISE` ships in the same workflow (`main.nf:97,171`) and `slot_wells` is imported by the importer. Replicate relation is a regex over a free-text role `INTER-PLATE REPLICATE (of plate R01)` written at `randomise.py:182` and parsed at `import_sample_sheet.py:65`, `randomise.py:196`.
- **Limitation:** Design generation and analysis share code and a text protocol.
- **Scientific implications:** A change to a phrase breaks replicate detection silently; design tooling bloats the analysis package.
- **Recommendation:** Separate `design` extra; typed `role` and `replicate_of` columns.
- **Proposed solution (not implemented):** `xxx.design` optional subpackage; assignment schema fields `role in {primary, replicate}`, `replicate_of_plate`.
- **Priority:** P2 (Medium)

### T - Thresholds and statistics

#### T-01 - Single global thresholds, not per assay  `P1 High` `evidence V`

- **Component:** Single global thresholds, not per assay
- **Current implementation:** `cq_positive_max=38`, `cq_trace_max=40`, `ctl_amplification_max=40`, `ipc_cq_max=32`, `miqe_*` one set for all targets (`nextflow.config:43-47,70,73-80`). No derivation of 38/40 appears in `docs/Assay_design.md` (grep for `38`: no hit) (V, absence-of-evidence).
- **Limitation:** Three assays with different amplicons (95/166/130 bp) and efficiencies share the same cutoffs; 40 doubles as 'cycle count' and 'trace bound'.
- **Scientific implications:** Cutoffs that are not derived from LOD/NTC data are not defensible for another assay; trace upper bound silently assumes a 40-cycle programme.
- **Recommendation:** Per-target thresholds with provenance (`derived_from`, date), a helper that proposes candidate cutoffs from NTC/low-standard data, and the cycle count recorded as run metadata.
- **Proposed solution (not implemented):** `assay.targets[].thresholds`; `qc.cutoff_advisor` reporting the evidence next to the chosen value.
- **Priority:** P1 (High)

#### T-02 - `miqe_*` parameter names imply compliance  `P2 Medium` `evidence V`

- **Component:** `miqe_*` parameter names imply compliance
- **Current implementation:** `miqe_r2_min`, `miqe_eff_min/max`, `miqe_slope_min/max` (`nextflow.config:73-77`); `plate_qc.py` header 'MIQE standard-curve and control QC'; Assay_design.md 'MIQE-Compliant Design'.
- **Limitation:** MIQE specifies information to report, not numeric acceptance values; the numbers are assay-design choices.
- **Scientific implications:** Naming implies a standard the thresholds do not come from.
- **Recommendation:** Rename to `qc.std_curve.*`; label thresholds as laboratory acceptance criteria.
- **Proposed solution (not implemented):** Config keys without `miqe_` prefix; docs distinguish 'reported per MIQE' from 'accepted per lab SOP'.
- **Priority:** P2 (Medium)

#### T-03 - Positive-control reference and slope handling  `P2 Medium` `evidence V`

- **Component:** Positive-control reference and slope handling
- **Current implementation:** Positive-control drift compares to the *run-wide median* (`plate_qc.py:69-77`, flag docstring `:46-51`), while Assay_design.md s.9 specifies a historical mean. Slope is checked only when non-null (`:122`) while efficiency/R2 NaN fail (`:118,120`); with E = 10^(-1/slope)-1 the 90-110% and -3.58..-3.10 limits are nearly the same constraint (slope -3.58 gives 90.2% efficiency, -3.10 gives 110.1%).
- **Limitation:** The documented deviation weakens drift detection on a single plate; slope/efficiency redundancy hides inconsistent NaN handling.
- **Scientific implications:** A uniformly drifted run cannot be detected by its own median; NaN slopes pass.
- **Recommendation:** Support a historical reference series; consistent missing-data rule; derive efficiency from slope once.
- **Proposed solution (not implemented):** `qc.reference_series` (Cq history per target/lot) and a single curve-acceptance function.
- **Priority:** P2 (Medium)

#### T-04 - Prevalence CIs ignore clustering  `P1 High` `evidence V`

- **Component:** Prevalence CIs ignore clustering
- **Current implementation:** `make_report.py:46-49` Wilson intervals on specimen counts; README reports plate ICC 0.000 but site ICC 0.755 and zone 0.538 (C: data absent).
- **Limitation:** Intervals treat specimens as independent although the report's own diagnostics show strong site clustering; the stated remedy ('carry plate as a random effect') is not implemented.
- **Scientific implications:** Anti-conservative uncertainty for site-clustered sampling.
- **Recommendation:** Provide cluster-robust or mixed-model intervals as an option and report design effect.
- **Proposed solution (not implemented):** `stats.prevalence(method='wilson'|'cluster_bootstrap'|'glmm', cluster=...)`.
- **Priority:** P1 (High)

#### T-05 - Randomisation diagnostics: sparse chi-square, ad-hoc flag rule  `P3 Low` `evidence V`

- **Component:** Randomisation diagnostics: sparse chi-square, ad-hoc flag rule
- **Current implementation:** Plate x stratum chi-square (`randomisation_check.py:119-120`, `randomise.py:221-222`) with 60 plates and many levels; 'balanced' if `p>=0.05 and share<=0.75` (`:126-127`); plate clustering if `p_perm<0.001 and obs>2*max(median,1)` (`:153`).
- **Limitation:** Expected cell counts are small in sparse tables; non-significance is read as balance; the 0.001 / x2 rule is unexplained.
- **Scientific implications:** Diagnostics can over- or under-report imbalance without saying so.
- **Recommendation:** Use exact/Monte-Carlo tests or standardized imbalance metrics; document and parametrise decision rules.
- **Proposed solution (not implemented):** `stats.balance` with `method`, effect-size output and documented thresholds.
- **Priority:** P3 (Low)

### P - Paths, packaging and environment

#### P-01 - Plate data absent (open decision F1)  `P1 High` `evidence V`

- **Component:** Plate data absent (open decision F1)
- **Current implementation:** `conf/params.yaml:3` points to `data/plates/*.xlsx`; `git ls-files data` -> only `data/sample_sheet.xlsx`; `.gitignore:2` ignores `data/plates`; `tests/fixtures/make_plates.py:4` says the repository carries no real specimen data. `data/sample_sheet.xlsx` (real specimen metadata incl. sites/dates) *is* tracked and asserted by `tests/test_sample_sheet.py` (C: from 12-18 audit).
- **Limitation:** Headline analysis cannot be reproduced from the repository; one test depends on a tracked data file whose privacy status is undecided.
- **Scientific implications:** FAIR data track and golden-output design cannot be finalised.
- **Recommendation:** **Open captain decision (F1)** - not resolved here. Whatever is chosen, make `.gitignore`, README and `params.yaml` agree.
- **Proposed solution (not implemented):** Pending decision; see Section 12 for the downstream tasks each option unlocks.
- **Priority:** P1 (High)

#### P-02 - Ownership and identity metadata (open decision F9)  `P1 High` `evidence V`

- **Component:** Ownership and identity metadata (open decision F9)
- **Current implementation:** `nextflow.config:3,8,110` and `CITATION.cff:8,12` -> `stephenatetteh`; `LICENSE:3` -> 'Cyril Kuma'; `git log` author Cyril Kuma. Old URL recorded as 404 and new as 200 on 2026-12-18 (C).
- **Limitation:** Citation, manifest and container metadata point at a location the previous audit found non-resolving.
- **Scientific implications:** Citations cannot resolve; package identity unclear.
- **Recommendation:** **Open captain decision (F9)** - not resolved here.
- **Proposed solution (not implemented):** Pending decision; then update manifest, CFF, container ref and LICENSE consistently.
- **Priority:** P1 (High)

#### P-03 - No packaging, no CI, no container recipe  `P1 High` `evidence V`

- **Component:** No packaging, no CI, no container recipe
- **Current implementation:** No `pyproject.toml`/`setup.*`; no `.github/` (README:514 lists `.github/workflows/ci.yml`); no Dockerfile while `docker` profile names `ghcr.io/stephenatetteh/xeno-qpcr:1.1.0` (`nextflow.config:109-110`); GHCR image not pullable (C).
- **Limitation:** Not pip-installable; regression suite has no runner; container cannot be rebuilt from source.
- **Scientific implications:** No reproducible deployment; contributors have no safety net.
- **Recommendation:** pyproject + console scripts; GitHub Actions; Dockerfile built in CI.
- **Proposed solution (not implemented):** See Section 9 and Phase 0/1.
- **Priority:** P1 (High)

#### P-04 - Environment and profile gaps  `P2 Medium` `evidence V`

- **Component:** Environment and profile gaps
- **Current implementation:** `test` profile sets params only (`nextflow.config:119-130`) so a bare host fails unless `-profile test,conda` (C: 12-18 exp. 3); `slurm` profile hardcodes queue `normal` (`:111`); fixed 1 CPU / 2 GB (`:96-97`); no lockfile; no declared minimum Python.
- **Limitation:** Quick-start commands fail on a clean host; HPC defaults are site-specific.
- **Scientific implications:** First-run failure; unreproducible dependency resolution.
- **Recommendation:** Profiles that bring their environment; resource labels; lockfile.
- **Proposed solution (not implemented):** `-profile test` implies conda/container; queue from site config; `uv`/`conda-lock` lockfile in CI.
- **Priority:** P2 (Medium)

#### P-05 - No run manifest or provenance record  `P1 High` `evidence V`

- **Component:** No run manifest or provenance record
- **Current implementation:** Version string reaches the report only through `--version` (`modules/analysis.nf`); no input hashes, config snapshot, package versions or seeds are written to a run record.
- **Limitation:** A result cannot be tied to exact inputs/software without Nextflow's work directory.
- **Scientific implications:** Weakens reproducibility and FAIR provenance.
- **Recommendation:** Write `run_manifest.json` into every results directory.
- **Proposed solution (not implemented):** Manifest: input checksums, config hash, package + dependency versions, seeds, git commit/tag, timestamps, host.
- **Priority:** P1 (High)

### C - Coupling

#### C-01 - Scripts are not importable modules  `P1 High` `evidence V`

- **Component:** Scripts are not importable modules
- **Current implementation:** 7 of 12 `bin/` scripts (`merge_ingest`, `validate_plate_maps`, `plate_qc`, `cross_reactivity`, `replicate_concordance`, `randomisation_check`, `make_report`) execute argparse and analysis at module import; `well_roles.py` has none (library). `grep -c 'def main'`: 0 for those 7 (V).
- **Limitation:** Functions such as `icc_oneway` (`randomisation_check.py:67`) cannot be unit-tested or reused without subprocess; tests insert `bin/` into `sys.path` (`tests/test_calls.py:12`).
- **Scientific implications:** Logic is untestable except end-to-end; libraries cannot embed the stages.
- **Recommendation:** Library-first layout: pure functions in modules, thin CLIs.
- **Proposed solution (not implemented):** See Section 5 layout; keep each CLI contract (flags, exit codes) stable.
- **Priority:** P1 (High)

#### C-02 - scipy pulled into pure arithmetic  `P2 Medium` `evidence V`

- **Component:** scipy pulled into pure arithmetic
- **Current implementation:** `randomise.py:57` imports `scipy.stats` at import time; `import_sample_sheet.py:55` and both fixture generators import `slot_wells` from it (C: 12-18 F4; V: import statements).
- **Limitation:** A layout helper needs scipy.
- **Scientific implications:** Misleading dependency errors (observed in 12-18 audit).
- **Recommendation:** Dependency-free layout module.
- **Proposed solution (not implemented):** `layout.py` with `slot_wells`; scipy only in stats.
- **Priority:** P2 (Medium)

#### C-03 - Implicit CSV contracts between stages  `P1 High` `evidence V`

- **Component:** Implicit CSV contracts between stages
- **Current implementation:** Stages exchange untyped CSVs; `make_report.py` expects columns such as `{t}_eligible`, `eligible_any`, `curve_ok`, `batch_effect_flag` produced elsewhere; `REPORT` takes 12 input files (`modules/analysis.nf`).
- **Limitation:** No schema validation at stage boundaries.
- **Scientific implications:** A renamed column fails late or silently produces empty sections.
- **Recommendation:** Typed tables with validated schemas at every boundary.
- **Proposed solution (not implemented):** `schema/*.json` per artefact; `validate` CLI; enforced in tests and optionally at runtime.
- **Priority:** P1 (High)

#### C-04 - Monolithic call script  `P2 Medium` `evidence V`

- **Component:** Monolithic call script
- **Current implementation:** `call_targets.py` (489 lines) mixes input validation, join logic, rule application, sensitivity analysis, IPC and summary printing (`:201-485`).
- **Limitation:** No seams for alternative rules or unit tests of sub-steps.
- **Scientific implications:** Extending the calling rule means editing a long procedure.
- **Recommendation:** Split into `calling.rules`, `calling.collapse`, `calling.sensitivity`.
- **Proposed solution (not implemented):** Rule objects with `apply(wide, config)`; sensitivity separate module.
- **Priority:** P2 (Medium)

### G - Duplication

#### G-01 - Specimen-key normalisation implemented five times  `P2 Medium` `evidence V`

- **Component:** Specimen-key normalisation implemented five times
- **Current implementation:** Strip underscores + upper-case at `ingest_plate.py:156-157`, `import_sample_sheet.py:96-97`, `call_targets.py:56-66`, `replicate_concordance.py:72,192`, `randomise.py:124`.
- **Limitation:** Lossy (`NS_003` and `NS003` collide) and duplicated; a change must be made in five places.
- **Scientific implications:** Cross-study key collisions; silent mismatches if one copy diverges.
- **Recommendation:** One configurable normaliser with collision detection.
- **Proposed solution (not implemented):** `ids.normalise(series, rule)` that fails on post-normalisation collisions.
- **Priority:** P2 (Medium)

#### G-02 - Repeated small parsers and role strings  `P3 Low` `evidence V`

- **Component:** Repeated small parsers and role strings
- **Current implementation:** Comma-list parsing (`[t.strip() for t in ...split(',')]`) in six scripts; replicate regex at `import_sample_sheet.py:65` and `randomise.py:196`; target list parsed separately per stage.
- **Limitation:** Copy-paste utilities drift.
- **Scientific implications:** Subtle inconsistencies as features are added.
- **Recommendation:** Shared utility module and config-derived objects.
- **Proposed solution (not implemented):** `config.targets` consumed everywhere.
- **Priority:** P3 (Low)

### V - Missing validation

#### V-01 - Drift guard compares one read to itself  `P1 High` `evidence V`

- **Component:** Drift guard compares one read to itself
- **Current implementation:** `ingest_plate.py:113-119` builds reference counts from the DataFrame `raw`; `:121-163` compares them with counts after rename/coercion of the *same* DataFrame. README:422 and the docstring say it 're-reads the raw sheet'.
- **Limitation:** It detects losses introduced *after* the read (renames, coercions, filters). It cannot detect a reader-level loss because there is no second independent read.
- **Scientific implications:** The claim is stronger than the mechanism; a reader/engine fault could pass. Whether the original incident (an earlier implementation) would have been caught is **unverified** here (A).
- **Recommendation:** Either implement an independent second read (a different engine, or cell-level checksum of the status column) or reword the claim precisely.
- **Proposed solution (not implemented):** Add an engine-independent status-column checksum in the audit JSON and test with a corrupted-cell fixture (this test is also missing, cf. 12-18 F10).
- **Priority:** P1 (High)

#### V-02 - Silent metadata-key fallback  `P1 High` `evidence V`

- **Component:** Silent metadata-key fallback
- **Current implementation:** `call_targets.py:289-290`: if `--metadata-key` is absent from the file, silently use the first column.
- **Limitation:** Contradicts the script's own `die()` style; a typo changes the join key.
- **Scientific implications:** Plausible-looking wrong joins (observed exit 0 in 12-18 exp. 8, C).
- **Recommendation:** Abort listing available columns.
- **Proposed solution (not implemented):** Use the `require()` pattern (`import_sample_sheet.py:89-93`).
- **Priority:** P1 (High)

#### V-03 - Inter-plate replicates collapse by file-name order  `P2 Medium` `evidence V`

- **Component:** Inter-plate replicates collapse by file-name order
- **Current implementation:** `.drop_duplicates('sample_code')` at `call_targets.py:333-335` and `randomisation_check.py:98-99`; merge order sorted by file name (`merge_ingest.py:19`).
- **Limitation:** Which replicate contributes to prevalence depends on alphabetical plate names, not design role.
- **Scientific implications:** Non-deterministic-by-design in the scientific sense; undocumented.
- **Recommendation:** Prefer `role == primary`, record which well contributed, report replicate disagreement.
- **Proposed solution (not implemented):** Pass the assignment into calling; emit `contributing_plate`.
- **Priority:** P2 (Medium)

#### V-04 - No schema/config validation  `P1 High` `evidence V`

- **Component:** No schema/config validation
- **Current implementation:** Parameters are passed as free strings (`nextflow.config:36-52,84-85`); validity is checked ad hoc per script (`call_targets.py:276-285`, `:355-360`).
- **Limitation:** No up-front validation that referenced targets exist, control patterns are exclusive, thresholds ordered (`positive_max <= trace_max`), etc.
- **Scientific implications:** Late, sometimes confusing failures; impossible combos accepted.
- **Recommendation:** Validated run configuration with cross-field rules.
- **Proposed solution (not implemented):** `config.load(path)` -> typed object; rules: targets referenced exist, patterns disjoint, thresholds ordered.
- **Priority:** P1 (High)

#### V-05 - Standards and replicate structure not validated  `P1 High` `evidence V`

- **Component:** Standards and replicate structure not validated
- **Current implementation:** `n_levels` is computed (`plate_qc.py:94`) but not tested against expectation; Assay_design.md s.4-5 require 6 levels, duplicate standards, minimum control replicates.
- **Limitation:** A plate with missing standard levels can pass.
- **Scientific implications:** Curve parameters estimated from too few points.
- **Recommendation:** Declare expected levels/replicates per plate layout and gate on them.
- **Proposed solution (not implemented):** Layout-declared `expected_standards`; QC check `standards_complete`.
- **Priority:** P1 (High)

### D - Misleading or stale documentation

#### D-01 - '62 tests'  `P3 Low` `evidence X`

- **Component:** '62 tests'
- **Current implementation:** README:508 and `CHANGELOG.md:67` say 62; suite is 75 cases (48 functions) (X).
- **Limitation:** Stale count.
- **Scientific implications:** Erodes trust in other numeric claims.
- **Recommendation:** Remove counts from prose or generate them in CI.
- **Proposed solution (not implemented):** CI badge/summary replaces literals.
- **Priority:** P3 (Low)

#### D-02 - CI and plate-shipping claims  `P1 High` `evidence V`

- **Component:** CI and plate-shipping claims
- **Current implementation:** README:514 lists `.github/workflows/ci.yml` (absent); CHANGELOG.md:69-70 says CI regenerates the fixture (no CI exists); README:181, 506, 526-530 claim 60 plates ship.
- **Limitation:** Documentation describes infrastructure and data that are not in the repository.
- **Scientific implications:** Reproducibility claims cannot be checked by a reader.
- **Recommendation:** Align docs with reality after F1; add the CI that the docs promise.
- **Proposed solution (not implemented):** See roadmap Phase 0.
- **Priority:** P1 (High)

#### D-03 - `.gitignore` contradicts itself  `P2 Medium` `evidence V`

- **Component:** `.gitignore` contradicts itself
- **Current implementation:** Active ignores `data/plates` and dead pattern `data/sample_sheets*` (`.gitignore:2-3`) above a comment block saying the specimen data 'ship with this repository' (C: 12-18 F1, F8; V: file content).
- **Limitation:** Mechanism and prose disagree.
- **Scientific implications:** Contributors cannot tell what is private.
- **Recommendation:** Decide per F1, then simplify.
- **Proposed solution (not implemented):** Single, commented policy block.
- **Priority:** P2 (Medium)

#### D-04 - '--param replaces a profile's whole params block'  `P3 Low` `evidence X`

- **Component:** '--param replaces a profile's whole params block'
- **Current implementation:** README:578-581 and the comment at `nextflow.config:114-118`.
- **Limitation:** Executed on Nextflow 26.04.1: `-profile test --randomise --n_plates 3` merged per key and wrote to the profile's `results_test` (X). The claim may reflect an older version (A).
- **Scientific implications:** Misleads users into avoiding flags that work.
- **Recommendation:** Re-verify across supported versions; correct or version-qualify.
- **Proposed solution (not implemented):** Add a CI matrix cell for the minimum supported Nextflow.
- **Priority:** P3 (Low)

#### D-05 - Design-document mismatch  `P2 Medium` `evidence V`

- **Component:** Design-document mismatch
- **Current implementation:** `randomise.py:14` and README:86-97 say Assay_design s.8 'requires' the allocation; `docs/Assay_design.md:226-247` names *complete randomisation* as preferred with a site x zone stratified-block fallback, while the code implements stratified systematic allocation over zone x site x year x method.
- **Limitation:** The code is neither documented option.
- **Scientific implications:** Method description in a paper could misstate what was done.
- **Recommendation:** State the implemented algorithm as the method; reference s.8 as rationale only.
- **Proposed solution (not implemented):** Update docs/Assay_design.md or the docstring.
- **Priority:** P2 (Medium)

#### D-06 - Stale references and 'MIQE' wording  `P2 Medium` `evidence V`

- **Component:** Stale references and 'MIQE' wording
- **Current implementation:** `randomisation_check.py:7` cites `scripts/randomise.py` (path is `bin/`); README:4 'through MIQE quality control'; `CITATION.cff` abstract 'MIQE standard-curve ... quality control'; Assay_design.md title 'MIQE-Compliant Design'.
- **Limitation:** Minor path drift; the MIQE wording equates features with compliance.
- **Scientific implications:** Over-claims compliance.
- **Recommendation:** Use 'informed by MIQE' and state what is reported vs verified.
- **Proposed solution (not implemented):** Docs pass with the Section 7 table as source.
- **Priority:** P2 (Medium)

## 5 Recommended software architecture

### Proposed repository layout (does not exist yet)

```
<pkg>/                              # PROPOSED - nothing below exists yet
|-- pyproject.toml                  # PEP 621 metadata, console_scripts, optional extras
|-- src/<pkg>/
|   |-- model/                      # domain-neutral typed objects: Well, Plate, Run, Assay, Target
|   |-- config/                     # run-config + assay-config schema, loader, cross-field validation
|   |-- io/
|   |   |-- adapters/               # quantstudio_xlsx, rdml, generic_csv  (column maps as data)
|   |   `-- excel.py                # one reader with engine fallback (replaces 3 readers)
|   |-- layout/                     # declarative plate-layout registry (Layout A/B as examples)
|   |-- qc/                         # well_state, controls, standard_curve (fit), drift/ingest guard, verdicts
|   |-- calling/                    # rule engine: thresholds, confidence floor, optional cross-target rules
|   |-- stats/                      # prevalence (Wilson/cluster), replicate stats, plate effects, balance
|   |-- design/                     # OPTIONAL extra: randomisation + allocation checks (today: randomise.py)
|   |-- provenance/                 # run manifest, hashing, seeds, versions
|   |-- report/                     # templates (md/html), figures, MIQE checklist exporter
|   `-- cli/                        # thin argparse/typer entry points; stable flags + exit codes
|-- workflows/                      # Nextflow DSL2 wrappers over the CLI (optional orchestration)
|-- examples/
|   |-- plasmodium-18s/             # today's study as config + fixtures (NOT package defaults)
|   `-- generic-detection/          # minimal neutral example
|-- tests/{unit,integration,golden,schema}/
|-- docs/                           # concepts, config reference, MIQE mapping, adapter guide
|-- .github/workflows/              # lint, tests (matrix), fixture workflow run, build, release
`-- CONTRIBUTING.md, CODE_OF_CONDUCT.md, SECURITY.md, CITATION.cff, CHANGELOG.md, LICENSE
```

### Mapping from today to proposed

| Existing | Proposed home | Treatment | Kind |
|---|---|---|---|
| `bin/well_roles.py` | `qc/controls` + `config.controls` | Keep the idea (roles from names, cross-check vs task); patterns become configuration | refactor |
| `bin/ingest_plate.py` | `io/adapters/quantstudio_xlsx` + `qc/ingest_guard` | Keep guard design and abort policy; move `RENAME` to data; fix independence of the re-read (V-01) | refactor |
| `bin/merge_ingest.py`, `bin/validate_plate_maps.py` | `io/merge` + `qc/plate_map_gate` | Keep exit semantics; add layout-aware validation of validation plates | refactor |
| `bin/plate_qc.py` | `qc/standard_curve` + `qc/controls` + `qc/verdicts` | Add local fit; verdicts become a first-class table consumed downstream (S-01, S-03) | rewrite core |
| `bin/cross_reactivity.py` | `qc/specificity` | Fix false-`clean` (S-02); channels from config | refactor |
| `bin/call_targets.py` | `calling/*` | Split rules / collapse / sensitivity; neutral schema; optional co-detection plugin | refactor |
| `bin/replicate_concordance.py` | `stats/replicates` | Keep independence test; add within-plate replicate SD/CV | refactor |
| `bin/randomisation_check.py` | `stats/plate_effects` + `stats/balance` | Keep decorrelation/residual split; remove hardcoded seed/column names | refactor |
| `bin/make_report.py` | `report/` | Template-driven; computed narrative; figures | rewrite |
| `bin/import_sample_sheet.py` | `io/sample_sheet` + `config` schema | Keep two-direction reconciliation; declared columns | refactor |
| `bin/randomise.py` | `design/` (optional extra) | Separate from the analysis core; typed replicate role | relocate |
| `main.nf`, `modules/*.nf` | `workflows/` | Thin wrappers; keep gate-by-dataflow pattern for orchestrated runs | keep + slim |
| `conf/params.yaml`, `nextflow.config` params | `examples/plasmodium-18s/config.yaml` | Study values leave defaults | move |
| `tests/*` | `tests/{unit,integration,golden,schema}` | Keep all 75 cases; add the missing guard tests | extend |

### Trade-offs between architectures

**Option A - Refactor in place, keep Nextflow-first.** Rename, parametrise targets/layout, add adapters inside the current `bin/` + modules layout.

- Pros: Smallest diff; the proven stage order stays; Existing 75 tests keep working with minimal change
- Cons: Scripts remain non-importable (C-01); no library users; Every new feature adds Nextflow plumbing and CSV-contract risk (C-03); Nextflow becomes a hard requirement for a Python user
- Verdict: Not recommended as the end state; acceptable only as Phase 0.

**Option B - Python-first package, Nextflow as optional orchestration (recommended).** Domain-neutral typed core + CLIs; `workflows/` wraps CLIs; study becomes an example config.

- Pros: Library, CLI and workflow share one tested core; pip-installable; works in notebooks, Snakemake or Nextflow; Typed schemas at boundaries; FAIR/provenance added once; Preserves gate-by-dataflow in the orchestrated path
- Cons: Largest up-front refactor; Two execution paths (CLI/library vs workflow) to keep in parity; Requires an agreed config schema before most features
- Verdict: Recommended: best fit for 'modular, extensible, reproducible'. Mitigate parity risk with a golden-output test run through both paths.

**Option C - Adopt nf-core scaffolding wholesale.** Re-home as an nf-core style pipeline with modules, schema, multiqc.

- Pros: Community conventions, lint, schema validation, ecosystem tooling
- Cons: Heavy for a single-assay detection tool; Python logic still needs library structure; nf-core does not solve C-01; The 12-18 audit judged full scaffolding poor value (F13, C)
- Verdict: Not recommended as the architecture; borrow CI-on-fixtures and params-schema ideas.

### Key design decisions

| Topic | Proposal | Rationale / trade-off |
|---|---|---|
| Config format | YAML run config + assay config, validated by JSON Schema (pydantic/dataclasses for in-code objects) | Human-editable, diffable, shareable; schema doubles as FAIR documentation. Trade-off: schema maintenance cost. |
| Internal table model | Long/tidy well table with explicit columns and a versioned schema; Parquet/CSV on disk | Matches current CSV habit; schema versioning fixes C-03. Trade-off: a one-time rename of today's wide `mosquito_level.csv` columns. |
| Extensibility | Entry-point plugin groups for adapters, calling rules, QC checks, report sections | Lets a lab add an instrument or rule without forking. Trade-off: API stability commitment. |
| Rule execution | Declarative rule objects evaluated in a recorded order; every rule emits its inputs/outputs to the manifest | Makes 'what rule produced this call' auditable (cf. guardband no-op guard). |
| Statistics | Core: Wilson + replicate stats. Optional `[models]` extra: GLMM/cluster methods (statsmodels already a dependency) | Keeps the base install light; avoids rebuilding mature R ecosystem packages (see Section 8 scope note). |
| Orchestration | CLI-first; Nextflow wrappers; no mandatory workflow engine | Lowers adoption barrier. |
| Versioning | SemVer for package, separate schema versions for config and outputs, deprecation window for renames (A-02) | Breaking output renames are inevitable once names go neutral. |

*(Figure: proposed layered architecture - see report.html for the drawing.)*

## 6 FAIR assessment

| Principle | Item | Current state (evidence) | Recommendation |
|---|---|---|---|
| Findable | F1 persistent identifier | None. `CITATION.cff` has no DOI; no release tags exist (`git tag` empty) (V); README s.'Before publishing' lists Zenodo as a to-do (README:533). | Tag releases; Zenodo-archived software DOI; per-run manifest carries the release DOI. **Depends on open decision F9.** |
| Findable | F2 rich metadata | Study metadata lives in `data/sample_sheet.xlsx` (specimens + assignment tabs), free-form beyond required columns (`import_sample_sheet.py:59-63`); no machine-readable run/plate metadata; plate class and id are inferred from file names (`ingest_plate.py:57`, `nextflow.config:40`). | Run metadata schema (investigation, assay, instrument, operator, lots, cycling program); plate table; JSON-LD sidecar per output. |
| Findable | F4 indexed/registered | Not registered. | Optional registry listings after release (not assessed; no availability checks performed). |
| Accessible | A1 retrievable by standard protocol | Source on a git host; the metadata URL points at `stephenatetteh/xeno-qpcr` (`nextflow.config:8`, `CITATION.cff:12`) which the 12-18 audit recorded as 404 (C). Plate data not retrievable (open decision F1). | Resolve F1 and F9; document retrieval of data and software. |
| Accessible | A2 metadata persists | No archive. | Archive manifest + schema with the software DOI. |
| Interoperable | I1 formal, shared representation | Inputs: QuantStudio Excel only (`ingest_plate.py:44-51`). Outputs: CSV/JSON/Markdown with study-specific column names (A-02). **No RDML** (no code reads or writes it) (V). | RDML import adapter first, RDML/CSV export of the validated table second; neutral schema with a published JSON Schema. |
| Interoperable | I2 FAIR vocabularies | Roles are ad hoc strings (`well_roles.py:32-37`); no ontology links. | Map control/sample roles and MIQE items to community terms where they exist (to be selected; not verified here). |
| Interoperable | I3 qualified references | References are prose (Shokoples 2009 in CITATION.cff references; oligo table unverified). | Machine-readable assay record (target, oligo sequences, amplicon, citation) validated at load. |
| Reusable | R1.1 clear licence | MIT (`LICENSE`, `nextflow.config:9`); copyright holder in LICENSE differs from manifest author (P-02). | Resolve under F9; add SPDX identifiers. |
| Reusable | R1.2 provenance | Nextflow `report/timeline/trace/dag` enabled (`nextflow.config:130-133`) and a `--version` string in the report; no run manifest; no input hashes; seed provenance misstated (S-05). | `run_manifest.json`: input checksums, config hash, software + dependency versions, seeds, commit/tag, host, timestamps. |
| Reusable | R1.3 community standards | MIQE-informed documentation (`docs/Assay_design.md` s.1) but no checklist export; no RDML. | MIQE checklist exporter (Section 7/8); RDML interchange. |
| Reusable | Determinism | Seeds are parameters (`seed=42`, `randomisation_seed`); outputs sort by sample code in places (`call_targets.py:329-330`) but row order of other tables is not guaranteed. | Document and test deterministic ordering; golden-output tests. |

### RDML specifically

- Not implemented. Importing RDML would give amplification curves, run conditions and sample/target metadata in one standard container, enabling local Cq estimation (B-03), standard-curve refit (S-03) and MIQE-aligned metadata capture.
- Recommendation: write an adapter against the package's internal model, using an existing open-source RDML parser if one proves suitable (to be evaluated; not assessed here).
- Risk: RDML files from different instruments populate different subsets of fields; the adapter must declare which capabilities it supplies (section 5, adapters).

### Versioning model

- Today: single version `1.1.0` repeated in `nextflow.config:5`, `CITATION.cff` and the README, no git tags, a CHANGELOG with prose releases.
- Proposed: one source of truth for the version, git tags per release, schema versions (config, outputs) independent of the package version, and the manifest recording all three.

## 7 MIQE assessment

**How to read this table.** Status describes what the *software* does today, judged from source. It is not a statement that any run is MIQE-compliant: MIQE is a reporting guideline about the experiment as a whole, and most items need laboratory information the pipeline does not receive. 'Implemented' means a feature exists in code, not that it is sufficient, validated or assay-appropriate. 'Partial' = exists with a stated limitation. 'Missing' = no code. 'Unverifiable' = cannot be judged from this repository.

| MIQE item | Status | Source files | Automatable vs lab metadata | Notes |
|---|---|---|---|---|
| Experimental design (groups, controls, replication scheme) | Partial | `bin/randomise.py`, `bin/import_sample_sheet.py:180-252`, `docs/Assay_design.md` s.8 | Partly automatable; design intent needs lab metadata | Allocation, reconciliation and replicate pairing exist for one design shape (A-05). Design rationale is documented in prose only. |
| Sample description, collection, handling, storage | Partial | `data/sample_sheet.xlsx` specimens tab; `randomise.py:199-204` column list | Lab metadata | Columns exist for the study; none validated, no controlled vocabulary. |
| Nucleic-acid extraction, quantity, purity, integrity | Missing | (none); `docs/Assay_design.md` header gives 2 ng/uL template; s.9 form is paper | Lab metadata (concentration, A260/280, integrity) | Software neither reads nor checks these. Extraction blanks exist as a control class only. |
| Assay design: primer/probe sequences, amplicon, location, specificity | Partial | `docs/Assay_design.md` s.2 (human-readable); `CITATION.cff` references | Lab metadata; machine-readable record is automatable | Sequences in Markdown with an unresolved provenance note (CHANGELOG:56-60). In-silico specificity not recorded. Accuracy **unverifiable** here. |
| Reaction conditions (chemistry, volumes, cycling program) | Partial | `docs/Assay_design.md` s.3 only | Lab metadata | Not captured per run. The 40-cycle assumption behind `cq_trace_max=40` (`nextflow.config:47`) is implicit. |
| Standard curve: multi-point, replicates, per target | Partial | `bin/plate_qc.py:90-131`, `docs/Assay_design.md` s.4 | Automatable | Consumes instrument-exported statistics; **no own fit**; `n_levels` not gated (S-03, V-05); crashes without vendor columns (X). |
| PCR efficiency (with confidence interval) | Partial | `plate_qc.py:96,118`; thresholds `nextflow.config:73-77` | Automatable | Gate exists and thresholds are configurable but global and instrument-derived; no CI; named `miqe_*` though MIQE sets no limits (T-02). |
| Linear dynamic range, LOD, LOQ | Missing | (none); STD7/STD8 optional in `docs/Assay_design.md` s.4 | Automatable given dilution data and replicates | No limit-of-detection estimation; Cq cut-offs 38/40 have no derivation in-repo (T-01). |
| Cq determination (threshold, baseline, algorithm) | Missing | Cq read from the export (`ingest_plate.py:47`) | Needs curves (RDML/raw) and instrument settings | Package cannot report how Cq was obtained or reproduce it (B-03). |
| No-template controls | Partial | `well_roles.py:41-45,56`; `plate_qc.py:64-65` | Automatable | Feature exists with per-class verdict; amplified = Cq <= 40 ignoring `Amp Status` (S-04); verdict is reported, not enforced (S-01). |
| Extraction blanks / reagent contamination | Partial | `well_roles.py:41-45,57`; `plate_qc.py:64-65` | Automatable | As NTC; also needs lab metadata linking blanks to extraction batches (`Assay_design.md` s.5 'per extraction batch' is not modelled). |
| Positive controls | Partial | `plate_qc.py:46-51,66-77` | Automatable | Drift compared with the run median, not the historical mean the design document specifies (T-03); the code documents the deviation. |
| Negative (matrix/host) control and specificity | Partial | `well_roles.py:37`, `plate_qc.py:64`, `bin/cross_reactivity.py` | Automatable | Class exists; the specificity verdict can report `clean` with no evidence (S-02, X). |
| Inhibition / internal positive control | Partial | `call_targets.py:181-198,346-376`; params `nextflow.config:65-70` | Automatable if IPC data exist | Machinery present but disabled and untested on data; the study had no IPC (`Assay_design.md` s.10); undetermined count reported instead. |
| Technical replicates (precision, repeatability) | Partial | `bin/replicate_concordance.py` | Automatable | Inter-plate replicate pairing only; no within-plate replicate SD/CV/range; the 12-18 record states 9/18 comparisons were copies (C). |
| Outlier handling | Missing | (none) | Automatable (flag, never silently drop) | No outlier rule for standards, controls or sample wells. |
| Normalisation (reference genes / input normalisation) | Missing | (none); README s.10 frames output as detection only | Needs a scope decision, then partly lab metadata | May be out of scope for detection assays; if in scope, relative quantification is already served by other tools (Section 8 scope note). |
| Quantification (absolute/relative) and uncertainty | Missing | `quantity` carried but unused (`plate_qc.py:94`) | Automatable | No copy-number estimate; prevalence only. |
| Inter-run calibration | Missing | `randomisation_check.py` diagnoses plate effects only | Automatable with calibrators | No calibrator-based correction. |
| Statistical analysis and reporting of uncertainty | Partial | `make_report.py:46-49`, `randomisation_check.py:67-158` | Automatable | Wilson CIs; ICC; permutation test; no cluster-aware intervals (T-04). |
| Data quality summary / run-level QC report | Partial | `make_report.py:93-176`, `ingest_audit.csv`, `plate_map_validation.csv` | Automatable | Good integrity sections, but QC outcomes do not drive results (S-01). |
| Software, versions, parameters used | Partial | `make_report.py:25,93`; Nextflow trace/report | Automatable | Package version only in report title; no dependency versions, config hash or input checksums (P-05). |
| Raw data availability and deposition | Unverifiable | (none) - data absent (open decision F1) | Lab/data-policy decision | Cannot be assessed until F1 is decided. |
| Compliance checklist export | Missing | (none) | Partly automatable; remainder lab-supplied | Feature proposal ME-01 (Section 8). |

### Are thresholds configurable and assay-appropriate?

- **Configurable:** yes, as global parameters (`nextflow.config:43-80`, `call_targets.py:205-216`, `plate_qc.py:35-51`).
- **Assay-appropriate:** not demonstrable. Values are single global numbers shared by three assays, with no derivation recorded for 38/40 and a `ipc_cq_max=32` for an assay that does not exist yet (T-01). A package should require each threshold to carry its provenance and be settable per target.
- The acceptance numbers (R2 >= 0.99, 90-110%, slope -3.58..-3.10) are conventional laboratory criteria taken from the study's design document (`docs/Assay_design.md` s.4, s.9); they are not MIQE requirements.

## 8 Recommended feature additions

| ID | Feature | Purpose | Justification | Module | Dependencies | Priority | Tier |
|---|---|---|---|---|---|---|---|
| FT-01 | Enforceable QC verdict model | Make plate/target/control QC outcomes inputs to calling and reporting with a selectable policy (package default `exclude_documented`; `flag_only` available) | S-01 | `qc/verdicts`, `calling` | FT-04 | P0 | Essential |
| FT-02 | Evidence-aware specificity assessment | Return `insufficient_evidence` unless required controls are present; channels from config | S-02 | `qc/specificity` | FT-04 | P0 | Essential |
| FT-03 | Run provenance manifest | Input hashes, config hash, versions, seeds, commit written to every results dir | P-05, S-05 | `provenance` | none | P0 | Essential |
| FT-04 | Validated run + assay configuration schema; `validate` CLI | Fail early on impossible configurations; one source of study values | V-04, A-01, A-04, T-01 | `config` | none | P0 | Essential |
| FT-05 | Instrument adapter registry (QuantStudio first) | Decouple parsing from vendor strings; declare capabilities | B-01, B-02 | `io/adapters` | FT-04 | P1 | Essential |
| FT-06 | Local standard-curve fitting | Slope, intercept, R2, efficiency with CI from quantity vs Cq; vendor values as cross-check | S-03, V-05 | `qc/standard_curve` | FT-05 | P1 | Essential |
| FT-07 | Declarative plate-layout registry (Layout A/B, 384-well) | Remove hardcoded `slot_wells`; validate slots and expected controls | L-01, L-02 | `layout` | FT-04 | P1 | Essential |
| FT-08 | Per-target thresholds with provenance + cutoff advisor | Make Cq cut-offs defensible and reportable | T-01 | `config`, `qc/cutoff_advisor` | FT-04, FT-06 | P1 | Important |
| FT-09 | Neutral output schema + template-driven reports | Remove species names and literals from outputs | A-02, A-03, S-05 | `report` | FT-04 | P1 | Essential |
| FT-10 | RDML import adapter | Curves and metadata in a standard container | B-03, FAIR I1 | `io/adapters/rdml` | FT-05 | P2 | Important |
| FT-11 | Cq re-estimation from curves with recorded settings | Auditable Cq; MIQE item 'how Cq was determined' | B-03 | `qc/cq_estimator` | FT-10 | P2 | Advanced |
| FT-12 | Outlier flagging with audit trail | Flag (never silently drop) standards, controls, replicate wells | MIQE outliers | `qc/outliers` | FT-06 | P2 | Important |
| FT-13 | Within-plate replicate statistics (SD/CV/range) | Precision reporting for technical replicates | MIQE replicates | `stats/replicates` | FT-07 | P2 | Important |
| FT-14 | Cluster-aware prevalence intervals / mixed-model option | Honest uncertainty under site/plate clustering | T-04 | `stats/prevalence` | none | P2 | Important |
| FT-15 | MIQE checklist exporter (csv/json) | State, per run, which items are evidenced by software and which need lab input | Section 7 | `report/miqe` | FT-03 | P2 | Important |
| FT-16 | Publication-ready plots | Standard curves, Cq distributions, control dashboards, forest plots | no plotting today | `report/figures` (extra `[plots]`) | FT-06 | P3 | Important |
| FT-17 | LOD/LOQ estimation from low-copy dilution series | Defensible detection limits | T-01, MIQE LOD | `qc/lod` | FT-06 | P3 | Advanced |
| FT-18 | Inter-run calibrator normalisation | Correct plate effects instead of only diagnosing | no normalisation today | `stats/calibration` | FT-04 | P3 | Advanced |
| FT-19 | Optional reference-gene / relative-quantification module | Interop or thin wrapper if scope includes expression | scope decision | `stats/relative` | scope decision | P3 | Advanced |
| FT-20 | JSON-LD / RO-Crate style export | Machine-actionable FAIR packaging of a run | FAIR | `provenance/export` | FT-03 | P3 | Advanced |

> **Scope note (assumption).** Relative quantification with reference genes (DeltaDeltaCq) is a different job from detection/prevalence calling and is addressed by existing third-party packages in other ecosystems. The 12-21 record made the same recommendation (C). This audit did not re-survey those packages; whether `<pkg>` should interoperate with them rather than reimplement is a scope decision for the maintainers (FT-19).

## 9 Packaging, testing and open-source readiness

| Area | Current (evidence) | Target | Priority |
|---|---|---|---|
| Packaging | None: no `pyproject.toml`; scripts rely on sibling imports and being run from `bin/` (`tests/test_calls.py:12`) | PEP 621 package, console scripts, extras `[plots] [models] [rdml] [design]` | P1 |
| Dependency management | `environment.yml` pins (python 3.11, pandas 2.2, numpy 1.26...); no lockfile; no declared minimum Python | Bounded ranges in pyproject for pip + lockfile for conda/container; tested matrix | P1 |
| Containers | No Dockerfile; docker profile points at an unbuildable image (`nextflow.config:109-110`) | Dockerfile built from source in CI; image tagged with release | P2 |
| CI | None; README promises one (README:514) | GitHub Actions: lint, unit, integration, fixture workflow run, schema validation, build | P0 |
| Static quality | No linter/formatter/type-check config; `from __future__ import annotations` used consistently (V) | ruff + format + mypy (gradual) + pre-commit | P2 |
| Test suite | 75 cases pass (X). Behaviourally untested per the 12-18 map (C): `ingest_plate.py` drift guard (only `--help`), `merge_ingest.py`, `randomise.py` allocation, `make_report.py`, `randomisation_check.py` | Unit + fixture-regression + golden-output + schema tiers; coverage tracked | P0 |
| Test data | Two synthetic plates + generators (`tests/fixtures/`); real plates absent (F1) | Synthetic suite always available; real-data goldens only after F1 | P1 |
| Docs | Strong README/Workflow/Assay_design; study-specific; numbers stale (D-01..D-06) | Concept guide, config reference, adapter-writing guide, MIQE mapping, case-study page | P1 |
| Community files | LICENSE (MIT), CITATION.cff, CHANGELOG. No CONTRIBUTING, CODE_OF_CONDUCT, SECURITY, issue/PR templates | Add the missing files; CODEOWNERS after F9 | P2 |
| Release process | No tags, no release workflow, no DOI | Tag-driven release, PyPI trusted publishing (if chosen), Zenodo DOI | P1 (after F9) |
| Security / data hygiene | Tracked `data/sample_sheet.xlsx` holds real specimen metadata incl. coordinates (C: per the 12-18 description; contents not inspected here) | Data-policy doc; scrub or synthesise for public fixtures | P1 (with F1) |

### Test strategy

| Tier | Content | Note |
|---|---|---|
| Unit | Pure functions after the library refactor: `well_state`, `slot_wells` bounds, key normaliser incl. collision, `icc_oneway`, curve fit, Wilson/cluster CIs | Currently impossible for 7 scripts without subprocess (C-01) |
| Fixture regression (reproduce incident classes) | Corrupt one status cell -> drift abort (V-01); rename a control -> role-integrity abort; duplicate plate ids; slot 0/13; validation plate without controls -> `insufficient_evidence` (S-02); control failure -> verdict enforced (S-01) | `tests/data/plates/R01,R02` + generators exist and can be reused |
| Golden-output end-to-end | Run the fixture through CLI and through Nextflow; diff against committed goldens; assert no study literals in generic output (S-05) | `-profile test` already completes (X) |
| Schema | Every example config, fixture sample sheet and output table validates against its schema | New |
| Property / robustness | Randomised well tables: calling is invariant to row order; thresholds monotonic | Optional, later |

### Evidence that no tracked or visible file in the audited tree was modified

```
$ git -C <worktree> status --porcelain
(no output: no modified or untracked-visible files)
$ git -C <worktree> log --oneline
20d9b62 Update copyright holder in LICENSE file
45cbb07 first commit
$ git -C <worktree> tag
(no tags)

$ git -C <worktree> status --porcelain --ignored   (at report time)
!! .claude/  !! .nextflow.log .nextflow.log.1-5  !! .nextflow/  !! .opencode/  !! .pytest_cache/
!! bin/__pycache__/  !! tests/__pycache__/  !! results/  !! results_test/  !! work/
```

**Ignored paths.** Every ignored path above except `.claude/` carries an mtime of 2026-12-18 (an earlier task in this reused worktree slot: `work/` with a conda env, `.nextflow*`, `.pytest_cache`, both `__pycache__`, `results*`). `.claude/settings.local.json` was created at 2026-12-24 23:26, at session start by the harness, before any command of this task. A scan for files newer than the task start found exactly three: that settings file, and **two `.pyc` files this task caused** under the ignored `work/conda/env-.../site-packages/scipy/stats/__pycache__/` when its interpreter was first invoked without `PYTHONDONTWRITEBYTECODE`. No tracked file, source file, config or data file changed. Later runs set that variable.

All pipeline and test execution happened in a `git archive HEAD` copy under the session scratchpad, using that pre-existing env's interpreter; nothing was installed or upgraded. The HTML and Markdown outputs were written under the Firstmate data directory, not in the repository.

## 10 Development roadmap

### Phase 0 - Foundation and honesty  (priority P0)

- **Derived from:** S-01, S-02, S-05, V-01, V-02, D-01, D-04, D-05, D-06, P-03 (CI part), C-02; the parts of D-02/D-03 that do not depend on F1
- **Objective:** Stop the software from asserting things the data do not support; make regressions visible. Independent of F1 and F9 except the data-shipping wording in D-02/D-03 and repository metadata, which wait for those decisions.
- **Components:** QC verdict visibility in the existing repo (default `flag_only` kept for compatibility, prominent warning when a check fails; strict policy selectable); the package-level default `exclude_documented` arrives with Phase 1; evidence-aware cross-reactivity; remove hardcoded seed/prose; abort on missing metadata key; independent ingest check or reworded claim; CI running pytest + fixture workflow; docs corrected (test count, CI, params-merge claim, MIQE wording); `layout.py` split from scipy.
- **Dependencies:** None (CI badge/links wait on F9).
- **Deliverables:** Patch release of the current repo; CI workflow; tests for each fixed defect (fixture-regression tier).
- **Completion criteria:** All Phase-0 findings closed with a failing-then-passing test; CI green on the fixture; docs make no claim the repo cannot demonstrate; `git grep 20261001` finds no literal in generic output paths.

### Phase 1 - Package skeleton and contracts  (priority P0)

- **Derived from:** C-01, C-03, V-04, P-03, P-05, G-01, G-02
- **Objective:** Make the code a library with typed boundaries and a provenance record, without changing behaviour.
- **Components:** `pyproject.toml`; `src/<pkg>` with the layers in Section 5; run/assay config schema + `validate` CLI; table schemas; manifest writer; shared normaliser; CLIs with stable flags/exit codes; Nextflow wrappers call CLIs.
- **Dependencies:** Phase 0 tests as the safety net; decision on schema tooling.
- **Deliverables:** Installable package; schemas; `run_manifest.json` in every results dir; CLI parity with today's scripts.
- **Completion criteria:** `pip install` then run fixture end to end; old 75 cases pass unchanged; every artefact validates against its schema; manifest present and checked in tests.

### Phase 2 - Domain neutrality via configuration  (priority P1)

- **Derived from:** A-01..A-07, B-02, L-01..L-04, T-01, T-02
- **Objective:** Plasmodium 18S becomes an example, not the default.
- **Components:** Target/assay objects; declarative controls and layouts (Layout A/B); neutral well-state vocabulary; optional cross-target rule plugin; neutral output schema with deprecation alias; per-target thresholds with provenance; typed replicate roles; `design` split into an extra.
- **Dependencies:** Phase 1 config schema; naming decision (Section 11); F9 for repository identity.
- **Deliverables:** `examples/plasmodium-18s` reproducing today's results; `examples/generic-detection`; migration note for renamed columns.
- **Completion criteria:** Plasmodium example output equals pre-refactor output except documented renames; generic example runs with no Plasmodium terms in any output (golden grep test).

### Phase 3 - Instruments and curve-level QC  (priority P1)

- **Derived from:** B-01, B-03, S-03, S-04, V-05, T-03
- **Objective:** Own the standard-curve and amplified/not decision; open the door to other instruments.
- **Components:** QuantStudio adapter with declared column map; capability declarations; local standard-curve fit with CI; single well-state model used by calling/QC/specificity; expected-levels/replicates gate; RDML import (curves + metadata); optional Cq re-estimation with recorded settings.
- **Dependencies:** Phase 1-2; sample RDML files from at least two instruments (to be sourced).
- **Deliverables:** `io/adapters/*`; `qc/standard_curve`; documentation of adapter capabilities.
- **Completion criteria:** Curve fit reproduces vendor slope/efficiency on fixtures within stated tolerance; pipeline runs when vendor stats are absent; one non-QuantStudio dataset ingests end to end.

### Phase 4 - Statistics, MIQE evidence and reporting  (priority P2)

- **Derived from:** T-04, T-05, FT-12..FT-17, MIQE table
- **Objective:** Defensible uncertainty and a machine-readable account of what each run evidences.
- **Components:** Cluster-aware intervals; outlier flags; within-plate replicate statistics; LOD/LOQ; cutoff advisor; MIQE checklist exporter; template reports; figures.
- **Dependencies:** Phase 3 (curve fit) for several items.
- **Deliverables:** Report v2 with figures; `miqe_checklist.{csv,json}`.
- **Completion criteria:** Checklist lists each Section-7 item as evidenced / user-supplied / absent for the fixture; figures regenerate deterministically.

### Phase 5 - FAIR packaging and release  (priority P1 (after F1/F9))

- **Derived from:** P-01, P-02, FAIR table, Section 9
- **Objective:** Citable, archived, community-ready release.
- **Components:** Data policy implemented per F1; repository identity and metadata per F9; tags, release workflow, Zenodo DOI; JSON-LD/RO-Crate export; docs site; contribution and governance files; container published.
- **Dependencies:** Decisions F1 and F9 (open); Phase 2 naming; Phase 0 CI.
- **Deliverables:** v1.0 of the new package, DOI, container image, docs.
- **Completion criteria:** A stranger can install, run the example, reproduce the documented numbers or retrieve the data per policy, and cite a DOI that resolves.

## 11 Candidate package names

| Name | Meaning | Relevance | Suitability |
|---|---|---|---|
| Cyclewright | A 'wright' builds things; qPCR is counted in cycles. Reads as 'maker of cycle-quantified results'. | Names the unit of the domain (cycles/Cq) without naming an organism or method; suggests craft and traceability. | Pronounceable; easy CLI (`cyclewright run`); slightly long; no organism bias. |
| Assayscope | 'Assay' + 'scope': an instrument to inspect an assay's evidence. | Emphasises inspection/QC and generality across assays; fits an evidence-first message. | Clear meaning to biologists; 'scope' may suggest viewer software more than a pipeline. |
| Wellspring | 'Well' (plate well) + 'spring' (source/origin). | Plays on wells as the unit of data and on provenance as the origin of results. | Memorable; common English word, so search discoverability depends on the rest of the name or a tagline. |
| Fluorlog | Fluorescence + log. | Signals fluorescence-based quantification and record-keeping/provenance. | Short, typeable; may imply raw fluorescence handling more than Cq-level calling today. |
| Threshline | Threshold + line (Cq threshold line on the amplification plot). | Ties directly to the central, assay-specific decision (threshold/cut-offs) the tool makes explicit. | Distinct; narrower, since the package does more than thresholding. |
| Curvekeep | Keeps amplification and standard curves. | Fits the roadmap emphasis on retaining curve evidence and auditability. | Friendly; may undersell detection calling and statistics. |
| Amplitrace | Amplification + trace (audit trail; also echoes the 'trace' call state). | Conveys traceable results from amplification evidence; resonates with the tool's trace-is-not-positive principle. | Descriptive; 'trace' is overloaded (trace band vs audit trail), which could confuse. |
| Quorumq | 'Quorum' (enough evidence to decide) + q(PCR). | Metaphor for multi-evidence calls: controls, curves and replicates must agree before a result is claimed. | Unusual; meaning is less obvious without explanation. |

> **Process note.** These names are original suggestions generated for this report; they were not derived from earlier lists. No availability, trademark, registry or domain search of any kind was performed, and none is implied. Clearance is a task for the maintainers at decision time. Choosing among names is a maintainer decision for Phase 2, not an audit finding.

## 12 Final recommendations

### Do first (independent of the open decisions)

1. Enforce or explicitly label QC: implement the verdict policy (S-01) and fix the false-`clean` specificity case (S-02). These two change what the output means.
2. Remove study literals from generic paths (seed, 'Six specimens', whole-mosquito disclaimer) and correct the stale/over-claiming docs (S-05, D-01..D-06, V-01 wording).
3. Add CI running the existing 75 cases and the fixture workflow; add the missing guard tests (drift abort, role integrity, duplicate plate ids, slot bounds).
4. Write the config + table schemas before any renaming: they are the contract everything else depends on (FT-04).

### Then re-architect (Option B)

1. Extract a library with typed boundaries; keep the CLIs' flags and exit codes as the compatibility surface; keep Nextflow as an optional wrapper.
2. Move all study knowledge to an example config; neutral defaults only; deprecate renamed output columns across one release.
3. Own the standard-curve fit and the amplified/no-signal state; accept vendor values as cross-checks, not as the only source.
4. Treat 'MIQE-informed' as a checklist export plus honest per-item status, never as a compliance label.

### Keep (do not rebuild)

- Gate-by-dataflow ordering; role integrity abort; separate control classes; trace-is-not-positive; guardband no-op guard; reconciliation denominator chain; replicate-independence testing; actionable error messages and distinct exit codes; the regression-test philosophy.

### Open decisions (carried forward, not resolved)

- **OPEN DECISION F1 - How plate data ships for reproducibility.** Options as recorded on 2026-12-18: (a) in-repo, (b) archived externally with DOI and documented retrieval, (c) supplied separately. Downstream effects: determines whether real-data golden tests and the case-study page can live in CI (Phase 5), what `.gitignore`/README/`params.yaml` should say (D-02, D-03), and whether `tests/test_sample_sheet.py`'s dependence on the tracked real sheet must change.
- **OPEN DECISION F9 - Canonical repository home and ownership lineage.** Determines the identity in `nextflow.config`, `CITATION.cff`, container reference and LICENSE (P-02), the DOI/archive owner (Phase 5), and whether lineage/fork history must be recorded.

Two further choices are maintainer decisions to make at Phase 2 and are not blockers for earlier phases: the package name (Section 11) and whether relative quantification (FT-19) is in scope. They are not raised as captain calls here.

## Appendix: verification log and uncertainties

### What was done

| Item | Detail |
|---|---|
| Prior records read in full | `data/xeno-qpcr/generalization-refactor-report-2026-12-21.md` and `.../audit-xeno-qpcr-pipeline-for-improvement-9a/report.md`. Their claims were re-checked against source where cheap; items not re-run are tagged C. The 12-21 report's name-collision and 'verified' availability remarks were deliberately not reused (Section 11). |
| Source read | Every tracked file under `bin/`, `modules/`, `main.nf`, `nextflow.config`, `conf/params.yaml`, `environment.yml`, `.gitignore`, README, CHANGELOG, CITATION.cff, selected parts of `docs/` (s.1-6, 8-10), test file lists and selected test sources. |
| Commands executed (scratch copy only) | `pytest -p no:cacheprovider tests -q` (75 passed); `nextflow run main.nf -profile test` (11 processes succeeded); `nextflow run main.nf -profile test --randomise --n_plates 3 --randomisation_seed 1` (succeeded, params merged); direct calls to `slot_wells`, `cross_reactivity.py`, `plate_qc.py` on synthetic well tables. |
| Environment | Nextflow 26.04.1 build 12112; Python 3.11 / pandas 2.2.3 from a pre-existing conda env (not created or modified by this task). |
| Not executed | Bare-host `-profile test` failure; reportable run (needs absent plates); GHCR pull; HTTP checks of repository URLs; any real-data analysis. Cited from the 2026-12-18 audit (C). |

### Uncertainty register

| Statement | Tag | Why |
|---|---|---|
| Whether the original ~60% -> 4.3% P. ovale incident would have been caught by the current guard | A | V-01: the guard compares one read to itself; the incident predates this code. Not testable without real plates. |
| Oligonucleotide orientation of the Pm/Po assays and hence the co-detection premise | A | Flagged unresolved by the authors (`CHANGELOG.md:56-60`, README:521-523). Not assessed by this audit. |
| Real-data statements (2160 matched wells, ICC values, 29 vs 69 Po positives, 165/701 undetermined, 9/18 non-independent replicates) | C | Plates are absent; none re-computed here. |
| Content/privacy of `data/sample_sheet.xlsx` | A | Not opened for this audit beyond what tests/docs state. |
| GitHub/GHCR reachability of the two owner URLs | C | Not re-checked this session. |
| Whether the `--param` params-block claim holds on older Nextflow | A | Executed only on 26.04.1; README may be right for an older version. |
| Third-party package landscape (qPCR analysis tools, RDML parsers) | A | Not surveyed here; recommendations name no external package as suitable. |
