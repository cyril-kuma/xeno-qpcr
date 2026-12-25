# xeno-qpcr wet-lab setup: MIQE review, design-basis robustness, and synthetic end-to-end simulation

- **Task:** qpcr-wetlab-miqe-sim (scout, read-only on the project) | **Date:** 2026-12-25
- **Reviewed (read-only):** `wetlab_files/` in the main clone: `18S_qPCR_plate_plan_singleplex_v2.1.md` (cited `PLAN:<line>`), `18S_qPCR_assay_tracker_singleplex_v2.1.xlsx` (cited `TRK:<sheet>!<row>`), `primers.xlsx` (`PRM:<row>`), `Singleplex PCR for Sporozoite detection IMPAVES v2.docx` (`PROT:<paragraph>`); real exports `data/plates/Plas_18S_qPCR_P01..P60.xlsx` (structure only); repo `20d9b62` (worktree, detached HEAD, clean).
- **Companion:** `report.html` (same content, for the Lavish review). Prior context: `qpcr-lavish-audit/report.md` (cited `AUDIT`).
- **Sequencing (captain message 002, 2026-12-25):** review first, including a proposed rewritten, instrument- and organism-neutral plan (Section 7); the simulation was then built from that reviewed plan (`simulated/neutral_plan.json`), not from the project plan. The real exports were used **only to learn the file structure**. **No pipeline or other software was run on the real data and the real data were not analysed.** (Disclosure: while learning structure I tabulated task/target/status counts and flag columns, and displayed a few values to see types; no Cq distributions, calls or results were derived or are reported.) The existing scripts were run only on synthetic data in a scratch copy, which the captain's message does not forbid.
- **Synthetic data:** `simulated/` (generator, 7 plates, ground-truth manifest, scratch-run outputs). **Everything in `simulated/` is synthetic.** No real sample identifier, Cq or metadata is copied into this report or into `simulated/`.
- **Evidence tags:** V read from the cited line/cell | X executed (on synthetic data, scratch copy) | I inference | M needs lab metadata the captain/bench must supply.
- **Status values:** met / partial / not met / unverifiable-from-files.

---

## 1 Executive summary

**Q1. Does the setup meet MIQE?** *No, not as documented, and the main gaps are documentation gaps, not bench-design gaps.* The v2.1 plan is a strong *design* document (fixed calling rules before data, IPC with explicit asymmetric logic, no-template and extraction-blank controls, a primer audit, randomised allocation, pre-registered acceptance criteria). Against the MIQE 2009 checklist it is **met on 13 items, partial on 29, not met on 21 and unverifiable-from-files on 5, of 68 scored items** (plus 3 not-applicable items and 2 good-practice items that are met; Section 3, tally under each table). The "not met / unverifiable" cluster is almost entirely information that exists only at the bench and must be recorded per run: extraction method and yield/purity/integrity, plasmid-standard derivation, amplicon sequence and in-silico specificity, per-assay efficiency/LoD/linear range on matrix, the Cq method as run, and instrument/software versions. Four problems are MIQE-relevant *contradictions between the four files* (Section 2.2), the most serious being that the protocol `.docx`, `primers.xlsx` and the plate plan describe **three different assays** (different primers, probe sequences, concentrations, annealing temperature and cycling).

**Q2. Robust enough as the design basis of a general-purpose package?** *The plan is not the design basis; its reporting concepts are.* Reusable and worth keeping as package concepts: control taxonomy (NTC vs extraction blank vs positive vs host-negative vs IPC), IPC-protects-only-negatives asymmetry, plate-level acceptance table, pre-registered thresholds, "detected, not quantifiable" band. Not reusable as a base: the plan hard-wires one target family sharing a reverse primer, one 96-well Pf|Pm|Po block layout, one IPC-in-one-well topology, one instrument/dye set, singleplex-only, singlicate samples, and calling rules specific to blood-fed abdomens (Section 4).

**Q3. What did the simulation show?** A synthetic 6+1 plate dataset in the real QuantStudio export schema, with a ground-truth manifest of 11 deliberate failure cases, was run through the *existing* `bin/` scripts on a scratch copy (Section 6). Headline results (all X):

| Result | Finding |
|---|---|
| Ingest | 7/7 synthetic plates ingest cleanly; the new Cy5 IPC rows enter as a fourth target `IPC` with no schema change. |
| Control semantics are per-plate-uniform, plan is per-channel | `plate_qc.py` applies one rule per role to every target. On the IPC channel it issued **27 FAIL verdicts that are false under the neutral plan's expectations** (13 `Neg_Ctl` Cy5 "host cross-reactivity", 14 `Pos_Pf` Cy5 "no amplification"; the second group assumes the synthetic positive control is plasmid, so Cy5 is expected undetermined, PLAN:163) on 7 clean plates, and **silently passed** the one deliberately dead IPC `Neg_Ctl` (F06). Plan s5.2/s8 require the opposite expectations on Cy5. |
| QC is reported, not enforced | 4 of 4 injected plate-target failures (NTC, extraction-blank, failed curve, positive-control dropout + host cross-reactivity) were *detected* by `plate_qc.py`, but **11 true-positive calls on those failed plate-targets still left `call_targets.py` as `positive`** (AUDIT S-01 reproduced). |
| Outlier standard replicate undetected | A +1.9 Ct standard outlier (F03a) gave R2 = 0.991, so the plate-target **passed** QC. Replicate dispersion is not a QC input. |
| Specificity gate | The synthetic V01 plate returned `cross_reactive` **for the wrong reason** (Cy5 amplification in mosquito-DNA wells counted as cross-reactivity) and **missed the real injected Pf-into-VIC bleed (F08)**, because only host/positive control wells are inspected (AUDIT S-02 reproduced). |
| IPC logic works | At sample level the existing `--ipc-enabled` logic reproduced the plan: negative + IPC fail -> indeterminate (5 well-calls, 2 samples), positive + IPC fail -> positive stands (F01b). Against plan truth, 36 POS and 174 NEG agree; one Ct 38.3 sample is `trace` (cut-off 38) where plan s9 says POS (cut-off 40). But the 5 INVALID well-calls appear as `negative` in the per-target `calls.csv`; only the specimen-level `mosq.csv` shows `indeterminate`, so the per-target output a user reads reports INVALID as negative. |

**Decisions needed from the captain** are in Section 8 (9 questions, each with options and a recommendation). Out of scope, untouched: code changes, the F1 plate-data decision, the F9 ownership decision.

