"""Roadmap Day 6: activation-policy checks and persisted T4 / TC6 evidence.

AC1  activation checks block when required evidence is missing (and when it is invalid);
AC2  TC6 and T4 evidence is stored in the decision journal and retrieved through its read path
     (``DecisionJournal.get`` and ``GET /api/journal/decisions/{id}``), then validated;
AC3  the missing-evidence path: T4 missing, TC6 missing, both missing.

Envelopes are the genuine analysis-service envelopes of the Day 5 regression set (synthetic
markets, FakeLive, no MT5). Journals live in temporary directories. Tampering is applied to the
*retrieved* decision (the stored rows are never edited), with ``reseal`` where a test needs an
item whose seal is valid but whose content is wrong. Nothing here can grant execution.
"""

from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_decision_journal import _app, _call, journal, repolled
from test_trend_integration import SCENARIOS, envelope_for

from johanna.backend.api import BackendAPI
from johanna.domain.execution import DisabledExecutionService, ExecutionPermissionRefused
from johanna.intelligence.analysis.strategy_contract import STRATEGY_IDS
from johanna.persistence.decision_journal import analysis_record
from johanna.risk import activation as act
from johanna.risk import activation_evidence as ae
from johanna.risk.autonomy import ExecutionPermissionDenied, require_execution_permission

QUALIFIED = ("default_bullish_R7", "default_bearish_R7", "slow_bullish_R7", "slow_bearish_R7")
SRC = Path(__file__).resolve().parents[1] / "src" / "johanna"


def _when(env: dict[str, Any], minutes: float = 5) -> datetime:
    t = datetime.fromisoformat(env["result"]["evaluated_at_utc"].replace("Z", "+00:00"))
    return t + timedelta(minutes=minutes)


@pytest.fixture(scope="module")
def envelopes() -> dict[str, dict[str, Any]]:
    return {name: envelope_for(name) for name in SCENARIOS}


@pytest.fixture
def stored(tmp_path, envelopes):
    """Record a scenario in a fresh journal; return (journal, decision id, retrieved detail)."""

    def record(name: str, env: dict[str, Any] | None = None):
        env = env if env is not None else envelopes[name]
        j = journal(tmp_path / name, clock=lambda: _when(env))
        decision_id = j.record_analysis(copy.deepcopy(env), "analysis_request")
        return j, decision_id, j.get(decision_id)["decision"]

    return record


def reseal(item: dict[str, Any]) -> dict[str, Any]:
    item["digest"] = ae.evidence_digest(item)
    return item


def decide(detail: dict[str, Any], env: dict[str, Any], **kwargs) -> dict[str, Any]:
    return act.decide_activation(detail, now=kwargs.pop("now", _when(env)), **kwargs)


def codes(out: dict[str, Any], kind: str = "blocking") -> list[str]:
    return [x["code"] for x in out[kind]]


def assert_blocked(out: dict[str, Any], *expected: str) -> None:
    assert out["status"] == act.BLOCKED, out
    assert out["activation_eligible"] is False and out["execution_permitted"] is False
    for code in expected:
        assert code in codes(out), (code, out["blocking"])


