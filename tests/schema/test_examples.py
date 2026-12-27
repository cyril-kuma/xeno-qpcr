"""Every example config validates, equals what its plan compiles to, and ingests its synthetic plates."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from cqgate.cli.fixture import find_fixture_dir, load_tool
from cqgate.cli.main import run

EXAMPLES = sorted(p.parent for p in (Path(__file__).resolve().parents[2] / "examples").glob("*/experiment.yaml"))


def test_there_is_an_example():
    assert [e.name for e in EXAMPLES] == ["generic-detection", "plasmodium-18s-detection"]


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda p: p.name)
def test_example_validates(example):
    assert run(["--quiet", "validate", str(example / "experiment.yaml")]) == 0


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda p: p.name)
def test_example_is_what_its_plan_compiles_to(example, tmp_path):
    assert run(["--quiet", "plan", "compile", str(example / "neutral_plan.json"), "--out", str(tmp_path)]) == 0
    for fresh in sorted(p for p in tmp_path.rglob("*") if p.is_file()):
        committed = example / fresh.relative_to(tmp_path)
        assert committed.read_bytes() == fresh.read_bytes(), committed


@pytest.mark.parametrize("example, variant", list(zip(EXAMPLES, ["syn-generic", "syn-core"], strict=True)),
                         ids=[e.name for e in EXAMPLES])
def test_example_ingests_its_synthetic_plates(example, variant, tmp_path):
    example = shutil.copytree(example, tmp_path / "example", ignore=shutil.ignore_patterns("config.local.yaml"))
    load_tool(find_fixture_dir()).generate(tmp_path / "data", variants=[variant])
    local = {"data_root": str(tmp_path / "data" / variant / "plates")}
    (example / "config.local.yaml").write_text(yaml.safe_dump(local))
    assert run(["--quiet", "ingest", str(example / "experiment.yaml"), "--out", str(tmp_path / "out")]) == 0