---

## 2 What was reviewed, and the contradictions found

### 2.1 Setup as documented (one paragraph)

Singleplex TaqMan on 18S rRNA gene, 12 uL reactions, 2 uL whole-mosquito gDNA at 2 ng/uL, Luna Universal Probe master mix, QuantStudio 5 96-well 0.2 mL block, 45 cycles of 95 C 15 s / 60 C 30 s (PLAN:104-113). Three reactions per sample (Pf FAM, Pm VIC, Po NED), shared reverse primer Plasmo2-R, plasmid mixed standard STD1-6 in duplicate (3.92e7-3.92e2 copies, PLAN:117-132), NTC x2, extraction blank x2, positive control x2, uninfected-*Anopheles* x2 per target (PLAN:138-146). v2.1 adds a Cy5 *An. gambiae* S7 IPC multiplexed into the Pf well (PLAN:148-154). 714 specimens + 6 inter-plate replicates in 720 slots on 60 routine plates, 12 samples per plate, **one well per sample per target** (PLAN:177-188, TRK:Sample_Assignment). Rules fixed before data: PLAN:234-250.

### 2.2 Contradictions between the four files (all MIQE-relevant; all need the captain/bench to resolve)

| # | Contradiction | Evidence | Why it matters |
|---|---|---|---|
| C1 | **Three different assays.** Plan: Fal-F + shared Plasmo2-R, Mal-F, degenerate Ova-F D2/Ovaprobe D, 300/200 nM. `primers.xlsx` and the protocol: Pf reverse `GCTGTAGT...` (Veron 95 bp), Pm-1 = genus Plasmo1-F, Po forward/reverse labels swapped, probes non-degenerate (the plan itself calls these the v1 errors). | PLAN:50-78 vs PRM:2-10, PROT:table 3.1 | MIQE oligo-identity items cannot be "met" until one table is declared authoritative and the freezer audit (PLAN:69) is closed. |
| C2 | **Cycling and mix.** Protocol: 95 C 5 min, 95 C 30 s / **58 C 40 s**, probe 0.5 uL and primers 0.4 uL of 10 uM (about 417 nM probe, 333 nM primers, wording suggests all three probes in one tube). Plan: 95 C 60 s, 95 C 15 s / **60 C 30 s**, 300/200 nM, singleplex. | PROT:para 1 vs PLAN:84-113 | The data in `data/plates` were produced under one of them; the files do not say which. |
| C3 | **Target stage.** Protocol title is "Sporozoite detection". Plan s10 states the material is blood-fed abdomens and the measure is abdominal infection prevalence, *not* a sporozoite rate. | PROT:title vs PLAN:256 | A reporting-validity issue (what is the claim), and a general-package issue (assay `analyte`/`claim` metadata). |
| C4 | **IPC status.** Real exports P01-P60 contain **no Cy5/IPC target** (3 targets only; X, Section 5). Repo docs call the IPC "planned, not validated" and `params.yaml` sets `ipc_enabled: false`. Plan v2.1/tracker are written for IPC-in-Pf-well. | `docs/Assay_design.md:24,315`, `conf/params.yaml` ipc block vs PLAN:148-154 | The real dataset is a v1-style run; v2.1 describes a re-run ("round 2", TRK:Cover!4). Pipeline and plan are two different generations. |
| C5 | **Version labels.** Plan header says "Version 2, 2026-10-04"; filename and tracker say v2.1 (19 Oct). | PLAN:5, TRK:Cover!4 | Trivial, but provenance fields should be machine-readable. |
| C6 | **Positive cut-off.** Plan/tracker POS = Ct <= 40; pipeline default `cq_positive_max: 38` with 38-40 "trace, not positive". | PLAN:239, TRK:Study_Rules!32 vs `conf/params.yaml` | Different prevalence from the same Cq table; simulation hit this once (Section 6). |
| C7 | **Threshold rule.** Plan: one fixed threshold per channel for the whole study. Real exports: `Automatic Ct Threshold = TRUE`, per-well threshold values of `0.2` (float), `'0.2'` (string), blank and `2741.9` (Po, P07) while Delta Rn is on a scale of 1e6. | PLAN:236 vs real `Results` columns `Automatic Ct Threshold`, `Ct Threshold` (structure) | The threshold in the file is not in the trace's units, so Cq cannot be re-derived from the exported trace (see 5.2). |

---

## 3 MIQE item-by-item review

Reference: MIQE guidelines (Bustin *et al.*, Clin Chem 2009;55:611-622), the item list the plan itself cites (PLAN:276). A 2025 revision (MIQE 2.0) tightens raw-data and Cq-uncertainty reporting; I recall this from memory, did not look it up, and have not scored against it. **E** = essential, **D** = desirable in the 2009 checklist. "Needs lab metadata" = M: the information exists only at the bench/captain, not in these four files. RT-qPCR items are **not applicable** (DNA template, no reverse transcription step: PLAN:9); template gDNA is of an rRNA gene so no RT-minus control is required, but DNase/RNA carry-over is not an issue for the claim.

### 3.1 Experimental design

| Item | E/D | Status | Evidence | Needs lab metadata |
|---|---|---|---|---|
| Definition of experimental and control groups | E | **met** | Groups, controls and replicates: PLAN:138-146, 177-188 | no |
| Number within each group | E | **met** | 714 + 6 replicates, 60 plates (PLAN:196, TRK:Cover!11-12) | no |
| Assay carried out by core or investigator | D | **unverifiable** | Operator is a `Plate_Run_Log` field, no value (TRK:Plate_Run_Log!2) | M |
| Randomisation / blinding | (good practice) | **met** | Stratified seed 20261001, blinded inter-plate replicates (PLAN:204) | no |
| Pre-registered analysis rules | (good practice) | **met** | PLAN:234 "fixed before any data are generated" | no |

Tally: 2 met, 0 partial, 0 not met, 1 unverifiable (+2 good-practice items met).

### 3.2 Sample

| Item | E/D | Status | Evidence | Needs lab metadata |
|---|---|---|---|---|
| Description of the sample | E | **partial** | Whole mosquito gDNA, blood-fed, species by sibling species; abdomen vs whole-body is inconsistent (C3; PLAN:256 vs PLAN:9) | M (what tissue exactly) |
| Volume/mass of sample processed | D | **unverifiable** | Not stated | M |
| Microdissection / macrodissection | E | **not met** | Not stated; abdomen vs whole mosquito | M |
| Processing procedure | E | **unverifiable** | Storage (ethanol) is in the assignment sheet; processing is not described | M |
| Freezing method / storage conditions and duration | E | **partial** | `specimen_storage` column exists (TRK:Sample_Assignment); duration, temperature not given | M |