# ======================================================== AC2: stored, retrieved, validated
@pytest.mark.parametrize("name", list(SCENARIOS))
def test_evidence_is_persisted_and_retrieved_with_its_identifiers(name, stored, envelopes) -> None:
    env = envelopes[name]
    _, decision_id, detail = stored(name)
    t6 = detail["t6_evidence"]
    t4, tc6 = t6[ae.T4_KEY], t6[ae.TC6_KEY]
    assert ae.validate_evidence(ae.T4_KEY, t4) == []
    assert ae.validate_evidence(ae.TC6_KEY, tc6) == []
    # bound to this decision row, its snapshot, its T6 evaluation and the shared context
    for item in (t4, tc6):
        b = item["binding"]
        for field in ("symbol", "timeframe", "as_of_utc", "snapshot_id", "evaluated_at_utc"):
            assert b[field] == detail[field]
        assert b["t6_rule"] == detail["t6_rule"] == env["result"]["decision"]["rule"]
        assert b["context_id"] == t6["strategies"]["context_id"]
        assert b["decision_version"] == env["result"]["decision_version"]
    # TC6 belongs to the trend-continuation evaluation journalled with it
    record = next(
        r for r in t6["strategies"]["results"] if r["strategy_id"] == ae.TREND_STRATEGY_ID
    )
    assert tc6["strategy"] == {k: record[k] for k in ae.STRATEGY_BINDING_FIELDS}
    assert tc6["strategy"]["strategy_ref"] == "trend_continuation@v2"
    # the content is what the evaluation produced (copied, never recomputed)
    projection = env["window_validation"]
    assert t4["verdict_state"] == projection["verdict"]["state"]
    assert t4["reason_codes"] == projection["reason_codes"]
    check = next(
        (c for c in (env["result"].get("opportunity") or {}).get("checklist") or []
         if c["id"] == "TC6_clearance"),
        None,
    )  # fmt: skip
    if check is None:
        assert tc6["status"] == ae.NOT_PRODUCED and "TC6 not evaluated" in tc6["reason"]
    else:
        assert tc6["status"] == ae.PRODUCED
        assert (tc6["result"], tc6["evidence_id"]) == (check["result"], check["evidence_id"])
        level = check.get("selected_level")
        assert tc6["selected_level"] == ({k: level[k] for k in ae.LEVEL_FIELDS} if level else None)
        assert tc6["opposing_level_check"] == check.get("opposing_level_check")
    assert decision_id


@pytest.mark.parametrize("name", QUALIFIED)
def test_valid_evidence_is_considered_and_makes_a_qualified_evaluation_eligible(
    name, stored, envelopes
) -> None:
    j, decision_id, _ = stored(name)
    out = act.assess_activation(j, decision_id, now=_when(envelopes[name]))
    assert out["status"] == act.ELIGIBLE and out["activation_eligible"] is True
    assert out["blocking"] == [] and out["failed"] == []
    assert out["required_evidence"] == [ae.T4_KEY, ae.TC6_KEY]
    assert out["strategy_ref"] == "trend_continuation@v2" and out["evaluation_id"]
    # eligible is still not permission: the Day 4 policy decides, and denies
    assert out["execution_permitted"] is False
    assert out["execution"]["execution_permitted"] is False
    assert "execution_policy_disabled" in out["execution"]["reasons"]
    assert "strategy_qualification_is_not_permission" in out["execution"]["ignored_inputs"]


def test_evidence_is_retrievable_through_the_api_read_path(tmp_path, envelopes) -> None:
    env = envelopes["default_bullish_R7"]
    app = _app(tmp_path)
    app.start()
    try:
        decision_id = app.decisions.record_analysis(copy.deepcopy(env), "analysis_request")
        status, body, _ = _call(BackendAPI(app), f"/api/journal/decisions/{decision_id}")
        assert status == "200 OK"
        t6 = body["decision"]["t6_evidence"]
        assert ae.validate_evidence(ae.T4_KEY, t6[ae.T4_KEY]) == []
        assert ae.validate_evidence(ae.TC6_KEY, t6[ae.TC6_KEY]) == []
        assert t6[ae.TC6_KEY]["evidence_id"] == "resistance_clearance_sufficient"
        assert body["decision"]["snapshot_id"] == t6[ae.T4_KEY]["binding"]["snapshot_id"]
        out = act.decide_activation(body["decision"], now=_when(env))
        assert out["status"] == act.ELIGIBLE and out["execution_permitted"] is False
    finally:
        app.stop()


@pytest.mark.parametrize(
    ("name", "failed"),
    [
        ("no_target_TC6", ["tc6_failed", "strategy_not_qualified"]),
        ("flat_TC1_TC2_R6", ["tc6_not_applicable", "strategy_not_qualified"]),
        ("pullback_TC4", ["strategy_not_qualified"]),
        ("veto_V1", ["strategy_not_qualified"]),
    ],
)
def test_valid_but_unsupportive_evidence_is_not_eligible_not_blocked(
    name, failed, stored, envelopes
) -> None:
    """Evaluated and failed is distinct from unavailable: valid evidence that says no."""
    j, decision_id, _ = stored(name)
    out = act.assess_activation(j, decision_id, now=_when(envelopes[name]))
    assert out["status"] == act.NOT_ELIGIBLE and out["blocking"] == []
    assert codes(out, "failed") == failed
    assert out["execution_permitted"] is False


