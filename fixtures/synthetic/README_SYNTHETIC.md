# SYNTHETIC DATA - NOT REAL

Everything under this folder is simulated by `generate_synthetic.py` (seed 20261225).
No real plate value, sample identifier or metadata was read into or copied from the project.
Only the export *schema* was reused. Never merge with real plate data.

- plates/            7 QuantStudio-style workbooks (R01-R06 routine, V01 validation), sheets Sample Setup / Amplification Data / Results, header on row 47, 45 cycles, Pf|Pm|Po blocks plus Cy5 IPC rows in the Pf block
- ground_truth/      wells_truth.csv, expected_calls_plan_v21.csv, expected_curve_fits.csv, failure_manifest.json (F01a..F08), synthetic metadata
- scratch_run/       outputs of the EXISTING xeno-qpcr scripts run on a scratch copy of bin/ (see run_existing_pipeline_scratch.sh)
