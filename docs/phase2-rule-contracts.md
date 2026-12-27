# Phase 2 rule contracts (design addendum, PR-A)

This addendum settles the vocabulary and the configuration rules that the Phase 2 QC, gate, calling and
quantification code share. It is the written specification of the oracle (`fixtures/synthetic/oracle.py`) and of the
engine for these rules. Each rule is accepted by the schemas and, until the engine PR named in the registry
(`src/cqgate/model/features.py`) flips its feature, refused by `cqgate validate` (exit 5, naming the feature).
Executable now: sections 3 (`group_by`), 4 (`shift_le`), 5 (`run_mean_sd`), 6 (`positive_control_trend`), 7 (`control:<role>`), 8 (per-target limits) 12 (specificity) and 13 (curve fit). The pipeline names of section 10 are the exception: they are selectable now and executed only from the owner PRs. Every number in an example is illustrative; the engine holds no acceptance default, and values live in profiles, fixtures and example configurations only.

Conventions used by every rule:

- A Cq bound written `cq_max` is **inclusive** and `cq_min_exclusive` is **exclusive**, the same convention as
  `positive_cq_max` and `low_level_cq_min_exclusive` (design 4.6: Cq = 40.000 is within, 40.001 is not). Comparisons
  are decimal-aware on the stored text, so a boundary value is never decided by binary rounding.
- Only wells whose state is `amplified` have a Cq. `excluded` wells are ignored everywhere below.
- "The run" is every plate of the experiment's `plates.csv`.

## 1 The call state `indeterminate`

