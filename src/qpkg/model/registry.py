"""The check registry and the pipeline registry: interfaces only (Phase 2 contract, PR-A).

A QC check is registered under an id with the scope its verdict is recorded at; an analysis pipeline is registered
under a name. Both registries are the single list configuration is validated against, so a rule can name nothing the
engine does not know. The ids and names declared here exist before any behaviour does: `fn` is `None` until the PR
that implements the check or the pipeline calls `register_check` / `register_pipeline` from its own module. Later
PRs therefore never edit this file to add behaviour, and `config` (which sits below `qc`) never imports `qc`.

Nothing here evaluates a check or runs a pipeline.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from .states import BUILTIN_CHECK_SCOPES, CHECK_SCOPES

CheckFn = Callable[..., Any]
PipelineFn = Callable[..., Any]

CONTROL_CHECK_PREFIX = "control:"
CONTROL_CHECK_TEMPLATE = f"{CONTROL_CHECK_PREFIX}*"
# `control:<role>` is the verdict of the expectation rows of a custom control role (a rules.control_roles id).
CONTROL_CHECK_PATTERN = re.compile(rf"^{re.escape(CONTROL_CHECK_PREFIX)}([A-Za-z0-9][A-Za-z0-9_.\-]*)$")
_CHECK_ID = re.compile(r"^[a-z][a-z0-9_]*$")
_PIPELINE_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
NO_PARAMS: dict[str, Any] = {"type": "object", "additionalProperties": False, "properties": {}}


@dataclass(frozen=True)
class CheckSpec:
    check_id: str
    scope: str
    fn: CheckFn | None = None        # None: declared, behaviour not yet registered


@dataclass(frozen=True)
class PipelineSpec:
    name: str
    available: bool = True           # False: a registered name that configuration still refuses (see `reason`)
    reason: str = ""
    params_schema: dict[str, Any] | None = None    # JSON Schema of `params`; None: no parameters are read yet
    fn: PipelineFn | None = None


_CHECKS: dict[str, CheckSpec] = {
    **{check_id: CheckSpec(check_id, scope) for check_id, scope in BUILTIN_CHECK_SCOPES.items()},
    CONTROL_CHECK_TEMPLATE: CheckSpec(CONTROL_CHECK_TEMPLATE, "plate_target"),
}

# One entry per line: the PR that implements a pipeline registers it with `register_pipeline` and never edits this
# table, except the one that makes `relative_quantification` available.
_PIPELINES: dict[str, PipelineSpec] = {
    "detection_calls": PipelineSpec("detection_calls"),
    "absolute_quantification": PipelineSpec("absolute_quantification"),
    "relative_quantification": PipelineSpec(
        "relative_quantification", available=False,
        reason="the optional relative-quantification pipeline is a registered name only; it is not built yet"),
}


def control_check_role(check_id: str) -> str | None:
    """The control role a `control:<role>` check id names, else None."""
    match = CONTROL_CHECK_PATTERN.match(check_id)
    return match.group(1) if match else None


def check_ids() -> tuple[str, ...]:
    """Every registered check id (the registry's content); `control:<role>` ids are accepted by `is_known_check`."""
    return tuple(c for c in _CHECKS if c != CONTROL_CHECK_TEMPLATE)


def is_known_check(check_id: str) -> bool:
    return check_id in _CHECKS or control_check_role(check_id) is not None


def check_spec(check_id: str) -> CheckSpec:
    """The spec of `check_id`; every `control:<role>` id resolves to the control template."""
    if check_id in _CHECKS:
        return _CHECKS[check_id]
    if control_check_role(check_id) is not None:
        return _CHECKS[CONTROL_CHECK_TEMPLATE]
    raise KeyError(f"unknown check {check_id!r}; registered: {', '.join(check_ids())}, {CONTROL_CHECK_PREFIX}<role>")


def register_check(check_id: str, scope: str, fn: CheckFn) -> CheckFn:
    """Bind `fn` to a check id (or add a new id), declaring the scope its verdict is recorded at.

    A declared id keeps its declared scope; `control:*` is the one id of a family. Returns `fn`, so it also works
    as a decorator through `functools.partial`. Registering a second function for one id is an error.
    """
    if scope not in CHECK_SCOPES:
        raise ValueError(f"check {check_id}: unknown scope {scope!r}; known: {', '.join(CHECK_SCOPES)}")
    if not callable(fn):
        raise TypeError(f"check {check_id}: fn must be callable")
    if check_id not in _CHECKS and not _CHECK_ID.match(check_id):
        raise ValueError(f"check id {check_id!r} must be lower-case words joined by underscores, "
                         f"or {CONTROL_CHECK_TEMPLATE}")
    held = _CHECKS.get(check_id)
    if held is not None:
        if held.scope != scope:
            raise ValueError(f"check {check_id} is declared at scope {held.scope}, not {scope}")
        if held.fn is not None:
            raise ValueError(f"check {check_id} already has a registered function")
    _CHECKS[check_id] = replace(held, fn=fn) if held else CheckSpec(check_id, scope, fn)
    return fn


def pipeline_names() -> tuple[str, ...]:
    return tuple(_PIPELINES)


def pipeline_spec(name: str) -> PipelineSpec:
    if name not in _PIPELINES:
        raise KeyError(f"unknown pipeline {name!r}; registered: {', '.join(_PIPELINES)}")
    return _PIPELINES[name]


def register_pipeline(name: str, fn: PipelineFn | None = None, *, params_schema: dict[str, Any] | None = None,
                      ) -> PipelineSpec:
    """Register a pipeline (or add its function and its `params` schema to a declared name).

    `params_schema` is the JSON Schema `analysis.pipelines[].params` is validated against; leave it out and the
    pipeline accepts no parameters, so a value nothing reads cannot be configured.
    """
    if fn is not None and not callable(fn):
        raise TypeError(f"pipeline {name}: fn must be callable")
    if name not in _PIPELINES and not _PIPELINE_NAME.match(name):
        raise ValueError(f"pipeline name {name!r} must be lower-case words joined by underscores")
    held = _PIPELINES.get(name) or PipelineSpec(name)
    if held.fn is not None and fn is not None:
        raise ValueError(f"pipeline {name} already has a registered function")
    spec = replace(held, fn=fn or held.fn, params_schema=params_schema or held.params_schema)
    _PIPELINES[name] = spec
    return spec
