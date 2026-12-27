# cqgate: package overview

A general-purpose, FAIR-oriented, MIQE-informed qPCR analysis package, named `cqgate` (formerly called `qpkg`). *MIQE-informed* means the checks and the
evidence checklist follow the guideline's topics; nothing here certifies or claims compliance.

The package is specified in a [design document](project-record/package-design/report.md) (a dated record).
The analysis method is described in [methods.md](methods.md). Its central rule: **QC is consumed,
not reported.** Calling accepts only observations that have passed a gate, so a failed plate x target produces no
positive or negative calls, only `withheld` ones and a re-run list. The gate is built (`cqgate gate`); calling is not. This repository's legacy
scripts do not do it either (see the [legacy banner](../README.md#legacy-pipeline-frozen)).

## Status

Merged: Phase 0 (skeleton, synthetic fixture, oracle), Phase 1 (contracts, configuration, ingest, layout), the
decoupling of the engine from study-specific values and controls, the Phase 2 rule contracts, export integrity checks,
a second (gene-expression) fixture kind, the per-plate verdict table (`cqgate qc`), and the gate (`cqgate gate`, `cqgate override add`). Calling and quantification are not built.

| Exists and works | Scheduled (raises `NotImplementedInPhase`) |
|---|---|
| `cqgate validate`: schema and cross-field validation of a config set, every violation listed | `call`, `run` (Phase 2) |
| `cqgate plan compile`: neutral plan (`neutral-0.1` / `0.2`) to a config set, defaults reported | `report`, `export`, `import`, `compare-legacy`, `miqe` (Phase 3) |
| `cqgate ingest`: QuantStudio xlsx to validated observations, wells, audit, reconciliation, plates table and `run_manifest.json` | plugin discovery, `generic_csv` |
| `cqgate qc EXP --in DIR`: `verdicts.csv`, `ipc_flags.csv` and `curve_fits.csv` of an ingested run; `cqgate gate` then decides what is withheld | a required check with no data is `not_evaluable` |
| `cqgate schema emit` / `check`; `cqgate fixture generate` / `verify` | |
| `cqgate gate` and `cqgate override add`: gate decisions, re-run list and hash-bound overrides, from a folder's `observations.csv` and `verdicts.csv` | |
| `examples/`: a neutral two-target config set and one worked study example | |

The Phase 2 rule vocabulary is specified in [phase2-rule-contracts.md](phase2-rule-contracts.md); `validate` refuses the extensions that
are not executable yet. [methods.md](methods.md#qc-checks-s3-partly-implemented) lists the checks `cqgate qc` runs;
gate and calling rules are accepted but not run. Both `experiment.yaml` and a neutral plan must name their `analysis.pipelines` (section 10 there).

In `tests/regression`, converted tests carry `@converted`; the rest are strict xfails naming their phase.

## Ingest in brief

`config.local.yaml` beside `experiment.yaml` names `data_root`; it holds local paths only and is not part of the
resolved-config hash. The export dialect (sheet, column headers, preamble label, status vocabulary, task names) is
`src/cqgate/io/adapters/quantstudio_xlsx.yaml`, overridable per plate through `plates.csv` `adapter_options`. The status
column is read twice, the second time straight from the worksheet XML, and any difference aborts (exit 2). A plate-map
or specimen mismatch writes the reconciliation table and the manifest, no observations, and exits 6.

The export is also checked against the configuration, and any disagreement aborts (exit 2) with the manifest written,
and `ingest_audit.csv` for the plates that could be read: the preamble's experiment name against the plates table's
optional `experiment_name`, the exported standard Quantity against the layout within the assay's
`standards.quantity_rel_tolerance` (from the plan or its profile; no engine value, absent means an error naming the
key), the Reporter against the assay's, and any non-omitted Cq above the instrument's `n_cycles`. Two plates whose
export files are identical also abort; two plate rows naming one workbook are a config error. An undeclared
`experiment_name` or an export without a Quantity or Reporter column does not abort, but is warned on stderr and
recorded in the audit. An `--out` where ingest would overwrite a file the experiment reads, or that holds a `plates.csv`
no earlier run's manifest lists, is refused. Rows with no sample, target and task are skipped and listed in the audit.
`plates.csv` in the output is the plates table with all its columns, written with the manifest, including after these
aborts. `cqgate ingest` reports "QC not performed (Phase 2
not run)" on stderr and in the manifest notes: exit 0 is not a pass.

## Acceptance values: none in the engine

The plan states the assay's acceptance values and consequences, or names the shipped profile
`"profile": "starter"` (`src/cqgate/config/profile_starter.yaml`: example values, to be confirmed per assay); a key
the plan states wins. `plan_compile_report.json` marks each value `plan`, `profile`, `default` (an engine value from
`src/cqgate/config/plan_defaults.yaml`, never a numeric acceptance value) or `derived` (computed, or merged from more
than one of these), and records the profile's sha256. A value that a required check needs and nobody states is an
error naming the key. Without a low-level limit there is no low-level tier; without `standards` there
are no standard wells, curve checks or dispersion check.

Required checks are derived from the control wells the layouts hold, with a warning for each one left out. A check
listed in `required_checks`, or held for only some targets, must have its wells for every plate x target it applies
to (`validate`).

A lab with another plate or control set overrides the built-in block template in `layout.block_template` (cell
positions and sample names, merged key by key) and may add control roles of its own. Control sample names default to
`<role>_<target>`; the starter profile supplies the `NTC_`/`ExB_`/`Pos_`/`Neg_Ctl` set. A control role that no required
check reads is warned about. `task_hint: null` in a plan's `control_roles` drops that role's instrument task check. `rules.low_level_cq_min_exclusive: null` switches a profile's low-level tier off.
`plate_failure_consequence` is `withhold_calls_for_plate_target`, `review` or `none`; per-check `checks` entries and
`expectation_rows` with an `on_fail` (the plan's or the profile's) win over it. A check and the analyte rows it evaluates
(for `ipc_matrix_control`, the `negative_matrix` x `internal_control` row) must state the same `on_fail`, or the plan is
rejected; `curve_fit` and `replicate_dispersion` evaluate no row.

Examples: `examples/generic-detection` and the worked example `examples/plasmodium-18s-detection`.

## Layout

```
src/cqgate/          the package;        _identity.py holds every identity constant
src/cqgate/schemas/  committed *.schema.json (generated: cqgate schema emit)
fixtures/synthetic/  generators, derivations, the independent oracle, committed variants/ (all synthetic)
tests/{unit,contract,schema,golden,oracle,regression,realdata}/   new tiers; tests/test_*.py are the legacy suite
scripts/             rename_package.py, fetch_specs.py
miqe_items scaffold  src/cqgate/miqe_items.yaml (empty; item_list_verified: false)
```

The legacy tree (`bin/`, `modules/`, `main.nf`, `conf/`) is unchanged and frozen.

## The synthetic fixture

Everything under `fixtures/synthetic/` is simulated. See `fixtures/synthetic/README.md`. The oracle reads the exported
plate workbooks and applies the rules of the design in plain pandas; on `syn-core` it reproduces the generator's ground
truth exactly (252 calls: 48 withheld, 161 negative, 30 positive, 13 invalid). The package must later agree with the
oracle, and both with the ground truth.

The variant `syn-rtq-rel` is a second kind of experiment (RT-qPCR gene expression, 384-well, a custom `no_rt` control,
no standards or internal control). The package ingests it; its relative-expression ground truth is test data only, since
`relative_quantification` is not built.

## Phase 0 completion criteria (design 9.2) and what verifies each

| | Criterion | Verified by |
|---|---|---|
| (a) | CI green on all jobs | `.github/workflows/ci.yml`: `lint`, `tests` (Python 3.11 and the newest stable), `legacy-baseline`, `rename-dry-run`; evidenced by the PR's checks |
| (b) | `cqgate fixture verify` regenerates all variants byte-identically | CI step `cqgate fixture verify`; `tests/oracle::test_regeneration_is_byte_identical_to_the_committed_fixture[<variant>]` (CSV/JSON compared byte for byte; plate workbooks by a digest of their cell values, since zip containers embed timestamps); `test_generation_is_deterministic_under_a_seed_override` |
| (c) | the oracle's `calls.csv` on `syn-core` equals `expected_calls_plan_v21.csv` after the documented mapping (252 rows: 48 withheld, 161 negative, 30 positive, 13 invalid) | `tests/oracle::test_oracle_on_syn_core_equals_plan_v21_after_documented_mapping`, `test_oracle_agrees_with_ground_truth[<variant>]`; the mapping is written in `fixtures/synthetic/README.md` |
| (d) | every test id of 8.3-8.5 exists, is collected and fails as `xfail(strict)` | `tests/contract/test_acceptance_registry.py` (id list, strict marker); pytest itself (`xfail_strict`, `raises=NotImplementedError`) |
| (e) | the legacy 75 tests still pass, unchanged | CI job `legacy-baseline` (exactly 75 passed); `tests/contract::test_legacy_code_and_identity_metadata_untouched` fails if a legacy test, `bin/`, `modules/` or `main.nf` changes |
| (f) | `rename-dry-run` passes | CI job `rename-dry-run` (renames a copy, installs it, runs the fast tiers under the new name); `tests/unit/test_scripts.py` |
| (g) | `git grep` for the legacy design seed finds it only in the fixture generator/plan and legacy files | `tests/contract::test_seed_literal_only_in_fixture_generator_and_legacy_files` |

Design follow-up: the completion criteria of design 9.3 and 9.4 name tests that need a command or output of a later
phase (`cqgate run`, `report.md`, `figure_data.csv`). Each acceptance stub is tagged with the phase in which its
prerequisite first exists, and a test that also checks a later output is split in two, so some tags differ from
9.3/9.4 until the design is revised.

Not tests: the README banner and the documentation corrections are reviewed by reading; the legacy suite itself
includes one case that reads the tracked legacy sample sheet (`tests/test_sample_sheet.py`); no package test does.

## Design follow-ups found in Phase 1

The design document is not edited; these are recorded for its next revision.

- **T-META is narrower than design 8.5 until F9 is decided.** The Phase 1 test covers this package's own metadata
  only (`pyproject.toml`, `_identity`, the installed version and the referenced licence file). The rest of 8.5
  (version, licence, repository URL and citation agreeing with `CITATION.cff`, `LICENSE` and the docs) is carried by
  the Phase 5 stub `test_T_META_legacy_metadata_agrees`, a strict xfail that fails today because they disagree.
- `plan.layout.sample_slots_per_plate` and `sample_replicates_per_target` are per-plate defaults. A plate that omits
  `slots` or `replicates` inherits them; a different explicit value overrides with a warning. A layout key is "unused",
  and an error, when every plate gives a different value; a plate repeating the default does not override it.
- Experiment `design` gains `join_key`, `id_rule` and `seed` (the tests of 8.4/8.5 need them; 2.1 lists none).
- A status of amplified without a Cq, and a Cq without a status, are not in the 2.5 table; both are `undetermined`
  with the reason recorded.
- Specimen reconciliation (4.2) states no consequence; a listed specimen without wells, or a sample well of an
  unlisted specimen, aborts like a plate-map mismatch.
- Schemas beyond section 2: `rules`, `layout`, `plan`, `assignment`, `ingest_audit`, `plate_map_validation`,
  `specimen_reconciliation`, `plan_compile_report`. The lab-metadata schema stays in Phase 3.
- 3.2 places `config` below `layout` and `qc`, so layout expansion is passed into the loader and compiler by `cli`, and
  the registered check ids live in `model`.
- The well table gains `slot`; the manifest's `git_dirty` is nullable (unknown outside a git checkout); `start_run`
  takes no `rules` argument, since the experiment carries them.
- `qc.well_state` takes the adapter's vocabulary; it has no vendor fallback.
- `generic_csv` and plugin discovery have no phase in section 9 and are not built; they are tagged Phase 3.
- 7.1 says every command accepts `--out`; `validate` writes nothing and takes none.

## Known follow-ups

- A plan names an export's experiment only through the optional per-plate `experiment_name`; without it the name is
  recorded in `ingest_audit.csv` as `undeclared`, warned on stderr and not compared, so two swapped exports of one study
  are not rejected.
