"""The generator and the oracle read the assay design: renaming what a design declares (target ids, control roles,
sample-name patterns, check ids) only renames it in the outputs. The expected result is the unrenamed run.

`standards_complete`, `curve_fit` and the other check ids the design does not declare keep their names.

SYNTHETIC DATA ONLY.
"""

from __future__ import annotations

import copy
import json
import re

import pandas as pd
import pytest

LIST_COLUMNS = ["failing_checks", "review_checks", "withheld_by"]
ID_COLUMNS = ["target_id", "target", "reference_id", "reference"]
CHECK_COLUMNS = ["check_id", *LIST_COLUMNS]
SAMPLE_COLUMNS = ["sample_id", "sample_name"]


def _alt(value: str) -> str:
    return f"alt_{value}"


def _rename_design(design: dict) -> tuple[dict, dict[str, str], dict[str, str]]:
    """The design with new control roles, sample-name patterns and check ids, and the old -> new checks and codes."""
    out, checks, codes = copy.deepcopy(design), {}, {}
    out["sample"]["role"] = _alt(out["sample"]["role"])
    for n, control in enumerate(out["controls"]):
        old_role = control["role"]
        control["role"] = _alt(old_role)
        for code in ("no_amplification", "drift"):
            codes[f"FAIL_{old_role}_{code}"] = f"FAIL_{control['role']}_{code}"
        marker = f"Zz{n}_"
        if control["pattern"].startswith("^"):
            control["name"] = marker + control["name"]
            control["pattern"] = "^" + marker + control["pattern"][1:]
        else:
            control["name"] = control["name"].replace(control["pattern"], f"_{marker}")
            control["pattern"] = f"_{marker}"
        declared = [control, control["ipc"]] if "ipc" in control else [control]
        for entry in declared:
            if "code" in entry:
                codes[entry["code"]] = _alt(entry["code"])
                entry["code"] = codes[entry["code"]]
            if "check" in entry and control["behavior"] != "standards":
                checks[entry["check"]] = _alt(entry["check"])
                entry["check"] = checks[entry["check"]]
    return out, checks, codes


def _renamed_outputs(frame: pd.DataFrame, maps: dict[str, dict[str, str]]) -> pd.DataFrame:
    """`frame` with `maps` (column -> old -> new) applied to the `;`/`|`-joined tokens of its cells."""
    out = frame.copy()
    for column, names in maps.items():
        if column in out:
            out[column] = out[column].map(
                lambda cell, names=names: "".join(names.get(t, t) for t in re.split(r"([;|])", cell))
                if isinstance(cell, str) else cell)
    return out


def _canonical(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    for column in LIST_COLUMNS:
        if column in out:
            out[column] = out[column].map(lambda cell: ";".join(sorted(cell.split(";"))) if isinstance(cell, str) else cell)
    return out.sort_values(list(out.columns), ignore_index=True) if len(out) else out


def _assert_same(plain: pd.DataFrame, renamed: pd.DataFrame, maps: dict) -> None:
    pd.testing.assert_frame_equal(_canonical(renamed), _canonical(_renamed_outputs(plain, maps)), check_exact=True)


@pytest.mark.parametrize("variant", ["syn-384", "syn-rtq-rel"])
def test_renaming_the_design_only_renames_the_generated_outputs(tool, built, tmp_path, variant):
    spec = json.loads((built / variant / "plan.json").read_text())
    new = copy.deepcopy(spec)
    ids = {t["id"]: _alt(t["id"]) for t in spec["targets"]}
    ids[spec["ipc"]["target_id"]] = _alt(spec["ipc"]["target_id"])
    samples = {s: f"Yy{s}" for s in spec["samples"]}
    new["design"], checks, codes = _rename_design(spec["design"])
    for target in new["targets"]:
        target["id"] = ids[target["id"]]
    new["ipc"]["target_id"] = ids[new["ipc"]["target_id"]]
    new["prevalence"] = {ids[k]: v for k, v in new["prevalence"].items()}
    new["samples"] = [samples[s] for s in new["samples"]]
    for plate in new["plates"]:
        plate["samples"] = [samples[s] for s in plate["samples"]]
        for failure in plate["failures"]:
            failure["target"] = ids[failure["target"]]
    for entry in new["withheld_truth"]:
        entry["target"] = ids[entry["target"]]
    if relative := new["design"].get("relative"):
        relative["reference"] = ids[relative["reference"]]
        relative["calibrator_pattern"] = relative["calibrator_pattern"].replace("^", "^Yy")
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(new))
    tool.generate(tmp_path, variants=[variant], plan=str(path))

    names = dict(samples)
    for old, renamed in zip(spec["design"]["controls"], new["design"]["controls"], strict=True):
        for target, new_target in ids.items():
            for level in range(1, 7):
                names[old["name"].format(target=target, level=level)] = renamed["name"].format(target=new_target,
                                                                                               level=level)
    maps = {**{c: ids for c in ID_COLUMNS}, **{c: checks for c in CHECK_COLUMNS},
            **{c: names for c in SAMPLE_COLUMNS}, "reason_code": codes}
    files = sorted(p.relative_to(built / variant) for d in ("expected", "ground_truth")
                   for p in (built / variant / d).glob("*.csv"))
    assert files
    for rel in files:
        _assert_same(pd.read_csv(built / variant / rel), pd.read_csv(tmp_path / variant / rel), maps)

    if variant == "syn-rtq-rel":
        plain, renamed = (json.loads((root / variant / "neutral_plan.json").read_text()) for root in (built, tmp_path))
        template = plain["layout"]["block_template"]
        for old, control in zip(spec["design"]["controls"], new["design"]["controls"], strict=True):
            after = renamed["layout"]["block_template"]
            assert after["controls"][control["role"]] == template["controls"][old["role"]]
            assert after["names"][control["role"]] == control["name"]
        assert renamed["required_checks"] == [checks[c] for c in plain["required_checks"]]


