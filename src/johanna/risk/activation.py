"""Central activation-eligibility policy (roadmap Phase 1, Day 6). Fails closed.

Decides whether **one strategy evaluation recorded in the decision journal** is eligible for
activation, from the T4 and TC6 evidence persisted with it (``johanna.activation_evidence``),
read back through the journal's established read path (``DecisionJournal.get``) and validated
independently. It gates nothing else: the coordinator, Phase 4, the shadow scheduler and every
existing analysis behaviour are unchanged, and nothing here writes.

Activation eligibility is a decision layer of its own. It is **not** strategy qualification (a
qualified evaluation is eligible only when its evidence is complete, valid, current and
consistent), not coordinator review eligibility, not risk approval and **not execution
permission**: every decision embeds the central autonomy policy's decision
(``johanna.autonomy.decide_execution``), which denies execution, and reports
``execution_permitted: False``.

Three outcomes, in the shared status style (``qualified`` / ``not_qualified`` /
``not_evaluable``):

- ``eligible``      every required evidence item exists, validates, belongs to this evaluation,
                    has valid provenance, is current and consistent, and supports the
                    qualified evaluation;
- ``not_eligible``  the evidence is valid and was evaluated, but what it says does not support
                    activation (the strategy is not qualified, T4 did not accept the window, or
                    TC6 failed) -- ``failed`` lists why;
- ``blocked``       required evidence is missing, unavailable, malformed, altered, mismatched,
                    of invalid provenance, stale, contradictory or cannot be retrieved --
                    ``blocking`` lists every such finding (evidence that was never produced is
                    reported as unavailable, distinct from evidence that failed).

Missing evidence is never converted into a rejection, a pass or a default approval: any blocking
finding makes the decision ``blocked``, whatever else the evidence says.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from johanna.intelligence.analysis.strategy_contract import QUALIFIED
from johanna.intelligence.analysis.strategy_interface import (
    UnknownStrategyError,
    spec,
    strategy_ref,
)
from johanna.intelligence.analysis.strategy_records import validate_decision_record
from johanna.persistence.decision_journal import (
    _TIMEFRAME_SECONDS,  # the journal's timeframe lengths
)
from johanna.risk import activation_evidence as ae
from johanna.risk.autonomy import decide_execution

POLICY_ID = "johanna.activation"
POLICY_VERSION = 1

ELIGIBLE, NOT_ELIGIBLE, BLOCKED = "eligible", "not_eligible", "blocked"

# Evidence each strategy needs before it can be activation-eligible. Only trend continuation has
# defined T4/TC6 requirements; any other strategy is blocked (requirements undefined).
REQUIRED_EVIDENCE: dict[str, tuple[str, ...]] = {ae.TREND_STRATEGY_ID: (ae.T4_KEY, ae.TC6_KEY)}

_PREFIX = {ae.T4_KEY: "t4", ae.TC6_KEY: "tc6"}

# Blocking codes (evidence problems) and failed codes (valid evidence, not supportive).
DECISION_NOT_FOUND = "decision_not_found"
DECISION_UNRETRIEVABLE = "decision_unretrievable"
DECISION_RECORD_INVALID = "decision_record_invalid"
REQUIREMENTS_UNDEFINED = "activation_requirements_undefined"
CLOCK_INVALID = "activation_clock_invalid"
EVIDENCE_STALE = "evidence_stale"
EVALUATION_MISMATCH = "evaluation_mismatch"
STRATEGY_RECORD_MISSING = "strategy_record_missing"
STRATEGY_RECORD_INVALID = "strategy_record_invalid"
STRATEGY_NOT_QUALIFIED = "strategy_not_qualified"
T4_WINDOW_NOT_ACCEPTED = "t4_window_not_accepted"
TC6_FAILED = "tc6_failed"
TC6_NOT_APPLICABLE = "tc6_not_applicable"
# Per-item suffixes: "<t4|tc6>_evidence_<suffix>".
MISSING, UNAVAILABLE, INVALID, UNVERIFIABLE = "missing", "unavailable", "invalid", "unverifiable"
MISMATCHED, PROVENANCE_INVALID, CONTRADICTORY = "mismatched", "provenance_invalid", "contradictory"


def _m(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _iso(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


class _Findings:
    def __init__(self) -> None:
        self.blocking: list[dict[str, str]] = []
        self.failed: list[dict[str, str]] = []

    def block(self, code: str, evidence: str, detail: str) -> None:
        self.blocking.append({"code": code, "evidence": evidence, "detail": detail})

    def fail(self, code: str, evidence: str, detail: str) -> None:
        self.failed.append({"code": code, "evidence": evidence, "detail": detail})


def _tc_record(t6: Mapping[str, Any], strategy_id: str) -> Mapping[str, Any] | None:
    block = _m(t6.get("strategies"))
    if block.get("status") != "available":
        return None
    return next(
        (
            r
            for r in block.get("results") or []
            if isinstance(r, Mapping) and r.get("strategy_id") == strategy_id
        ),
        None,
    )


def _check_item(
    key: str, item: Any, decision: Mapping[str, Any], context_id: Any, f: _Findings
) -> Mapping[str, Any] | None:
    """Presence, schema, integrity, binding and provenance of one item; the item when usable."""
    p = _PREFIX[key]
    if item is None:
        f.block(f"{p}_evidence_{MISSING}", key, f"no {key} is stored with this decision")
        return None
    if isinstance(item, Mapping) and item.get("status") == "build_failed":
        f.block(
            f"{p}_evidence_{UNVERIFIABLE}",
            key,
            f"{key} could not be built at capture time ({item.get('reason')})",
        )
        return None
    problems = ae.validate_evidence(key, item)
    if problems:
        f.block(f"{p}_evidence_{INVALID}", key, "; ".join(problems))
        return None
    b = item["binding"]
    mismatched = [
        name
        for name in ("symbol", "timeframe", "as_of_utc", "snapshot_id", "evaluated_at_utc")
        if b.get(name) != decision.get(name)
    ]
    if b.get("t6_rule") != decision.get("t6_rule"):
        mismatched.append("t6_rule")
    if b.get("context_id") != context_id:
        mismatched.append("context_id")
    if mismatched:
        f.block(
            f"{p}_evidence_{MISMATCHED}",
            key,
            f"belongs to another evaluation or context ({', '.join(mismatched)})",
        )
    bad = [
        name
        for name in ("snapshot_id", "evaluated_at_utc", "context_id")
        if not isinstance(b.get(name), str) or not b.get(name)
    ]
    if _iso(b.get("evaluated_at_utc")) is None and "evaluated_at_utc" not in bad:
        bad.append("evaluated_at_utc")
    if not isinstance(b.get("decision_version"), int) or isinstance(
        b.get("decision_version"), bool
    ):
        bad.append("decision_version")
    if bad:
        f.block(
            f"{p}_evidence_{PROVENANCE_INVALID}",
            key,
            f"missing or invalid provenance: {', '.join(bad)}",
        )
    if item["status"] == ae.NOT_PRODUCED:
        f.block(
            f"{p}_evidence_{UNAVAILABLE}",
            key,
            f"the evaluation produced no {key}: {item['reason']}",
        )
        return None
    return item


def _tc6_check(t6: Mapping[str, Any]) -> Mapping[str, Any] | None:
    return next(
        (
            c
            for c in _m(t6.get("opportunity")).get("checklist") or []
            if isinstance(c, Mapping) and c.get("id") == ae.TC6_CHECK_ID
        ),
        None,
    )


def decide_activation(
    detail: Any,
    *,
    now: Any,
    strategy_id: str = ae.TREND_STRATEGY_ID,
    evaluation_id: str | None = None,
) -> dict[str, Any]:
    """The activation decision for one retrieved journal decision (``DecisionJournal.get(id)
    ["decision"]``). Pure: ``now`` is the caller's timezone-aware evaluation time."""
    f = _Findings()
    decision = _m(detail)
    t6 = decision.get("t6_evidence")
    record: Mapping[str, Any] | None = None
    required = REQUIRED_EVIDENCE.get(strategy_id)
    if not isinstance(now, datetime) or now.tzinfo is None:
        f.block(CLOCK_INVALID, "activation", "no timezone-aware evaluation time was supplied")
    if required is None:
        f.block(
            REQUIREMENTS_UNDEFINED,
            "activation",
            f"no activation evidence requirements are defined for {strategy_id!r}",
        )
    if not decision or not isinstance(t6, Mapping):
        f.block(DECISION_RECORD_INVALID, "decision", "the decision carries no T6 evidence")
    if required is not None and isinstance(t6, Mapping):
        record = _tc_record(t6, strategy_id)
        _check_record(record, strategy_id, evaluation_id, f)
        context_id = _m(t6.get("strategies")).get("context_id")
        items = {key: _check_item(key, t6.get(key), decision, context_id, f) for key in required}
        _check_strategy_binding(items.get(ae.TC6_KEY), record, f)
        _check_consistency(t6, items, record, f)
        _check_current(decision, now, f)
        _check_outcome(items, record, f)
    status = BLOCKED if f.blocking else NOT_ELIGIBLE if f.failed else ELIGIBLE
    qualified = _m(record).get("setup_status") == QUALIFIED
    execution = decide_execution(strategy_qualified=qualified or None)
    return {
        "policy_id": POLICY_ID,
        "policy_version": POLICY_VERSION,
        "decision_id": decision.get("id"),
        "strategy_id": strategy_id,
        "strategy_ref": _m(record).get("strategy_ref"),
        "evaluation_id": _m(record).get("evaluation_id"),
        "status": status,
        "activation_eligible": status == ELIGIBLE,
        "blocking": f.blocking,
        "failed": f.failed,
        "required_evidence": list(required or ()),
        "execution_permitted": False,
        "execution": execution.to_dict(),
        "note": (
            "activation eligibility is not strategy qualification, coordinator review, risk "
            "approval or execution permission; the central autonomy policy denies execution"
        ),
    }


