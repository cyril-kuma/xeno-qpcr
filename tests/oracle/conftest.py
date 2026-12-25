"""Session fixtures: regenerate every synthetic variant once (plates + ground truth + oracle expectations)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic" / "tool.py"
COMMITTED = TOOL.parent / "variants"


@pytest.fixture(scope="session")
def tool():
    spec = importlib.util.spec_from_file_location("_synthetic_fixture_tool_tests", TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def built(tool, tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("variants")
    tool.generate(root)
    return root


@pytest.fixture(scope="session")
def committed() -> Path:
    return COMMITTED
