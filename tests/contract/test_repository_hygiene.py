"""Repository-level guarantees of Phase 0 (design 9.1, 9.2 criterion g, 10.5): legacy frozen, no real data."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# Files the decisions say Phase 0 must not modify (D-P0, F9): code and ownership/identity metadata.
FROZEN = ["bin", "modules", "main.nf", "LICENSE", "CITATION.cff", "nextflow.config", "conf", "environment.yml",
          "tests/test_calls.py", "tests/test_plate_maps.py", "tests/test_qc.py", "tests/test_roles.py",
          "tests/test_sample_sheet.py", "tests/fixtures", "tests/data"]
# `git grep` for the legacy design seed may match only the fixture generator/plan and legacy files (criterion g).
LITERAL_ALLOWED = {"main.nf", "bin/randomise.py", "bin/randomisation_check.py", "nextflow.config", "conf/params.yaml",
                   "README.md", "docs/Workflow.md", "CHANGELOG.md"}
LITERAL_ALLOWED_PREFIXES = ("fixtures/synthetic/core/",)
LITERAL = "2026" + "1001"          # written split so that this file itself does not match


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)


def _in_git() -> bool:
    return _git("rev-parse", "--is-inside-work-tree").stdout.strip() == "true"


def _base_ref() -> str | None:
    for ref in (os.environ.get("QPKG_BASE_REF"), "origin/main", "main"):
        if ref and _git("rev-parse", "--verify", "--quiet", ref).returncode == 0:
            return ref
    return None


def test_legacy_code_and_identity_metadata_untouched():
    if not _in_git():
        pytest.skip("not a git checkout")
    base = _base_ref()
    if base is None:
        pytest.skip("no base ref (set QPKG_BASE_REF) to diff against")
    merge_base = _git("merge-base", base, "HEAD").stdout.strip() or base
    changed = _git("diff", "--name-only", merge_base, "--", *FROZEN).stdout.split()
    assert changed == [], f"Phase 0 must not modify these frozen files: {changed}"


def test_changed_oracle_expectations_are_explained_in_fixture_changes():
    if not _in_git():
        pytest.skip("not a git checkout")
    base = _base_ref()
    if base is None:
        pytest.skip("no base ref (set QPKG_BASE_REF) to diff against")
    merge_base = _git("merge-base", base, "HEAD").stdout.strip() or base
    changed = _git("diff", "--name-only", merge_base, "--", "fixtures").stdout.split()
    if any("/expected/" in path for path in changed):
        assert "fixtures/CHANGES.md" in changed, "record which rule changed and why (design 8.6)"


def test_seed_literal_only_in_fixture_generator_and_legacy_files():
    if not _in_git():
        pytest.skip("not a git checkout")
    hits = _git("grep", "-l", LITERAL).stdout.split()
    stray = [h for h in hits if h not in LITERAL_ALLOWED and not h.startswith(LITERAL_ALLOWED_PREFIXES)]
    assert stray == []


def test_no_reference_to_real_plate_data_in_new_code():
    needles = ["data" + "/plates", "data" + "/sample_sheet"]
    legacy_tests = {"test_calls.py", "test_plate_maps.py", "test_qc.py", "test_roles.py", "test_sample_sheet.py"}
    offenders = []
    for top in ("src", "fixtures", "scripts", "tests", ".github"):
        for path in (ROOT / top).rglob("*"):
            if (not path.is_file() or path.suffix in {".xlsx", ".pyc"} or "__pycache__" in path.parts
                    or (top == "tests" and (path.name in legacy_tests or "fixtures" in path.parts[-3:-1]))
                    or path.parts[-2:] == ("contract", "test_repository_hygiene.py")):
                continue
            if "data" in path.parts and top == "tests":
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if any(n in text for n in needles):
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []
