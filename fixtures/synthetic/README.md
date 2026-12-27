# Synthetic fixture (Phase 0)

**Everything here is simulated.** No real plate, sample identifier or measurement is read, copied or referenced; the
only thing reused from instrument exports is their *layout* (sheet names, header on row 47, Results columns).

| Path | What it is |
|---|---|
| `core/generate_synthetic.py`, `core/neutral_plan.json` | the vendored generator of `syn-core` (seed 20261225) and its plan; three small edits are listed in the generator's docstring |
| `gen_variant.py` | generator for `syn-384`, `syn-dup`, `syn-v1`, `syn-generic`, `syn-rtq-rel` (written for this repository) |
| `variants.py` | the registry of the ten variants (nine of design 8.2 and `syn-rtq-rel`), their assay designs, their descriptors and the derivations (`syn-core+composition`, `syn-s02`, `syn-s03`, `syn-s04`) |
| `oracle.py` | the independent oracle: a deliberately simple pandas implementation of the rules that imports nothing from `cqgate` |
| `tool.py` | `cqgate fixture generate|verify` (loaded by path from the CLI) |
| `faults.py`, `scenarios/` | the scenario suite (below): the table `scenarios.json`, the seeded fault injector and the digests of the workbooks it changes |
| `variants/<id>/` | the committed form of each variant: `variant.json`, `plan.json` (generator input), `neutral_plan.json`, `ground_truth/`, `expected/` (oracle output), `plates.digest.json`, optional `composition.csv` |

Plate workbooks are **not committed**: they are regenerated on demand (`cqgate fixture generate --out DIR`). Their zip
containers embed timestamps, so `verify` compares a digest of the cell values (`plates.digest.json`, floats rounded to 7 significant digits because
the curve values come from `exp()` kernels that differ in the last bits between CPUs) rather than bytes;
every CSV/JSON under `variants/` is compared byte for byte.

```bash
cqgate fixture generate --out /tmp/fx                  # all variants, plates included
cqgate fixture generate --out /tmp/fx --variant syn-v1 # one variant (parents are built too)
cqgate fixture verify                                   # regenerate everything, compare with variants/, oracle == truth
cqgate fixture verify --variant syn-generic --seed 7    # no committed copy for an override: generated twice and compared
```

## Scenarios

`scenarios/scenarios.json` is the acceptance table of the software-test scenarios: `Q00`-`Q12` and the guards `L-1`-`L-4`.
Each names its injected fault (edits of the `syn-dup` workbooks), the config edits that belong to it (`setup`, before
ingest; `rules`, before the Phase 2 stages) and, per stage, the expected outcome and the PR that owns it. A row with
`"pending": true` is a strict xfail in `tests/regression/test_scenarios.py`; the PR that completes its chain sets it
to `false`. The workbooks are not committed:

```bash
cqgate fixture generate --out /tmp/fx --variant Q02          # one scenario: /tmp/fx/Q02/plates and scenario.json
cqgate fixture generate --out /tmp/fx --variant scenarios    # all of them
```

A plain `generate` also writes them, under `<out>/scenarios/`, and `verify` compares `scenarios/digests.json`.

Changing the oracle or a generator changes `expected/`; record why in `fixtures/CHANGES.md`. A test enforces that.

## The neutral plan of each variant

`neutral_plan.json` is what `plan compile` reads (design 5.3). It is derived from the built variant, so its target ids
are the ones in the workbooks: the vendored core plan's `T1`, `T2`, `T3` appear as `Pf`, `Pm`, `Po` in `syn-core` and
the variants derived from it. Beyond the `neutral-0.1` keys it carries what a config set also needs:

- `profile`: the acceptance policy (see `docs/package-overview.md`); `expectation_rows` (detection variants): the study's
  matrix-control verdict code;
- `control_roles`, `required_checks`, `layout.block_template` (`syn-rtq-rel` only): its controls, taken from its assay
  design (see `docs/package-overview.md`);
- `assays[].block_row`: row offset of a target's quadrant on a 384-well plate;
- `plates[]`: `plate_id`, `class`, `file`, `replicates` and `slots` (sample ids in slot order); `replicates` and the number of slots default to `layout.sample_replicates_per_target` and `sample_slots_per_plate`, and override them for that plate;
- `design.seed` (`null` when not recorded) and `design.primary` (primary plate of each replicate specimen).

`composition.csv`, where a variant has one, belongs in the compiled config set.

## The documented mapping from the generator's ground truth to the oracle's calls

`ground_truth/expected_calls_plan_v21.csv` (generator) is compared with `expected/calls.csv` (oracle) after:

- `plan_v21_call` `POS` / `NEG` / `INVALID` -> `positive` / `negative` / `invalid`;
- any row whose `plate_target_should_be_withheld` is set -> `withheld` (whatever `plan_v21_call` says);
- column names `plate`, `sample_name`, `target` -> `plate_id`, `sample_id`, `target_id`.

On `syn-core` that is 252 rows: 48 withheld, 161 negative, 30 positive, 13 invalid (design 9.2 criterion c).
`tool.check_oracle` implements the mapping; `tests/oracle` asserts it.