Tally: 0 met, 2 partial, 1 not met, 2 unverifiable.

### 3.3 Nucleic acid extraction

| Item | E/D | Status | Evidence | Needs lab metadata |
|---|---|---|---|---|
| Procedure and/or instrument | E | **not met** | Extraction method is absent from all four files; only "extraction batches" are recorded per plate (PLAN:212) | M |
| Name of kit and details of any modifications | E | **not met** | Absent | M |
| Source of additional reagents | D | **not met** | Absent | M |
| Details of DNase or RNase treatment | E | **not met / n.a.** | gDNA target: DNase n.a.; RNase treatment not stated | M |
| Contamination assessment (extraction blank) | E | **met** | ExB x2 per target per plate, own acceptance rule (PLAN:142,224) | no |
| Nucleic acid quantification (instrument, method) | E | **partial** | Concentration "2 ng/uL" asserted (PLAN:9); instrument and method not stated | M |
| Purity (A260/280) | D | **not met** | Not stated | M |
| Yield | D | **not met** | Not stated | M |
| Integrity (RIN/Cq 3'/5' assay) | E | **partial** | IPC (S7 Cq) is a per-sample integrity/inhibition proxy (PLAN:146,154) but it does not report DNA integrity of the parasite target | M (optional) |
| Inhibition testing (Cq dilutions, spike or other) | E | **met** | Per-sample S7 IPC, validation tests IPC-2/IPC-6 (TRK:Validation_Plan!7,11) | no (V00 results needed) |

Tally: 2 met, 2 partial, 6 not met, 0 unverifiable.

### 3.4 Reverse transcription

Not applicable (no RT step). 0 items scored.

### 3.5 qPCR target information

| Item | E/D | Status | Evidence | Needs lab metadata |
|---|---|---|---|---|
| Gene symbol / accession | E | **partial** | "18S rRNA" and, for IPC, AGAP010592 (TRK:Assay_Design!31); no accession for Plasmodium targets | M (accession IDs) |
| Location of each primer by exon/intron; splice variants | D | **not applicable** | Multi-copy rDNA | no |
| Amplicon length | E | **partial** | 95/166/142 bp in PRM:2-8 are v1 values and the plan calls 166 wrong (PLAN:21); v2.1 amplicon lengths for Mal-F/Ova-F D2 with Plasmo2-R are not stated | M |
| In-silico specificity (BLAST) | E | **not met** | Specified as to-do for S7 only (PLAN:78); no result recorded | M |
| Pseudogenes, retropseudogenes, homologs | D | **partial** | Cross-reactivity V01 designed (PLAN:76, TRK:Validation_Plan!15-20); no result | M (V01 result) |
| Sequence alignment | D | **not met** | Absent | M |
| Secondary structure analysis of amplicon | D | **not met** | Absent | M |
| Amplicon sequence verification | E | **not met** | Absent | M |
| Target copy number per genome | (assay-specific) | **not met** | 18S is multi-copy (different per species and stage); no copy-per-genome statement, so parasite load cannot be converted to cells | M |

Tally: 0 met, 3 partial, 5 not met, 0 unverifiable (1 n.a. row).

### 3.6 qPCR oligonucleotides

| Item | E/D | Status | Evidence | Needs lab metadata |
|---|---|---|---|---|
| Primer sequences | E | **partial** | Full in PLAN:52-65 and TRK:Assay_Design!21-33, but **contradicted** by PRM and PROT (C1); the S7 probe sequence is "to be designed" (PLAN:65) | M (decide authoritative table) |
| RTPrimerDB identifier | D | **not met** | Absent | no |
| Probe sequences | D (E in 2009 for probe assays when proprietary) | **partial** | Present for Pf/Pm/Po; S7 probe missing; Pm probe changed from v1 (TRK:Assay_Design!27) | M |
| Location and identity of any modifications | E | **met** | FAM/VIC/NED/Cy5-NFQ-MGB stated (PLAN:52-65) | no |
| Manufacturer of oligonucleotides | D | **unverifiable** | Lot columns exist (TRK:Plate_Run_Log!2) but are empty | M |
| Purification method | D | **not met** | Absent | M |
| Final concentration | E | **partial** | 300/200 nM (plan) vs ~333/417 nM (protocol) (C2) | M |

Tally: 1 met, 3 partial, 2 not met, 1 unverifiable.

### 3.7 qPCR protocol

| Item | E/D | Status | Evidence | Needs lab metadata |
|---|---|---|---|---|
| Complete reaction conditions | E | **partial** | Volume, template, master mix in PLAN:84-102; contradicted by PROT (C2) | M |
| Reaction volume and amount of cDNA/DNA | E | **met** | 12 uL, 2 uL at 2 ng/uL (PLAN:7-9) | no |
| Primer, probe, Mg2+, dNTP concentrations | E | **partial** | Primers/probe given; Mg2+ and dNTP are proprietary to Luna and not stated (acceptable only with kit lot) | M |
| Polymerase identity and concentration | E | **partial** | "Luna Universal Probe master mix" only | M (lot) |
| Buffer/kit identity and manufacturer | E | **met** | Luna Universal Probe qPCR Master Mix, NEB M3004 (PLAN:286) | no |
| Exact chemical constitution of buffer | D | **not met** | Proprietary, not disclosed | no |
| Additives (SYBR Green I, DMSO, etc.) | E | **met** | None, carrier DNA in standards stated (PLAN:119) | no |
| Plate type and manufacturer | D | **partial** | 0.2 mL 96-well block; plate/seal make not stated | M |
| Complete thermocycling parameters | E | **partial** | PLAN:104-113 vs PROT (C2) | M |
| Reaction setup (manual/robotic) | D | **unverifiable** | Not stated | M |
| Manufacturer of the qPCR instrument | E | **met** | QuantStudio 5 (PLAN:10; exports carry type, serial) | no |

Tally: 4 met, 5 partial, 1 not met, 1 unverifiable.

### 3.8 qPCR validation