def test_the_relative_neutral_plan_describes_96_well_plates(tool, tmp_path):
    spec = tool.V.generated_spec("syn-rtq-rel")
    spec["geometry"] = "96_blocks"
    for plate in spec["plates"]:
        plate["samples"] = plate["samples"][:4] + plate["samples"][8:12]
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(spec))
    tool.generate(tmp_path, variants=["syn-rtq-rel"], plan=str(path))
    root = tmp_path / "syn-rtq-rel"
    plan = json.loads((root / "neutral_plan.json").read_text())
    truth = pd.read_csv(root / "ground_truth" / "wells_truth.csv")
    profile = plan["instrument_profile"]
    assert (profile["plate_rows"], profile["plate_cols"]) == (8, 12)
    template = plan["layout"]["block_template"]
    listed = set(zip(truth.target, truth.sample_name, truth.well, strict=True))
    for assay in plan["assays"]:
        for role, cells in template["controls"].items():
            name = template["names"][role].format(target=assay["id"])
            for r, c in cells:
                well = f"{'ABCDEFGH'[assay.get('block_row', 0) + r]}{assay['block_col'] + c + 1}"
                assert (assay["id"], name, well) in listed


def test_a_design_kind_alone_does_not_select_the_gene_expression_plan(tool, built):
    root = built / "syn-384"
    desc, spec, plan = (json.loads((root / f"{n}.json").read_text()) for n in ("variant", "plan", "neutral_plan"))
    desc["design"]["kind"] = "relative_expression"
    truth = pd.read_csv(root / "ground_truth" / "wells_truth.csv")
    assert tool.V.neutral_plan(desc, tool.V.core_plan(), spec["standards"], truth) == plan


def test_renaming_roles_and_checks_covers_specificity_and_the_window_control(tool, built):
    root = built / "syn-core+composition"
    desc = json.loads((root / "variant.json").read_text())
    renamed_desc = copy.deepcopy(desc)
    renamed_desc["design"], checks, codes = _rename_design(desc["design"])
    for old, new in zip(desc["design"]["controls"], renamed_desc["design"]["controls"], strict=True):
        new.update(name=old["name"], pattern=old["pattern"])          # these workbooks keep their sample names
    plain, renamed = (tool.ORACLE.run_oracle(d, root / "plates", root / "composition.csv")
                      for d in (desc, renamed_desc))
    v = plain["verdicts"]
    assert "cross_reactive" in set(v.reason_code)
    assert ((v.check_id == "positive_control") & (v.status == "fail")).any()
    maps = {**{c: checks for c in CHECK_COLUMNS}, "reason_code": codes}
    assert plain.keys() == renamed.keys()
    for name in plain:
        _assert_same(plain[name], renamed[name], maps)