def test_evidence_that_was_never_produced_is_unavailable_not_failed(stored, envelopes) -> None:
    # T6 R5: TC6 ran on untrusted levels (result unavailable)
    j, decision_id, _ = stored("t6_not_evaluable_R5")
    out = act.assess_activation(j, decision_id, now=_when(envelopes["t6_not_evaluable_R5"]))
    assert_blocked(out, "tc6_evidence_unavailable")
    assert "tc6_failed" not in codes(out, "failed")
    # T4 rejected the window, T6 refused (R1): no TC6 check exists at all
    env = envelopes["stale_window_refused"]
    j, decision_id, detail = stored("stale_window_refused")
    assert detail["t6_evidence"][ae.TC6_KEY]["status"] == ae.NOT_PRODUCED
    out = act.assess_activation(j, decision_id, now=_when(env))
    assert_blocked(out, "tc6_evidence_unavailable")
    assert "t4_window_not_accepted" in codes(out, "failed")  # T4 itself was produced: it failed


def test_t4_that_did_not_run_is_recorded_as_not_produced(stored, envelopes) -> None:
    env = copy.deepcopy(envelopes["default_bullish_R7"])
    env["window_validation"] = {"available": False, "reason": "T4 did not run: R1 refused"}
    _, _, detail = stored("t4_not_run", env)
    t4 = detail["t6_evidence"][ae.T4_KEY]
    assert t4["status"] == ae.NOT_PRODUCED and t4["reason"] == "T4 did not run: R1 refused"
    assert ae.validate_evidence(ae.T4_KEY, t4) == []
    assert_blocked(decide(detail, env), "t4_evidence_unavailable")


# ======================================================== AC1 / AC3: the missing-evidence path
@pytest.mark.parametrize(
    ("removed", "expected"),
    [
        ((ae.T4_KEY,), ["t4_evidence_missing"]),
        ((ae.TC6_KEY,), ["tc6_evidence_missing"]),
        ((ae.T4_KEY, ae.TC6_KEY), ["t4_evidence_missing", "tc6_evidence_missing"]),
    ],
    ids=["t4_missing", "tc6_missing", "both_missing"],
)
@pytest.mark.parametrize("name", QUALIFIED)
def test_missing_evidence_blocks_activation(name, removed, expected, stored, envelopes) -> None:
    """A fully qualified evaluation is still blocked when required evidence is missing."""
    env = envelopes[name]
    _, _, detail = stored(name)
    assert decide(detail, env)["status"] == act.ELIGIBLE  # the same decision, complete
    for key in removed:
        del detail["t6_evidence"][key]
    out = decide(detail, env)
    assert_blocked(out)
    assert sorted(c for c in codes(out) if c.endswith("_missing")) == sorted(expected)
    present = {ae.T4_KEY, ae.TC6_KEY} - set(removed)
    assert not any(c.startswith(("t4_", "tc6_")) and c not in expected for c in codes(out)), (
        f"a present, valid item ({present}) was reported as a problem"
    )


def test_an_envelope_without_t4_projection_stores_no_t4_evidence(stored, envelopes) -> None:
    """Absent evidence is never reconstructed: nothing is written, the policy reports missing."""
    env = copy.deepcopy(envelopes["default_bullish_R7"])
    del env["window_validation"]  # an envelope that does not carry T4's projection
    j, decision_id, detail = stored("no_projection", env)
    assert ae.T4_KEY not in detail["t6_evidence"]
    out = act.assess_activation(j, decision_id, now=_when(env))
    assert_blocked(out, "t4_evidence_missing")