| Item | E/D | Status | Evidence | Needs lab metadata |
|---|---|---|---|---|
| Evidence of optimisation (gradients, primer/probe concentrations) | D | **not met** | No optimisation record; probe concentration changed v1->v2 by argument, not data (PLAN:23) | M |
| Specificity (gel, sequence, melt, restriction) | E | **partial** | V01 designed (TRK:Validation_Plan!15-20) but no result in the files; probe-based so no melt expected | M (V01 result) |
| For SYBR Green I, Cq of NTC | E | **n.a.** | TaqMan | no |
| Calibration curves with slope and y-intercept | E | **partial** | Planned, acceptance criteria defined (PLAN:132); numbers are in the exports (slope, Y-intercept, R2, efficiency per plate-target) | no (read from exports) |
| PCR efficiency calculated from slope | E | **met** | PLAN:132; exports carry `Efficiency` | no |
| CI for PCR efficiency | D | **not met** | Not computed; efficiency is a point estimate from 6 levels, 12 wells | no |
| r2 of calibration curve | E | **met** | PLAN:132 | no |
| Linear dynamic range | E | **partial** | 6 routine levels over 5 logs; STD7-8 only on V02 (PLAN:129-130) | no |
| Cq variation at lower limit | E | **partial** | V02 "describes" it (PLAN:262) | M (V02 result) |
| Confidence intervals throughout range | D | **not met** | Absent | no |
| Evidence for limit of detection | E | **not met** | Plan itself states LoD is not established (PLAN:262) | M |
| If multiplex, efficiency and LoD of each assay | E | **partial** | Pf+IPC duplex: IPC-2 competition test (TRK:Validation_Plan!7); no data | M (V00 result) |

Tally: 2 met, 5 partial, 4 not met, 0 unverifiable (1 n.a.).

### 3.9 Data analysis

| Item | E/D | Status | Evidence | Needs lab metadata |
|---|---|---|---|---|
| qPCR analysis program (source, version) | E | **partial** | Pipeline in repo; QuantStudio software version not in exports (Instrument Name/Date/User blank) | M |
| Cq method determination | E | **partial** | Preamble: `Quantification Cycle Method = Ct`, "Signal Smoothing On = true", auto baseline/threshold; but plan requires a single fixed threshold per channel (C7) | M |
| Outlier identification and disposition | E | **partial** | Duplicate standards only; samples are singlicate, so within-sample outliers cannot exist (Section 4, D3) | no |
| Results of NTC | E | **met** | Criterion PLAN:223 | no |
| Justification of number and choice of reference genes | E | **not applicable** | Absolute presence/absence, no relative quantification | no |
| Description of normalisation method | E | **partial** | Per-sample S7 used as IPC/gate, not as normaliser; copy numbers are "per reaction" against plate curve, not per cell or per mosquito | M |
| Number of biological replicates | E | **met** | 1 mosquito = 1 specimen, 714 | no |
| Number and stage (RT or qPCR) of technical replicates | E | **partial** | Samples: 1 qPCR well per target per plate; standards/controls duplicated; 6 inter-plate replicates (PLAN:204) | no |
| Repeatability (intra-assay variation) | E | **partial** | Duplicate-standard SD only; no sample-level repeatability | no |
| Reproducibility (inter-assay variation, CV) | D | **partial** | Six inter-plate replicates; positive-control +-2 Ct window (PLAN:225) | no |
| Power analysis | D | **not met** | None | no |
| Statistical methods for result significance | E | **partial** | Prevalence CIs ignore clustering (AUDIT T-04) | no |
| Software (source, version) | E | **partial** | Repo pinned by `environment.yml`; no run manifest (AUDIT P-05) | no |
| Cq or raw data submission with RDML | D | **not met** | Raw exports kept (PLAN:214) but no RDML/standard format | no |

Tally: 2 met, 9 partial, 2 not met, 0 unverifiable (1 n.a.).

**Roll-up (Sections 3.1-3.9, each item scored once):** met 13, partial 29, not met 21, unverifiable 5 = 68 scored (counted by script from the status cells); n.a. 3 (one each in 3.5, 3.8, 3.9; RT section not scored); 2 additional good-practice items met (3.1). The DNase/RNase row is scored not met.

### 3.10 What would move the most items from not met to met

Ten facts, all lab metadata, would close most of the 26 not-met or unverifiable items: (1) extraction kit/protocol/elution volume; (2) quantification instrument, purity and yield per extraction batch; (3) plasmid identity, insert, length and the copies/ng derivation behind 3.92e7; (4) amplicon sequences and in-silico specificity for all four assays; (5) one authoritative oligo table with lots and supplier; (6) the cycling profile and master-mix volumes actually run for P01-P60; (7) QuantStudio software version, analysis settings and calibration dates (the calibration dates *are* in the exports: all 11-22-2024); (8) V00/V01/V02 results; (9) specimen tissue/dissection and storage duration; (10) LoD design decision.

---

## 4 Robustness as a design basis for a general-purpose package

Method: scientific-critical-thinking (assumptions, confounders, controls, replicate structure, failure modes) and scientific-brainstorming (alternative designs). Findings are numbered D-xx so the captain can refer to them.

### 4.1 Assumptions that break for other assays, targets, plate sizes or instruments

