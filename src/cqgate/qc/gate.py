"""The gate, and the ONLY constructor of GatedObservations (design 3.3, 4.5, 4.7).

The gate reads a verdict table and the rules and decides, per plate x target pair, what calling may see. It evaluates
no check and holds no acceptance value. Where the table or the rules leave it unsure, it withholds:

- The pairs come from the reconciled plate map, never from the verdict rows.
- A required check without a verdict where it applies counts as failed, whatever `gate.not_evaluable_as` says.
  Where it applies, and its consequence, follow `qc`.
- A verdict of a `withhold` check that did not pass and blocks nothing (nothing to close, or `not_evaluable` under
  `not_evaluable_as: pass`) is listed as a review item.
- A verdict made under other rules, or naming an unknown plate or target, or a group value that no listed sample
  has for that attribute, is refused. A check the rules do not list is accepted: if it withholds and nothing names
  what, it closes its own pair.

`withholds` is the union of the check's entry in `rules.checks`, the expectation rows of the role it reads and the
scopes the verdict itself declares; a blocking verdict that names nothing closes its own pair. A verdict without a
target covers every target of its plate, one without a plate every plate. `{group_by: A}` withholds the samples whose
value of A is the verdict's `scope.group` value (or is unknown), on every plate; the other samples of a pair stay
callable. A verdict that declares its own `group_by` is grouped by that alone. Without a `scope.group` the target is
withheld on every plate, except by a `not_evaluable` verdict that records `this_target`, which closes its own pair.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd

from ..config.contracts import row_for
from ..model.coverage import CHECK_NEEDS
from ..model.errors import GateBypassError, InvalidOverride, SchemaViolation
from ..model.ids import normalise
from ..model.overrides import validate_overrides
from ..model.registry import control_check_role
from ..model.states import WITHHOLD_SCOPES
from ..model.tables import GateDecisions, Verdicts, columns_of
from ..model.types import Experiment, Target
from .controls import CONTROL_CHECKS, applies
from .ipc import multiplexed
from .plate_map_gate import ValidatedObservations
from .specificity import CHECK_ID as SPECIFICITY
from .specificity import VALIDATION_CLASS

_TOKEN = object()
_KEY = ["plate_id", "well", "target_id"]
MISSING_REASON = "NOT_EVALUABLE_missing_verdict"

Pair = tuple[str, str]                       # (plate id, target id)
Unit = tuple[str, str, "str | None"]         # a pair, or one sample of a pair


class GatedObservations:
    """Observations that have passed the gate; only `apply_gate` may construct it.

    `frame` is a copy of the validated observations with the design's `role` and `sample_id` and the gate's verdict
    on every row: `gate` (open, closed, open_override), `withheld_by` (verdict ids) and `override_ids`.
    """

    def __init__(self, frame: pd.DataFrame | None = None, _token: object = None) -> None:
        if _token is not _TOKEN:
            raise GateBypassError("GatedObservations is produced only by qc.gate.apply_gate")
        self._frame = frame
        self._seal = _token

    def __init_subclass__(cls, **kwargs: Any) -> None:
        raise GateBypassError("GatedObservations cannot be subclassed")

    @property
    def frame(self) -> pd.DataFrame:
        return self._frame.copy()

    def __len__(self) -> int:
        return len(self._frame)


def require_gated(obj: Any) -> GatedObservations:
    """What calling must do with its input: accept the gate's own object and nothing else."""
    if type(obj) is not GatedObservations or getattr(obj, "_seal", None) is not _TOKEN:
        raise GateBypassError(f"calling accepts only the gate's GatedObservations, not {type(obj).__name__}")
    return obj


def _text(value: Any) -> str:
    """A cell as text; an absent value is empty."""
    return "" if value is None or (not isinstance(value, (dict, list)) and pd.isna(value)) else str(value).strip()