def _check_record(
    record: Mapping[str, Any] | None,
    strategy_id: str,
    evaluation_id: str | None,
    f: _Findings,
) -> None:
    if record is None:
        f.block(
            STRATEGY_RECORD_MISSING,
            "strategy",
            f"no {strategy_id} decision record is stored with this decision",
        )
        return
    if "record_error" in record:
        f.block(
            STRATEGY_RECORD_INVALID, "strategy", "the stored strategy result broke the contract"
        )
        return
    problems = validate_decision_record(record)
    if problems:
        f.block(STRATEGY_RECORD_INVALID, "strategy", "; ".join(problems))
    try:
        current = strategy_ref(strategy_id, spec(strategy_id).version)
    except UnknownStrategyError as exc:
        f.block(STRATEGY_RECORD_INVALID, "strategy", str(exc))
        return
    if record.get("strategy_ref") != current:
        f.block(
            STRATEGY_RECORD_INVALID,
            "strategy",
            f"recorded {record.get('strategy_ref')!r}, the registry is {current!r}",
        )
    if evaluation_id is not None and record.get("evaluation_id") != evaluation_id:
        f.block(
            EVALUATION_MISMATCH,
            "strategy",
            f"the stored evaluation is {record.get('evaluation_id')!r}, not {evaluation_id!r}",
        )


