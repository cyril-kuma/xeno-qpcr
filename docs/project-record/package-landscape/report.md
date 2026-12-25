# qPCR analysis-package landscape: what to learn from tidyqpcr and its peers, for the xeno-qpcr generalisation

- **Task:** qpcr-landscape-rea (scout; written report, no implementation) | **Date:** 2026-12-25
- **Worktree:** xeno-qpcr @ 20d9b62, untouched. No repository files were modified; all clones live under `/tmp/fm-qpcr-landscape-rea/`.
- **Companion:** `report.html` (same content, review layout) next to this file.
- **Evidence tags:** **V** read in the cloned source at the cited path | **W** fetched from a public registry/API this session | **X** executed here | **C** cited from the earlier xeno-qpcr audit (`data/qpcr-lavish-audit/report.md`, not re-run) | **A** assumption.
- **Not legal advice.** Licence statements are what each repository's own files say (V); the captain's own licence is unresolved (F9) and is not resolved here.

---

## 1 Executive summary

**Question.** What do existing open-source qPCR analysis packages do well and badly, so the new general-purpose, FAIR, MIQE-informed package (the xeno-qpcr generalisation) can adopt the right ideas, avoid the wrong ones, and differ where it matters?

**Answer in five lines.**

1. **rea was not run, on purpose.** Host Node (22.22.1) is below rea's required range; rea inspects compiled/JS/mobile artefacts, not R or Python source; its `setup`/`mcp` paths write into `~/.claude*`; its install pulls a 208 MB package and 44 runtime npm dependencies. The same analysis was done by reading source (Section 2). Nothing was installed.
2. **The landscape is mature for relative quantification and thin for everything xeno-qpcr already cares about.** Eighteen qPCR-related repositories were cloned and read, plus rea itself (Section 3). ΔCq/ΔΔCq, reference-gene selection, plots and RDML import are well covered. **Well-level flags and exclusions exist (HTqPCR categories, RDML `excl`, rdmlpython exclusions, `qpcr` filters), but no surveyed package turns a plate- or target-level control failure into exclusion of that plate's results, none has an evidence-aware specificity verdict, design reconciliation or replicate-independence test, and none writes an input-hashed run manifest** (the nearest are HTqPCR's `CtHistory` and Qupid's session log; grep evidence, Section 7). That is the new package's differentiator.
3. **Two standards give the new package its spine:** RDML (MIT-licensed schema, v1.0-1.3 REC, v1.4 CR; MIT Python library) and its simple spreadsheet sibling RDES. Their `sample type` vocabulary (`unkn ntc nac std ntp nrt pos opt`), per-reaction `excl` reason strings and per-target `cq/N0/Ncopy/ampEff/corrCq` fields map almost one-to-one onto the audit's FT-01/FT-04/FT-05/FT-10 (Sections 4.3, 8).
4. **Licence reality shapes the build.** Permissive and reusable with notice: tidyqpcr (Apache-2.0), RDML R package, rdmlpython, rdml-schema (MIT), qPCRtools (MIT), eleven (BSD). **Copyleft, concept-only (clean-room): pcr, qpcR, chipPCR, nondetects, MBmca, qpcrnlme, qpcr/Qupid, rdml-tools, zqfang/QPCR (GPL family), ReadqPCR/NormqPCR (LGPL-3), HTqPCR (Artistic-2.0)** (Section 9).
5. **Maintenance is uneven and the "well-regarded" signal is weaker than reputation suggests.** tidyqpcr has had no commit to `R/` since 2022-06-08 and is not on CRAN (CRAN page 404) although its README shows a CRAN badge; pcr was archived on CRAN 2025-11-07; chipPCR's last commit is 2021-02-27; qpcR was returned to CRAN in 2025 after what its NEWS describes as reactivation (Section 3).

**What this report recommends (detail in Sections 8-11).** Keep the audit's Option B (Python-first core, Nextflow optional). Add three things the landscape tells us to: (a) make **RDML/RDES the interchange backbone** and depend on, rather than rewrite, the MIT `rdmlpython` for RDML I/O; (b) borrow tidyqpcr's **rowkey/colkey plate-authoring idiom and reserved-column well table**, but add typed well states and validated joins, which tidyqpcr lacks; (c) treat **non-detects as censored data, not as NA/40**, and keep a per-well **reason-string** (RDML `excl`) as the QC-verdict carrier. Do **not** compete on ΔΔCq plotting; offer relative quantification as an optional module implemented clean-room, with efficiency correction.

**Seven questions need the captain (Section 12):** implementation language/dependency stance, copy-vs-clean-room policy, quantification scope, own-Cq-estimator timing, RDML target version, MIQE edition, and whether rea deserves a later isolated trial.

---

## 2 Step 1: rea, safety and capability assessment (before anything was run)

### 2.1 What rea is (V)

`morluto/rea` ("REA: Reverse Engineer Anything"), MIT, TypeScript/Node, npm package `rea-agents` 7.1.0 (`package.json`), reviewed at `main@5193c28` (2026-12-25). It exposes reverse-engineering workflows to an agent over MCP and a CLI: native binaries through Hopper/Ghidra/IDA, JavaScript/Electron bundles, .NET, Android/APK, firmware, `.pyc`, PyInstaller executables, **Python wheels (metadata and ZIP/RECORD checks only)**, network captures, and runtime instrumentation (Frida, GDB, Rizin). (`README.md`, `docs/reference/supported-targets.md`.)

GitHub shows 510,293 stars and 121,357 forks (W, `gh-axi repo view morluto/rea`). For a project whose first commit date I did not establish, these numbers are unusually large; I treat them as an observation and **not** as a trust signal, as the brief asked.

### 2.2 Evidence for the decision not to run it

| # | Fact | Evidence | Consequence |
|---|---|---|---|
| R1 | Needs Node `^22.23.4 \|\| ^24.22.1 \|\| >=26.12.1`. Host `node --version` = **v22.22.1**. | `package.json` `engines`; `docs/reference/supported-targets.md` line 3; run: `node --version` (X) | Cannot run on this host without installing another Node, which the brief forbids. |
| R2 | Targets are built artefacts, not source. Supported list: binaries, JS/Electron bundles, .NET, APK, firmware, captures, PyInstaller, `.whl`, etc. There is **no R or Python source semantic analysis**; the wheel reader returns tags, METADATA, entry points and RECORD digests. | `docs/reference/supported-targets.md` target table (lines ~100-182) (V) | tidyqpcr (R source) and the other packages are already human-readable; rea adds no analytical value there. |
| R3 | `setup` and MCP registration write global agent state: "writes `mcpServers.rea` in `~/.claude.json` and installs the bundled skill under `~/.claude/skills`", affecting every project. | `docs/getting-started/installation.md` ~486-490 (V) | These are the user's global agent configuration, so a registration would affect every agent session on this account, including the operator's own. Never run `setup`/`mcp`. |
| R4 | Network behaviour: a detached update check against `registry.npmjs.org` (24 h refresh, 10 s timeout); optional features (IDA Free cloud decompiler, browser/network workflows, Hopper download) reach out. Opt-in HTTP MCP is "plain HTTP without TLS or client authentication". | `src/cli/updateNotice.ts` (constants `REFRESH_INTERVAL_MS`, `DEFAULT_REGISTRY`); `SECURITY.md` "Security boundary"; `src/application/HopperDownload.ts` listed by grep of `fetch(` (V) | Needs network allow-listing to run safely. |
| R5 | "REA is not a general-purpose sandbox... run with the host process's permissions"; hostile targets need "an appropriately isolated account, VM or restricted environment". Runtime workflows "can deliberately execute code, attach to processes, make network requests". | `SECURITY.md` "Security boundary", "Limits and caller responsibilities" (V) | It ships no isolation of its own; isolation is the caller's job. |
| R6 | Heavy supply chain: npm tarball unpacked size **208,246,571 bytes**; 44 runtime dependencies plus optional `frida`; 263 npm scripts; `prepare`/`prepack` scripts; five git submodules (jadx-headless-mcp, binwalk, unblob, ghidra-nativeaot, wakaru). Maintainer on npm: `morluto`. | `npm view rea-agents@7.1.0` (W); `package.json`; `.gitmodules` (V) | Installing means fetching and trusting a large third-party tree. |
| R7 | `install.sh` installs globally with `npm install --global --prefix $HOME/.local` and then starts `rea setup`; the README's `npx rea-agents setup` is a fetch-and-run path. | `install.sh`; `README.md` "Get started" (V) | Both are the global-install/curl-pipe class the brief prohibits. |
| R8 | No telemetry SDK found. A grep for `telemetry\|posthog\|mixpanel\|sentry` across `src`, `scripts`, `package.json` returned only unrelated substrings (e.g. `procfsEntryVanished`). | grep (X); the update check in R4 is the one network call I found by this method | Not proof of absence; I did not audit all 263 scripts or the full dependency tree. |