class _Run:
    """What the plate map and the configuration say about the run the verdicts describe."""

    def __init__(self, validated: ValidatedObservations, exp: Experiment, rules: Mapping[str, Any]):
        self.rules = rules
        self.targets: dict[str, Target] = {t.target_id: t for t in exp.targets}
        self.internal = {t.target_id for t in exp.targets if t.target_role == "internal_control"}
        self.plates = [p.plate_id for p in exp.plates]
        self.validation = {p.plate_id for p in exp.plates if p.plate_class == VALIDATION_CLASS}
        self.design = pd.DataFrame(validated.validation)
        for column, known in (("plate_id", self.plates), ("target_id", self.targets)):
            stray = sorted(set(self.design[column]) - set(known))
            if stray:       # these rows would get no decision, so they must not pass as open
                raise GateBypassError(f"the validated observations hold {column} {', '.join(stray)}, "
                                      "which the experiment does not declare")
        self.on_plate = {p: set(self.design.loc[self.design.plate_id == p, "target_id"]) for p in self.plates}
        empty = [p for p, targets in self.on_plate.items() if not targets]
        if empty:
            raise GateBypassError(f"the validated observations hold nothing for plate(s) {', '.join(empty)}")
        self.pairs: list[Pair] = [(p, t) for p in self.plates for t in self.targets
                                  if t in self.on_plate[p] and t not in self.internal]
        wells = self.design[self.design.expected_role == "sample"]
        self.samples: dict[Pair, list[str]] = {
            pair: sorted(set(rows.expected_sample_id)) for pair, rows in wells.groupby(["plate_id", "target_id"])}
        self.id_rule = exp.doc.get("design", {}).get("id_rule", "exact")
        self.attributes: dict[str, dict[str, str]] = {}
        key = exp.doc.get("design", {}).get("join_key", "sample_id")
        if exp.samples is not None and key in exp.samples.columns:
            listed = exp.samples.to_dict("records")
            for raw, record in zip(normalise([r[key] for r in listed], self.id_rule), listed, strict=True):
                self.attributes[raw] = {k: _text(v) for k, v in record.items() if k != key}

    def group_members(self, pair: Pair, attribute: str, value: str) -> list[str]:
        """The samples of `pair` in the group, and those whose group is unknown."""
        samples = self.samples.get(pair, [])
        if not samples:
            return []
        keys = normalise(samples, self.id_rule)
        return [s for s, k in zip(samples, keys, strict=True)
                if self.attributes.get(k, {}).get(attribute, "") in ("", value)]

    def is_internal(self, target_id: str) -> bool:
        return target_id in self.internal

    def population(self, check: str, plate: str) -> dict[str, Mapping[str, Any]]:
        """The targets of `plate` for which a required `check` owes a verdict, each with the row `qc` judges it by."""
        if check == SPECIFICITY and self.validation and plate not in self.validation:
            return {}           # judged on validation plates; a run without any owes it everywhere
        here = [t for t in self.targets if t in self.on_plate[plate]]
        if check in CONTROL_CHECKS or control_check_role(check) or check == "standards_complete":
            return {t: row for t in here if (row := applies(self, check, t)) is not None}
        return {t: {} for t in here if t not in self.internal}

    def dependents(self, target_id: str) -> list[str]:
        """The targets whose results lean on `target_id`."""
        target = self.targets[target_id]
        others = [t for t in self.targets if t not in self.internal and t != target_id]
        if target.target_role == "internal_control":
            linked = multiplexed(self.targets, target_id)
            if self.rules.get("ipc", {}).get("scope") == "per_well" and linked:
                return [t for t in others if t in linked]
            return others                                   # one sample's internal control speaks for all its targets
        if target.target_role in ("reference", "calibrator"):
            return others
        return []

    def concerns(self, checked: str, target: str) -> bool:
        """Whether a check owed on `checked` is about `target`'s pair; an internal control has no pair of its own."""
        return target in (self.dependents(checked) if checked in self.internal else [checked])

    def role_of(self, check: str, verdict: Mapping[str, Any]) -> str | None:
        return (control_check_role(check) or CHECK_NEEDS.get(check, (None,))[0]
                or (verdict.get("scope") or {}).get("role"))

    def rows(self, check: str, verdict: Mapping[str, Any], targets: Sequence[str]) -> list[Mapping[str, Any]]:
        role = self.role_of(check, verdict)
        if role is None:
            return []
        rows = self.rules.get("expectations", [])
        return [row for t in targets if (row := row_for(rows, role, self.targets[t]))]


