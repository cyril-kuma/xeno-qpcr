"""Phase 0 skeleton behaviour: identity, version, CLI surface, and that everything unbuilt says so honestly."""

from __future__ import annotations

import importlib
import inspect
import pkgutil

import pytest

import qpkg
from qpkg import _identity
from qpkg._unimplemented import NotImplementedInPhase
from qpkg.cli.main import PLANNED, build_parser, run


def test_identity_constants_are_one_consistent_set():
    assert _identity.PACKAGE_NAME == _identity.CLI_NAME == _identity.SCHEMA_PREFIX == "qpkg"
    assert _identity.ENV_PREFIX == _identity.PACKAGE_NAME.upper()
    assert _identity.REPOSITORY_URL == "TBD-F9" and _identity.LICENSE_ID == "TBD-F9"     # F9 is open


def test_version_comes_from_one_source():
    from qpkg._version import VERSION

    assert qpkg.__version__ == VERSION


def test_every_planned_command_is_listed_and_raises_not_implemented():
    parser_help = build_parser().format_help()
    for command in PLANNED:
        assert command in parser_help
        with pytest.raises(NotImplementedInPhase) as err:
            run([command])
        assert err.value.phase == PLANNED[command][0]


def test_schema_check_is_not_part_of_phase_0():
    with pytest.raises(NotImplementedInPhase):
        run(["schema", "check"])


def test_usage_errors_exit_1_not_2(capsys):
    assert run(["fixture", "generate"]) == 1            # argparse's own 2 would collide with "ingest integrity"
    assert run(["no-such-command"]) == 1
    assert "requires --out" in capsys.readouterr().err


IMPLEMENTED = {f"qpkg.model.schema_defs.{name}" for name in ("all_schemas", "build_schema", "sid")}


def test_every_skeleton_function_raises_not_implemented_in_phase():
    checked = 0
    for mod in pkgutil.walk_packages(qpkg.__path__, "qpkg."):
        if mod.name.split(".")[-1] in {"__main__", "main", "fixture", "emit"}:
            continue
        module = importlib.import_module(mod.name)
        for name, fn in inspect.getmembers(module, inspect.isfunction):
            if fn.__module__ != module.__name__ or name.startswith("_"):
                continue
            if f"{module.__name__}.{name}" in IMPLEMENTED:
                continue
            params = inspect.signature(fn).parameters
            args = [None] * sum(1 for p in params.values() if p.default is inspect.Parameter.empty)
            with pytest.raises(NotImplementedInPhase):
                fn(*args)
            checked += 1
    assert checked >= 30


def test_phase_message_names_the_phase():
    err = NotImplementedInPhase(2, "qc.gate")
    assert "Phase 2" in str(err) and isinstance(err, NotImplementedError)


def test_fixture_generate_rejects_no_plates(tmp_path):
    assert run(["fixture", "generate", "--out", str(tmp_path), "--no-plates"]) == 1
