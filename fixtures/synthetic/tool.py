"""`cqgate fixture generate|verify` implementation (design 8.2, 8.6, 9.2).

Lives with the fixtures, not in the package: it drives the generators and the independent oracle, and shares no
code with `cqgate`. Loaded by `cqgate.cli.fixture` by path. SYNTHETIC DATA ONLY.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd

HERE = Path(__file__).resolve().parent
COMMITTED = HERE / "variants"
sys.path.insert(0, str(HERE))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"_syn_{name}", HERE / f"{name}.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


V = _load("variants")
ORACLE = _load("oracle")
GEN = _load("gen_variant")
FAULTS = _load("faults")

CANON_FILES = ("variant.json", "plan.json", "neutral_plan.json", "composition.csv", "plates.digest.json")
CANON_DIRS = ("ground_truth", "expected")


def _cell(value: Any) -> Any:
    # 7 significant digits: the Amplification Data curves come from vectorised exp(), whose last bits differ
    # between CPU kernels (AVX-512 vs AVX2); a drift of the generator moves values far more than that.
    return format(value, ".7g") if isinstance(value, float) else value


def content_digest(path: Path) -> str:
    """Digest of the cell values of a workbook: stable although the zip container embeds timestamps."""
    h = hashlib.sha256()
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    for ws in wb.worksheets:
        h.update(f"#{ws.title}\n".encode())
        for row in ws.iter_rows(values_only=True):
            h.update((json.dumps([_cell(v) for v in row], default=repr, separators=(",", ":")) + "\n").encode())
    wb.close()
    return h.hexdigest()


def split(names: list[str] | None) -> tuple[list[str] | None, list[str]]:
    """(variant ids, scenario ids) named by `--variant`; no name means everything, `scenarios` every scenario."""
    known = list(FAULTS.scenarios())
    if not names:
        return None, known
    wanted = [s for n in names for s in (known if n == "scenarios" else [n])]
    return [n for n in wanted if n not in known], [n for n in wanted if n in known]


def build_scenarios(ids: list[str], out_root: Path, base_root: Path) -> dict[str, dict[str, str]]:
    """Inject every scenario of `ids` into the built base variant; returns the digests of the changed workbooks."""
    base = base_root / FAULTS.table()["base_variant"] / "plates"
    digests = {}
    for sid in ids:
        changed = FAULTS.build(sid, base, out_root / sid)
        digests[sid] = {n: content_digest(out_root / sid / "plates" / n) for n in changed}
    return digests


def _check_digests(found: dict[str, dict[str, str]]) -> list[str]:
    committed = json.loads(FAULTS.DIGESTS.read_text())
    problems = [f"scenario {sid}: workbook digests differ from {FAULTS.DIGESTS.name}"
                for sid, digests in found.items() if committed.get(sid) != digests]
    stale = set(committed) - set(FAULTS.scenarios())
    return problems + [f"scenario {sid}: in {FAULTS.DIGESTS.name} but not in the table" for sid in sorted(stale)]


def expand(variants: list[str] | None) -> list[str]:
    wanted = list(V.VARIANTS) if not variants else list(variants)
    for v in wanted:
        if v not in V.VARIANTS:
            raise SystemExit(f"unknown variant {v!r}; known: {', '.join(V.VARIANTS)}")
    closure = set(wanted)
    for v in wanted:
        parent = V.VARIANTS[v].get("parent")
        if parent:
            closure.add(parent)
    return [v for v in V.VARIANTS if v in closure]


def _write_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _build_core(out: Path, plan: str | None, seed: int | None) -> dict[str, Any]:
    plan_obj = json.loads(Path(plan).read_text()) if plan else V.core_plan()
    if seed is not None:
        plan_obj["synthetic_model"]["seed"] = seed
    with tempfile.TemporaryDirectory() as tmp:
        plan_path = Path(tmp) / "plan.json"
        _write_json(plan_path, plan_obj)
        subprocess.run([sys.executable, "-I", str(HERE / "core" / "generate_synthetic.py"), str(out), str(plan_path)],
                       check=True, capture_output=True, text=True)
    return plan_obj


def _build_generated(vid: str, out: Path, plan: str | None, seed: int | None) -> dict[str, Any]:
    spec = json.loads(Path(plan).read_text()) if plan else V.generated_spec(vid)
    if seed is not None:
        spec["seed"] = seed
    GEN.build(spec, out)
    return spec


def build_variant(vid: str, out_root: Path, plan: str | None = None, seed: int | None = None) -> Path:
    """Generate one variant (plates + ground truth + oracle expectations) into out_root/<vid>."""
    info = V.VARIANTS[vid]
    out = out_root / vid
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    spec: dict[str, Any] | None = None
    if info["kind"] == "core":
        spec = _build_core(out, plan, seed)
        _write_json(out / "plan.json", spec)
    elif info["kind"] == "generated":
        spec = _build_generated(vid, out, plan, seed)
        _write_json(out / "plan.json", spec)
    else:
        if plan or seed is not None:
            raise SystemExit(f"{vid} is derived from {info['parent']}; --plan/--seed apply to that variant")
        V.derive(vid, out_root / info["parent"], out)
        _write_json(out / "plan.json", {"derived_from": info["parent"], "seed": info["seed"],
                                        "derivation": info["purpose"]})
    desc = V.descriptor(vid, spec)
    _write_json(out / "variant.json", desc)
    base = spec if info["kind"] == "core" else V.core_plan()
    _write_json(out / "neutral_plan.json", V.neutral_plan(desc, base, (spec or base)["standards"],
                                                          pd.read_csv(out / "ground_truth" / "wells_truth.csv")))
    comp = out / "composition.csv"
    results = ORACLE.run_oracle(desc, out / "plates", comp if comp.exists() else None)
    ORACLE.write_expected(results, out / "expected")
    _write_json(out / "plates.digest.json",
                {f.name: content_digest(f) for f in sorted((out / "plates").glob("*.xlsx"))})
    (out / "README_SYNTHETIC.md").write_text(
        f"# SYNTHETIC DATA - NOT REAL\n\nVariant `{vid}`: {info['purpose']}.\nSeed {desc['seed']}. Generated by "
        "fixtures/synthetic; never merge with real plates.\n", encoding="utf-8")
    return out


def generate(out: Path, variants: list[str] | None = None, plan: str | None = None,
             seed: int | None = None) -> list[Path]:
    wanted, cases = split(variants)
    base = FAULTS.table()["base_variant"]
    names = expand(wanted) if wanted is None or wanted else []
    if plan or seed is not None:
        cases = []
        asked = list(variants or [])
        if len(asked) != 1 or V.VARIANTS.get(asked[0], {}).get("kind") in (None, "derived"):
            raise SystemExit("--plan/--seed need exactly one non-derived --variant")
    built = []
    for vid in names:
        override = V.VARIANTS[vid]["kind"] != "derived"
        built.append(build_variant(vid, out, plan if override else None, seed if override else None))
    if cases:
        # scenarios sit beside the variants when named, and under scenarios/ when everything is generated
        root = out / "scenarios" if wanted is None else out
        with tempfile.TemporaryDirectory() as tmp:
            source = out if base in names else Path(tmp)
            if base not in names:
                build_variant(base, source)
            build_scenarios(cases, root, source)
        built += [root / sid for sid in cases]
    return built


# ------------------------------------------------------------------ oracle vs generator ground truth

def _text(series: pd.Series) -> pd.Series:
    return series.astype(object).where(series.notna(), "").astype(str)


def check_oracle(vdir: Path) -> list[str]:
    """The oracle's expected calls and curve fits must equal the generator's ground truth (criterion c)."""
    problems: list[str] = []
    name = vdir.name
    truth = pd.read_csv(vdir / "ground_truth" / "expected_calls_plan_v21.csv")
    calls = pd.read_csv(vdir / "expected" / "calls.csv", keep_default_na=False, na_values=[""])
    mapped = truth.rename(columns={"plate": "plate_id", "sample_name": "sample_id", "target": "target_id"}).copy()
    mapped["call"] = mapped.plan_v21_call.map({"POS": "positive", "NEG": "negative", "INVALID": "invalid"})
    withheld = mapped.plate_target_should_be_withheld.notna() & (mapped.plate_target_should_be_withheld != "")
    mapped.loc[withheld, "call"] = "withheld"
    merged = mapped.merge(calls, on=["plate_id", "sample_id", "target_id"], how="outer", suffixes=("_truth", ""),
                          indicator=True)
    if (merged._merge != "both").any():
        problems.append(f"{name}: oracle/truth rows differ: {int((merged._merge != 'both').sum())} unmatched")
        return problems
    diff = merged[merged.call_truth != merged.call]
    if len(diff):
        problems.append(f"{name}: {len(diff)} oracle call(s) disagree with ground truth, e.g. "
                        f"{diff.iloc[0][['plate_id', 'sample_id', 'target_id', 'call_truth', 'call']].to_dict()}")
    if "n_wells_truth" in merged.columns or "n_wells" in truth.columns:
        flags_t = _text(merged["replicate_flags_truth"]) if "replicate_flags_truth" in merged else None
        if flags_t is not None and (flags_t != _text(merged["replicate_flags"])).any():
            problems.append(f"{name}: replicate flags disagree with ground truth")
    fits_t = pd.read_csv(vdir / "ground_truth" / "expected_curve_fits.csv").rename(
        columns={"plate": "plate_id", "target": "target_id", "slope": "t_slope", "icpt": "t_icpt", "r2": "t_r2",
                 "eff": "t_eff"})
    fits_o = pd.read_csv(vdir / "expected" / "curve_fits.csv")
    fm = fits_t.merge(fits_o, on=["plate_id", "target_id"], how="outer", indicator=True)
    if (fm._merge != "both").any():
        problems.append(f"{name}: oracle curve fits cover different plate x target pairs than the ground truth")
    else:
        for col_t, col_o, tol in (("t_slope", "slope", 5e-3), ("t_icpt", "intercept", 5e-2), ("t_r2", "r2", 5e-4),
                                  ("t_eff", "efficiency_pct", 0.1)):
            bad = fm[(fm[col_t] - fm[col_o]).abs() > tol]
            if len(bad):
                problems.append(f"{name}: oracle {col_o} outside tolerance {tol} on {len(bad)} fit(s)")
    problems += _check_relative(vdir)
    return problems


def _check_relative(vdir: Path) -> list[str]:
    """Where a variant has relative-quantification ground truth, the oracle must reproduce it (test data only)."""
    truth_path = vdir / "ground_truth" / "expected_relative_expression.csv"
    if not truth_path.exists():
        return []
    t = pd.read_csv(truth_path).rename(columns={"plate": "plate_id", "sample_name": "sample_id", "target": "target_id",
                                                 "reference": "reference_id", "true_dcq": "dcq", "true_ddcq": "ddcq"})
    o = pd.read_csv(vdir / "expected" / "relative_expression.csv")
    m = t.merge(o, on=["plate_id", "sample_id", "target_id"], how="outer", suffixes=("_t", ""), indicator=True)
    if (m._merge != "both").any():
        return [f"{vdir.name}: oracle relative expression covers different rows than the ground truth"]
    problems = []
    if (m.status_t != m.status).any():
        problems.append(f"{vdir.name}: relative-expression status disagrees with ground truth")
    for col in ("dcq", "ddcq", "relative_quantity"):
        both = m[m[f"{col}_t"].notna() | m[col].notna()]
        if ((both[f"{col}_t"] - both[col]).abs() > 1e-6).any() or (both[f"{col}_t"].isna() != both[col].isna()).any():
            problems.append(f"{vdir.name}: relative-expression {col} disagrees with ground truth")
    return problems


def _same_file(a: Path, b: Path) -> bool:
    """Byte equality; CSVs may differ in the last float digit across numpy/pandas versions (rtol 1e-12)."""
    if a.read_bytes() == b.read_bytes():
        return True
    if a.suffix != ".csv":
        return False
    import pandas as pd

    try:
        fa, fb = pd.read_csv(a), pd.read_csv(b)
        pd.testing.assert_frame_equal(fa, fb, check_exact=False, rtol=1e-12, atol=0)
    except (AssertionError, ValueError):
        return False
    return True


def _compare_trees(fresh: Path, committed: Path, name: str) -> list[str]:
    problems: list[str] = []
    for fn in CANON_FILES:
        a, b = fresh / fn, committed / fn
        if a.exists() != b.exists():
            problems.append(f"{name}/{fn}: {'missing from committed' if a.exists() else 'not regenerated'}")
        elif a.exists() and not _same_file(a, b):
            problems.append(f"{name}/{fn}: regenerated bytes differ from the committed file")
    for d in CANON_DIRS:
        fa = {p.name for p in (fresh / d).glob("*")} if (fresh / d).exists() else set()
        fb = {p.name for p in (committed / d).glob("*")} if (committed / d).exists() else set()
        for missing in sorted(fa ^ fb):
            problems.append(f"{name}/{d}/{missing}: present on one side only")
        for fn in sorted(fa & fb):
            if not _same_file(fresh / d / fn, committed / d / fn):
                problems.append(f"{name}/{d}/{fn}: regenerated bytes differ from the committed file")
    return problems


def verify(variants: list[str] | None = None, plan: str | None = None, seed: int | None = None) -> list[str]:
    """Regenerate and compare. Returns a list of problems (empty = verified).

    Without --plan/--seed: byte equality of every ground-truth/expected CSV/JSON against the committed
    variants, equality of the plate content digests, and oracle == ground truth.
    With an override there is nothing committed to compare against, so the data are generated twice and the two
    runs are compared (determinism), then checked against the oracle.
    """
    problems: list[str] = []
    wanted, cases = split(variants)
    if plan or seed is not None:
        cases = []
    names = expand(wanted) if wanted is None or wanted else []
    base = FAULTS.table()["base_variant"]
    with tempfile.TemporaryDirectory() as t1, tempfile.TemporaryDirectory() as t2:
        a, b = Path(t1), Path(t2)
        override = bool(plan) or seed is not None
        if override:        # refused by generate() unless it names one non-derived variant
            generate(a, variants, plan, seed)
            generate(b, variants, plan, seed)
        elif names:
            generate(a, names)
        ref_root = b if override else COMMITTED
        for vid in names:
            problems += check_oracle(a / vid)
            if not (ref_root / vid).exists():
                problems.append(f"{vid}: no {'second run' if override else 'committed copy'} to compare with")
                continue
            problems += _compare_trees(a / vid, ref_root / vid, vid)
        if cases:
            if base not in names:
                build_variant(base, a)
            problems += _check_digests(build_scenarios(cases, a / "scenarios", a))
    return problems