def test_a_pre_day6_decision_without_evidence_is_blocked(stored, envelopes) -> None:
    """Legacy decision rows (recorded before the evidence existed) carry neither item."""
    env = envelopes["default_bullish_R7"]
    _, _, detail = stored("default_bullish_R7")
    legacy = {k: v for k, v in detail["t6_evidence"].items() if k not in (ae.T4_KEY, ae.TC6_KEY)}
    detail["t6_evidence"] = legacy
    assert_blocked(decide(detail, env), "t4_evidence_missing", "tc6_evidence_missing")


# ======================================================== AC1: invalid evidence blocks
def _tamper(item: dict[str, Any], change) -> dict[str, Any]:
    change(item)
    return item


# case -> (item key, in-place change, reseal afterwards?). Resealed items have a valid seal over
# wrong content (schema checks must catch them); unresealed ones are altered after sealing.
INVALID = {
    "incomplete_field_removed": (ae.TC6_KEY, lambda x: x.pop("selected_level"), True),
    "incomplete_binding": (ae.T4_KEY, lambda x: x["binding"].pop("context_id"), True),
    "incomplete_unsealed": (ae.T4_KEY, lambda x: x.pop("reason_codes"), False),
    "wrong_type": (ae.T4_KEY, lambda x: x.update(reason_codes="R"), True),
    "unknown_field": (ae.TC6_KEY, lambda x: x.update(extra=1), True),
    "wrong_version": (ae.T4_KEY, lambda x: x.update(evidence_version=9), True),
    "wrong_kind": (ae.TC6_KEY, lambda x: x.update(kind="t4"), True),
    "unknown_state": (ae.T4_KEY, lambda x: x.update(verdict_state="ok"), True),
    "unknown_result": (ae.TC6_KEY, lambda x: x.update(result="maybe"), True),
    "no_evidence_id": (ae.TC6_KEY, lambda x: x.update(evidence_id=None), True),
    "seal_removed": (ae.TC6_KEY, lambda x: x.pop("digest"), False),
    "altered_without_reseal": (ae.TC6_KEY, lambda x: x.update(evidence_id="x"), False),
    "level_altered": (ae.TC6_KEY, lambda x: x["selected_level"].update(low=1), False),
}


@pytest.mark.parametrize("case", [*INVALID, "not_an_object"])
def test_malformed_incomplete_or_altered_evidence_blocks(case, stored, envelopes) -> None:
    env = envelopes["default_bullish_R7"]
    _, _, detail = stored("default_bullish_R7")
    if case == "not_an_object":
        key = ae.TC6_KEY
        detail["t6_evidence"][key] = "resistance_clearance_sufficient"
    else:
        key, change, sealed = INVALID[case]
        change(detail["t6_evidence"][key])
        if sealed:
            reseal(detail["t6_evidence"][key])
    out = decide(detail, env)
    assert_blocked(out, f"{act._PREFIX[key]}_evidence_invalid")


def test_unbuildable_evidence_is_unverifiable_and_the_decision_is_still_recorded(
    stored, envelopes, monkeypatch
) -> None:
    def boom(*_a, **_k):
        raise RuntimeError("simulated")

    monkeypatch.setattr(ae, "tc6_evidence", boom)
    env = envelopes["default_bullish_R7"]
    j, decision_id, detail = stored("default_bullish_R7")
    assert detail["t6_evidence"][ae.TC6_KEY]["status"] == "build_failed"
    assert j.capture_failures == 0  # the decision itself was recorded
    assert_blocked(
        act.assess_activation(j, decision_id, now=_when(env)), "tc6_evidence_unverifiable"
    )


