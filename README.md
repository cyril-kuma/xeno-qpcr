# xeno-qpcr

This repository holds **`qpkg`** (working name), a standalone qPCR analysis package that assumes no particular
organism, assay or specimen type, together with the frozen [legacy pipeline](#legacy-pipeline-frozen) it is replacing.
The *Plasmodium falciparum* / *Anopheles gambiae* blood-meal study that the repository started with is now only a
worked example and test case.

`qpkg` is designed to be MIQE-informed and FAIR-oriented: targets, controls, acceptance values and the supported claim
are configuration, inputs are checked against that configuration, and runs are recorded with hashes and versions. No
compliance with either guideline is claimed. The MIQE 2.0 item list is not yet verified, no checklist is produced, and
the licence, repository home and persistent identifier of the package are still open.

## Status

**`qpkg` cannot yet tell you whether a sample is positive.** It validates a configuration, reads and checks plate
exports, and writes per-plate QC verdicts (`qpkg qc`). Nothing is withheld or called yet: the gate, calling and
quantification are still being built (Phase 2), as are the curve-fit and replicate-dispersion checks.

| Works now | Not yet |
|---|---|
| `qpkg validate`: schema and cross-file checks of a configuration set | `gate`, `call`, `run`, `override` (Phase 2) |
| `qpkg plan compile`: one neutral plan to a configuration set | `report`, `export`, `import`, `compare-legacy`, `miqe` (Phase 3) |
| `qpkg ingest`: QuantStudio xlsx to observations, wells, audit, reconciliation and run manifest | RDML, RDES and generic CSV input |
| `qpkg qc`: control, standards-completeness and specificity (declared composition) verdicts, internal-control flags | curve fit, replicate dispersion and vendor cross-check (a required one is `not_evaluable`) |
| `qpkg schema emit` / `check`, `qpkg fixture generate` / `verify` | [some rule-contract extensions](docs/methods.md#configuration-s0-implemented), which `validate` refuses |

An `ingest` that exits 0 means the files were read and match the design, **not** that the data passed QC.

How the analysis works, stage by stage: [docs/methods.md](docs/methods.md). More detail:
[package overview](docs/package-overview.md), [Phase 2 rule contracts](docs/phase2-rule-contracts.md).

## Install

Python 3.11 or later, from a source checkout:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e .            # add ".[dev]" to run the tests
```

## Quick start

No real data is needed. This uses the two-target example and generates its synthetic plate exports:

```bash
qpkg validate examples/generic-detection/experiment.yaml
qpkg fixture generate --variant syn-generic --out /tmp/qpkg-fixture
echo "data_root: /tmp/qpkg-fixture/syn-generic/plates" > examples/generic-detection/config.local.yaml
qpkg ingest examples/generic-detection/experiment.yaml --out /tmp/qpkg-ingest
qpkg qc examples/generic-detection/experiment.yaml --in /tmp/qpkg-ingest
```

`qc` writes `verdicts.csv` and `ipc_flags.csv` beside the ingest outputs. Read the verdicts: exit 0 means they were
written, not that every check passed.

For your own assay, start from an example's `neutral_plan.json` and compile it with
`qpkg plan compile PLAN --out DIR`. The starter profile's acceptance values are examples; confirm each one.

Examples: [generic detection](examples/generic-detection/README.md) and the
[*Plasmodium* 18S worked example](examples/plasmodium-18s-detection/README.md), both synthetic.

## Repository layout

```
src/qpkg/             the package
examples/             two synthetic configuration sets
fixtures/synthetic/   synthetic data generators and an independent oracle
tests/                package tests in sub-directories; tests/test_*.py are the legacy suite
docs/                 methods, overview, rule contracts, legacy references, dated project record
main.nf, modules/, bin/, conf/    the frozen legacy pipeline
```

---

## Legacy pipeline (frozen)

> **Legacy pipeline: frozen. Results from these scripts are not reportable.**
> In this pipeline QC is *reported, not enforced*: a plate x target that fails its
> controls or its standard curve still produces positive and negative calls
> downstream, and the report does not withhold them. Several outputs also carry
> constants of the original study (see [Known defects](#known-defects-recorded-not-fixed)).
> The scripts under `bin/`, `modules/` and `main.nf` are not being patched; `qpkg` is their
> replacement.

It detects *Plasmodium* DNA in blood-fed *Anopheles gambiae* sensu lato by singleplex 18S rRNA TaqMan qPCR (*P.
falciparum*, *P. malariae*, *P. ovale*), from QuantStudio exports and one sample sheet through plate-map and control
checks to prevalence estimates. **Version 1.1.0.** Requires Nextflow 25.10 or later with the strict syntax parser.

```bash
# the study's run: every parameter pinned in one file (needs data/plates/, which is not in the repository)
NXF_SYNTAX_PARSER=v2 nextflow run main.nf -params-file conf/params.yaml -profile conda

# the whole workflow on a two-plate synthetic fixture
NXF_SYNTAX_PARSER=v2 nextflow run main.nf -profile test

# the legacy suite (75 cases)
python3 -m pytest tests/test_*.py -q
```

Its calling rule differs from the package's: positive at Cq <= 38 (Pm also needs Cq Conf >= 0.50), a separate `trace`
state up to 40, and *P. ovale* never called positive alongside *P. falciparum*. A positive means *Plasmodium* DNA was
present in a whole mosquito; it is neither a sporozoite rate nor a parasitaemia.

Stage-by-stage reference, reasoning, study results, open publication tasks and Nextflow notes:
[docs/Workflow.md](docs/Workflow.md). Plate design: [docs/Assay_design.md](docs/Assay_design.md).

## Known defects (recorded, not fixed)

These were found by an audit of this repository and are recorded here rather
than patched, because the legacy scripts are frozen (decision D-P0). Each is
covered by a regression test that the replacement package must pass.

- **QC is reported, not enforced (S-01).** Calls on a failed plate x target are
  still emitted.
- **`clean` without evidence (S-02).** The specificity verdict can read `clean`
  although no validation plate evidences it.
- **Curve QC needs the vendor's statistics (S-03).** Exports without the
  `Y-Intercept`, `R(superscript 2)`, `Slope` or `Efficiency` columns break it.
- **Three definitions of "amplified" (S-04).** A well the instrument called
  `No Amp` that still carries a Cq is treated differently by calling, control
  QC and specificity.
- **Hard-coded seed and prose (S-05).** `bin/randomisation_check.py` writes
  `randomisation_seed_recorded = 20261001` for any allocation, and
  `bin/make_report.py` prints "Six specimens were aliquoted onto a second plate"
  and a whole-mosquito disclaimer whatever the data contain.
- **Stale documentation (D-01, D-02, D-04, D-06).** Test counts, CI claims,
  the `--param` merge note and the word "MIQE" were out of date or over-claimed;
  MIQE informs the checks, it does not certify them. Still uncorrected, because
  these files are frozen or wait on open decisions: the `--param` comment in
  `nextflow.config`, the "MIQE" wording in `CITATION.cff`, and the `.gitignore`
  comment about shipping specimen data.