`CALL_STATES` is `positive, negative, indeterminate, invalid, withheld`. `indeterminate` is what a replicate-policy
table (section 2) returns when its replicate wells cannot support a positive or a negative; the engine never produces
it without a table that names it. The gate does not produce it (`withheld` stays the gate's state) and the internal
control does not produce it (`invalid` stays the internal control's state).

- **Calling order.** The table decides first. The internal-control rule (design 4.6 step 5) then applies to a
  `negative` outcome only: a negative with a failing internal control becomes `invalid`. A `positive` stands and an
  `indeterminate` stays `indeterminate`.
- **Specimen result** (`SPECIMEN_RESULTS`, schema `specimen_result`): `detected` when at least one analyte target is
  `positive`; `not_detected` when every analyte target is `negative`; otherwise `indeterminate` (no positive, and at
  least one analyte target `invalid`, `withheld` or `indeterminate`).
- **Proportions** (design 4.8): the Wilson denominator holds the specimens that are `detected` or `not_detected`;
  `indeterminate` and withheld specimens are excluded from it and their counts are reported beside it.
- A per-target table prints every one of the five states; an `indeterminate` row is never printed as `negative`.

## 2 Replicate-policy clause table (probe P01)

**Configuration.** `calling.replicate_policy` holds either `positive_if` (`any`, `majority`, `all`) **or** `table`,
never both and never neither. A `table` is an ordered list of clauses `{n_amplified, cq_max, cq_min_exclusive, call}`.
`call` is `positive`, `negative` or `indeterminate`. `n_amplified` is at least 1 and is required whenever a Cq bound
is given; a `positive` clause always requires it. A clause with none of the three conditions always matches; the
**last** clause must be one (the explicit fall-through; there is no engine default).

The **effective cut-off** of a target is its `thresholds.positive_cq_max` when stated, otherwise
`calling.positive_cq_max`. `cq_max` may not exceed the effective cut-off of any target, and a `positive` clause
without `cq_max` is capped at it: a table can only be stricter than the cut-off. `cq_min_exclusive` must be below the
upper bound of its clause. A clause that can never decide, because an earlier clause matches whenever it would, is an
error.

**Semantics.** For one sample on one plate and one target, a replicate well *qualifies for a clause* when it is
amplified, its Cq is above `cq_min_exclusive` (if given) and at or below `cq_max` (if given; for a `positive`
clause without it, the target's effective cut-off). A clause *matches*
when the number of wells qualifying for it is at least `n_amplified`. Clauses are tried in order; **the first
matching clause decides the call**. The count does not depend on how many replicate wells the sample has, so one
table serves duplicates and triplicates alike. The representative Cq and the tier follow design 4.6 (minimum Cq among
the amplified wells; `low_level` above the tier threshold).

**Worked example (P01: "positive if both replicates are within 40 or one within 38, else indeterminate").**

```yaml
replicate_policy:
  table:
    - {n_amplified: 2, cq_max: 40, call: positive}
    - {n_amplified: 1, cq_max: 38, call: positive}
    - {n_amplified: 1, call: indeterminate}          # amplified, but not strongly enough to be positive
    - {call: negative}                                # fall-through: nothing amplified
```

| Replicate wells (Cq) | Clause that decides | Call |
|---|---|---|
| 39.5, 39.8 | 1 (two wells at or below 40) | positive |
| 40.000, 38.000 | 1 (both at or below 40: the bound is inclusive) | positive |
| 37.2, not amplified | 2 (one well at or below 38) | positive |
| 39.2, not amplified | 3 (one amplified well, none at or below 38) | indeterminate |
| 40.001, 39.0 | 3 (clause 1 counts one well; clause 2 none) | indeterminate |
| not amplified, not amplified | 4 | negative |

## 3 `withholds: {group_by: <sample attribute>}` and the verdict `group` (probe P02)

**Configuration.** An entry of a check's or an expectation row's `withholds` list is a named scope (`this_target`,
`dependents`, `plate`) or the mapping `{group_by: <attribute>}`, where `<attribute>` is a column of the sample list
(`samples.csv`) other than the join key and
`sample_kind`. Entries combine: the verdict withholds the union of what they name.

**Semantics.** When a verdict that carries `{group_by: A}` fails, let *g* be the value of attribute `A` of the sample
named by the failing control well. The verdict withholds the calls, for the verdict's target, of **every sample whose
value of `A` is *g*, on every plate of the run**; samples with another value are unaffected. The verdict records
`scope.group = {attribute: A, value: g}`. If the failing control well's sample has no value for `A`, the verdict is
`not_evaluable` (never a silent pass) and follows `gate.not_evaluable_as`.

**The verdict table the gate reads.** `withholds` records the scopes as declared, not resolved pairs: each entry is
`{"scope": "this_target" | "dependents" | "plate"}` or `{"group_by": <attribute>}`, and the gate resolves them. A
withholding verdict that names no scope records `this_target` (design 4.5). A verdict that must withhold by group but
has no group to name (no wells, a sample without the value, a level omitted in full) is `not_evaluable` and records
`this_target` beside `group_by`. A check that fails in several groups writes one row per group, so
(plate, target, check) is not unique; `verdict_id` is. `plate_id` and `target_id` repeat the scope as flat columns,
`*` standing for every plate or target.

**Worked example.** `samples.csv` has a column `batch`: S_001-S_005 are in batch E1 and S_006-S_010 in batch E2. The
extraction blank `ExB_E1` is a member of E1 and amplifies at Cq 36 for target A, so `extraction_blank_clean` fails
with `scope.group = {attribute: batch, value: E1}`. With `withholds: [{group_by: batch}]`, the calls of S_001-S_005 for target A are
withheld and those of S_006-S_010 stay callable (subject to their own verdicts).

**At the gate.** A sample with no value for the attribute is withheld too, and a failing verdict without a
`scope.group` withholds the target on every plate: nobody can tell which samples are clean. A `not_evaluable` verdict
without a group that records `this_target` closes its own pair only; the stand-in for a missing verdict records
nothing, so it withholds the target on every plate. A verdict is grouped by the `group_by` it
declares; the configured entries apply only when it declares none. A pair with only some
samples withheld stays `open` and lists them in `withheld_samples` and in the re-run list. A `scope.group.value` that
no listed sample has for that attribute is refused (exit 9). A verdict of a `withhold` check that did not pass and
blocks nothing is listed in `review_checks` and in the `review` section of the re-run list: one with nothing to close
(for example a `dependents` entry on an analyte), or a `not_evaluable` one under `gate.not_evaluable_as: pass`.

## 4 Expectation outcome `shift_le` (probe P03)

**Configuration.** An expectation row with `outcome: shift_le` carries `shift: {reference_role, max_shift_cq}`. The
reference role is a declared control role (not `sample`), other than the row's own, with wells for the same target on every layout
of the run that has wells of the row's role for a target the row applies to;
`max_shift_cq` is at least 0. A required check must judge the row for every target it applies to that has wells of
its role (a control check of that role; `standards_complete` for internal-control targets only). A row no check
judges, such as one for role `sample`, is refused.

A `standard` row for a target that is not an internal control states `amplify` or `any`: `standards_complete`
judges no other outcome there, so any other is refused.

**Semantics.** For each well of the row's role and target on a plate, the reference value is the arithmetic mean Cq
of the amplified wells of `reference_role` on the same plate and the same target. The well passes when it is
amplified and **Cq - reference <= max_shift_cq** (earlier than the reference always passes; a shift exactly equal to
the limit passes). A well that does not amplify fails. The row's `aggregation` combines the wells as for any outcome.
If no `reference_role` well is amplified on that plate and target, the verdict is `not_evaluable`.

**Worked example (inhibition: the internal control in the matrix control may be at most `max_shift_cq` later than in
the no-matrix control).** Reference wells of role `no_matrix_control` have Cq 24.1 and 24.3, so the reference is
24.2. With `max_shift_cq: 1.5` the limit is 25.7. Matrix-control wells at 25.2 and 25.7 pass; a well at 26.0 (shift
1.8) fails, and so does a well that does not amplify.

## 5 Window centre `run_mean_sd` (probe P04)

**Configuration.** `window: {center: run_mean_sd, k_sd: k}` with `k > 0`. It takes no `half_width_cq`; the other
centres (`plate_median`, `run_median`, `reference_series`) keep `half_width_cq` and take no `k_sd`. The run needs at
least three wells of the row's role for each target that has any.

**Semantics.** For each well under test, pool the **other** amplified wells of that role on that target across
**all plates of the run**, including the plate under test. Let *m* be their mean and *s* their sample standard
deviation (n - 1). The well passes when **m - k*s <= Cq <= m + k*s**. With fewer than two other pooled wells (fewer
than three in all) *s* is undefined and the verdict is `not_evaluable`. If *s* is 0 the window is the single value
*m*. A well is left out of its own reference because otherwise, in a small pool, no value could fail.

**Worked example (k = 2).** Positive-control Cq over six wells on three plates: 30.1, 30.3, 30.2, 30.0, 30.1 and
33.5. For 33.5 the other five give m = 30.14 and s = 0.114, a window of 29.912 to 30.368, so it fails. For 30.0 the
other five give m = 30.84 and s = 1.489, a window of 27.861 to 33.819, so it passes, as do the remaining wells. Note
that a plate that drifts as a whole inflates *s* and can hide itself: in 30.1, 30.3, 30.2, 30.0, 33.0, 33.2 the well
33.2 is tested against m = 30.72 and s = 1.279, a window of 28.161 to 33.279, and every well passes. The cross-plate
check in section 6 exists for that case.

## 6 Check `positive_control_trend` (probe P04, plate drift)

**Configuration.** The id is added to `qc.required_checks`, with a consequence in `checks` and
`qc.positive_control_trend: {k_sd: k}` (`k > 0`). Each analyte, reference and calibrator target on the layouts needs
positive-control wells on at least three plates.

**Semantics.** Scope `run`, one verdict per target. For each plate with amplified positive-control wells, *m_p* is the
mean Cq of those wells. For each plate *p*, take the other plates' *m* values: their mean *mu* and sample standard
deviation *s* (n - 1). Plate *p* is flagged when **|m_p - mu| > k * s**. At least three plates are needed (two other
plates give a standard deviation); fewer gives `not_evaluable`. The verdict fails when any plate is flagged, and lists
the flagged plates in `observed`. The configured consequence (`on_fail` and `withholds` of
`checks.positive_control_trend`) governs; for this run-scope check `this_target` means the plate x target pairs of
the flagged plates. This is the exception to section 3: the verdict's `withholds` holds those `{plate_id, target_id}`
pairs, not the declared scopes, which would reach every plate. A `not_evaluable` trend names the target's pairs on
every plate. `validate` refuses `dependents` in this check's `withholds`: a plate mean has no dependents. Leaving the
plate under test out of its own reference is what lets a single drifting plate be seen.

**Worked example (k = 3).** Plate means 30.2 (G01), 30.1 (G02), 30.3 (G03), 32.4 (G04). G04 against the others
(mu = 30.2, s = 0.1): the difference is 2.2, above 0.3, so G04 is flagged. G01 against the others
(mu = 30.933, s = 1.274): the difference is 0.733, below 3.822, so G01 is not flagged, and likewise G02 and G03.
Comparing to a stored reference series is not part of this revision.

## 7 Check `control:<role>` for a custom control role

**Configuration.** For any custom role declared in `rules.control_roles` (not `sample`, nor a role a built-in check
reads), `control:<role>` is a check id (scope `plate_target`); it needs a consequence in `checks` like every required
check, equal to the `on_fail` of the role's rows where they state one. A required one needs wells of that role on
every plate x target that a row of the role applies to.

**Semantics.** It evaluates the expectation rows of that role exactly as the built-in role checks do (design 4.4):
the most specific row for each well, aggregation per row, one verdict per plate x target, and it carries the row's
reason code. A role with wells and no such check is the unchecked role PR #4 recorded as a follow-up.

**Worked example.** A role `no_rt` with an expectation row `outcome: undetermined` for analyte targets. The check
`control:no_rt` fails on a plate x target where any `no_rt` well amplifies, with that row's `verdict_code`.

## 8 Per-target `curve_fit` and `replicate_dispersion` limits (probe P05)

**Configuration.** An assay target's `thresholds` may carry `curve_fit: {r2_min, slope_range, efficiency_pct_range,
min_levels}` and `replicate_dispersion: {max_std_replicate_range_cq}`, with the `provenance` string every per-target
threshold needs. Each is a partial override. The check must be a required check, or the override is an error.

**Semantics.** The effective limit of a target is the per-target value where it states one, otherwise the value in
`rules.qc`, key by key. Nothing else about the check changes. Neither check reads internal-control targets, so an
internal-control target takes no such override. `min_levels` is at least 1 (a fit still needs two levels) and must be
met by the standard wells of every layout for that target; `max_std_replicate_range_cq` is at least 0.

**Worked example.** `qc.curve_fit.r2_min` is 0.99. Target B states `thresholds.curve_fit.r2_min: 0.97` with a
provenance. A fit with R2 0.975 fails for target A and passes for target B.

## 9 Standards `quantity_unit`, `unit_conversion` and `background` (probes P08, P09)

**Configuration.** A `unit_conversion` needs `absolute_quantification` in `analysis.pipelines`. A target's `standards`
declaration may carry `quantity_unit` (text) and `unit_conversion:
{to_unit, factor}`; `factor` is above 0, `to_unit` differs from `quantity_unit`, and a conversion needs its unit.
`standards` is a closed mapping: a key its schema does not declare is an error.

**Semantics.** The `levels` are declared in `quantity_unit`. The curve is fitted on the declared quantities. A
quantity read from the curve is reported in `to_unit` as **declared quantity x factor**; its interval scales by the
same factor and the Cq values are untouched.

**Worked example.** Levels 5.0e4, 5.0e3 and 5.0e2 IU/mL with `unit_conversion: {to_unit: copies_per_reaction,
factor: 5}`. A sample whose curve reading is 4.0e3 IU/mL is reported as 2.0e4 copies per reaction.

**`background` is refused until Phase 4.** A background of a standard series changes the efficiency per matrix,
which is Phase 4 work. A configuration that states it exits 5 with "not supported until Phase 4"; it is never
accepted and ignored.

## 10 `experiment.analysis.pipelines`

**Configuration.** `analysis: {pipelines: [{name, params}]}` is required in `experiment.yaml` and has no engine
default. `name` is a registered pipeline (`detection_calls`, `absolute_quantification`, `relative_quantification`),
listed at most once; `params` is required and is validated against the schema the pipeline registers (none declare
parameters yet, so `params` must be `{}`). `relative_quantification` is a registered name that validation refuses
until it is built. `absolute_quantification` needs `detection_calls` listed before it. `detection_calls` and
`absolute_quantification` are selectable now and are executed only from their owner PRs (PR-E and PR-F). A neutral
plan states `analysis` too; `plan compile` refuses a plan without it.

**Semantics.** Each listed pipeline runs once, in the listed order, on the gated observations. `detection_calls`
produces the calls table; `absolute_quantification` adds quantities to positive calls on open pairs. A pipeline
that is not listed does not run.

## 11 The registries

- **Feature registry** (`cqgate.model.features`): one entry per rule feature with `executable`, `owner` (the PR that
  enables it) and the schema key and value paths it covers. Validation reports every use of a non-executable
  feature, naming it and where. `tests/contract/test_rule_feature_registry.py` walks the rules, assay and
  experiment schemas and fails for any accepted key or value that is neither in the frozen Phase 1 baseline nor
  registered, so a rule cannot be accepted and ignored.
- **Check registry** (`cqgate.model.registry`): `register_check(id, scope, fn)` binds behaviour to a declared id (or
  adds one) at a verdict scope (`well`, `plate_target`, `plate`, `run`). `check_ids()` is the content configuration
  is validated against; `control:<role>` ids are accepted for declared custom roles.
- **Pipeline registry**: `register_pipeline(name, fn, params_schema=...)` binds a function and the schema of the
  parameters it reads.

## 12 Check `specificity` with a declared composition

**Configuration.** `rules.checks.specificity` gives the consequence, and
`rules.qc.specificity.required_evidence: {host_negative_wells, own_positive_wells}` (both at least 1) the evidence;
the second is required when an experiment with a `validation` plate configures the check. The composition is
`composition.csv` beside `experiment.yaml`: `plate_id, well, target_id, sample_id, expected, material`, where
`expected` says whether the probe set of `target_id` must (`present`) or must not (`absent`) detect the sample, and
`material` (optional) is `host_negative`, `target_positive` or `other`. Only plates of class `validation` are
declared; a plate with any row declares every analyte sample well.

**Semantics.** `cqgate qc` runs the check whenever `rules.checks.specificity` is configured. One verdict per `validation` plate (scope `plate`, target `*`), run by `cqgate qc`. A well is *detected* when amplified at or below
`qc.control_amplification_cq_max` (absent: the target's effective cut-off). `inconclusive` and `excluded` wells are no
evidence. Each analyte target needs `own_positive_wells` detected wells declared `present` and `host_negative_wells`
read wells declared `absent` of material `host_negative`. A detected well declared `absent` is an off-target relation
*source -> target*, one for each target its sample is declared to hold on that plate, or `host` when it holds none.

- Any relation: `fail`, `cross_reactive`, whether or not the other evidence is complete.
- No relation and short evidence, or no composition: `not_evaluable`, `insufficient_evidence`; never a pass.
- Otherwise `pass`.

A required check with no `validation` plate is `not_evaluable` on every plate. A `host_negative` well counts as host evidence only when its sample holds no target on that plate; the engine is stricter than the oracle here, which counts every `host_negative` well. A non-pass verdict
`withholds` the declared scopes (`this_target` when the check names none); `excluded_wells` lists the omitted wells it
declared.

A shared-oligo group is named as `declared_relation` and suppresses nothing. A `withhold` whose only scope is
`dependents` is recorded as `review` while no calling rule that relies on specificity (`codetection_exclusion`) is
enabled (design 4.5).

**Worked example.** S1 is declared to hold A, H to hold host material only; the cap is 40. B reads S1 at 33.5 and
nothing else off-target: `fail`, A -> B. With that well not amplified and A's well on H excluded:
`not_evaluable`, `host_negative=0<1`.

## 13 Curve fit, dispersion and vendor cross-check

**Curve fit.** One fit per plate x target (internal controls aside): least squares of Cq on log10 of the declared
quantity over the amplified standard wells; no well is dropped. A fit needs two levels and three wells. `curve_fits`
records the slope, intercept and efficiency with their intervals at `qc.curve_fit.confidence_level` (required with the
check; the engine holds no level), R2 and the lowest leave-one-out R2. A curve is judged on its point estimates.
`qc.curve_fit.judge_by: confidence_interval` judges slope and efficiency on the intervals instead: a limit fails only
when the whole interval lies outside its range; a slope interval that reaches zero has no bounded efficiency and fails
it. R2 is always the point estimate. Fewer than `min_levels` amplified levels, or no fit, is `not_evaluable`.

**Replicate dispersion.** The exact Cq range of each standard level with two or more amplified wells against
`max_std_replicate_range_cq` (a range equal to the limit passes). The evidence of a level over the limit is its well
farthest from the fitted line. Without a fitted line or a replicated level the verdict is `not_evaluable`.

**Vendor cross-check.** Information only: `on_fail` is `review` (or `none`), never `withhold`. Each exported statistic
of the standard wells is compared with the package's fit where `qc.vendor_crosscheck.{slope, intercept, r2,
efficiency_pct}` states a tolerance; other differences are recorded. An export without statistics passes with
`vendor: null`.

**In `cqgate qc`.** `curve_fit` and `replicate_dispersion` run when required; `vendor_crosscheck` runs whether or not it
is required. The fits are written to `curve_fits.csv`. A standard well names no sample, so under `group_by` a failing
curve check is `not_evaluable` (section 3).