def _check_strategy_binding(
    tc6: Mapping[str, Any] | None, record: Mapping[str, Any] | None, f: _Findings
) -> None:
    if tc6 is None or record is None:
        return
    bound = tc6.get("strategy")
    if not isinstance(bound, Mapping):
        f.block(
            f"tc6_evidence_{PROVENANCE_INVALID}",
            ae.TC6_KEY,
            "the TC6 evidence is not bound to a trend-continuation evaluation",
        )
        return
    wrong = [k for k in ae.STRATEGY_BINDING_FIELDS if bound.get(k) != record.get(k)]
    if wrong:
        f.block(
            f"tc6_evidence_{MISMATCHED}",
            ae.TC6_KEY,
            f"bound to another strategy evaluation ({', '.join(wrong)})",
        )


def _check_consistency(
    t6: Mapping[str, Any],
    items: Mapping[str, Mapping[str, Any] | None],
    record: Mapping[str, Any] | None,
    f: _Findings,
) -> None:
    """Evidence that contradicts itself or the rest of the stored decision."""
    t4, tc6 = items.get(ae.T4_KEY), items.get(ae.TC6_KEY)
    if t4 is not None:
        why = []
        if t4["verdict_state"] != t6.get("validation_verdict"):
            why.append(
                f"verdict {t4['verdict_state']!r} but the decision recorded "
                f"{t6.get('validation_verdict')!r}"
            )
        if [r.get("code") for r in t4["reasons"] if isinstance(r, Mapping)] != t4["reason_codes"]:
            why.append("reason_codes do not match the verdict reasons")
        if t4["verdict_state"] in ("provisional", "rejected") and not t4["reason_codes"]:
            why.append(f"a {t4['verdict_state']} verdict without a reason code")
        if why:
            f.block(f"t4_evidence_{CONTRADICTORY}", ae.T4_KEY, "; ".join(why))
    if tc6 is not None:
        why = []
        stored = _tc6_check(t6)
        if stored is None or stored.get("result") != tc6["result"]:
            why.append("the decision's T6 checklist does not carry this TC6 result")
        mapped = next(
            (e for e in _m(record).get("evidence") or [] if _m(e).get("id") == ae.TC6_CHECK_ID),
            None,
        )
        if record is not None and _m(mapped).get("result") != tc6["result"]:
            why.append("the strategy record's TC6 evidence disagrees")
        level_ok = _m(tc6["opposing_level_check"]).get("valid")
        if tc6["result"] == "pass" and (tc6["selected_level"] is None or level_ok is not True):
            why.append("a TC6 pass without a valid selected level")
        if tc6["result"] == "fail" and level_ok is True:
            why.append("a TC6 fail whose level check is valid")
        if (
            record is not None
            and tc6["result"] == "pass"
            and record.get("selected_level") is not None
            and any(
                _m(record.get("selected_level")).get(k) != _m(tc6["selected_level"]).get(k)
                for k in ("low", "high", "strength")
            )
        ):
            why.append("the strategy record's selected level differs")
        if why:
            f.block(f"tc6_evidence_{CONTRADICTORY}", ae.TC6_KEY, "; ".join(why))
    if record is not None and record.get("setup_status") == QUALIFIED:
        if t4 is not None and t4["verdict_state"] != "accepted":
            f.block(
                f"t4_evidence_{CONTRADICTORY}",
                ae.T4_KEY,
                "a qualified evaluation on a window T4 did not accept",
            )
        if tc6 is not None and tc6["result"] != "pass":
            f.block(
                f"tc6_evidence_{CONTRADICTORY}",
                ae.TC6_KEY,
                "a qualified evaluation whose TC6 did not pass",
            )


