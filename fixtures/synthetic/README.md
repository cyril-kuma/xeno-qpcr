# Synthetic fixture (Phase 0)

**Everything here is simulated.** No real plate, sample identifier or measurement is read, copied or referenced; the
only thing reused from instrument exports is their *layout* (sheet names, header on row 47, Results columns).

| Path | What it is |
|---|---|
| `core/generate_synthetic.py`, `core/neutral_plan.json` | the vendored generator of `syn-core` (seed 20261225) and its plan; two small edits are listed in the generator's docstring |
| `gen_variant.py` | generator for `syn-384`, `syn-dup`, `syn-v1`, `syn-generic` (written for this repository) |
| `variants.py` | the registry of the nine variants of design 8.2, their descriptors and the derivations (`syn-core+composition`, `syn-s02`, `syn-s03`, `syn-s04`) |
| `oracle.py` | the independent oracle: a deliberately simple pandas implementation of the rules that imports nothing from `qpkg` |
| `tool.py` | `qpkg fixture generate|verify` (loaded by path from the CLI) |
| `variants/<id>/` | the committed form of each variant: `variant.json`, `plan.json`, `ground_truth/`, `expected/` (oracle output), `plates.digest.json`, optional `composition.csv` |

Plate workbooks are **not committed**: they are regenerated on demand (`qpkg fixture generate --out DIR`). Their zip
containers embed timestamps, so `verify` compares a digest of the cell values (`plates.digest.json`, floats rounded to 7 significant digits because
the curve values come from `exp()` kernels that differ in the last bits between CPUs) rather than bytes;
every CSV/JSON under `variants/` is compared byte for byte.

```bash
qpkg fixture generate --out /tmp/fx                  # all variants, plates included
qpkg fixture generate --out /tmp/fx --variant syn-v1 # one variant (parents are built too)
qpkg fixture verify                                   # regenerate everything, compare with variants/, oracle == truth
qpkg fixture verify --variant syn-generic --seed 7    # no committed copy for an override: generated twice and compared
```

Changing the oracle or a generator changes `expected/`; record why in `fixtures/CHANGES.md` and update its digest
table (`python scripts/fixture_digests.py`). A test enforces that.

## The documented mapping from the generator's ground truth to the oracle's calls

`ground_truth/expected_calls_plan_v21.csv` (generator) is compared with `expected/calls.csv` (oracle) after:

- `plan_v21_call` `POS` / `NEG` / `INVALID` -> `positive` / `negative` / `invalid`;
- any row whose `plate_target_should_be_withheld` is set -> `withheld` (whatever `plan_v21_call` says);
- column names `plate`, `sample_name`, `target` -> `plate_id`, `sample_id`, `target_id`.

On `syn-core` that is 252 rows: 48 withheld, 161 negative, 30 positive, 13 invalid (design 9.2 criterion c).
`tool.check_oracle` implements the mapping; `tests/oracle` asserts it.
