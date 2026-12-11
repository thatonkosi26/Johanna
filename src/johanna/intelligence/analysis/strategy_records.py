"""Independent per-strategy decision records (roadmap Phase 1, Day 3). Pure: no I/O, no clock.

Every evaluation of every strategy produces **its own** decision record -- qualified, not
qualified, not applicable and not evaluable alike (rejections and unavailable evaluations are
first-class records, spec §C). A record is built only from that strategy's own contract result
(``strategy_interface``): it never reads, merges or overwrites another strategy's result, and the
coordinator's assessment is kept separately (it never replaces a strategy record).

``decision_record(result)``      one record from one validated contract result;
``decision_records(suite)``      the four records of one evaluation cycle, keyed by strategy id
                                 (refuses a suite in which one strategy's result sits under
                                 another strategy's key, or appears twice);
``validate_decision_record(r)``  every schema violation of a record (empty list: valid).

A record is JSON-safe (no NaN or infinity) and carries its own deterministic ``record_id``: the
hash of what the record says, so an altered record no longer matches its id.

A qualified record is not a trade decision: coordination and Phase 4 still decide everything.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from johanna.intelligence.analysis.strategy_context import CONTEXT_VERSION, canonical_json
from johanna.intelligence.analysis.strategy_contract import (
    NOT_APPLICABLE_STATUS,
    NOT_EVALUABLE,
    QUALIFIED,
    STATUSES,
    STRATEGY_IDS,
    ContractError,
    UnknownStrategyError,
)
from johanna.intelligence.analysis.strategy_interface import (
    CONTRACT_VERSION,
    EVIDENCE_RESULTS,
    INVALIDATION_STATES,
    spec,
    strategy_ref,
    validate_result,
)

DECISION_RECORD_VERSION = 1
EVIDENCE_KEYS = (
    "id",
    "result",
    "observed",
    "threshold",
    "comparison",
    "t",
    "direction",
    "detail",
    "kind",
)
# Every field of a record and its JSON type(s). ``None`` allowed where listed.
RECORD_SCHEMA: dict[str, tuple[type, ...]] = {
    "record_version": (int,),
    "record_id": (str,),
    "strategy_id": (str,),
    "strategy_name": (str,),
    "strategy_version": (int,),
    "strategy_ref": (str,),
    "parameter_set": (str,),
    "parameter_status": (str,),
    "parameter_fingerprint": (str,),
    "contract_version": (int,),
    "evaluation_id": (str,),
    "symbol": (str, type(None)),
    "timeframe": (str, type(None)),
    "as_of_utc": (str, type(None)),
    "evaluated_at_utc": (str, type(None)),
    "market_context_ref": (dict,),
    "setup_status": (str,),
    "qualified": (bool,),
    "applicability": (dict,),
    "direction": (str, type(None)),
    "evidence": (list,),
    "events": (list,),
    "structure_reference": (dict, type(None)),
    "selected_level": (dict, type(None)),
    "level_check": (dict, type(None)),
    "reason_codes": (list,),
    "invalidation": (dict,),
    "data_quality": (dict,),
    "dependencies": (list,),
    "candidate_id": (str, type(None)),
    "candidate": (dict, type(None)),
    "cautions": (list,),
    "limitations": (list,),
    "summary": (str,),
    "contract_violations": (list,),
}


def _plain(value: Any) -> Any:
    """A JSON-safe deep copy with plain dicts and lists (no shared or read-only objects)."""
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


def _record_id(record: Mapping[str, Any]) -> str:
    body = {k: v for k, v in record.items() if k != "record_id"}
    return "rec-" + hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()[:24]


def decision_record(result: Mapping[str, Any]) -> dict[str, Any]:
    """One strategy's own decision record from its contract result (``ContractError`` when the
    result does not satisfy the shared contract -- a broken result is never recorded as valid)."""
    errors = validate_result(result)
    if errors:
        raise ContractError("; ".join(errors))
    candidate = result.get("candidate")
    record = {
        "record_version": DECISION_RECORD_VERSION,
        "strategy_id": result["strategy_id"],
        "strategy_name": result["strategy_name"],
        "strategy_version": result["strategy_version"],
        "strategy_ref": result["strategy_ref"],
        "parameter_set": result["parameter_set"],
        "parameter_status": result["parameter_status"],
        "parameter_fingerprint": result["parameter_fingerprint"],
        "contract_version": result["contract_version"],
        "evaluation_id": result["evaluation_id"],
        "symbol": result.get("symbol"),
        "timeframe": result.get("timeframe"),
        "as_of_utc": result.get("as_of_utc"),
        "evaluated_at_utc": (result.get("timestamps") or {}).get("evaluated_at_utc"),
        "market_context_ref": _plain(result["market_context_ref"]),
        "setup_status": result["setup_status"],
        "qualified": result["setup_status"] == QUALIFIED,
        "applicability": _plain(result.get("applicability") or {}),
        "direction": result.get("direction"),
        "evidence": [
            {k: _plain(e.get(k)) for k in EVIDENCE_KEYS if k in e}
            for e in result.get("evidence") or []
            if isinstance(e, Mapping)
        ],
        "events": _plain(result.get("events") or []),
        "structure_reference": _plain(result.get("structure_reference")),
        "selected_level": _plain(result.get("selected_level")),
        "level_check": _plain(result.get("level_check")),
        "reason_codes": [str(c) for c in result.get("reason_codes") or []],
        "invalidation": _plain(result["invalidation"]),
        "data_quality": _plain(result["data_quality"]),
        "dependencies": [str(d) for d in result.get("dependencies") or []],
        "candidate_id": candidate.get("candidate_id") if isinstance(candidate, Mapping) else None,
        "candidate": _plain(candidate) if isinstance(candidate, Mapping) else None,
        "cautions": [str(c) for c in result.get("cautions") or [] if c is not None],
        "limitations": [str(x) for x in result.get("limitations") or []],
        "summary": str(result.get("summary") or ""),
        "contract_violations": [str(x) for x in result.get("contract_violations") or []],
    }
    record["record_id"] = _record_id(record)
    return record


def decision_records(suite: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """The independent records of one evaluation cycle: exactly one per strategy, keyed by its
    own id, all from the same shared context. Never merges, drops or overwrites a record."""
    results = suite.get("results")
    if not isinstance(results, Mapping):
        raise ContractError("the suite carries no results")
    records: dict[str, dict[str, Any]] = {}
    for key, result in results.items():
        if not isinstance(result, Mapping) or result.get("strategy_id") != key:
            raise ContractError(f"the result under {key!r} belongs to another strategy")
        if key in records:  # pragma: no cover - a Mapping cannot repeat a key
            raise ContractError(f"two results for {key!r}")
        records[key] = decision_record(result)
    if tuple(records) != STRATEGY_IDS:
        raise ContractError(f"expected one record per strategy {list(STRATEGY_IDS)}")
    contexts = {r["market_context_ref"]["context_id"] for r in records.values()}
    if len(contexts) != 1:
        raise ContractError("the four records do not reference one shared context")
    return records


def _finite_json(value: Any) -> bool:
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError):
        return False
    return True


def validate_decision_record(record: Any) -> list[str]:
    """Every schema violation of a decision record (empty list: valid)."""
    if not isinstance(record, Mapping):
        return ["a decision record must be an object"]
    errors: list[str] = []
    for name, types in RECORD_SCHEMA.items():
        if name not in record:
            errors.append(f"{name} is required")
        elif isinstance(record[name], bool) and bool not in types:
            errors.append(f"{name} must be {', '.join(t.__name__ for t in types)}")
        elif not isinstance(record[name], types):
            errors.append(f"{name} must be {', '.join(t.__name__ for t in types)}")
    extra = sorted(set(record) - set(RECORD_SCHEMA))
    if extra:
        errors.append(f"unknown fields: {', '.join(extra)}")
    if errors:
        return errors
    if record["record_version"] != DECISION_RECORD_VERSION:
        errors.append(f"record_version must be {DECISION_RECORD_VERSION}")
    try:
        s = spec(record["strategy_id"])
    except UnknownStrategyError as exc:
        return [*errors, str(exc)]
    if record["strategy_version"] != s.version:
        errors.append(f"strategy_version does not match the registry ({s.version})")
    if record["strategy_ref"] != strategy_ref(record["strategy_id"], record["strategy_version"]):
        errors.append("strategy_ref does not match strategy_id and strategy_version")
    if record["parameter_set"] != s.parameter_set:
        errors.append("parameter_set does not match the registry")
    if record["contract_version"] != CONTRACT_VERSION:
        errors.append(f"contract_version must be {CONTRACT_VERSION}")
    if record["market_context_ref"].get("context_version") != CONTEXT_VERSION:
        errors.append("market_context_ref.context_version does not match")
    if not isinstance(record["market_context_ref"].get("context_id"), str):
        errors.append("market_context_ref.context_id is required")
    status = record["setup_status"]
    if status not in STATUSES:
        return [*errors, f"unknown setup_status {status!r}"]
    if record["qualified"] != (status == QUALIFIED):
        errors.append("qualified does not match setup_status")
    for i, item in enumerate(record["evidence"]):
        if not isinstance(item, Mapping) or not isinstance(item.get("id"), str) or not item["id"]:
            errors.append(f"evidence[{i}] has no id")
        elif item.get("result") not in EVIDENCE_RESULTS:
            errors.append(f"evidence[{i}] ({item['id']}) has result {item.get('result')!r}")
    state = record["invalidation"].get("state")
    if state not in INVALIDATION_STATES[status]:
        errors.append(f"invalidation.state {state!r} contradicts {status}")
    if status == QUALIFIED:
        if not record["candidate_id"] or not isinstance(record["candidate"], Mapping):
            errors.append("a qualified record must reference its candidate")
        elif record["candidate"].get("candidate_id") != record["candidate_id"]:
            errors.append("candidate_id does not match the recorded candidate")
        if record["data_quality"].get("status") != "trusted":
            errors.append("a qualified record needs trusted data")
        if not record["evidence"]:
            errors.append("a qualified record needs evidence")
    else:
        if record["candidate_id"] is not None or record["candidate"] is not None:
            errors.append(f"a {status} record must not reference a candidate")
    if status == NOT_EVALUABLE and record["invalidation"].get("state") != "not_assessed":
        errors.append("a not_evaluable record is never an invalidation")
    if status == NOT_APPLICABLE_STATUS and record["applicability"].get("applicable") is not False:
        errors.append("a not_applicable record needs applicable=False")
    if not _finite_json(dict(record)):
        errors.append("the record is not JSON-safe (NaN, infinity or a non-JSON value)")
    elif record["record_id"] != _record_id(record):
        errors.append("record_id does not match the record content (altered?)")
    return errors