@pytest.mark.parametrize(
    "case",
    ["snapshot", "candle", "symbol", "context", "tc_evaluation", "tc_record", "transplanted"],
)
def test_evidence_of_another_evaluation_or_context_blocks(case, stored, envelopes) -> None:
    env = envelopes["default_bullish_R7"]
    _, _, detail = stored("default_bullish_R7")
    t6 = detail["t6_evidence"]
    t4, tc6 = t6[ae.T4_KEY], t6[ae.TC6_KEY]
    expected = "tc6_evidence_mismatched"
    if case == "snapshot":
        reseal(_tamper(tc6, lambda x: x["binding"].update(snapshot_id="another-snapshot")))
    elif case == "candle":
        reseal(_tamper(t4, lambda x: x["binding"].update(as_of_utc="2026-11-11T12:00:00Z")))
        expected = "t4_evidence_mismatched"
    elif case == "symbol":
        reseal(_tamper(t4, lambda x: x["binding"].update(symbol="GBPUSD")))
        expected = "t4_evidence_mismatched"
    elif case == "context":
        reseal(_tamper(tc6, lambda x: x["binding"].update(context_id="ctx-other")))
    elif case == "tc_evaluation":
        reseal(_tamper(tc6, lambda x: x["strategy"].update(evaluation_id="eval-other")))
    elif case == "tc_record":
        reseal(_tamper(tc6, lambda x: x["strategy"].update(record_id="rec-other")))
    else:  # valid, sealed evidence of a different evaluation copied into this decision
        _, _, other = stored("slow_bullish_R7")
        t6[ae.T4_KEY] = other["t6_evidence"][ae.T4_KEY]
        t6[ae.TC6_KEY] = other["t6_evidence"][ae.TC6_KEY]
        assert ae.validate_evidence(ae.TC6_KEY, t6[ae.TC6_KEY]) == []  # valid on its own
    assert_blocked(decide(detail, env), expected)


def test_a_requested_evaluation_that_is_not_the_stored_one_blocks(stored, envelopes) -> None:
    env = envelopes["default_bullish_R7"]
    _, _, detail = stored("default_bullish_R7")
    assert_blocked(
        decide(detail, env, evaluation_id="eval-of-something-else"), "evaluation_mismatch"
    )


@pytest.mark.parametrize(
    "case", ["snapshot_missing", "evaluated_at_malformed", "unbound_tc6", "version_mismatch"]
)
def test_invalid_provenance_blocks(case, stored, envelopes) -> None:
    env = envelopes["default_bullish_R7"]
    _, _, detail = stored("default_bullish_R7")
    t6 = detail["t6_evidence"]
    expected = "tc6_evidence_provenance_invalid"
    if case == "snapshot_missing":
        detail["snapshot_id"] = None
        reseal(_tamper(t6[ae.TC6_KEY], lambda x: x["binding"].update(snapshot_id=None)))
    elif case == "evaluated_at_malformed":
        detail["evaluated_at_utc"] = "yesterday"
        for key in (ae.T4_KEY, ae.TC6_KEY):
            reseal(_tamper(t6[key], lambda x: x["binding"].update(evaluated_at_utc="yesterday")))
        expected = "t4_evidence_provenance_invalid"
    elif case == "unbound_tc6":
        reseal(_tamper(t6[ae.TC6_KEY], lambda x: x.update(strategy=None)))
    else:  # the stored strategy record claims another version than the registry
        record = next(
            r for r in t6["strategies"]["results"] if r["strategy_id"] == ae.TREND_STRATEGY_ID
        )
        record["strategy_ref"] = "trend_continuation@v1"
        expected = "strategy_record_invalid"
    assert_blocked(decide(detail, env), expected)


