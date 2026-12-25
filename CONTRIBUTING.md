# Contributing

This repository holds two things that must not be confused.

1. **The legacy pipeline** (`bin/`, `modules/`, `main.nf`, `conf/`, the legacy tests `tests/test_*.py`). It is
   **frozen** (design decision D-P0): its QC is reported, not enforced, so its results are not reportable. Only
   documentation changes are accepted there; a CI test fails if code or identity metadata (`LICENSE`,
   `CITATION.cff`, `nextflow.config`) changes.
2. **The replacement package**, working name `qpkg`, in `src/qpkg`, with `fixtures/`, `scripts/` and the new test
   tiers under `tests/`. Phase 0 (this state) is the skeleton, the committed JSON Schemas, the synthetic fixture with
   its independent oracle, and a red acceptance suite. `docs/package-overview.md` explains the layout.

## Ground rules

- **No third-party code.** Implement from the design, published specifications and method papers only. Never copy
  or paraphrase the source of another qPCR package. Reuse of this repository's own legacy code is allowed but must
  be listed in `docs/provenance-of-code.md`.
- **No real data.** Nothing reads, bundles or references real plate exports or the real sample sheet. The only data in
  the package are the synthetic fixtures, each labelled synthetic. Decisions about how real data would be supplied
  are not made here.
- **Identity is isolated** in `src/qpkg/_identity.py`. Do not hard-code the name, repository URL or licence anywhere
  else, and do not edit `LICENSE`, `CITATION.cff` or ownership metadata.
- **Neutral core.** No organism, specimen, instrument or study term in package code, defaults or generic output.
- **Scientific parameters live in hashed config**, not on the command line and not in code.

## Working

```bash
pip install -e ".[dev]"
ruff check .
python -m pytest tests/unit tests/contract tests/schema tests/golden tests/oracle tests/regression   # ~3 min
qpkg fixture verify                       # regenerate every variant, compare with fixtures/synthetic/variants
python -m pytest tests/test_*.py          # the legacy suite, needs the legacy dependencies (environment.yml)
```

### The acceptance suite is red until a phase delivers

Every test id of design sections 8.3-8.5 exists in `tests/regression/` as `@acceptance(id, phase)`, a **strict
xfail** that expects `NotImplementedError`. They are converted deliberately, in the phase named in the decorator:
replace `@acceptance` with `@converted(id, phase)` (which keeps the id in the registry) and make the test pass. A stub that starts passing while still decorated breaks CI (strict), and
a stub that fails for any other reason than "not implemented" is a real failure. Never loosen `raises=`.

### Changing the fixture or the oracle

Both live under `fixtures/synthetic/`. The oracle shares no code with the package; keep it that way. Any change
to a variant's `expected/` needs an entry in `fixtures/CHANGES.md` (which rule changed and why); `tests/contract`
enforces it. Regenerate the committed fixture with
`qpkg fixture generate --out fixtures/synthetic/variants` (the plate workbooks it writes are git-ignored).

### Renaming the package

`python scripts/rename_package.py NEWNAME` (CI proves it with `rename-dry-run`).
