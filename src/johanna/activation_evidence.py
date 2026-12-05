"""T4 and TC6 activation evidence: what is persisted, and its contract (roadmap Phase 1, Day 6).

Pure: no I/O, no clock. This module defines the two evidence items the activation policy
(``johanna.activation``) requires for trend continuation, builds them from what the evaluation
actually produced, and validates them when they are read back.

Existing definitions only (``docs/JOHANNA_CURRENT_STATUS.md`` §24 #5, register item TC-I3,
``docs/P627_OFFLINE_CANDIDATE_RISK_CONSISTENCY_REPORT.md`` §8, spec §B.1 item 9). Nothing is
recomputed:

- **T4 evidence** is the T4 window-validation verdict the evaluation used, copied from the
  envelope's verbatim projection (``market_analysis._window_validation``): verdict state, reason
  codes in T4's order with their severities, dimension statuses, window bounds, window version,
  snapshot id and evaluation time. When T4 did not run, the item records that (``not_produced``)
  with T4's own reason.
- **TC6 evidence** is T6's ``TC6_clearance`` check: result, ``evidence_id``, the selected level
  summary (low, high, level, strength, latest confirmation), distance in ATR, threshold,
  ``opposing_level_check`` (valid, code, distance in ATR), the nearest non-qualifying level
  summary and whether the close is inside the zone. When T6 produced no trend-continuation
  checklist, the item records that (``not_produced``) with the T6 rule. Free-text details are
  not persisted.

Each item carries a ``binding`` (market, closed candle, snapshot, T6 evaluation time and rule,
decision version, shared context id) and TC6 additionally the trend-continuation evaluation it
belongs to (strategy ref, evaluation id, decision-record id). Each item is sealed with a
``digest`` over its content, so an altered or truncated item no longer validates.

Evidence absent from an envelope is never reconstructed: the item is simply not written, and the
activation policy reports it as missing.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

EVIDENCE_VERSION = 1
T4_KEY = "t4_evidence"
TC6_KEY = "tc6_evidence"
PRODUCED, NOT_PRODUCED = "produced", "not_produced"
TC6_CHECK_ID = "TC6_clearance"
TREND_STRATEGY_ID = "trend_continuation"

T4_STATES = ("accepted", "provisional", "rejected")
TC6_RESULTS = ("pass", "fail", "unavailable", "not_applicable")  # T6 check results
TC6_RESULTS_WITH_EVIDENCE_ID = ("pass", "fail", "unavailable")  # not_applicable: no direction

BINDING_FIELDS = (
    "symbol",
    "timeframe",
    "as_of_utc",
    "snapshot_id",
    "evaluated_at_utc",
    "t6_rule",
    "decision_version",
    "context_id",
)
STRATEGY_BINDING_FIELDS = ("strategy_id", "strategy_ref", "evaluation_id", "record_id")
LEVEL_FIELDS = ("low", "high", "level", "strength", "latest_confirmed_at_utc")

_STR, _NONE, _INT, _BOOL, _NUM = (str,), (type(None),), (int,), (bool,), (int, float)
_LIST, _DICT = (list,), (dict,)

# Field -> allowed JSON types, per item kind (the persisted schema).
COMMON_SCHEMA: dict[str, tuple[type, ...]] = {
    "evidence_version": _INT,
    "kind": _STR,
    "status": _STR,
    "reason": _STR + _NONE,
    "binding": _DICT,
    "digest": _STR,
}
T4_SCHEMA: dict[str, tuple[type, ...]] = {
    **COMMON_SCHEMA,
    "verdict_state": _STR + _NONE,
    "reason_codes": _LIST,
    "reasons": _LIST,
    "dimensions": _DICT,
    "window": _DICT + _NONE,
    "window_version": _INT + _STR + _NONE,
    "t4_snapshot_id": _STR + _NONE,
    "t4_evaluated_at_utc": _STR + _NONE,
}
TC6_SCHEMA: dict[str, tuple[type, ...]] = {
    **COMMON_SCHEMA,
    "strategy": _DICT + _NONE,
    "result": _STR + _NONE,
    "evidence_id": _STR + _NONE,
    "direction": _STR + _NONE,
    "distance_atr": _NUM + _NONE,
    "threshold": _NUM + _NONE,
    "comparison": _STR + _NONE,
    "price_inside_zone": _BOOL + _NONE,
    "selected_level": _DICT + _NONE,
    "opposing_level_check": _DICT + _NONE,
    "nearest_non_qualifying_level": _DICT + _NONE,
}
SCHEMAS = {T4_KEY: T4_SCHEMA, TC6_KEY: TC6_SCHEMA}
KINDS = {T4_KEY: "t4", TC6_KEY: "tc6"}


def _m(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _canonical(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def evidence_digest(item: Mapping[str, Any]) -> str:
    """The seal of an evidence item: SHA-256 of its canonical content without the digest."""
    body = {k: v for k, v in item.items() if k != "digest"}
    return "sha256:" + hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()


def _seal(item: dict[str, Any]) -> dict[str, Any]:
    item["digest"] = evidence_digest(item)
    return item


def binding(envelope: Mapping[str, Any], context_id: Any) -> dict[str, Any]:
    """Which evaluation an evidence item belongs to (the same values the decision row stores)."""
    result = _m(envelope.get("result"))
    inputs = _m(result.get("inputs"))
    return {
        "symbol": envelope.get("symbol"),
        "timeframe": envelope.get("timeframe"),
        "as_of_utc": result.get("as_of_utc"),
        "snapshot_id": _m(envelope.get("snapshot")).get("snapshot_id") or inputs.get("snapshot_id"),
        "evaluated_at_utc": result.get("evaluated_at_utc"),
        "t6_rule": _m(result.get("decision")).get("rule"),
        "decision_version": result.get("decision_version"),
        "context_id": context_id,
    }


def t4_evidence(envelope: Mapping[str, Any], context_id: Any = None) -> dict[str, Any] | None:
    """The T4 evidence item, or ``None`` when the envelope carries no T4 projection at all
    (absent evidence is never reconstructed)."""
    projection = envelope.get("window_validation")
    if not isinstance(projection, Mapping):
        return None
    item: dict[str, Any] = {
        "evidence_version": EVIDENCE_VERSION,
        "kind": "t4",
        "binding": binding(envelope, context_id),
        "verdict_state": None,
        "reason_codes": [],
        "reasons": [],
        "dimensions": {},
        "window": None,
        "window_version": None,
        "t4_snapshot_id": None,
        "t4_evaluated_at_utc": None,
    }
    if projection.get("available") is not True:
        item["status"] = NOT_PRODUCED
        item["reason"] = str(projection.get("reason") or "T4 did not run")
        return _seal(item)
    verdict = _m(projection.get("verdict"))
    window = projection.get("window")
    item.update(
        status=PRODUCED,
        reason=None,
        verdict_state=verdict.get("state"),
        reason_codes=[str(c) for c in projection.get("reason_codes") or []],
        reasons=[
            {"code": r.get("code"), "severity": r.get("severity")}
            for r in verdict.get("reasons") or []
            if isinstance(r, Mapping)
        ],
        dimensions={
            str(name): _m(dim).get("status")
            for name, dim in sorted(_m(projection.get("dimensions")).items())
        },
        window={k: _m(window).get(k) for k in ("count", "first_t", "last_t")}
        if isinstance(window, Mapping)
        else None,
        window_version=projection.get("window_version"),
        t4_snapshot_id=projection.get("snapshot_id"),
        t4_evaluated_at_utc=projection.get("evaluated_at_utc"),
    )
    return _seal(item)


def _level(value: Any, fields: tuple[str, ...]) -> dict[str, Any] | None:
    return {k: value.get(k) for k in fields} if isinstance(value, Mapping) else None


def tc6_evidence(
    envelope: Mapping[str, Any],
    tc_record: Mapping[str, Any] | None = None,
    context_id: Any = None,
) -> dict[str, Any]:
    """The TC6 evidence item from T6's own ``TC6_clearance`` check, bound to the
    trend-continuation evaluation (``tc_record``, the journalled decision record) when known."""
    result = _m(envelope.get("result"))
    opportunity = _m(result.get("opportunity"))
    record = _m(tc_record)
    strategy = (
        {k: record.get(k) for k in STRATEGY_BINDING_FIELDS}
        if record.get("strategy_id") == TREND_STRATEGY_ID and "record_error" not in record
        else None
    )
    item: dict[str, Any] = {
        "evidence_version": EVIDENCE_VERSION,
        "kind": "tc6",
        "binding": binding(envelope, context_id),
        "strategy": strategy,
        "result": None,
        "evidence_id": None,
        "direction": opportunity.get("direction"),
        "distance_atr": None,
        "threshold": None,
        "comparison": None,
        "price_inside_zone": None,
        "selected_level": None,
        "opposing_level_check": None,
        "nearest_non_qualifying_level": None,
    }
    check = next(
        (
            c
            for c in opportunity.get("checklist") or []
            if isinstance(c, Mapping) and c.get("id") == TC6_CHECK_ID
        ),
        None,
    )
    if check is None:
        rule = _m(result.get("decision")).get("rule")
        item["status"] = NOT_PRODUCED
        item["reason"] = f"T6 rule {rule}: no trend-continuation checklist (TC6 not evaluated)"
        return _seal(item)
    item.update(
        status=PRODUCED,
        reason=None,
        result=check.get("result"),
        evidence_id=check.get("evidence_id"),
        distance_atr=check.get("observed"),
        threshold=check.get("threshold"),
        comparison=check.get("comparison"),
        price_inside_zone=check.get("price_inside_zone"),
        selected_level=_level(check.get("selected_level"), LEVEL_FIELDS),
        opposing_level_check=_level(
            check.get("opposing_level_check"), ("valid", "code", "distance_atr")
        ),
        nearest_non_qualifying_level=_level(
            check.get("nearest_non_qualifying_level"), ("low", "high", "strength", "distance_atr")
        ),
    )
    return _seal(item)


def journal_items(
    envelope: Mapping[str, Any], strategies: Mapping[str, Any] | None
) -> dict[str, dict[str, Any]]:
    """The evidence items one decision row persists (``t6_evidence`` keys). Never raises: an item
    that cannot be built is recorded as a sealed ``build_failed`` item (unverifiable, so the
    activation policy blocks), and the decision itself is still recorded."""
    block = _m(strategies)
    context_id = block.get("context_id")
    tc_record = next(
        (
            r
            for r in block.get("results") or []
            if isinstance(r, Mapping) and r.get("strategy_id") == TREND_STRATEGY_ID
        ),
        None,
    )
    items: dict[str, dict[str, Any]] = {}
    for key, build in (
        (T4_KEY, lambda: t4_evidence(envelope, context_id)),
        (TC6_KEY, lambda: tc6_evidence(envelope, tc_record, context_id)),
    ):
        try:
            item = build()
            if item is not None:
                _canonical(item)  # JSON-safe, or it is not persisted as evidence
                items[key] = item
        except Exception as exc:  # isolated: evidence failure never loses the decision record
            items[key] = _seal(
                {
                    "evidence_version": EVIDENCE_VERSION,
                    "kind": KINDS[key],
                    "status": "build_failed",
                    "reason": type(exc).__name__,
                    "binding": {},
                }
            )
    return items


def validate_evidence(key: str, item: Any) -> list[str]:
    """Schema and integrity violations of one persisted evidence item (empty list: valid).
    Contract only; whether the item belongs to a given decision is the policy's check."""
    if key not in SCHEMAS:
        return [f"unknown evidence key {key!r}"]
    if not isinstance(item, Mapping):
        return ["evidence must be an object"]
    errors: list[str] = []
    schema = SCHEMAS[key]
    for name, types in schema.items():
        if name not in item:
            errors.append(f"{name} is required")
        elif isinstance(item[name], bool) and bool not in types:
            errors.append(f"{name} has the wrong type")
        elif not isinstance(item[name], types):
            errors.append(f"{name} has the wrong type")
    extra = sorted(set(item) - set(schema))
    if extra:
        errors.append(f"unknown fields: {', '.join(extra)}")
    if errors:
        return errors
    if item["evidence_version"] != EVIDENCE_VERSION:
        errors.append(f"evidence_version must be {EVIDENCE_VERSION}")
    if item["kind"] != KINDS[key]:
        errors.append(f"kind must be {KINDS[key]!r}")
    if item["status"] not in (PRODUCED, NOT_PRODUCED):
        errors.append(f"unknown status {item['status']!r}")
    missing = [f for f in BINDING_FIELDS if f not in item["binding"]]
    if missing:
        errors.append(f"binding lacks {', '.join(missing)}")
    if key == TC6_KEY and isinstance(item["strategy"], Mapping):
        absent = [f for f in STRATEGY_BINDING_FIELDS if f not in item["strategy"]]
        if absent:
            errors.append(f"strategy binding lacks {', '.join(absent)}")
    if item["status"] == PRODUCED:
        if key == T4_KEY and item["verdict_state"] not in T4_STATES:
            errors.append(f"verdict_state {item['verdict_state']!r} is not a T4 state")
        if key == TC6_KEY and item["result"] not in TC6_RESULTS:
            errors.append(f"result {item['result']!r} is not a check result")
        if (
            key == TC6_KEY
            and item["result"] in TC6_RESULTS_WITH_EVIDENCE_ID
            and not isinstance(item["evidence_id"], str)
        ):
            errors.append(f"a TC6 {item['result']} item needs its evidence_id")
    elif not item["reason"]:
        errors.append("a not_produced item needs its reason")
    try:
        sealed = item["digest"] == evidence_digest(item)
    except (TypeError, ValueError):
        return [*errors, "the item is not JSON-safe"]
    if not sealed:
        errors.append("digest does not match the content (altered or truncated)")
    return errors