def _verdict_records(verdicts: Verdicts, run: _Run, rules_hash: str) -> list[dict[str, Any]]:
    records, problems, seen = [], [], set()
    for row in verdicts.frame.to_dict("records"):
        row = {k: v for k, v in row.items() if isinstance(v, (dict, list)) or not pd.isna(v)}
        vid, scope = row["verdict_id"], row["scope"]
        if vid in seen:
            problems.append(f"verdict {vid}: the id is used twice")
        seen.add(vid)
        if row["rules_hash"] != rules_hash:
            problems.append(f"verdict {vid}: made under other rules (rules_hash {row['rules_hash']})")
        if scope.get("plate_id") and scope["plate_id"] not in run.plates:
            problems.append(f"verdict {vid}: unknown plate {scope['plate_id']!r}")
        if scope.get("target_id") and scope["target_id"] not in run.targets:
            problems.append(f"verdict {vid}: unknown target {scope['target_id']!r}")
        group = scope.get("group")
        if group:
            listed = [a for a in run.attributes.values() if group["attribute"] in a]
            if listed and group["value"] not in {a[group["attribute"]] for a in listed} - {""}:
                problems.append(f"verdict {vid}: no sample has {group['attribute']} {group['value']!r}")
        records.append(row)
    if problems:
        raise SchemaViolation("the verdict table does not belong to this run:\n  - " + "\n  - ".join(problems))
    return records


def _missing(run: _Run, records: list[dict[str, Any]], rules_hash: str) -> list[dict[str, Any]]:
    """A stand-in verdict for every required check that is silent where it applies; none can be overridden."""
    held: dict[str, set[tuple[str, str]]] = {}
    for r in records:
        held.setdefault(r["check_id"], set()).add((r["scope"].get("plate_id", "*"), r["scope"].get("target_id", "*")))
    out = []
    for check in run.rules["qc"]["required_checks"]:
        have = held.get(check, set())
        for plate in run.plates:
            for target, row in run.population(check, plate).items():
                if not have & {(plate, target), (plate, "*"), ("*", target), ("*", "*")}:
                    out.append({"verdict_id": f"missing:{check}:{plate}:{target}", "check_id": check,
                                "scope": {"level": "plate_target", "plate_id": plate, "target_id": target},
                                "status": "not_evaluable", "reason_code": MISSING_REASON, "missing": True,
                                "on_fail": (row.get("on_fail")
                                            or run.rules["checks"].get(check, {}).get("on_fail", "withhold")),
                                "rules_hash": rules_hash})
    return out


def _declared(verdict: Mapping[str, Any]) -> list[Any]:
    """The scopes a verdict records, as `qc` writes them: `{"scope": name}` or `{"group_by": attribute}`."""
    out: list[Any] = []
    for entry in verdict.get("withholds", []):
        if set(entry) == {"scope"} and entry["scope"] in WITHHOLD_SCOPES:
            out.append(entry["scope"])
        elif set(entry) == {"group_by"}:
            out.append(entry)
        else:
            raise SchemaViolation(f"verdict {verdict['verdict_id']}: unreadable withholds entry {dict(entry)}")
    return out