### 2.3 Capability assessment

- **Strong:** structured Evidence outputs with stated limits; many static readers that "do not run the target"; documented threat model. These are good ideas for the new package's own provenance/limits reporting (concept only; see Section 8, "evidence with limits").
- **Weak for this task:** none of the first-class target types is an R/Python scientific package. At best its JavaScript analysis could inspect the **client bundle of a web tool** (for example `rdml-tools/client`), but that bundle's un-minified source is already in the clone.
- **Safety verdict:** *cannot be run safely here as supplied.* Isolation would need a container or VM with no network, a read-only target mount, and a newer Node. Docker is present on this host and its daemon answers (`docker ps` returned an empty container list, X), so a container trial is technically possible, but it would answer no question this task asks.

### 2.4 Decision

**rea was not installed or run.** I did not run `npx rea-agents`, `install.sh`, `npm install`, `setup` or `mcp`, and I did not pull a container image. The analysis in the rest of this report is therefore **manual source reading**, which is what the brief prescribes when isolation is not warranted. I do not claim any finding "was produced by rea". If the captain wants a throwaway container trial later, that is Question Q7.

---

## 3 Step 2: survey, what exists and what state it is in

### 3.1 How candidates were chosen

By evidence, not memory: GitHub repository search through `gh-axi search repos` for `qpcr analysis`, `rdml`, `qpcr nextflow`, `real-time pcr analysis`, `qpcr python`, `delta delta ct` (W); the packages named in tidyqpcr's own README comparison table and `paper.md` (V); and registry checks of CRAN (`crandb.r-pkg.org`, `cran.r-project.org/web/packages/<pkg>`), Bioconductor (`git.bioconductor.org/packages/<pkg>`) and PyPI (W). Every package below was cloned (shallow) and read; anything I could not clone or confirm is listed in Section 3.4.

### 3.2 Inventory (all verified by cloning; SHAs are the commits read)

| Package | Repo / source | Lang | Licence (file) | Last commit read | Registry status (W) | Maintenance read |
|---|---|---|---|---|---|---|
| **tidyqpcr** | github.com/ropensci/tidyqpcr `0d3f62f` | R | Apache-2.0 (`LICENSE.md`, `CITATION.cff`; `DESCRIPTION` says "Apache License (>= 2)") | 2024-04-29 (merge); last change to `R/`: **2022-06-08** | **not on CRAN** (CRAN page 404, crandb `not_found`) although `README.md` shows a CRAN badge | Low activity; README "Status" still says "As of June 2022"; 61 stars |
| **RDML (R)** | github.com/PCRuniversum/RDML `a898512` | R (R6 classes) | MIT + file LICENSE | 2024-08-30 | CRAN 1.1 published 2025-07-23 (GitHub `DESCRIPTION` says 1.3: **version mismatch**) | Maintained intermittently; 21 stars |
| **rdmlpython** | github.com/RDML-consortium/rdmlpython `fce7a44` | Python | MIT | **2026-05-02** | PyPI `rdmlpython` 1.7.2 (2023-05-22); repo release notes show 2.0.x (**PyPI lags the repo**) | Most active qPCR repo found |
| **rdml-tools** | github.com/RDML-consortium/rdml-tools `0aaf86d` | JS + Python (Flask) | GPL-3 (`LICENSE`) | 2026-05-02 | n/a (web app) | Active with rdmlpython |
| **rdml-schema** | github.com/RDML-consortium/rdml-schema `e127cd0` | XSD/text | MIT | 2025-09-22 | n/a | Curates RDML v1.0-1.4 and RDES v1.0 |
| **pcr** | github.com/MahShaaban/pcr `0c5242c` | R | GPL-3 | 2024-07-15 | CRAN 1.2.2; **archived 2025-11-07 "as issues were not corrected despite reminders"** | Effectively unmaintained |
| **qpcR** | github.com/cran/qpcR `0ad07f2` (CRAN mirror) | R + C | GPL (>= 2) | 2025-06-10 | CRAN 1.4-2 (2025-06-10); NEWS: "fixed some issues so that the package gets reactivated on CRAN" | Revived, minimal; `pcrimport` removed |
| **chipPCR** | github.com/PCRuniversum/chipPCR `b7c751a` | R | GPL-3 | **2021-02-27** | CRAN 1.0-2 (2021-03-05) | Dormant (stable) |
| **HTqPCR** | git.bioconductor.org/packages/HTqPCR `67758db` | R (S4) | Artistic-2.0 | 2026-11-23 (devel version bump) | Bioconductor package page 200; version 1.69.0 (devel) | Kept building; **bump commits are not feature evidence** |
| **NormqPCR** | git.bioconductor.org/packages/NormqPCR `058ed26` | R (S4) | LGPL-3 | 2026-11-23 (bump) | Bioconductor | As above; `Depends: qpcR` |
| **ReadqPCR** | git.bioconductor.org/packages/ReadqPCR `b8095ad` | R (S4) | LGPL-3 | 2026-11-23 (bump) | Bioconductor | As above |
| **nondetects** | git.bioconductor.org/packages/nondetects `05e8250` | R | GPL-3 | 2026-11-23 (bump); `DESCRIPTION` Date 2025-05-21 | Bioconductor | Method package, small |
| **MBmca** | github.com/michbur/MBmca `def2bb5` | R | GPL (>= 2) | 2021-03-08 | CRAN 1.1-0 (2025-06-11) | Melting-curve analysis (secondary) |
| **qpcrnlme** | github.com/daniel-gerhard/qpcrnlme `409a07c` | R | GPL | **2014-08-27** | not on CRAN (crandb `not_found`) | Dormant; method code for Gerhard et al. 2014 |
| **qPCRtools** | github.com/lixiang117423/qPCRtools `02d8801` | R | MIT + file LICENSE | 2026-10-29 | CRAN 1.0.2 (2026-10-29); GitHub `DESCRIPTION` says 2.0.1 (**mismatch**) | Active; 18 stars |
| **qpcr (Python)** | github.com/NoahHenrikKleinschmidt/qpcr `4a0a66b` | Python | GPL-3 (`LICENSE`) | 2025-04-22 | PyPI `qpcr` 4.1.4 (2025-04-22); 29 stars | Slow but alive |
| **Qupid** | github.com/NoahHenrikKleinschmidt/Qupid `115e4dd` | Python/Streamlit | GPL-3 | 2023-02-13 | web app over `qpcr` | Wrapper |
| **eleven** | github.com/tdsmith/eleven `c79b7e7` | Python 2.7 | BSD | **2014-02-20** | PyPI 0.1.1 (2014-02-21) | Abandoned; useful as a concept |
| **zqfang/QPCR** | github.com/zqfang/QPCR `2fff705` | Python | none found in the clone root | 2020-02-06 | n/a | Scripts, not a package |

### 3.3 What the survey did NOT find

- **No Nextflow/Snakemake qPCR analysis pipeline.** `gh-axi search repos "nextflow pcr"` and `"qPCR pipeline snakemake"` returned 0 repositories (W). The nf-core pipeline index (168 pipelines, `nf-co.re/pipelines.json`, W) has one PCR-related entry, `stableexpression`, whose description is reference-gene discovery from RNA-seq/microarray datasets, **not** qPCR plate analysis. So the new package has no workflow-world peer to learn from; this is open ground.
- **No R or Python package surveyed ships an enforcing QC gate** (Section 7 evidence).
- **Commercial or closed tools** (instrument vendor software, LinRegPCR as a standalone program, Real-time PCR Miner, and others) were out of scope: only open-source code that could be read was assessed. The standalone LinRegPCR program's licence was **not** checked; only rdmlpython's MIT re-implementation was.