| ID | Design assumption (evidence) | Breaks when | What the package must do instead |
|---|---|---|---|
| D1 | **One plate = three fixed target blocks** of 4 columns (Pf cols 1-4, Pm 5-8, Po 9-12) (PLAN:175-188). | 384-well plates, 2-6 targets, targets in the same well (multiplex), genes of interest x samples in rows, plates with more than 8 rows used. | Layout as data: a tidy `well -> {sample, target, role, replicate_group, dilution}` table, the plan generated *from* it, never the reverse. |
| D2 | **Target vocabulary Pf/Pm/Po** and "species" semantics, a shared reverse primer (PLAN:50) so co-detection exclusion is a rule (AUDIT S-06). | Any assay set without shared primers; non-pathogen applications (gene expression, GMO, viral load). | Targets declared in an assay registry (name, channel/reporter, chemistry, expected amplicon, shared-oligo group), specificity relations declared explicitly. |
| D3 | **Samples are singlicate per target; replicates exist only for standards/controls and 6 of 720 slots** (PLAN:177-204). | Any assay where Cq SD, outlier removal or replicate concordance is a gate (gene expression, copy-number, low-copy detection); the MIQE "technical replicates" and "repeatability" items cannot be computed per sample. | Replicate structure is an input (`replicate_group`, `n_expected`), and the engine must run with n = 1, 2, 3+. |
| D4 | **One instrument/dye/channel plan:** QuantStudio 5 (FAM/VIC/NED/ROX/Cy5; x1-x6 filter map) (PLAN:31-44). NED/Cy5 calibration is a hard gate for the *assay*. | Other instruments (CFX, LightCycler, Rotor-Gene), other dye names, passive-reference-free chemistries, 4-channel machines. | A channel/dye model per instrument profile; calibration status as a declared dependency, not a code assumption. |
| D5 | **IPC lives in the Pf well only** (PLAN:150-152): its failure "condemns" all three targets and cannot detect a pipetting miss in the Pm/Po wells (PLAN:152,264). | IPC absent, IPC in every well, IPC as a separate reaction on a 4-channel instrument (Assay_design s10.2), IPC per sample vs per well. | `ipc_scope` (per-well | per-sample | per-plate) and `ipc_well_map` as configuration; well-level and sample-level verdicts both reported. |
| D6 | **Channel-specific control expectations** (PLAN:156-165): Cy5 must *amplify* in Neg_Ctl and be undetermined in NTC/ExB/standards; the three Plasmodium channels are the reverse. | The pipeline applies one expectation per role to all targets (X: 27 false FAIL, Section 6). | Expected outcome is keyed `(role, target)`, not `role`. |
| D7 | **Absolute quantification against a mixed plasmid curve on every plate** (PLAN:117-132), copies/reaction, with a hand-derived 3.92e7 anchor. | Relative quantification, no standards (end-point calls), digital PCR, single-plate studies, curves shared across plates, SYBR. | Quantification mode as a declared strategy (absolute/standard-curve, delta-Cq, presence/absence, shared-curve), each with its own QC. |
| D8 | **Calling rules are study-specific constants:** POS Ct <= 40, 45 cycles, IPC_Ct_max 32 set from the first five accepted plates (PLAN:167,239). | Different cycle number, different assay Ct distribution, any study without a "first five accepted plates" notion. | Rules as a versioned, validated config file; pinned before data; hash recorded in every output. |
| D9 | **Plate identity and ordering from file names** (P01..P60 exports vs tracker R01..R60 and `Plas_18S_rerun_R##.eds`). | Different naming, repeats (`-2`), multi-plate files. | Plate id from a manifest or from the export metadata, not the file name (AUDIT L-03). |
| D10 | **Tracker is the source of truth and is a formula workbook** (TRK:Sample_Assignment, Plate_Maps formulas). | Open-source reuse, version control, CI (Excel formulas with cross-sheet COUNTIFS are not machine-diffable). | Tidy, version-controlled tables; a workbook is an *export*, not the source. |
| D11 | **Biology baked into the plan:** blood-fed abdomen, abdominal prevalence not sporozoite rate, stratified randomisation by bioclimatic zone x site x year x method (PLAN:204,256). | Any other study. | Study-design metadata (`stratification_keys`, `claim`) separate from assay and instrument metadata. |
| D12 | **Fixed Ct window semantic** "detected, not quantifiable" = Ct 36-40 (PLAN:134) tied to this assay's LoD. | Assays with a different LoD/Ct range. | LoD/LoQ as per-assay validated parameters. |

### 4.2 Confounders and failure modes in the plan (independent of generality)

- **Singlicate + stochastic low copy.** At about 10 copies per reaction Poisson sampling alone makes a single well miss in a non-trivial fraction of true positives (V02 row for ~10 copies, TRK:Validation_Plan!29). The six inter-plate replicates (0.8 % of slots) cannot estimate this; the simulation's F03b pair (6 copies, one plate positive, one negative) is the expected behaviour, not an error.
- **Plate = batch = extraction batch mixing.** Randomisation protects against confounding but one extraction blank eluate per plate cannot attribute contamination to a batch if batches mix (TRK:Study_Rules!54).
- **Shared reverse primer** (Plasmo2-R) means Pm/Po wells can show a genuine low-level Pf signal (AUDIT S-06, PLAN:76). The plan defers the rule until V01. Simulated V01 shows the existing specificity check cannot see it (F08).
- **Abdomen vs sporozoite claim** (C3) is a claim-validity confounder: positives are ingested material.
- **Dilution error in the standard** propagates to every plate (3.92e7 anchor undocumented) and shows as a systematic curve offset that no per-plate QC can detect.
- **Calibration:** the NED/Cy5 spectral calibration gate (PLAN:44) is a prerequisite; exports show all calibration dates identical (11-22-2024) (the exports do not say which dye plates were used).

### 4.3 Alternative designs worth stating (brainstorming)

| Alt | Idea | Gain | Cost / risk |
|---|---|---|---|
| A1 | **Triplex + IPC** in one well (PLAN:196) | 10 plates not 60; 75 sample wells/plate | Probe competition; the package must support multi-target wells per well: `Pf` and `IPC` already share a well, so this is the same ingest path |
| A2 | **Duplicate sample wells** with a 2-fold cut in sample capacity | Real Cq SD, within-run outlier rule, MIQE repeatability | Plates double (about 20 triplex plates) |
| A3 | **Shared standard curve** on a reference plate plus a per-plate calibrator | Frees 12 wells per target | Plate-to-plate drift must be bounded; MIQE wants per-run efficiency |
| A4 | **Digital PCR** for the standard and LoD exercise | Standard value anchored absolutely, closes the 3.92e7 question | Cost, off-site |
| A5 | **Spike-in exogenous control** (non-mosquito) in the lysis step | Separates extraction failure from inhibition, which the S7 IPC cannot | An extra oligo set |

---

## 5 Real plate-export structure (structure only; no identifiers reproduced)

Inspected `P01`, then summarised across all 60 files (X).

### 5.1 Workbook schema

