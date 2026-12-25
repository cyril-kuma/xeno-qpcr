# qpkg (working name): package overview

A general-purpose, FAIR-oriented, MIQE-informed qPCR analysis package. *MIQE-informed* means the checks and the
evidence checklist follow the guideline's topics; nothing here certifies or claims compliance.

The package is specified in a design document (not part of this repository). Its central rule: **QC is consumed,
not reported.** Calling accepts only observations that have passed a gate, so a failed plate x target produces no
positive or negative calls, only `withheld` ones and a re-run list. This repository's legacy scripts do not do that
(see the banner in `README.md`).

## Status: Phase 0 (foundation and oracle)

| Exists and works | Scheduled (raises `NotImplementedInPhase`) |
|---|---|
| `qpkg schema emit`: the 13 JSON Schemas of the data model, committed in `src/qpkg/schemas/` | `validate`, `plan compile`, `ingest` (Phase 1) |
| `qpkg fixture generate` / `verify`: nine synthetic variants, ground truth, independent oracle | `qc`, `gate`, `call`, `run`, `override` (Phase 2) |
| Package skeleton with the module layout and dependency direction of the design | `report`, `export`, `import`, `compare-legacy`, `miqe` (Phase 3) |
| A red acceptance suite: every test id of the design as a strict-xfail stub | |

Run `pytest`: the new tiers pass, `tests/regression` reports every acceptance stub as an expected failure (`xfail`), each because the entry
point it calls says which phase implements it.

## Layout

```
src/qpkg/            package skeleton; _identity.py holds every identity constant
src/qpkg/schemas/    committed *.schema.json (generated: qpkg schema emit)
fixtures/synthetic/  generators, derivations, the independent oracle, committed variants/ (all synthetic)
tests/{unit,contract,schema,golden,oracle,regression,realdata}/   new tiers; tests/test_*.py are the legacy suite
scripts/             rename_package.py, fetch_specs.py
miqe_items scaffold  src/qpkg/miqe_items.yaml (empty; item_list_verified: false)
```

The legacy tree (`bin/`, `modules/`, `main.nf`, `conf/`) is unchanged and frozen.

## The synthetic fixture

Everything under `fixtures/synthetic/` is simulated. See `fixtures/synthetic/README.md`. The oracle reads the exported
plate workbooks and applies the rules of the design in plain pandas; on `syn-core` it reproduces the generator's ground
truth exactly (252 calls: 48 withheld, 161 negative, 30 positive, 13 invalid). The package must later agree with the
oracle, and both with the ground truth.

## Phase 0 completion criteria (design 9.2) and what verifies each

| | Criterion | Verified by |
|---|---|---|
| (a) | CI green on all jobs | `.github/workflows/ci.yml`: `lint`, `tests` (Python 3.11 and the newest stable), `legacy-baseline`, `rename-dry-run`; evidenced by the PR's checks |
| (b) | `qpkg fixture verify` regenerates all variants byte-identically | CI step `qpkg fixture verify`; `tests/oracle::test_regeneration_is_byte_identical_to_the_committed_fixture[<variant>]` (CSV/JSON compared byte for byte; plate workbooks by a digest of their cell values, since zip containers embed timestamps); `test_generation_is_deterministic_under_a_seed_override` |
| (c) | the oracle's `calls.csv` on `syn-core` equals `expected_calls_plan_v21.csv` after the documented mapping (252 rows: 48 withheld, 161 negative, 30 positive, 13 invalid) | `tests/oracle::test_oracle_on_syn_core_equals_plan_v21_after_documented_mapping`, `test_oracle_agrees_with_ground_truth[<variant>]`; the mapping is written in `fixtures/synthetic/README.md` |
| (d) | every test id of 8.3-8.5 exists, is collected and fails as `xfail(strict)` | `tests/contract/test_acceptance_registry.py` (id list, strict marker); pytest itself (`xfail_strict`, `raises=NotImplementedError`) |
| (e) | the legacy 75 tests still pass, unchanged | CI job `legacy-baseline` (exactly 75 passed); `tests/contract::test_legacy_code_and_identity_metadata_untouched` fails if a legacy test, `bin/`, `modules/` or `main.nf` changes |
| (f) | `rename-dry-run` passes | CI job `rename-dry-run` (renames a copy, installs it, runs the fast tiers under the new name); `tests/unit/test_scripts.py` |
| (g) | `git grep` for the legacy design seed finds it only in the fixture generator/plan and legacy files | `tests/contract::test_seed_literal_only_in_fixture_generator_and_legacy_files` |

Design follow-up: the completion criteria of design 9.3 and 9.4 name tests that need a command or output of a later
phase (`qpkg run`, `report.md`, `figure_data.csv`). Each acceptance stub is tagged with the phase in which its
prerequisite first exists, and a test that also checks a later output is split in two, so some tags differ from
9.3/9.4 until the design is revised.

Not tests: the README banner and the documentation corrections are reviewed by reading; the legacy suite itself
includes one case that reads the tracked legacy sample sheet (`tests/test_sample_sheet.py`); no package test does.