### 3.4 Candidates I could not use or verify

`pcrimport` (removed from qpcR 1.4-2 per NEWS); MIQE-specific checkers and web tools such as RDML-Tools' hosted instance were not exercised (read-only code review only). I did not verify any other qPCR web application beyond `rdml-tools` and `Qupid`.

---

## 4 Deep dive: tidyqpcr (read in full; 1,252 lines of R)

### 4.1 Identity and process (V)

rOpenSci package by Edward Wallace and Sam Haynes (Univ. Edinburgh); `DESCRIPTION` Version 1.0; Apache-2.0; imports `rlang dplyr ggplot2 scales readr forcats assertthat tidyr`. rOpenSci peer-review badge (software-review #470), CII Best Practices badge, fair-software.eu workflow, codecov config, R-CMD-check workflow (`.github/workflows/`). JOSS-style `paper.md`. **Version drift:** `DESCRIPTION` 1.0, README comparison table 0.5.0, `CITATION.cff` 0.3.0 with `repository-code` pointing at `ewallace/tidyqpcr`, and README advertises CRAN while CRAN returns 404. This is exactly the metadata-consistency problem F9/P-02 describes for xeno-qpcr; the lesson is a **single-source version plus a CI metadata check**, not a criticism of the authors.

### 4.2 Data model (V: `R/plate_functions.R`, `R/calculate_deltacq.R`)

Everything is a tibble with **reserved column names**: `well_row`, `well_col`, `well` (unite of row+col), `sample_id`, `target_id`, `prep_type` (`+RT`, `-RT`, `NT`), `cq`, and optional `dilution`, `biol_rep`, `tech_rep`. `label_plate_rowcol()` only *messages* if `sample_id`, `target_id` or `prep_type` are missing (lines near the end of the function), and *warns then silently coerces* non-factor `well_row/well_col` to factors from first appearance ("May lead to incorrect plate plans"). No plate/run/experiment object, no instrument or run metadata, no units, no schema.

### 4.3 Plate-layout handling, the genuinely good idea (V)

- `create_blank_plate(well_row, well_col)` returns the crossing of row and column labels; `_96well`, `_1536well` wrappers; row-name generators for Roche LightCycler 1536 (`Aa..Hd`) and Labcyte Echo 1536 (`A..AF`).
- **Rowkey/colkey composition:** describe what varies by *row* (e.g. `target_id`) in one small table and what varies by *column* (e.g. `sample_id`, `prep_type`) in another, then `left_join` both onto the blank plate. Preset keys encode lab-standard designs (`create_colkey_6_in_24`: 6 samples x (3 technical +RT, 1 -RT); `create_colkey_6diln_2ctrl_in_24`: 5-fold dilution series plus -RT and NT).
- `display_plate_qpcr()` draws the plan (target/sample/prep per tile); `display_plate_value()` colours wells by any value (Cq, ΔCq...), with an assertion that each well has exactly one value.

**Why it matters for xeno-qpcr:** this is the most reusable piece of tidyqpcr, and it directly addresses audit findings L-01/L-02/FT-07 (hardcoded `slot_wells`, no layout registry). **Limits:** layouts that are not row-wise or column-wise separable (the xeno-qpcr Layout A with slot blocks and offsets) need a third, explicit per-well override, which tidyqpcr does not offer; joins are not validated for completeness (an unmatched key silently yields `NA`).

### 4.4 Inputs and instruments (V: `R/read_qpcr_data.R`)

Two readers only: `read_lightcycler_1colour_cq()` and `_raw()` for **Roche LightCycler text exports, single colour**, with `skip = 2` and fixed column names/types. `DESCRIPTION` states plainly: "It does NOT (yet) calculate Cq data from amplification curves." No QuantStudio, CFX, RDML or multi-colour support (README "Future priorities" lists multi-colour and RDML-compatible metadata as future work).

### 4.5 Cq, efficiency, normalisation, statistics (V: `calculate_efficiency.R`, `calculate_deltacq.R`, `amp_melt_curve_functions.R`)

- **Cq determination:** none. `debaseline()` subtracts the per-well median of the first `maxcycle` cycles but **filters on `program_no == 2`**, a LightCycler-specific column, so it is not portable. `calculate_drdt_plate()` differentiates melt curves with `smooth.spline` (or finite differences).
- **Efficiency:** `lm(cq ~ log2(dilution) + biol_rep)` per target; returns `efficiency = -slope`, the standard error of the slope, and R². Because the regressor is `log2(dilution)`, the reported "efficiency" is cycles per two-fold dilution (ideal 1.0), **not** the 10^(-1/slope)-1 percentage and with no confidence interval. A reader comparing with a "90-110 %" rule has to convert (the xeno-qpcr audit's T-03 uses exactly that conversion).
- **Normalisation:** `calculate_normvalue()` takes a user-chosen set of reference ids and a summary function (default `median`, `na.rm = TRUE`); `calculate_deltacq_bysampleid()` gives ΔCq = Cq - reference Cq and `rel_abund = 2^-ΔCq`; `calculate_deltadeltacq_bytargetid()` normalises to reference samples and returns `fold_change = 2^ΔΔCq`. **Assumes 100 % efficiency** (the README lists "including primer efficiencies in quantification" as a future priority). No reference-gene stability assessment.
- **Non-detects:** a missing Cq is `NA`; the vignette treats "-RT and NT ... missing" as good ("The grey tiles ... mean the value is `NA` ... This is good", `vignettes/calibration_vignette.Rmd` ~line 163). No distinction between *no amplification*, *undetermined*, *excluded* and *not run*.
- **Statistics:** none packaged (README table marks "Statistical methods" and "Repeatability" as "No†" with "generic R capabilities can be applied").

### 4.6 Tests, docs, reporting (V)

Ten `test_that` blocks across five files (`tests/testthat/`), with 25 `expect_*` calls; the efficiency test uses a synthetic noise-free dataset. Four vignettes built on real data (plate set-up, ΔCq 96-well, multifactor, primer calibration). Reporting is "ggplot figures in Rmarkdown"; no report generator, no provenance record, no session log, no checksums (grep: 0 hits for `sessionInfo|manifest|sha256|md5`).

### 4.7 MIQE/FAIR/RDML alignment (V)

README claims "MIQE best-practice compliant" and carries a MIQE feature table versus HTqPCR/NormqPCR/qpcR/pcr. Its own table marks LOD, linear dynamic range, multiplex efficiency and outlier handling as "No" for tidyqpcr. FAIR is addressed through repository practice (fair-software badge, open licence, citation file) rather than through data/metadata structures; RDML is a stated future goal. The "compliant" wording is stronger than the evidence, the same over-claim the xeno-qpcr audit flagged (T-02, D-06).

### 4.8 One-paragraph verdict

tidyqpcr is an excellent **teaching-grade, plate-design-first, ΔCq/ΔΔCq** package with exemplary community practice, and a clean tidy-data convention. It is not a QC, calling or provenance tool. For xeno-qpcr it is a source of **layout authoring idioms, reserved-column conventions, and project hygiene**, not of QC or quantification logic.

---

## 5 The other packages, one by one (V unless marked)

### 5.1 RDML ecosystem (standards and tools)

- **RDML schema** (`rdml-schema`, MIT; v1.0, 1.1, 1.2, 1.3 REC, **1.4 CR**; `changes_v1.x_to_v1.y.txt`, `file_format_notes_*.txt`). Master elements `experimenter`, `documentation`, `dye`, `sample`, `target`, `thermalCyclingConditions`, `experiment` (with `run` > `react` > `data`), each with a unique `id` referenced elsewhere. A sample means "an absolute identical solution at the moment of adding it to the qPCR reaction"; technical replicates are one sample; dilutions are different samples (`README.md`). Per-reaction/target `data` carries `tar, cq, N0, Ncopy, ampEffMet, ampEff, ampEffSE, corrF, corrP, corrCq, meltTemp, excl, note, adp, mdp, endPt, bgFluor, quantFluor` (rdmlpython `_getXMLDataType`, rdml.py:~1235). Target has `detectionLimit`, `amplificationEfficiency(+Method/SE)`; sample has `interRunCalibrator`, `calibratorSample`, quantity, `cdnaSynthesisMethod` (xsd element list). **The fluorescence stored is deliberately not baseline-corrected** ("to allow reevaluation of the data").
- **RDES v1.0** (`RDES_v1_0_REC.txt`, MIT): a flat TSV for one run. Columns `Well, Sample, Sample Type, Target, Target Type, Dye, Cq`, then one column per cycle; UTF-8, `\n`, tab-separated, dot decimal. **Sample types:** `unkn` (unknown), `ntc`, `nac` (no amplification control), `std`, `ntp` (no target present), `nrt` (minus RT), `pos`, `opt` (optical calibrator). Fluorescence must be raw, only machine-background corrected.
- **rdmlpython** (MIT): one 15,562-line `rdml.py` with ~317 `def` lines (functions and methods together; 14 `class` lines); classes mirror the schema (`Rdml`, `Experimenter`, `Dye`, `Sample`, `Target`, `Therm_cyc_cons`, `Experiment`, `Run`). CLI/API for `validate`, `load/save` (RDML zip), `linRegPCR`, `meltCurveAnalysis`, `genorm`, RDML-Analyze (absolute/relative quantification), inter-run correction, digital-PCR import. Release notes: 2.0.0 (2024-01-24) introduced `Ncopy` and RDML v1.4; `corrCq = log2(copyThreshold / corrNcopy)`. `linRegPCR()` parameters (`pcrEfficiencyExl`, `excludeNoPlateau`, `excludeEfficiency in {outlier, mean, include}`, `maxCycExpPhase`, `ignoreExclusion`) are documented in its docstring. **A catalogue of machine-readable warning strings** (`amplification in negative control`, `no plateau`, `baseline error`, `instable baseline`, `PCR efficiency outlier`, `Cq > 34`, `N0 unreliable`, ...) is carried in `excl`/`note` (rdml.py:~1195-1215). Tests: a `test/` directory with fixtures and a `test.py`; no CI workflow found in the repo.
- **rdml-tools** (GPL-3): web applications over rdmlpython as a git submodule (its `server/` holds sample RDML files for LinRegPCR, geNorm, melt-curve, merge and inter-plate correction, which indicates those tools; I did not run it). Useful as a **conformance oracle** (validate our exports) rather than as code to reuse.
- **RDML (R)** (MIT): R6 classes mirroring the schema (86 `R6Class` definitions in `R/RDML.types.R`), `AsTable()` to flatten to a data frame, converters to qpcR/chipPCR formats; imports RDML v1.1 per its README, described in its README as published in *Bioinformatics* (doi suffix `btx528`).

### 5.2 Bioconductor family (HTqPCR, ReadqPCR, NormqPCR, nondetects)

- **HTqPCR** (Artistic-2.0): `qPCRset` S4 class extending `eSet`, with a Ct matrix, a `flag` data frame (as supplied by the instrument file), a **`featureCategory`** data frame ("OK", "Undetermined", "Unreliable") and a **`CtHistory`** slot that appends the deparsed call of every transform (`setCtHistory(q) <- rbind(getCtHistory(q), capture.output(match.call(...)))`, `R/normalizeCtData.R`). `readCtData` has column maps for `plain, SDS, LightCycler, CFX, OpenArray, BioMark` (`R/readCtData.R:42-48`) and converts `"Undetermined"`, `"No Ct"`, `"999"`, `"N/A"` to NA with category `Undetermined`. `filterCtData(remove.type, remove.name, remove.class, remove.category, remove.IQR)`; limma-based `limmaCtData`, `ttestCtData`, `mannwhitneyCtData`; 20+ plot functions including `plotCtCard`. **No `tests/` directory** in the Bioconductor source clone (it has `inst/exData`, `inst/NEWS`, `inst/CITATION`); vignette is Sweave (`HTqPCR.Rnw`).
- **ReadqPCR** (LGPL-3): `read.qPCR`, `read.taqman`, LightCycler 480 readers; classes `qPCRBatch`, `CyclesSet`.
- **NormqPCR** (LGPL-3): `selectHKs` (geNorm and NormFinder style stability), `deltaCt`, `deltaDeltaCt`, `combineTechReps`, `dealWithNA`, `geomMean`. `Depends: qpcR`.
- **nondetects** (GPL-3): `qpcrImpute()`, an EM/model-based imputation of non-detects (Bioconductor description: "Methods to model and impute non-detects in the results of qPCR experiments"). The key idea is **statistical treatment of censored values**.

### 5.3 Curve-level R packages

- **qpcR** (GPL >= 2, C code): sigmoidal model fitting `pcrfit`, model selection `mselect`, `efficiency`, `takeoff`, `Cy0`, sliding-window `sliwin`, `LRE`, `ratiocalc` with `propagate` error propagation, `pcrbatch`. Largest function set; NEWS shows baseline options (`mean/median/lin/quad/parm`). No `tests/` directory in the CRAN mirror clone.
- **chipPCR** (GPL-3): `CPP` pre-processing pipeline (background `bg.max`, smoothers, normalisation), `th.cyc` threshold cycle, `amptester` (statistical classification of amplification vs no amplification), `effcalc`, `MFIaggr`, `AmpSim`. A `humanrater` function exists (by file name and CHANGELOG, for comparing against human raters; not read in detail).
- **MBmca** (GPL >= 2): nucleic-acid melting-curve analysis.
- **qpcrnlme** (GPL): nonlinear mixed models on raw sigmoidal curves (Gerhard, Bremer & Ritz 2014, per README); dormant since 2014.

### 5.4 Relative-quantification tools

- **pcr** (GPL-3, archived on CRAN): `pcr_analyze` (ΔCt/ΔΔCt end to end), `pcr_assess`/`pcr_efficiency`/`pcr_standard`/`pcr_curve`, `pcr_ttest`, `pcr_wilcox`, `pcr_lm`. Inputs are plain data frames of Ct values with a grouping vector; tests exist (`tests/testthat/*`, 5 files).
- **qPCRtools** (MIT, active): `CalCurve`, `CalExp2dCt`, `CalExp2ddCt`, `CalExpCurve`, `CalExpRqPCR`, `CalRTable` (RT volume calculator); two regression test scripts in `tests/`; one file mentions "manifest" (not a run manifest in the FAIR sense; not read in detail).
- **qpcr** (Python, GPL-3) and **Qupid** (Streamlit app, GPL-3): `Readers` (`SingleReader`, `MultiReader`, `MultiSheetReader`, `BigTableReader`), `Filters` (`RangeFilter`, `IQRFilter`), `Pipes`, `Plotters`, `stats`, `Curves/EfficiencyCurve`; Qupid records "all settings it uses ... in a `Session Log`" as JSON (README), the nearest thing in the survey to a provenance record. No tests directory found in the clone. `TODO.md` lists missing statistics and double normalisation.
- **eleven** (BSD, Python 2.7, abandoned): GeNorm implementation plus **`censor_background`**, which drops wells whose Cq is within `log2(10)` cycles of the NTC for that target (`eleven/eleven.py:47`). A small, good, NTC-relative detection rule.
- **zqfang/QPCR**: two scripts for ΔCt/ΔΔCt from ABI 7900/ViiA7 exports. Not a package; no licence file found in the clone.

---

## 6 Standards and guidance (W where noted)

- **MIQE 2.0:** Bustin SA, Ruijter JM, van den Hoff MJB, Kubista M, Pfaffl MW, Shipley GL, et al. *Clinical Chemistry* 71(6):634-651 (2025), DOI 10.1093/clinchem/hvaf043, published online 2025-04-24 (W: bibliographic records; I did **not** retrieve the full text, so item-level statements about MIQE 2.0 must be checked against the paper). Commentary indicates it recommends converting Cq to target quantities against a known standard and addresses multiplex assays. The original MIQE (2009) is what tidyqpcr and the xeno-qpcr audit cite. **The audit's Section 7 table should be re-based on MIQE 2.0 once its full text is read** (Q6).
- **RDML:** v1.3 is the latest REC in `rdml-schema`; v1.4 exists as a candidate recommendation (`RDML_v1_4_CR.xsd`). rdmlpython 2.0 reads/writes v1.4 (release notes).
- **RDES v1.0:** simple TSV alternative for single-run exchange (MIT).
- **Nextflow/nf-core:** no qPCR analysis pipeline (Section 3.3).

---

## 7 Comparison matrix

Legend: ● has it, documented in code or docs | ◐ partial or user-assembled | ○ absent | n/a not applicable. Entries are from the source read above (V); "absent" means **not found in the clone**, not "proved impossible".

| Dimension | tidyqpcr | RDML (R) | rdmlpython | HTqPCR | Read/NormqPCR | qpcR | chipPCR | pcr | nondetects | qpcr (Py)/Qupid | eleven | qPCRtools |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **Data model** | tibble, reserved cols | R6 mirror of RDML | RDML object tree | S4 `qPCRset` (eSet) | S4 `qPCRBatch`/`CyclesSet` | data frames + model objects | data frames | data frames | Biobase set | `Assay`/`Normaliser` classes | pandas frame | data frames |
| **Instrument input** | LightCycler 480 1-colour only | RDML (+CSV/XLSX) | RDML, RDES, several digital-PCR formats | plain, SDS, OpenArray, BioMark, LC, CFX | TaqMan, LC480 | `pcrimport` removed | generic curves | CSV Ct | via Biobase | Excel/CSV readers | CSV Cq | txt/csv/xlsx |
| **Plate layout / metadata** | ● rowkey/colkey, 96/384/1536 plotting | ◐ via RDML | ● RDML sample/target/run | ◐ plate position, `plotCtCard` | ○ | ○ | ○ | ○ | ○ | ◐ id + assay columns | ○ | ◐ |
| **Well-state / QC flags** | ○ (`NA` only) | ◐ `excl` | ● `excl`/`note` reason strings | ● `flag`, `featureCategory` | ◐ | ◐ outlier tests | ● `amptester` | ○ | ◐ | ◐ range/IQR filters | ◐ NTC censoring | ○ |
| **Enforced QC gating of results** | ○ | ○ | ◐ exclusions feed efficiency/Cq | ◐ filter by category | ○ | ○ | ○ | ○ | ○ | ◐ filters in pipe | ◐ | ○ |
| **Own Cq from curves** | ○ (stated) | ○ | ● LinRegPCR, baseline | ○ | ○ | ● model-based | ● `th.cyc`, FDM/SDM | ○ | ○ | ○ | ○ | ○ |
| **Standard curve / efficiency** | ◐ slope per target, no CI | ○ | ● per-well + target | ○ | ◐ | ● | ◐ `effcalc` | ● | ○ | ● `EfficiencyCurve` | ○ | ● `CalCurve` |
| **Reference genes** | user-chosen, median | ○ | ● geNorm | ◐ | ● geNorm/NormFinder | ◐ | ○ | one | ○ | ● normalisers | ● geNorm | ◐ |
| **Non-detect handling** | NA only | ○ | flags | `Undetermined` category | `dealWithNA` | ○ | ○ | ○ | ● imputation | ◐ | ◐ | ○ |
| **Statistics** | ○ | ○ | ● tests in RDML-Analyze | ● limma, t, MWU | ◐ | ◐ | ◐ | ● t, Wilcoxon, lm | ● | ◐ planned | ○ | ◐ |
| **Reporting / plots** | ● ggplot, vignettes | ○ | ● figures | ● 20+ plots | ◐ | ● | ● | ● | ◐ | ● plots, Qupid app | ○ | ● |
| **Provenance / run record** | ○ | ○ | ◐ RDML file itself | ◐ `CtHistory` (deparsed calls) | ○ | ○ | ○ | ○ | ○ | ◐ Qupid session log JSON | ○ | ○ |
| **Tests** | ◐ 10 blocks | ◐ | ◐ `test/` dir | ○ none found | ○ none found | ○ none in mirror | ◐ spelling | ● 5 files | ◐ | ○ none found | ◐ | ◐ 2 scripts |
| **CI** | ● R-CMD-check, covr | ◐ Travis badge (legacy) | ○ | n/a (Bioc build) | n/a | ○ | ● R-CMD-check | ◐ Travis/AppVeyor (legacy) | n/a | ○ | ○ | ○ |
| **MIQE / RDML alignment** | MIQE table, RDML future | ● RDML import | ● RDML v1.4 native | ○ | ○ | ◐ | ○ | ○ | ○ | ○ | ○ | ○ |
| **Licence** | Apache-2.0 | MIT | MIT | Artistic-2.0 | LGPL-3 | GPL≥2 | GPL-3 | GPL-3 | GPL-3 | GPL-3 | BSD | MIT |
| **Maintenance (Section 3)** | low | low | high | bump only | bump only | revived | dormant | archived | bump only | slow | abandoned | active |

**Cross-package grep evidence (X)** for the "absent" claims: searching each clone's `.R/.r/.py` for `sessionInfo|session_log|session log|manifest` found a relevant hit only in `qPCRtools` (1 file, not a run manifest); `sha256|md5|hashlib` found hits only in RDML-R (4 files) and rdmlpython (1 file), where they relate to RDML ids/zip handling rather than input-data provenance (not read line by line). Searching for `ntc|no template|negative control` found NTC logic in tidyqpcr docs/tests, eleven's `censor_background`, RDML-R and rdmlpython; no package turns an NTC failure into an exclusion of a plate's results.

---

## 8 Step 3a: gap analysis against the xeno-qpcr audit's architecture

Reference: audit Sections 5, 7, 8 (`FT-xx` features, `qc/ calling/ io/ layout/ stats/ report/ provenance/ design/` layers).

| Audit element / feature | Best prior art found | What it gives | What the new package must add (differentiator) |
|---|---|---|---|
| `model/` Well, Plate, Run, Assay, Target | RDML schema ids (sample/target/dye/thermal conditions); tidyqpcr reserved columns | A proven master-element + id-reference structure; a tidy well table | Typed well **state** (`amplified/no_signal/inconclusive/undetermined/excluded`) and explicit plate/run ids; schema versioning |
| `config/` (FT-04) | nothing comparable (tidyqpcr and others take function arguments) | - | The validated config schema is **novel in this field**; keep it |
| `io/adapters/` (FT-05, FT-10) | HTqPCR `column.info` maps per platform; rdmlpython RDML/RDES; ReadqPCR readers | Column-map-as-data pattern; RDML/RDES reading | Capability declarations per adapter; QuantStudio adapter (not found in any surveyed package) |
| `layout/` (FT-07) | tidyqpcr blank plate + rowkey/colkey + 1536 row naming | Authoring idiom, plate drawing | Per-well override layer, validated joins, expected-control checks, slot-range validation (audit L-01) |
| `qc/controls` (A-06) | RDES sample types `ntc nac ntp nrt pos opt std`; tidyqpcr `prep_type` `+RT -RT NT` | Common vocabulary | Declarative control classes with expectation and verdict text |
| `qc/verdicts` (FT-01) | HTqPCR `featureCategory`/`flag`; RDML `excl` reason strings; rdmlpython warning catalogue | Per-well reason carriers; filtering by category | **Plate/target-level verdicts that are inputs to calling** - nobody has this |
| `qc/specificity` (FT-02) | none (eleven's `censor_background` is NTC-relative only) | - | Evidence-aware verdict with `insufficient_evidence`; keep |
| `qc/standard_curve` (FT-06) | tidyqpcr `calculate_efficiency`, pcr `pcr_standard`, qpcR `efficiency`, rdmlpython per-target efficiency | Regression with replicate handling; efficiency from slope | CI on efficiency, level/replicate gating, conversion to percent, vendor values as cross-check |
| `qc/cutoff_advisor`, LOD (FT-08, FT-17) | none found (tidyqpcr's own table lists LOD as "No" for all five packages) | - | Open ground; MIQE 2.0 emphasis on quantification makes it relevant |
| `qc/cq_estimator` (FT-11) | rdmlpython LinRegPCR; qpcR sigmoid models; chipPCR `th.cyc`, `amptester`, FDM/SDM | Window-of-linearity efficiency and baseline methods; amplification classification | Start threshold + second-derivative; record settings; keep vendor Cq alongside |
| `calling/` rule engine | none (packages do ΔΔCq, not detection calls) | - | Keep xeno-qpcr's gate-by-dataflow and trace-is-not-positive design |
| `stats/replicates`, `stats/balance`, `stats/prevalence` (FT-13, FT-14) | qpcrnlme mixed models; pcr tests; HTqPCR limma | Mixed-model on curves; testing helpers | Replicate-independence test, cluster-aware prevalence: unique to xeno-qpcr |
| Non-detects | nondetects EM imputation; HTqPCR `Undetermined` category; eleven NTC censoring | Censoring as a first-class state | Carry censoring through to statistics; never silently convert to 40 or NA |
| Relative quantification (FT-19) | tidyqpcr, pcr, qpcr/Qupid, NormqPCR, rdmlpython (geNorm, relative) | Many implementations; geNorm/NormFinder | **Optional extra**, efficiency-corrected, clean-room; do not make it the core |
| `provenance/` (FT-03) | HTqPCR `CtHistory` (deparsed calls); Qupid session log JSON; RDML file as container | Per-step history; JSON settings log | Structured manifest with input hashes, config hash, versions, seeds (audit P-05) |
| `report/` (FT-09, FT-15, FT-16) | tidyqpcr vignettes + plate heatmaps; HTqPCR/qpcR plots | Plate-view heatmap of any per-well value; real-data teaching vignettes | Template-driven narrative, MIQE checklist exporter, no literal study text (S-05) |
| `design/` | none | - | Keep as optional extra (xeno-qpcr unique) |
| Tests/CI/docs | tidyqpcr: rOpenSci review, codecov, vignettes, fair-software; rdmlpython: fixtures | Community and review practice | Audit's four test tiers + golden outputs |
| FAIR packaging | tidyqpcr fair-software badge; RDML as exchange | Open licence, citation file | Persistent identifiers, RO-Crate/JSON-LD export (FT-20): none of the surveyed projects does it |

**Headline gaps in the field that xeno-qpcr already addresses or should keep:** enforced QC → results; evidence-aware specificity; two-direction design reconciliation; replicate independence; run manifest; instrument-agnostic well-state vocabulary; config validation. **Headline gaps in xeno-qpcr that the field covers well:** relative quantification and reference-gene stability, curve-level Cq/efficiency estimation, RDML interchange, plot libraries, non-detect statistics.

---

## 9 Step 3b: concepts to adopt, adapt or avoid, mapped to proposed modules

"Source licence" decides the mechanism: **P** = permissive (copy only with notice; concept use is always fine) | **C** = copyleft or restrictive (**do not copy code or documentation text; implement clean-room from the published method or a written specification**).

### 9.1 Adopt (take the idea essentially as is)

| # | Concept | Source (licence) | Module | Note |
|---|---|---|---|---|
| A1 | RDML master-element + id-reference model (experimenter, dye, sample, target, thermal conditions, experiment/run/react/data) as the **metadata schema backbone** | RDML spec, rdml-schema (MIT, **P**) | `model/`, `config/`, `provenance/export` | Cite spec; XSD may be vendored with MIT notice. |
| A2 | RDES TSV as the minimum interchange (Well, Sample, Sample Type, Target, Target Type, Dye, Cq + cycles) | rdml-schema (MIT, **P**) | `io/adapters/rdes` | Easy first adapter; also the simplest FAIR export. |
| A3 | Control vocabulary `unkn ntc nac std ntp nrt pos opt` as the *default* mapping for control classes | RDES (MIT, **P**) | `qc/controls`, `config` | Map to the audit's declarative classes; keep user-defined classes. |
| A4 | Per-well **reason strings** (`excl`/`note`) as the verdict carrier, with a catalogue of standard reasons | RDML schema, rdmlpython (MIT, **P**) | `qc/verdicts` | Pair with the audit's `QCVerdict(plate,target,check,status,reason)` table; do not rely on free text alone. |
| A5 | Non-baseline-corrected fluorescence stored with the data so Cq can be re-derived | RDML notes (MIT, **P**) | `io/`, `qc/cq_estimator` | Matches audit B-03. |
| A6 | NTC-relative detection margin (drop wells within N cycles of the NTC for that target) | eleven `censor_background` (BSD, **P**, concept) | `qc/cutoff_advisor` | A principled alternative to a global Cq cutoff (audit T-01). |
| A7 | Project practice: independent peer review, coverage, `fair-software`-style checks, vignettes on real data, teaching materials | tidyqpcr (Apache-2.0, **P**) | repo/docs | Add a CI check that version/URL/licence metadata agree across files (the tidyqpcr drift is the cautionary tale). |

### 9.2 Adapt (take the idea, change it)

| # | Concept | Source (licence) | Change needed | Module |
|---|---|---|---|---|
| D1 | **rowkey/colkey layout authoring** joined onto a blank plate; preset series keys | tidyqpcr (Apache-2.0, **P**) | Add per-well overrides, completeness-validated joins, no silent factor coercion, 24/96/384/1536 + named layouts as YAML | `layout/` |
| D2 | **Plate heatmap of any per-well value** with a one-value-per-well assertion | tidyqpcr (Apache-2.0, **P**) | Keep the assertion; render from the long table; optional extra `[plots]` | `report/figures` |
| D3 | Reserved tidy column names (`sample_id, target_id, prep_type, cq`) | tidyqpcr (**P**) | Add `plate_id, run_id, role, well_state, replicate_of`; publish a versioned schema | `model/` |
| D4 | Standard-curve regression with biological/technical replicate terms | tidyqpcr, pcr (**P** / **C**) | Report percent efficiency with CI, number of levels/replicates; gate on both | `qc/standard_curve` |
| D5 | `featureCategory` (OK/Undetermined/Unreliable) + `flag` as separate columns | HTqPCR (Artistic-2.0, **C**, concept) | Merge into one typed `well_state` plus reasons | `qc/verdicts` |
| D6 | `CtHistory` step log | HTqPCR (**C**, concept) | Store structured parameters and hashes, not deparsed call strings | `provenance/` |
| D7 | LinRegPCR-style per-well window-of-linearity efficiency, baseline correction and exclusion options | rdmlpython (MIT, **P**) and Ruijter et al. 2009 (published method) | Optional and **cross-check only**; record parameters; keep vendor Cq | `qc/cq_estimator` |
| D8 | geNorm-style reference-gene stability, NormFinder | rdmlpython (MIT, **P**) for code; NormqPCR/eleven for ideas | Optional `[relative]` extra; clean-room from the papers if not vendoring rdmlpython | `stats/relative` |
| D9 | Session-settings log as JSON | Qupid (GPL-3, **C**, concept) | Fold into the run manifest with input checksums and config hash | `provenance/` |
| D10 | Mixed-model / cluster-aware inference on raw curves or Cq | qpcrnlme (GPL, **C**), method paper | Use statsmodels (already a dependency) clean-room; optional | `stats/prevalence` |

### 9.3 Adopt as a method, implement clean-room (copyleft sources)

| # | Concept | Source (licence) | Why clean-room |
|---|---|---|---|
| K1 | Non-detects as **censored data**, EM/model-based imputation | nondetects (GPL-3) | Implement from the published method (McCall et al.), not from R source |
| K2 | Amplification vs no-amplification classification with statistical tests (`amptester`), threshold cycle, FDM/SDM | chipPCR (GPL-3) | GPL cannot enter an MIT-style package; algorithms are published |
| K3 | Sigmoid-model Cq/efficiency, model selection, error propagation | qpcR (GPL >= 2) | As above; start with threshold + SDM, defer model zoo |
| K4 | ΔΔCq with efficiency correction (Pfaffl-style), t-tests, Wilcoxon, linear models | pcr (GPL-3, archived) | As above; pcr is also unmaintained |
| K5 | Reference-gene stability measures | NormqPCR (LGPL-3), eleven (BSD) | LGPL linking is fine, copying is not; BSD-eleven is permissive but Python 2-era |

### 9.4 Avoid

| # | Pattern | Evidence | Instead |
|---|---|---|---|
| V1 | Missing Cq as the only non-detect representation (`NA` means good in tidyqpcr's vignette) | `calibration_vignette.Rmd` ~163 | Typed well state; censoring carried to statistics |
| V2 | ΔΔCq with an assumed 100 % efficiency by default | `calculate_deltacq.R` `2^-delta_cq` | Require or report efficiency; warn when assuming 2.0 |
| V3 | Efficiency expressed as an unconverted slope with no CI | `calculate_efficiency.R` | Percent efficiency with CI (audit S-03) |
| V4 | Instrument-specific constants inside analysis code (`program_no == 2`) | `debaseline()` | Adapter-supplied cycle ranges |
| V5 | Silent coercion with only a warning (`label_plate_rowcol`) | `plate_functions.R` | Fail on ambiguous plate/key joins (audit V-04) |
| V6 | Heavy S4/eSet or R6 mirror classes that tie users to one ecosystem | HTqPCR, RDML-R | Plain typed tables + schema; adapters at the edges |
| V7 | "MIQE compliant" wording | tidyqpcr README tagline | "MIQE-informed" with per-item status (audit Section 7) |
| V8 | Metadata drift across files | tidyqpcr version 1.0 / 0.5.0 / 0.3.0 + CRAN badge | Single source of truth + CI check |
| V9 | Depending on archived/unmaintained packages | pcr archived 2025-11-07; qpcR revived; chipPCR 2021 | Own implementation or a maintained permissive dependency |
| V10 | Dependence on a GPL tool at runtime inside the MIT-style core | Section 10 | Keep GPL tools outside the install graph; interop through RDML/CSV files only |

### 9.5 Summary map: concept to proposed module

| Module | Adopt / adapt from | Clean-room from |
|---|---|---|
| `model/`, `config/` | RDML ids, RDES columns, tidyqpcr reserved columns | - |
| `io/adapters/` | rdmlpython (RDML/RDES via dependency), HTqPCR column-map pattern | - |
| `layout/` | tidyqpcr rowkey/colkey, plate drawing | - |
| `qc/controls`, `qc/verdicts` | RDES sample types, RDML `excl` reasons, HTqPCR categories | chipPCR `amptester` |
| `qc/standard_curve`, `qc/lod` | tidyqpcr regression idiom, rdmlpython efficiency | qpcR, pcr |
| `qc/cq_estimator` | rdmlpython LinRegPCR (optional) | chipPCR, qpcR |
| `stats/` | - | nondetects, qpcrnlme, pcr |
| `stats/relative` (optional) | rdmlpython geNorm | NormqPCR, eleven |
| `provenance/` | Qupid session log, HTqPCR history (concepts) | - |
| `report/` | tidyqpcr plate heatmaps and vignette culture | - |

---

## 10 Licensing and clean-room guidance

### 10.1 Licence table (from each repository's own files, V)

| Licence | Packages | May the **code** go into an MIT-style package? | May the **ideas** be adopted? |
|---|---|---|---|
| MIT | RDML (R), rdmlpython, rdml-schema/RDES, qPCRtools | Yes, with copyright and licence notice retained | Yes |
| BSD | eleven | Yes, with notice | Yes |
| Apache-2.0 | tidyqpcr | Yes, with notice and NOTICE-file/patent-grant terms followed; keep clearly marked | Yes |
| LGPL-3 | ReadqPCR, NormqPCR | **No** (copying copyleft code); linking from MIT code is possible in principle but see note below | Yes |
| Artistic-2.0 | HTqPCR | **Avoid copying**; Artistic 2.0 has modification-notice conditions | Yes |
| GPL-3 / GPL (>= 2) | pcr, qpcR, chipPCR, nondetects, MBmca, qpcrnlme, qpcr, Qupid, rdml-tools | **No** | Yes |
| none found | zqfang/QPCR | **No** (no licence = all rights reserved) | Generic ΔΔCt idea only |

### 10.2 Rules for the project

1. **Concepts, formulas, published algorithms, vocabularies and file-format specifications may be adopted freely.** Copyright covers expression, not methods. Implement from the **published paper or format specification**, not from the package.
2. **Permissive code (MIT/BSD/Apache) may be copied or vendored only with its notice**, and only after the captain's own licence choice is made (F9 is unresolved; this report does not resolve it). The conservative default while F9 is open is *no copying at all*.
3. **Copyleft code and documentation text must not be copied or translated.** Use a **clean-room** process: one person (or session) writes a behaviour specification from the paper and public documentation, a second implements from the specification without opening the source, and tests are written from published values, not by running the GPL package on private data.
4. **Prefer depending on a permissive library over re-implementing it** where the licence allows: `rdmlpython` (MIT) for RDML I/O fits. A GPL package must not become a runtime dependency of an MIT-style distribution; interoperate through RDML/CSV files instead.
5. **LGPL note (A):** linking an MIT program against an LGPL library is generally permissible but adds obligations on the *combined distribution*; I recommend avoiding the question by not depending on ReadqPCR/NormqPCR. (A: not verified with counsel.)
6. **Do not copy test fixtures or example data** from any package without checking their own data licence; tidyqpcr's `inst/extdata` examples are from the authors' lab, and I did not check a separate data licence.
7. **Cite** the RDML consortium, MIQE 2.0, and the method papers (Ruijter et al. for LinRegPCR, Vandesompele et al. for geNorm, Andersen et al. for NormFinder, McCall et al. for non-detects, Pfaffl for efficiency-corrected ratios) in the docs. (Reference details were recalled, not re-fetched here; verify before citing.)

---

## 11 Recommendations (what changes in the audit's roadmap)

1. **Adopt RDES + RDML as the interchange backbone in Phase 3** (audit FT-05/FT-10). Start with RDES (a spreadsheet adapter is days of work) and use `rdmlpython` (MIT) as an *optional* dependency for RDML. Validate every export with `rdmlpython`'s validator and, in CI, the `rdml-schema` XSDs.
2. **Reuse tidyqpcr's layout idiom in Phase 2** (audit FT-07) as the authoring layer that compiles to the long well table, with validated joins and a per-well override for irregular layouts such as xeno-qpcr Layout A.
3. **Make the verdict table the novelty.** Carry RDML-style reason strings *and* a typed state; make QC verdicts inputs to calling (audit S-01). This is the clearest differentiator against every surveyed package.
4. **Handle non-detects as censored values** from the start (new item; not in the audit): add a `censored` state with the detection limit/cycle ceiling recorded, and let statistics consume it.
5. **Scope relative quantification as an optional `[relative]` extra**, efficiency-corrected, clean-room, after the detection core (audit FT-19). Relative quantification is the most crowded niche.
6. **Treat own-Cq estimation as cross-check first** (audit FT-11): implement threshold and second-derivative methods; allow `rdmlpython` LinRegPCR as an optional cross-check; always keep vendor Cq.
7. **Re-base the MIQE table on MIQE 2.0** after reading the full text (Section 6), and add an item for quantification against standards.
8. **Add three new test/CI ideas from the survey:** (a) metadata-consistency check (version/licence/URLs agree across `pyproject`, CITATION, docs); (b) RDML/RDES round-trip conformance tests against `rdml-schema`; (c) a golden test that a plate with failed standards produces *no* result row (the gap every surveyed package shares).
9. **Do not use rea for this project** unless the captain wants a container trial (Q7).

---

## 12 Questions for the captain

Each question has options and a recommendation. None resolves F1 or F9.

**Q1. Implementation stance: Python-first core with R interop, or R-first?**
- A. Python-first core (audit Option B), R users interoperate through RDML/CSV and a documented schema. *(recommended)*
- B. R-first, to sit next to tidyqpcr/Bioconductor.
- C. Two parallel implementations.
- *Recommendation: A.* The landscape's best standards implementation (rdmlpython, MIT, actively maintained) is Python, the audit already chose Python, and the R peers are largely unmaintained or copyleft. Option B would restart the architecture work.

**Q2. Policy for borrowing from other projects.**
- A. Concepts and specifications only; **no code copied** from anything until F9 (licence/ownership) is resolved; depend on permissive libraries as ordinary dependencies. *(recommended)*
- B. Permissive code (MIT/BSD/Apache) may be vendored now with notices; copyleft stays clean-room.
- C. Strict clean-room for everything, including permissive projects.
- *Recommendation: A.* It costs little (the useful parts are ideas and a dependency) and avoids pre-judging the unresolved licence decision.

**Q3. Quantification scope of the new package.**
- A. Detection + standard-curve/absolute quantification + QC as core; relative quantification (ΔΔCq with efficiency, reference-gene stability) as an optional extra. *(recommended)*
- B. Detection and QC only; link out for relative quantification.
- C. Make relative quantification a core equal.
- *Recommendation: A.* MIQE 2.0 pushes quantities against standards, relative quantification is already crowded (tidyqpcr, pcr, qpcr, NormqPCR, rdmlpython), and the audit's FT-19 asked for exactly this scope decision.

**Q4. When should the package estimate Cq itself from amplification curves?**
- A. Phase 3 as a cross-check next to vendor Cq (threshold + second-derivative, parameters recorded). *(recommended)*
- B. Immediately, as a core feature.
- C. Never; vendor Cq only.
- *Recommendation: A.* tidyqpcr states it does not do this; qpcR/chipPCR/rdmlpython do; MIQE asks how Cq was determined; the audit's B-03 already ranks it P2.

**Q5. RDML version and direction.**
- A. Read RDML 1.1-1.4 and RDES; write RDES and RDML **v1.3 REC**, treating v1.4 (candidate recommendation) as read-only until it is final. *(recommended)*
- B. Target v1.4 for write now.
- C. RDES only.
- *Recommendation: A.* v1.4 is still marked "CR" in `rdml-schema`; v1.3 is the latest recommendation.

**Q6. Which MIQE edition should the checklist exporter follow?**
- A. MIQE 2.0 (Clinical Chemistry 2025) as the item list, with the 2009 essential/desirable split mapped for continuity. *(recommended)*
- B. MIQE 2009 only.
- *Recommendation: A, after the full text is read.* This report verified only bibliographic details of MIQE 2.0, not its item list; the Section 7 table of the audit should be re-based first.

**Q7. Should rea get a second look later?**
- A. No: its targets (binaries, JS bundles, APKs) do not include R/Python source, and manual reading already covered the survey. *(recommended)*
- B. Yes: a container trial (no network, read-only mount, newer Node image) only to demonstrate JavaScript analysis of a web tool's client bundle (for example `rdml-tools`).
- C. Yes: install it on a separate throwaway VM.
- *Recommendation: A.* Option B is feasible because Docker is present, but would answer no question about qPCR design.

---

## 13 Limits and uncertainty

| Statement | Tag | Why |
|---|---|---|
| rea behaviour beyond what its docs and source layout say | A | Not run; 263 npm scripts and the dependency tree were not audited. No-telemetry is only "none found by grep". |
| tidyqpcr numbers (10 test blocks, 25 expectations, 1,252 lines) | V | Counted from the clone at `0d3f62f`. Not executed: R packages (`dplyr`, `testthat`, `tidyqpcr`) are not installed on this host (X: `requireNamespace` returned FALSE), and I did not install them. All tidyqpcr conclusions come from reading source. |
| "Absent" feature claims | V | "Not found in the clone", established by reading plus the greps in Section 7; a feature could exist in a place not read (for example in vignettes of the Bioconductor packages, which I read only by their function lists). |
| Maintenance judgments | V/W | Based on last commit dates in shallow clones (depth 30) and registry pages; commit counts are not reported because of the shallow depth. Bioconductor `2026-11-23` commits are version bumps, not feature evidence. |
| Registry facts (CRAN, PyPI, crandb, Bioconductor page, GitHub stars) | W | Fetched 2026-12-25; may change. |
| MIQE 2.0 content | W/A | Bibliographic records and commentary only; full text not retrieved. |
| Method citations in Section 10.2 item 7 | A | Author names recalled, not re-fetched; verify before use. |
| Licence statements | V | From files in each repository; I did not check dependencies' licences or data licences. Not legal advice. |
| RDML-R CRAN 1.1 vs GitHub 1.3, qPCRtools CRAN 1.0.2 vs GitHub 2.0.1 | W/V | Observed mismatches; I did not determine which is current for users. |
| rdmlpython PyPI 1.7.2 vs repo 2.0.x | W/V | Pip users may not get the 2.0 features (`Ncopy`, RDML 1.4) the repo describes. |
| Instrument support claims (HTqPCR LightCycler/CFX/OpenArray/BioMark etc.) | V | Taken from the column maps in `readCtData.R`, not from running the readers. |

---

## Appendix A: commands and artefacts

All under `/tmp/fm-qpcr-landscape-rea/` (each repo in its own folder; hooks disabled with `-c core.hooksPath=/dev/null`; shallow `--depth 30`):

```
git clone --depth 50 ... morluto/rea (main@5193c28, 2026-12-25)
git clone ... ropensci/tidyqpcr (0d3f62f)  PCRuniversum/RDML (a898512)  RDML-consortium/rdmlpython (fce7a44)
             RDML-consortium/rdml-tools (0aaf86d)  RDML-consortium/rdml-schema (e127cd0)  MahShaaban/pcr (0c5242c)
             PCRuniversum/chipPCR (b7c751a)  cran/qpcR (0ad07f2)  tdsmith/eleven (c79b7e7)  zqfang/QPCR (2fff705)
             NoahHenrikKleinschmidt/Qupid (115e4dd)  NoahHenrikKleinschmidt/qpcr (4a0a66b)  daniel-gerhard/qpcrnlme (409a07c)
             lixiang117423/qPCRtools (02d8801)  michbur/MBmca (def2bb5)
git clone https://git.bioconductor.org/packages/{HTqPCR 67758db, NormqPCR 058ed26, ReadqPCR b8095ad, nondetects 05e8250}
node --version                       -> v22.22.1   (rea needs ^22.23.4 || ^24.22.1 || >=26.12.1)
npm view rea-agents@7.1.0 ...        -> dist.unpackedSize 208246571; maintainer morluto; time.modified 2026-12-17
gh-axi repo view morluto/rea         -> stars 510293, forks 121357
curl https://crandb.r-pkg.org/<pkg>  -> tidyqpcr not_found; pcr 1.2.2; qpcR 1.4-2; RDML 1.1; chipPCR 1.0-2; MBmca 1.1-0; qPCRtools 1.0.2
curl https://cran.r-project.org/web/packages/<pkg>/index.html -> tidyqpcr 404; pcr "Archived on 2025-11-07"; RDML Published 2025-07-23
curl https://nf-co.re/pipelines.json -> 168 pipelines; PCR-related: stableexpression
curl https://pypi.org/pypi/<pkg>/json -> qpcr 4.1.4 (2025-04-22); rdmlpython 1.7.2 (2023-05-22, MIT); eleven 0.1.1 (2014, BSD)
Rscript -e 'requireNamespace(...)'   -> tidyqpcr/dplyr/testthat not installed
```

Nothing was installed, nothing was run from the cloned repositories, and no file in the xeno-qpcr worktree was changed. No captain plate data were opened.

Worktree evidence (X, run after the report was written):

```
$ git -C <repo-worktree> status --porcelain
(no output)
$ git -C <repo-worktree> log --oneline -2
20d9b62 Update copyright holder in LICENSE file
45cbb07 first commit
$ git -C ... tag | wc -l
0
```

Process note: three early shell commands began with `cd` (against brief rule 8) and one left the session's working directory in `<scratch-dir>`; all later commands used absolute paths. No state outside the report, status file and `/tmp/fm-qpcr-landscape-rea/` was written.