- 3 sheets in every file: `Sample Setup` (143 rows x 13 cols), `Amplification Data` (4367 rows x 6), `Results` (143 x 31). Sheet sizes identical on all 60 files.
- Each sheet opens with a **45-row key/value preamble** (instrument type/serial, chemistry `TAQMAN`, experiment type `Standard Curve`, passive reference field (blank), calibration dates, `Quantification Cycle Method`, `Signal Smoothing On`, `Stage/Cycle where Ct analysis is performed`), row 46 blank, **header on row 47**, data from row 48. Some preamble fields (Date Created, User Name, Instrument Name, Run End Time, Experiment File Name) are blank or padded with whitespace.
- `Sample Setup` columns: Well, Well Position, Sample Name, Sample Color, Biogroup Name/Color, Target Name, Target Color, Task, Reporter, Quencher, Quantity, Comments.
- `Amplification Data` columns: Well, Well Position, Cycle, Target Name, Rn, Delta Rn; **96 wells x 45 cycles = 4320 rows**, numeric values stored as strings; one target per well.
- `Results` columns (31): Well, Well Position, Omit, Sample Name, Target Name, Task, Reporter, Quencher, CT, Ct Mean, Ct SD, Quantity, Quantity Mean, Quantity SD, Y-Intercept, R(superscript 2), Slope, Efficiency, Automatic Ct Threshold, Ct Threshold, Automatic Baseline, Baseline Start, Baseline End, Amp Status, Comments, Cq Conf, HIGHSD, DRNMIN, THOLDFAIL, CQCONF, EXPFAIL.
- **No melt-curve sheet** (TaqMan chemistry; no melt expected) and **no multicomponent data** (the plan asks for "all four channels", PLAN:214, so a Cy5/NED multicomponent export is not currently captured).
- Task vocabulary: `STANDARD`, `UNKNOWN`, `NTC`, `Positive control`, `NEGATIVE`. Amp Status: `Amp`, `No Amp`, `Inconclusive`. `Undetermined` is a string in CT.
- **Well layout:** positions verified on one plate (the routine v2.1 layout, plan Section 6, with extraction-blank wells `ExB_*` carried as `Task = NTC`); role and target counts are consistent on all 60 plates. Counts over 60 plates: per target 720 STANDARD, 720 UNKNOWN, 240 NTC (NTC + ExB), 120 Positive control, 120 NEGATIVE. **Targets present: Pf, Pm, Po only. No IPC/Cy5 row on any plate.**

### 5.2 Quirks a general pipeline must survive (and that the simulation reproduces)

1. **Cq reported for `No Amp` wells** with `Cq Conf = 0` (and `CQCONF`, `THOLDFAIL` flags) (the ingest-integrity hazard documented in `ingest_plate.py:4-12`).
2. **`Ct Mean` / `Ct SD` populated for `Undetermined` wells** with large SD, so they are not interpretable replicate statistics.
3. **Threshold units mismatch:** `Ct Threshold` is `0.2` (float or string), blank, or 2741.9 (Po, on one plate inspected) with `Automatic Ct Threshold = TRUE`, while the `Delta Rn` trace is on a scale of 1e6. The threshold in the file is not in the units of the exported trace, so Cq cannot be re-derived from it as exported.
4. **Fit statistics (slope, Y-intercept, R2, efficiency) are repeated on STANDARD *and* NTC rows** and absent on UNKNOWN rows.
5. Mixed types (numbers as strings in `Amplification Data`, mixed float/str in thresholds).
6. `ingest_plate.py` states that 57/60 exports break openpyxl on a malformed workbookView and prefers calamine (docstring `read_sheet`; AUDIT B-04). In this session openpyxl opened all 60 real files and the 7 synthetic files without error, so that claim was not reproduced here; `python_calamine` is not installed, and ingest fell back to openpyxl on the synthetic files.

---

## 6 Synthetic end-to-end simulation

### 6.1 What was generated (all synthetic; `simulated/`)

| Item | Detail |
|---|---|
| Generator | `generate_synthetic.py` reading `neutral_plan.json` (Section 7), seed 20261225, stdlib + numpy/pandas/openpyxl only. Never reads `data/plates` values. |
| Plates | `SYNTHETIC_18S_qPCR_R01..R06.xlsx` (routine, plan s6 layout, 12 samples each) + `..._V01.xlsx` (validation, defined templates). 7 files x 3 sheets, schema as 5.1 (header row 47, 45 cycles). |
| IPC | Cy5 target `IPC` in all 32 Pf-block wells, expected per plan s5.2 (amplifies in samples and `Neg_Ctl`, undetermined in standards/NTC/ExB/Pos_Pf). |
| Specimens | 70 synthetic specimens (`SYN_001..`) incl. 2 inter-plate replicates (72 slots), true copy numbers per target, Poisson detection below 40 copies. |
| Chemistry | Ct = 37.6 - 3.33 log10(copies) + noise (intercept/slope from the *structure* of the real fits, not per-plate copies). |
| Ground truth | `ground_truth/wells_truth.csv` (896 well-target rows), `expected_calls_plan_v21.csv` (plan s9 calls and `plate_target_should_be_withheld`), `expected_curve_fits.csv`, `failure_manifest.json`, synthetic metadata. |

### 6.2 Deliberate failure cases (ground truth)

| ID | Plate | Failure | Expected behaviour of a correct pipeline |
|---|---|---|---|
| F01a | R03 | Inhibition: S7 Ct 35.5 > 32, no parasite DNA | Pf/Pm/Po all INVALID (not NEG) |
| F01b | R03 | Inhibition with a Pf positive (Ct +2.5, IPC 33.2) | Pf POS stands; Pm/Po INVALID |
| F02a/b | R04 | Contamination: NTC_Pf Ct 34.2; ExB_Pm Ct 36.6 | plate x Pf and x Pm fail; their calls withheld |
| F03a | R02 | Outlier standard replicate (+1.9 Ct on STD4 rep 2) | Flagged by replicate dispersion |
| F03b | R01+R05 | Inter-plate replicate pair, 6 copies, one dropout | Discordance reported |
| F04 | R05 | Failed Pm standard curve (slope -2.55 on STD3-6, noisy low end) | plate x Pm fails; calls withheld |
| F05 | R06 | Positive control dropout (Pos_Po rep 2) | FAIL no amplification |
| F06 | R03 | Dead IPC in one `Neg_Ctl` (host stock degraded) | IPC Neg_Ctl criterion fails (plan PLAN:227) |
| F07 | R06 | Host cross-reactivity (`Neg_Ctl` Po Ct 37.4) | FAIL host cross-reactivity |
| F08 | V01 | Pf-high template gives VIC Ct 33.5 | Specificity not clean |

### 6.3 Existing pipeline on a scratch copy (X)

