# Project record

Point-in-time planning records dated **2026-12-25**, kept so the work can be continued on another device. They describe the repository as of commit `20d9b62` (before Phase 0) and are not updated as the code changes. Each report is available as Markdown (`report.md`) and a self-contained HTML rendering (`report.html`).

## Reading order

1. [`codebase-audit/`](codebase-audit/report.md) - audit of the existing pipeline: findings, priorities and the open decisions F1 and F9.
2. [`wetlab-miqe-sim/`](wetlab-miqe-sim/report.md) - wet-lab MIQE review and the synthetic simulation write-up. The simulated data it describes is vendored under `fixtures/` by Phase 0 and is not duplicated here.
3. [`package-landscape/`](package-landscape/report.md) - survey of existing qPCR packages and standards.
4. [`package-design/`](package-design/report.md) - design specification for the new package (it uses the placeholder name `qpkg`; the package is now named `cqgate`).
5. [`DECISIONS.md`](DECISIONS.md) - the project owner's choices on the above, and the two decisions still open (F1, F9).

## Notes

- The reports were copied unchanged except for sanitizing: local absolute paths and one tool name were replaced with generic references. No specimen identifiers, plate values or contact details are included.
- Paths and line numbers in the reports refer to the repository state they were written against.
