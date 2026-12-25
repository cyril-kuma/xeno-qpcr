# Decision record

Choices made by the project owner on 2026-12-25 after reading the four reports in this directory. This is a point-in-time record. Each item is a choice, not a specification; the design report remains the place for detail.

## Wet-lab calls (all recommended options adopted)

| Q | Call |
|---|---|
| Q1 (A) | The plates in `data/plates` were run with the older `primers.xlsx` / `.docx` conditions. v2.1 is the planned re-run. |
| Q2 (A) | The paper claim is abdominal infection prevalence. |
| Q3 (A) | Positive cut-off is Ct <= 40, with a labelled low-level tier at 38-40. |
| Q4 (A) | Singlicate and replicate wells are both supported. Dispersion QC applies when n >= 2. |
| Q5 (A) | A per-(control role, target) expectation matrix, with configurable IPC scope. |
| Q6 (A) | A failed plate x target withholds its calls and lists them for re-run. Override only with a written reason. |
| Q7 (A) | The bench supplies all ten missing MIQE metadata items before the next analysis release. |
| Q8 (A) | The synthetic dataset is the regression fixture, extended with 384-well and duplicate-sample layouts. |
| Q9 (A) | The neutral plan is the working draft that the project owner edits. |

## Landscape calls (all recommended options adopted)

- Python-first core, with R interoperability through RDML and CSV.
- Concepts and specifications only: no code is copied from other projects until ownership is resolved (see F9).
- Core scope is detection plus standard-curve / absolute quantification plus QC. Relative quantification is optional.
- Own Cq estimation is a later-phase cross-check beside the vendor Cq.
- Read RDML 1.1-1.4 and RDES. Write RDES and RDML v1.3.
- MIQE 2.0 is the checklist edition.
- `rea` gets no second look (it was assessed and not run).

## Design calls (recommended options adopted)

- Name: chosen from the audit's list, or another, after clearance checks, by the end of Phase 2. The placeholder `qpkg` is used until then.
- The MIT licence applies only once F9 is settled.
- Replicate dispersion and the IPC matrix-control check are listed for review. Other QC failures withhold calls.
- The project owner or the bench supplies the MIQE 2.0 article text before Phase 4.
- The bench confirms the acceptance defaults before the first real run.
- Phases 0-1 are built in this repository, on a branch.
- Legacy scripts are frozen with a warning banner.

## Status

Phase 0 landed as PR #1 (`feat: add qpkg Phase 0 skeleton, synthetic fixture and oracle`).

## Open decisions (NOT resolved)

- **F1 - How plate data ships for reproducibility.** The 60 QuantStudio exports named in `conf/params.yaml` are not in the repository (`data/` tracks only `sample_sheet.xlsx`; `.gitignore` ignores `data/plates`), while README text says they ship. Options recorded by the 2026-12-18 audit: (a) ship in-repo; (b) archive externally with a DOI and document retrieval; (c) document that data is supplied separately. The choice gates the FAIR data track and the golden-output test strategy.
- **F9 - Canonical repository home, ownership lineage, and licence.** `nextflow.config` and `CITATION.cff` name `stephenatetteh/xeno-qpcr`; `LICENSE` names "Cyril Kuma"; `git log` shows two squashed commits by Cyril Kuma. The audit recorded the former URL as 404 and the latter as reachable. The choice gates every citation/metadata/container fix, the package's identity, the DOI/archive owner, whether lineage/fork history must be recorded, and when the MIT licence can be applied to the new package. See the audit and design reports for the options as stated there.