Safe and non-destructive: `bin/` was copied to a scratch directory under the session scratchpad and run only against the synthetic plates; nothing in the repo or in `data/` was written. Steps: `ingest_plate.py` -> `merge_ingest.py` -> `plate_qc.py` -> `cross_reactivity.py` -> `call_targets.py --ipc-enabled`. `scipy` and `python_calamine` are not installed (nothing was installed); these stages do not need them. Re-run with `simulated/run_existing_pipeline_scratch.sh <repo>/bin <scratch>`; outputs are kept in `simulated/scratch_run/`. `call_targets.py` exits 3 on its "guardband is a no-op" gate for this small dataset but writes its outputs first. `replicate_concordance.py`, `randomisation_check.py` and the Nextflow run were not run (they need the tracker-schema assignment sheet).

| Scoring item | Result |
|---|---|
| Ingest of IPC rows | accepted; `IPC` appears as a 4th target with the same roles (14 each); no code change needed |
| Plate-target failures detected | R04xPf (NTC), R04xPm (ExB), R05xPm (eff 80.2 %, R2 0.954, slope -3.91), R06xPo (positive control + host): **4/4** |
| F03a (outlier standard) | **missed**: R02 Pf R2 = 0.991, efficiency in range, curve_ok = True |
| F06 (dead IPC Neg_Ctl) | **missed**: counted `pass` (the no-amplification rule is applied to the IPC) |
| IPC channel control verdicts on clean plates | **27 false FAIL** (13 Neg_Ctl "host cross-reactivity", 14 Pos_Pf "no amplification") |
| Calls on failed plate-targets | **11 positive calls remain** (R04xPf 7, R04xPm 1, R05xPm 2, R06xPo 1) |
| Sample-level IPC rule | matches plan: 5 well-calls INVALID -> `indeterminate`, F01b stays positive |
| 216 sample-target calls vs plan truth | 36 POS agree; 174 NEG agree; 5 INVALID shown as `negative` at well-call level (only `mosq.csv` shows `indeterminate`); 1 POS (Ct 38.3) shown as `trace` |
| V01 cross-reactivity | verdict `cross_reactive`, reason = IPC channel; F08 (VIC bleed) **not detected**; host/positive checks returned n = 0 |
| Replicate pair F03b | pair is present in the data (R01 positive, R05 negative); concordance script not run |

### 6.4 What a general-purpose pipeline must therefore ingest and evaluate (derived from 5 and 6.3; 7.1 items 6-8 carry them)

1. A **long-format target table** (well x target x reporter) where one well may carry several targets; Cq, Amp Status, Cq confidence, flags, threshold and baseline per row.
2. **Role x target expectation matrix** for controls (D6), with IPC-aware expectations.
3. **Replicate model** independent of plate role (n = 1, 2, 3+), dispersion as a QC input (F03a).
4. **QC as a gate with consequences** on calls (withhold/flag at plate x target level), not just a report.
5. **Specificity evaluation from validation-sample wells** with declared composition, not only control wells (F08).
6. Handling of every quirk in 5.2 (Cq on `No Amp`, `Ct Mean` on undetermined, string numerics, threshold units).
7. A **versioned rules file** whose values match the plan (Ct 40 vs 38, IPC_Ct_max) and are hashed into the output.
8. Optional **raw-trace re-analysis** (baseline, threshold, Cq) so the package does not depend on the instrument's Cq alone; the exports contain `Rn`/`Delta Rn` for all wells and cycles.

---

## 7 Proposed instrument- and organism-neutral plan (draft v0, for captain review)

This is the rewrite the review recommends. It is a specification, not an SOP: the project plan (v2.1) becomes one *instance* of it. Machine-readable form: `simulated/neutral_plan.json` (`neutral-0.1`), from which the synthetic experiment is generated.

### 7.1 Structure (what the plan must contain, with the project instance in brackets)

1. **Purpose and claim.** Analyte class, specimen stage and the claim the data can support (here: abdominal infection prevalence, not sporozoite rate; C3). Free-text plus controlled fields `analyte`, `specimen_stage`, `claim`.
2. **Instrument profile.** Well geometry (rows x cols, any of 96/384), dye->filter map, passive reference, calibration prerequisites and where their date is recorded, export dialect, cycles. (QuantStudio 5, 96-well, NED/Cy5 calibration gate.)
3. **Assay registry**, one record per target: id, reporter/quencher, chemistry (hydrolysis probe | intercalating dye), oligo set (sequence, final nM, lot, supplier), amplicon (length, accession/sequence ID, in-silico specificity record), shared-oligo group (groups that share a primer, so co-detection is a declared relationship), role (`analyte` | `internal_control` | `reference`), multiplex partners, validated efficiency/LoD/linear range. (Pf/Pm/Po share Plasmo2-R; S7 IPC multiplexed with Pf.)
4. **Reaction and cycling record.** Volumes, template mass, master-mix identity/lot, cycling table, which step collects data; a single authoritative copy (C1/C2).
5. **Standards.** Material, derivation of copy number (plasmid length, concentration, method), dilution factor, levels, replicates, which levels are routine and which validation-only.
6. **Plate layout as data.** A tidy well table (`plate, well, sample, target, role, replicate_group, quantity`) plus a *generator kind* (`target_blocks`, `target_rows`, `multiplex_wells`, `custom`). Sample replicates per target is a parameter (n = 1, 2, 3+). Roles: sample, standard, NTC, extraction_blank, positive, negative_matrix, IPC, calibrator, inter-plate replicate.
7. **Control expectation matrix** keyed `(role, target-role)`: `undetermined | amplify | amplify_le_max | within_window | any`, with the named failure verdict and the corrective action. (For the IPC channel: negative_matrix amplifies, NTC/extraction blank/standards undetermined.)
8. **Acceptance and calling rules**: R2, slope, efficiency, replicate dispersion (new), positive Cq max, indeterminate band, IPC scope (`per_well` | `per_sample` | `per_plate`) and IPC Cq max, the asymmetry rule (IPC protects negatives only), and the plate-failure consequence (`withhold_calls_for_plate_target`). Versioned, pinned before data, hash recorded in outputs.
9. **Validation plan** (specificity, matrix/inhibition, LoD with replicate numbers and probit, IPC competition), with the result fields that feed MIQE reporting.
10. **Randomisation and study metadata**, separated from assay (stratification keys, seed, inter-plate replicate policy).
11. **Run record** (per plate): operator, instrument id/software version, calibration dates, lots, analysis settings (Cq method, threshold mode and value), exports kept (native file, Results, amplification, multicomponent), repeat linkage. Mapped one-to-one to MIQE fields (Section 3).
12. **MIQE crosswalk**: each field above is tagged with the MIQE item it satisfies, so the methods text can be generated.

