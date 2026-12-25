"""The Phase 0 helper scripts: spec fetching is hash-pinned; renaming is mechanical and identity-isolated."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fetch_specs = _load("fetch_specs")
rename_package = _load("rename_package")
OLD = rename_package.current_name(ROOT)                  # the working name until question Q1 is answered
NEW = "zzcalc" if OLD != "zzcalc" else "yycalc"


def test_fetch_specs_downloads_only_pinned_matching_files(tmp_path):
    src = tmp_path / "spec.xsd"
    src.write_text("<xs:schema/>")
    sha = hashlib.sha256(src.read_bytes()).hexdigest()
    manifest = tmp_path / "m.json"
    cache = tmp_path / "cache"
    manifest.write_text(json.dumps({"entries": [{"name": "spec.xsd", "url": src.as_uri(), "sha256": sha}]}))
    assert fetch_specs.fetch(manifest, cache) == []
    assert (cache / "spec.xsd").read_text() == "<xs:schema/>"
    assert fetch_specs.fetch(manifest, cache, check_only=True) == []


def test_fetch_specs_rejects_hash_mismatch_and_unpinned_entries(tmp_path):
    src = tmp_path / "spec.xsd"
    src.write_text("x")
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps({"entries": [{"name": "a.xsd", "url": src.as_uri(), "sha256": "0" * 64},
                                                {"name": "b.xsd", "url": src.as_uri()}]}))
    problems = fetch_specs.fetch(manifest, tmp_path / "cache")
    assert len(problems) == 2 and not (tmp_path / "cache" / "a.xsd").exists()


def test_committed_manifest_is_valid_and_empty_in_phase_0():
    assert json.loads(fetch_specs.DEFAULT_MANIFEST.read_text())["entries"] == []
    assert fetch_specs.fetch(fetch_specs.DEFAULT_MANIFEST, ROOT / "tests" / "_spec_cache", check_only=True) == []


def _tree(tmp_path: Path) -> Path:
    dest = tmp_path / "copy"
    shutil.copytree(ROOT, dest, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.egg-info", ".pytest_cache",
                                                              "data", "variants", ".ruff_cache"))
    return dest


def test_rename_dry_run_touches_nothing(tmp_path):
    dest = _tree(tmp_path)
    before = (dest / "src" / OLD / "_identity.py").read_text()
    assert rename_package.main([NEW, "--root", str(dest), "--dry-run"]) == 0
    assert (dest / "src" / OLD).is_dir() and (dest / "src" / OLD / "_identity.py").read_text() == before


def test_rename_rewrites_identity_directory_and_derived_mentions(tmp_path):
    dest = _tree(tmp_path)
    assert rename_package.main([NEW, "--root", str(dest)]) == 0
    assert not (dest / "src" / OLD).exists() and (dest / "src" / NEW / "_identity.py").exists()
    ident = (dest / "src" / NEW / "_identity.py").read_text()
    assert f'PACKAGE_NAME = "{NEW}"' in ident and f'ENV_PREFIX = "{NEW.upper()}"' in ident
    assert f'name = "{NEW}"' in (dest / "pyproject.toml").read_text()
    assert f'"$id": "{NEW}.call/1"' in (dest / "src" / NEW / "schemas" / "call.schema.json").read_text()
    assert OLD not in "".join(p.read_text() for p in (dest / "src" / NEW).rglob("*.py"))


def test_rename_leaves_legacy_and_identity_metadata_alone(tmp_path):
    dest = _tree(tmp_path)
    rename_package.main([NEW, "--root", str(dest)])
    for rel in ("LICENSE", "CITATION.cff", "nextflow.config", "main.nf", "bin/call_targets.py", "README.md"):
        assert (dest / rel).read_bytes() == (ROOT / rel).read_bytes(), rel


def test_rename_onto_an_existing_package_changes_nothing(tmp_path):
    dest = _tree(tmp_path)
    (dest / "src" / NEW).mkdir()
    before = {p: p.read_bytes() for p in dest.rglob("*") if p.is_file()}
    with pytest.raises(SystemExit):
        rename_package.main([NEW, "--root", str(dest)])
    assert {p: p.read_bytes() for p in dest.rglob("*") if p.is_file()} == before


@pytest.mark.parametrize("bad", ["Bad-Name", "1abc", "a", "has space"])
def test_rename_rejects_invalid_names(bad, tmp_path):
    with pytest.raises(SystemExit):
        rename_package.main([bad, "--root", str(tmp_path), "--dry-run"])