def _withheld(run: _Run, verdict: Mapping[str, Any]) -> set[Unit]:
    """The pairs, and the samples of pairs, that a blocking verdict withholds."""
    check, scope = verdict["check_id"], verdict["scope"]
    named_pairs = [e for e in verdict.get("withholds", []) if check == "positive_control_trend"
                   and set(e) == {"plate_id", "target_id"}]
    if named_pairs:     # a run-level verdict that names the pairs it closes (contracts section 6)
        return {(e["plate_id"], e["target_id"], None) for e in named_pairs}
    target = scope.get("target_id")
    plates = [scope["plate_id"]] if scope.get("plate_id") else run.plates
    named = [target] if target else list(run.targets)
    entries: list[Any] = list(run.rules.get("checks", {}).get(check, {}).get("withholds", []))
    for row in run.rows(check, verdict, named):
        entries += row.get("withholds", [])
    declared = _declared(verdict)
    if any(isinstance(e, Mapping) for e in declared):
        entries = [e for e in entries if not isinstance(e, Mapping)]
    entries += declared
    if not entries:
        entries = ["this_target"]

    def pairs(on: Sequence[str], targets: Sequence[str] | None) -> set[Unit]:
        return {(p, t, None) for p, t in run.pairs if p in on and (targets is None or t in targets)}

    out: set[Unit] = set()
    for entry in entries:
        if entry == "plate":
            out |= pairs(plates, None)
        elif entry == "this_target":
            # an internal control has no calls of its own: withholding "it" withholds what leans on it
            aimed = run.dependents(target) if target in run.internal else [target] if target else None
            out |= pairs(plates, aimed)
        elif entry == "dependents":
            if check == "specificity":
                continue          # closes dependents only under a calling rule that relies on specificity; none exists
            if target:
                out |= pairs(plates, run.dependents(target))
            else:
                out |= pairs(plates, None)
        else:
            attribute, group = entry["group_by"], scope.get("group") or {}
            targets = [target] if target else list(run.targets)
            targets = [d for t in targets for d in (run.dependents(t) if t in run.internal else [t])]
            if (not group and verdict["status"] == "not_evaluable"
                    and {"scope": "this_target"} in verdict.get("withholds", [])):
                continue
            if group.get("attribute") != attribute:      # nobody knows which samples are clean: none is called
                out |= pairs(run.plates, targets)
                continue
            out |= {(p, t, s) for p, t in run.pairs if t in targets
                    for s in run.group_members((p, t), attribute, group["value"])}
    return out


def _corrective(run: _Run, verdict: Mapping[str, Any], target: str) -> str:
    check = verdict["check_id"]
    for row in run.rows(check, verdict, [verdict["scope"].get("target_id") or target]):
        if row.get("corrective_action"):
            return row["corrective_action"]
    return f"Investigate the failed {check} check and resolve its cause before re-running."