def test_stale_superseded_or_unretrievable_evidence_blocks(tmp_path, stored, envelopes) -> None:
    env = envelopes["default_bullish_R7"]
    j, decision_id, detail = stored("default_bullish_R7")
    # stale: a newer candle has closed since the evaluated one
    assert_blocked(decide(detail, env, now=_when(env, minutes=61)), "evidence_stale")
    # a decision time before the evaluation is contradictory clock evidence
    assert_blocked(decide(detail, env, now=_when(env, minutes=-10)), "evidence_stale")
    # still current within the evaluated candle's validity
    assert decide(detail, env, now=_when(env, minutes=55))["status"] == act.ELIGIBLE
    # superseded by a changed evaluation of the same market (real journal)
    changed = copy.deepcopy(env)
    changed["result"]["decision"]["reasons"] = ["changed"]
    j.record_analysis(changed, "analysis_request")
    assert_blocked(act.assess_activation(j, decision_id, now=_when(env)), "evidence_stale")

    # cannot be retrieved
    class Broken:
        def get(self, _id):
            raise OSError("journal unreadable")

    out = act.assess_activation(Broken(), decision_id, now=_when(env))
    assert_blocked(out, "decision_unretrievable")
    assert_blocked(
        act.assess_activation(j, "01NOSUCHDECISION", now=_when(env)), "decision_not_found"
    )
    # no usable clock
    assert_blocked(act.decide_activation(detail, now=None), "activation_clock_invalid")
    assert_blocked(
        act.decide_activation(detail, now=_when(env).replace(tzinfo=None)),
        "activation_clock_invalid",
    )


@pytest.mark.parametrize(
    "case",
    ["t4_state_vs_decision", "t4_codes_vs_reasons", "t4_rejected_without_code",
     "tc6_vs_checklist", "tc6_vs_strategy_record", "pass_without_level", "fail_with_valid_level",
     "level_vs_strategy_record", "qualified_on_rejected_window"],
)  # fmt: skip
def test_contradictory_evidence_blocks(case, stored, envelopes) -> None:
    env = envelopes["default_bullish_R7"]
    _, _, detail = stored("default_bullish_R7")
    t6 = detail["t6_evidence"]
    t4, tc6 = t6[ae.T4_KEY], t6[ae.TC6_KEY]
    record = next(
        r for r in t6["strategies"]["results"] if r["strategy_id"] == ae.TREND_STRATEGY_ID
    )
    expected = "tc6_evidence_contradictory"
    if case == "t4_state_vs_decision":
        reason = {"code": "r", "severity": "provisional"}
        t4.update(verdict_state="provisional", reason_codes=["r"], reasons=[reason])
        reseal(t4)
        expected = "t4_evidence_contradictory"
    elif case == "t4_codes_vs_reasons":
        reseal(_tamper(t4, lambda x: x.update(reason_codes=["invented_code"])))
        expected = "t4_evidence_contradictory"
    elif case == "t4_rejected_without_code":
        t6["validation_verdict"] = "rejected"
        reseal(
            _tamper(t4, lambda x: x.update(verdict_state="rejected", reason_codes=[], reasons=[]))
        )
        expected = "t4_evidence_contradictory"
    elif case == "tc6_vs_checklist":
        next(c for c in t6["opportunity"]["checklist"] if c["id"] == "TC6_clearance")["result"] = (
            "fail"
        )
    elif case == "tc6_vs_strategy_record":
        next(e for e in record["evidence"] if e["id"] == "TC6_clearance")["result"] = "fail"
    elif case == "pass_without_level":
        reseal(_tamper(tc6, lambda x: x.update(selected_level=None)))
    elif case == "fail_with_valid_level":
        reseal(_tamper(tc6, lambda x: x.update(result="fail")))
    elif case == "level_vs_strategy_record":
        reseal(
            _tamper(
                tc6, lambda x: x["selected_level"].update(low=x["selected_level"]["low"] - 0.001)
            )
        )
    else:
        t6["validation_verdict"] = "rejected"
        reason = {"code": "r", "severity": "fail"}
        t4.update(verdict_state="rejected", reason_codes=["r"], reasons=[reason])
        reseal(t4)
        expected = "t4_evidence_contradictory"
    assert_blocked(decide(detail, env), expected)


# ======================================================== missing evidence never approves
@pytest.mark.parametrize("name", list(SCENARIOS))
def test_no_blocking_finding_ever_yields_eligibility(name, stored, envelopes) -> None:
    env = envelopes[name]
    _, _, detail = stored(name)
    for removed in ((ae.T4_KEY,), (ae.TC6_KEY,), (ae.T4_KEY, ae.TC6_KEY)):
        broken = copy.deepcopy(detail)
        for key in removed:
            broken["t6_evidence"].pop(key, None)
        out = decide(broken, env)
        assert out["status"] == act.BLOCKED and out["activation_eligible"] is False
    for bad in (None, {}, {"t6_evidence": None}, "decision", []):
        out = act.decide_activation(bad, now=_when(env))
        assert_blocked(out, "decision_record_invalid")