def _check_current(decision: Mapping[str, Any], now: Any, f: _Findings) -> None:
    """Current = not superseded, and the evaluated candle is still the latest closed candle.

    ``as_of_utc`` is the *open* time of the last closed candle, which closes at ``as_of + step``;
    the evidence is current until the next candle closes (``as_of + 2 * step``). The journal's
    list ``state`` is not used here: it reports ``EXPIRED`` from ``as_of + step``, i.e. from the
    moment a real evaluation is made (recorded as a limitation; the journal is not changed)."""
    why = []
    if decision.get("superseded_by"):
        why.append(f"superseded by {decision['superseded_by']}")
    as_of, step = _iso(decision.get("as_of_utc")), _TIMEFRAME_SECONDS.get(decision.get("timeframe"))
    evaluated = _iso(decision.get("evaluated_at_utc"))
    if as_of is None or step is None or evaluated is None:
        why.append("the evaluated candle, timeframe or evaluation time is unknown")
    elif isinstance(now, datetime) and now.tzinfo is not None:
        if now >= as_of + timedelta(seconds=2 * step):
            why.append("a newer candle has closed since the evaluated candle")
        if now < evaluated:
            why.append("the evaluation time lies in the future of the decision time")
    if why:
        f.block(EVIDENCE_STALE, "decision", "; ".join(dict.fromkeys(why)))