### 7.2 What changes from the project plan

| Project plan element | Neutral plan |
|---|---|
| Pf/Pm/Po, Plasmodium, mosquito, S7 | assay registry entries; organism terms appear only in instance data |
| Three fixed 4-column blocks | layout generator kind + tidy well table |
| One IPC topology (Cy5 in Pf well) | IPC record with scope and partner |
| Per-role control rules | `(role, target-role)` matrix |
| Samples singlicate | replicate count parameter; dispersion QC when n >= 2 |
| Ct <= 40, IPC_Ct_max 32 constants | `rules` block, pinned and hashed |
| QuantStudio/NED/Cy5 text | instrument profile |
| Excel formulas as source of truth | version-controlled tables; workbook is an export |
| Abdomen/EIR statements | `claim` metadata |

Carried over unchanged: control taxonomy, IPC-protects-negatives rule, pre-registration, the "detected, not quantifiable" category, per-plate acceptance table, the primer audit step.

### 7.3 What the simulation implements from this plan, and what it does not

Read from `neutral_plan.json`: instrument profile (96-well, 45 cycles, dyes), assay registry (reporters, block columns, IPC), standards, control counts, control-expectation semantics (used to write the ground truth), rules (IPC max, positive Cq max), synthetic model. **Not yet simulated:** layout kinds other than `target_blocks`, 384-well, sample replicates > 1, SYBR chemistry, non-QuantStudio export dialects. These are the first extensions to ask for if the captain accepts the neutral plan (Q8).

---

## 8 Questions for the captain

Each question blocks a specific decision; recommended option first.

1. **Which oligo/cycling record is authoritative for the data in `data/plates` (P01-P60)?**
   Context: C1/C2: plan v2.1, `primers.xlsx` and the `.docx` protocol describe different primers, probe and cycling.
   - A. **The plate in `data/plates` was run with the `.docx`/`primers.xlsx` (v1) conditions; v2.1 is the planned re-run.** *(Recommended: consistent with C4 and with the absence of IPC in the exports.)*
   - B. The exports were run with v2.1 but without the IPC.
   - C. Mixed or unknown: collect per-plate run records first.
   Action: update the "authoritative table" and mark the other files superseded.

2. **What is the intended claim for the paper?**
   - A. **Abdominal infection prevalence** (consistent with PLAN:256). *(Recommended.)*
   - B. Sporozoite rate / EIR (title of the `.docx`); requires head-thorax assay.
   Context: C3. Drives whether the package carries a `stage/claim` field.

3. **Positive cut-off: Ct <= 40 (plan) or <= 38 with 38-40 as trace (pipeline)?**
   - A. **Ct <= 40 as the primary, with 38-40 reported as "low-level" tier.** *(Recommended: the plan fixes it before data, and the pipeline can keep the trace tier as a labelled stratum.)*
   - B. Ct <= 38 as the primary.
   - C. Decide from V02 low-copy results.

4. **Should the general package support singlicate sample wells as first-class (as here) or require duplicates?**
   - A. **Support n = 1, 2, 3+ with replicate dispersion QC when n >= 2.** *(Recommended.)*
   - B. Require n >= 2 (changes this study's design).
   - C. Singlicate only.

5. **Which control-expectation model should the package encode for the IPC?**
   - A. **Per-(role, target) expectation matrix, per-sample IPC scope configurable (this plan: Pf-well only).** *(Recommended.)*
   - B. Fixed IPC-per-well in every reaction.
   - C. IPC as a separate reaction.

6. **What is the plate-QC consequence on calls?**
   - A. **Hard withhold calls at the failed plate x target and list them for re-run; override only with a written reason.** *(Recommended; matches PLAN:230 "re-run in full".)*
   - B. Flag only (current behaviour; AUDIT S-01).
   - C. Per-target option set by study config.

7. **Which lab metadata can the bench supply for the MIQE gaps (Section 3.10)?**
   - A. **All ten items before the next analysis release.** *(Recommended for a publication; some can be supplied from the bench book.)*
   - B. Only extraction kit, standard derivation and software versions (cheapest, closes most essential items).
   - C. None now; the package should not hard-code the MIQE report until these exist.

8. **Do we adopt the synthetic dataset as the package's regression fixture?**
   - A. **Yes: keep `generate_synthetic.py` + ground-truth manifest as a seeded, versioned test suite for the package, extended with a 384-well and a duplicate-sample layout.** *(Recommended.)*
   - B. Use it only for this review.
   - C. Replace with the real plates after the F1 decision.
   Note: F1 (plate-data) and F9 (ownership) decisions are not touched here.

---

9. **Adopt the Section 7 neutral plan structure as the basis for the package design (and for rewriting the project plan as an instance of it)?**
   - A. **Adopt as the working draft; the captain edits it, and the simulation is regenerated from the edited `neutral_plan.json`.** *(Recommended: matches the stated sequence of plan first, software second.)*
   - B. Adopt with changes the captain lists (e.g. IPC scope, replicate default).
   - C. Keep the project plan as the design basis.

---

## 9 Evidence and reproducibility

- Real-plate inspection: openpyxl read-only on all 60 files; output limited to sheet shapes, column names, task/target/status counts, flags and layout classes; no sample names or values reproduced.
- Synthetic: `python3 -I simulated/generate_synthetic.py <outdir>` (seed 20261225) -> `simulated/plates/`, `simulated/ground_truth/`.
- Pipeline: `simulated/run_existing_pipeline_scratch.sh <repo>/bin <scratch>`; outputs in `simulated/scratch_run/` (`target_qc.csv`, `control_qc.csv`, `calls.csv`, `mosq.csv`, `xr.json`, `ipc.csv`).
- Writes outside `data/qpcr-wetlab-miqe-sim/`: scratch copy in the session scratchpad and the status file only; the project, the worktree tracked files and `data/plates` were not modified.
- Limitations: the neutral plan is a draft proposed by this review and has not been reviewed by the captain; the MIQE tallies are my scoring of the checklist against four files and may differ by a few items from a lab's own reading; MIQE 2.0 not scored; `replicate_concordance.py`, `randomisation_check.py`, the Nextflow run and `make_report.py` were not run; the simulated Ct model is a generic linear fit and does not reproduce real inhibition curve shapes; the simulation assumes the IPC is exported as an additional `Target Name` row, as QuantStudio does for multi-reporter wells, which has not been confirmed on a real multi-reporter export.