def test_strategies_without_defined_requirements_are_blocked(stored, envelopes) -> None:
    env = envelopes["default_bullish_R7"]
    _, _, detail = stored("default_bullish_R7")
    for sid in [*STRATEGY_IDS[1:], "unknown_strategy"]:
        assert_blocked(decide(detail, env, strategy_id=sid), "activation_requirements_undefined")
    assert set(act.REQUIRED_EVIDENCE) == {"trend_continuation"}


# ======================================================== §7 regression and boundaries
def test_activation_never_grants_execution(stored, envelopes) -> None:
    env = envelopes["default_bullish_R7"]
    _, _, detail = stored("default_bullish_R7")
    out = decide(detail, env)
    assert out["status"] == act.ELIGIBLE
    with pytest.raises(ExecutionPermissionDenied):
        require_execution_permission(strategy_qualified=True, coordinator_state="SINGLE_CANDIDATE")
    with pytest.raises(ExecutionPermissionRefused):  # the boundary refuses, whatever is passed
        DisabledExecutionService().submit({"activation": out}, authorisation=out)

    def permissions(value):  # every *permitted* flag anywhere in the decision
        if isinstance(value, dict):
            for k, v in value.items():
                if "permit" in k:
                    yield v
                yield from permissions(v)
        elif isinstance(value, list):
            for v in value:
                yield from permissions(v)

    found = list(permissions(out))
    assert found and all(v is False for v in found)


def test_activation_reads_only(stored, envelopes) -> None:
    env = envelopes["default_bullish_R7"]
    j, decision_id, _ = stored("default_bullish_R7")

    def counts():
        with j.store.read() as conn:
            return [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                    for t in ("decision", "decision_observation", "audit_log")]  # fmt: skip

    before = counts()
    for _ in range(3):
        act.assess_activation(j, decision_id, now=_when(env))
    assert counts() == before


def test_decision_identity_and_deduplication_are_unchanged(stored, envelopes) -> None:
    env = envelopes["default_bullish_R7"]
    record = analysis_record(env)
    identity_view = copy.deepcopy(env)
    identity_view.pop("window_validation")  # no T4 projection: no T4 evidence item
    assert analysis_record(identity_view)["analysis_fingerprint"] == record["analysis_fingerprint"]
    j, decision_id, first = stored("default_bullish_R7")
    for _ in range(3):
        assert j.record_analysis(repolled(env), "analysis_request") == decision_id
    again = j.get(decision_id)["decision"]
    assert again["observations"] == 4
    assert again["t6_evidence"] == first["t6_evidence"]  # first occurrence's evidence kept


def test_evidence_keys_are_additive_to_the_previous_t6_evidence(envelopes) -> None:
    for env in envelopes.values():
        evidence = analysis_record(env)["t6_evidence"]
        assert set(evidence) == {
            "decision", "gate", "validation_verdict", "analysis_status", "window",
            "market_condition", "opportunity", "strategies", ae.T4_KEY, ae.TC6_KEY,
        }  # fmt: skip
        json.dumps(evidence, allow_nan=False)


def test_coordinator_phase4_and_strategies_do_not_consult_activation() -> None:
    """Activation gates nothing existing: no coordinator, risk, strategy or scheduler code
    imports it (their behaviour is pinned by the Day 5 baseline and their own suites)."""
    names = (
        "strategy_coordination",
        "risk_engine",
        "risk_service",
        "shadow_evaluation",
        "autonomy",
    )
    modules = [path for n in names for path in SRC.rglob(f"{n}.py")]
    assert len(modules) == len(names)  # every named module was found after the restructure
    for path in [*modules, *(SRC / "intelligence" / "analysis").glob("*.py")]:
        text = path.read_text(encoding="utf-8")
        assert "johanna.risk.activation" not in text and "import activation" not in text, path.name