def _check_outcome(
    items: Mapping[str, Mapping[str, Any] | None],
    record: Mapping[str, Any] | None,
    f: _Findings,
) -> None:
    """What valid evidence says (only reported as ``failed``; never overrides blocking)."""
    t4, tc6 = items.get(ae.T4_KEY), items.get(ae.TC6_KEY)
    if t4 is not None and t4["verdict_state"] != "accepted":
        f.fail(
            T4_WINDOW_NOT_ACCEPTED,
            ae.T4_KEY,
            f"T4 verdict {t4['verdict_state']}: {', '.join(t4['reason_codes']) or '-'}",
        )
    if tc6 is not None:
        if tc6["result"] == "unavailable":
            f.block(
                f"tc6_evidence_{UNAVAILABLE}",
                ae.TC6_KEY,
                f"TC6 could not be evaluated ({tc6['evidence_id']})",
            )
        elif tc6["result"] == "not_applicable":
            f.fail(TC6_NOT_APPLICABLE, ae.TC6_KEY, "TC6 not applicable: no setup direction")
        elif tc6["result"] != "pass":
            f.fail(TC6_FAILED, ae.TC6_KEY, f"TC6 {tc6['result']}: {tc6['evidence_id']}")
    if record is not None and record.get("setup_status") != QUALIFIED:
        codes = ", ".join(str(c) for c in record.get("reason_codes") or []) or "-"
        f.fail(
            STRATEGY_NOT_QUALIFIED,
            "strategy",
            f"{record.get('strategy_id')} is {record.get('setup_status')} ({codes})",
        )


def assess_activation(
    journal: Any,
    decision_id: Any,
    *,
    now: datetime | None = None,
    strategy_id: str = ae.TREND_STRATEGY_ID,
    evaluation_id: str | None = None,
) -> dict[str, Any]:
    """Retrieve one decision through the journal read path and decide its activation
    eligibility. A decision that cannot be retrieved is ``blocked``, never assumed."""
    when = now if now is not None else getattr(journal, "_clock", lambda: None)()
    try:
        payload = journal.get(decision_id)
    except Exception as exc:  # an unreadable journal is not evidence
        return _unretrieved(decision_id, strategy_id, DECISION_UNRETRIEVABLE, type(exc).__name__)
    if payload is None:
        return _unretrieved(decision_id, strategy_id, DECISION_NOT_FOUND, "no such decision")
    out = decide_activation(
        _m(payload).get("decision"), now=when, strategy_id=strategy_id, evaluation_id=evaluation_id
    )
    out["decision_id"] = decision_id
    return out


def _unretrieved(decision_id: Any, strategy_id: str, code: str, detail: str) -> dict[str, Any]:
    """Blocked: only the retrieval failure is reported (nothing else could be examined)."""
    return {
        "policy_id": POLICY_ID,
        "policy_version": POLICY_VERSION,
        "decision_id": decision_id,
        "strategy_id": strategy_id,
        "strategy_ref": None,
        "evaluation_id": None,
        "status": BLOCKED,
        "activation_eligible": False,
        "blocking": [{"code": code, "evidence": "decision", "detail": detail}],
        "failed": [],
        "required_evidence": list(REQUIRED_EVIDENCE.get(strategy_id, ())),
        "execution_permitted": False,
        "execution": decide_execution().to_dict(),
        "note": (
            "activation eligibility is not strategy qualification, coordinator review, risk "
            "approval or execution permission; the central autonomy policy denies execution"
        ),
    }