def apply_gate(validated: ValidatedObservations, verdicts: Verdicts, rules: Mapping[str, Any],
               overrides: Sequence[Mapping[str, Any]] = (), *, exp: Experiment,
               rules_hash: str) -> tuple[GatedObservations, GateDecisions, pd.DataFrame]:
    """The gated observations, one decision per plate x target and the re-run list.

    The re-run list holds the pairs with withheld calls (section `withheld`), then those with review items
    (section `review`).

    `rules_hash` is the digest of the rules file `rules` were read from; every verdict must carry it. A closed pair
    stays in the observations, marked. Overrides waive named blocking verdicts, one pair at a time.
    """
    if not isinstance(validated, ValidatedObservations):
        raise GateBypassError("the gate takes the plate-map gate's ValidatedObservations")
    if not isinstance(verdicts, Verdicts):
        raise GateBypassError("the gate takes a validated verdict table (model.tables.Verdicts)")
    run = _Run(validated, exp, rules)
    records = _verdict_records(verdicts, run, rules_hash)
    records += _missing(run, records, rules_hash)
    by_id = {r["verdict_id"]: r for r in records}
    not_evaluable_blocks = rules.get("gate", {}).get("not_evaluable_as", "fail") == "fail"

    def failed(r: Mapping[str, Any]) -> bool:
        return r["status"] == "fail" or (r["status"] == "not_evaluable" and (not_evaluable_blocks or "missing" in r))

    blockers: dict[Unit, set[str]] = {}
    unblocked: set[str] = set()
    for r in records:
        if r["on_fail"] == "withhold" and r["status"] != "pass":
            units = _withheld(run, r) if failed(r) else set()
            if not units:
                unblocked.add(r["verdict_id"])
            for unit in units:
                blockers.setdefault(unit, set()).add(r["verdict_id"])

    waived: dict[Pair, dict[str, list[str]]] = {}            # pair -> verdict id -> override ids
    problems = []
    for o in validate_overrides(overrides, verdicts):
        pair = (o["plate_id"], o["target_id"])
        blocking = set().union(*(ids for unit, ids in blockers.items() if unit[:2] == pair))
        idle = sorted(set(o["verdict_ids"]) - blocking)
        if idle:
            problems.append(f"override {o['override_id']}: {', '.join(idle)} do(es) not withhold anything on plate "
                            f"{pair[0]} target {pair[1]}")
        for vid in o["verdict_ids"]:
            waived.setdefault(pair, {}).setdefault(vid, []).append(o["override_id"])
    if problems:
        raise InvalidOverride("invalid override:\n" + "\n".join(f"  - {p}" for p in problems))

    def ordered(ids: set[str]) -> list[str]:
        return sorted(ids, key=lambda v: (by_id[v]["check_id"], v))

    def rerun_row(section: str, pair: Pair, ids: list[str], n_withheld: int, action: str,
                  samples: list[str]) -> dict[str, Any]:
        return {"section": section, "plate_id": pair[0], "target_id": pair[1], "failing_verdict_ids": ids,
                "reason_codes": list(dict.fromkeys(by_id[v].get("reason_code") or by_id[v]["check_id"] for v in ids)),
                "corrective_actions": list(dict.fromkeys(_corrective(run, by_id[v], pair[1]) for v in ids)),
                "n_calls_withheld": n_withheld, "suggested_action": action, "withheld_samples": samples}

    decisions, rerun, reviews, state = [], [], [], {}
    for pair in run.pairs:
        plate, target = pair
        mine = waived.get(pair, {})
        samples = run.samples.get(pair, [])
        whole = blockers.get((*pair, None), set())
        per_sample = {s: whole | blockers.get((*pair, s), set()) for s in samples}
        held = {s: ids - set(mine) for s, ids in per_sample.items()}
        withheld = [s for s in samples if held[s]]
        partial = [ids for unit, ids in blockers.items() if unit[:2] == pair and unit[2] is not None]
        everything = whole.union(*partial)
        closed = bool(whole - set(mine)) or (bool(samples) and len(withheld) == len(samples))
        used = sorted({o for vid in everything for o in mine.get(vid, [])})
        gate = "closed" if closed else "open_override" if used else "open"
        for s in [None, *samples]:
            ids = (everything if closed else whole) if s is None else per_sample[s]     # None: the control wells
            left = ids - set(mine)
            state[(*pair, s)] = (
                "closed" if (closed if s is None else bool(left)) else "open_override" if ids & set(mine) else "open",
                tuple(ordered(left)), tuple(sorted({o for v in ids for o in mine.get(v, [])})))
        review = {r["verdict_id"] for r in records
                  if (r["verdict_id"] in unblocked
                      or r["on_fail"] == "review" and (r["status"] == "fail" or "missing" in r))
                  and r["scope"].get("plate_id", plate) == plate
                  and (not r["scope"].get("target_id") or run.concerns(r["scope"]["target_id"], target))}
        partial_samples = [] if closed else withheld
        decisions.append({"plate_id": plate, "target_id": target, "gate": gate, "failing_checks": ordered(everything),
                          "review_checks": ordered(review), "override_ids": used,
                          "rerun_required": closed or bool(withheld), "rules_hash": rules_hash,
                          "withheld_samples": partial_samples})
        if closed or withheld:
            rerun.append(rerun_row(
                "withheld", pair, ordered(everything - set(mine)), len(withheld),
                f"Re-run plate {plate} for target {target}." if closed else
                f"Re-run the withheld samples of plate {plate} for target {target}.", partial_samples))
        if review:
            reviews.append(rerun_row("review", pair, ordered(review), 0,
                                     f"Review the flagged checks of plate {plate} for target {target}.", []))

    frame = validated.frame.copy()
    where = {tuple(r[k] for k in _KEY): r for r in validated.validation}
    marks = []
    for key in zip(*(frame[k] for k in _KEY), strict=True):
        row = where[key]
        sample = row["expected_sample_id"] if row["expected_role"] == "sample" else None
        # only an internal control has no decision of its own; any other row without one is a fault
        mark = ("open", (), ()) if key[2] in run.internal else state[(key[0], key[2], sample)]
        marks.append((row["expected_role"], row["expected_sample_id"], *mark))
    for i, column in enumerate(("role", "sample_id", "gate", "withheld_by", "override_ids")):
        frame[column] = pd.Series([m[i] for m in marks], index=frame.index, dtype=object)
    return (GatedObservations(frame, _TOKEN),
            GateDecisions.validate(pd.DataFrame(decisions, columns=columns_of("gate_decision"), dtype=object)),
            pd.DataFrame(rerun + reviews, columns=columns_of("rerun_list"), dtype=object))
