"""Four-strategy integration: the analysis envelope, the decision journal and Phase 4.

Real pipeline envelopes (synthetic market) and the fake broker only; no MT5, no production data.
"""

from __future__ import annotations

import copy
import math
from dataclasses import replace

import pytest
from risk_fixtures import (
    BUY_LEVEL,
    PRODUCTION_COSTS,
    VERIFIED_COSTS,
    StubAnalysis,
    check_ids,
    envelope,
    make_fake,
    stack,
)
from test_market_analysis import FakeLive, service
from test_strategies import FILLER_REASON

from johanna.intelligence.analysis.strategy_interface import _candidate as build_candidate
from johanna.intelligence.strategy_coordination import RANKING_CRITERIA, coordinate
from johanna.persistence.decision_journal import _sha256, analysis_record, risk_record
from johanna.risk import risk_engine
from johanna.risk.risk_engine import AUTHORISING_STATE, RISK_POLICY, STRATEGY_IDS


def test_analysis_envelope_carries_the_suite_and_coordination() -> None:
    env = service(FakeLive()).analyse("EURUSD", "H1")
    block = env["strategies"]
    assert block["status"] == "available"
    assert list(block["suite"]["results"]) == list(STRATEGY_IDS)
    assert block["suite"]["snapshot_id"] == env["result"]["inputs"]["snapshot_id"]
    assert block["coordination"]["individual_results_preserved"] is True


# ================================================================ journal
def test_journal_records_all_four_strategy_decisions_with_evidence() -> None:
    env = envelope()
    record = analysis_record(env)
    strategies = record["t6_evidence"]["strategies"]
    assert [r["strategy_id"] for r in strategies["results"]] == list(STRATEGY_IDS)
    tc = strategies["results"][0]
    assert tc["setup_status"] == "qualified" and tc["structure_reference"]["kind"]
    check = tc["evidence"][0]
    assert {"id", "result", "observed", "threshold"} <= set(check)  # not a bare pass/fail
    assert strategies["coordination"]["final_state"]
    assert all(r["parameter_status"] for r in strategies["results"])


def test_a_changed_strategy_conclusion_is_a_new_decision() -> None:
    env = envelope()
    other = copy.deepcopy(env)
    other["strategies"]["suite"]["results"]["range_reversal"]["setup_status"] = "not_evaluable"
    assert (
        analysis_record(env)["analysis_fingerprint"]
        != analysis_record(other)["analysis_fingerprint"]
    )


def test_envelopes_without_the_suite_keep_their_previous_identity() -> None:
    env = envelope()
    del env["strategies"]
    record = analysis_record(env)
    assert "strategies" not in record["t6_evidence"]
    result, decision = env["result"], env["result"]["decision"]
    legacy = _sha256(
        {
            "symbol": env["symbol"],
            "timeframe": env["timeframe"],
            "as_of_utc": result["as_of_utc"],
            "outcome": decision["outcome"],
            "rule": decision["rule"],
            "direction": "BUY",
            "reasons": sorted(decision["reasons"]),
            "verdict": result["inputs"]["validation_verdict"],
            "states": {
                k: v["state"] for k, v in sorted(result["market_condition"]["dimensions"].items())
            },
        }
    )
    assert record["analysis_fingerprint"] == legacy


# ================================================================ Phase 4 for every strategy
# Envelopes are kept consistent: after a record is edited, the coordination is regenerated with
# the real coordinator, exactly as the analysis service attaches it. ``RiskService`` recomputes
# it again from the suite (D-1), so no test relies on a hand-written coordination object.
# breakout reference giving an estimate just above 2.0 (Phase 4 exact ratio, with spread, below)
REFERENCE_NEAR_MINIMUM = 1.23417
TC_LEVEL = {"low": 1.2622, "high": 1.2622, "level": 1.2622, "strength": 6}  # genuine T6 level


def coordinated(env: dict) -> dict:
    env["strategies"]["coordination"] = coordinate(env["strategies"]["suite"])
    return env


FIXTURE_EVIDENCE = {
    "id": "fixture_qualified",
    "result": "pass",
    "observed": None,
    "threshold": None,
    "detail": "hand-built qualified record (test fixture; not a strategy evaluation)",
}


def record(env: dict, sid: str, status: str = "qualified", **fields) -> dict:
    """Set one strategy record (same analysis) and regenerate the coordination.

    Gate8 (K1 as clarified): Phase 4 checks every record against the strategy-result contract,
    so the edited record stays contract-consistent. A hand-built ``qualified`` record carries
    the ``not_invalidated`` state, applicability ``True``, one passing evidence item labelled as
    a fixture (it is not a strategy evaluation; the genuine strategy-to-Phase-4 paths are in
    ``test_phase3_result_integrity.py``) and a candidate built from it by the interface's own
    builder. A ``not_qualified`` record carries no candidate and the ``not_formed`` state."""
    env = copy.deepcopy(env)
    result = env["result"]
    rec = env["strategies"]["suite"]["results"][sid]
    invalidation = dict(rec.get("invalidation") or {})
    if status == "qualified":
        rec.update(
            setup_status="qualified",
            direction=fields.pop("direction", "bullish"),
            structure_reference={
                "kind": fields.pop("kind", "retest_extreme"),
                "price": fields.pop("reference", 1.23455),
                "t": result["as_of_utc"],
            },
            selected_level=dict(fields.pop("level")),
            reason_codes=[],
            cautions=list(fields.pop("cautions", [])),
            applicability={"applicable": True, "reason": "hand-built qualified record (fixture)"},
            evidence=[dict(FIXTURE_EVIDENCE)],
            invalidation={**invalidation, "state": "not_invalidated", "reasons": []},
        )
    else:
        # a real code the strategy emits on a non-qualified result (exact-vocabulary
        # correction, 2026-12-04; see test_strategies.FILLER_REASON for each code's source)
        rec.update(
            setup_status=status,
            direction=None,
            reason_codes=[FILLER_REASON[sid]],
            invalidation={**invalidation, "state": "not_formed", "reasons": []},
        )
    rec.update(as_of_utc=result["as_of_utc"], **fields)
    rec["timestamps"] = {**(rec.get("timestamps") or {}), "as_of_utc": rec["as_of_utc"]}
    rec["candidate"] = build_candidate(rec) if rec["setup_status"] == "qualified" else None
    return coordinated(env)


def br_level() -> dict:
    return {"low": BUY_LEVEL[0], "high": BUY_LEVEL[1], "level": sum(BUY_LEVEL) / 2, "strength": 3}


def with_breakout(env: dict, *, status="qualified", reference=1.23455) -> dict:
    """Breakout is the only qualified strategy (trend continuation's record not qualified), so
    the coordinator authorises it when its estimate meets the minimum."""
    env = record(env, "trend_continuation", "not_qualified")
    if status == "qualified":
        return record(env, "breakout_retest", reference=reference, level=br_level())
    return record(env, "breakout_retest", status)


def proposal(env, strategy, costs=VERIFIED_COSTS):
    _, _, risk = stack(make_fake(), StubAnalysis(env), costs=costs)
    return risk.proposal("EURUSD", "H1", strategy)


def authorisation(result: dict) -> dict:
    return result.get("strategy_authorisation") or {}


def refused(result: dict, check: str = "strategy_authorisation") -> dict:
    assert result["status"] == "REJECTED", check_ids(result)
    assert check in check_ids(result) and result["proposal"] is None
    assert result["sizing"] is None and result["costs"] is None  # nothing constructed
    auth = authorisation(result)
    assert auth["authorised"] is False and auth["check"] == check and auth["reason"]
    return auth


def test_a_breakout_candidate_is_constructed_by_the_same_phase4() -> None:
    env = with_breakout(envelope(level=BUY_LEVEL))
    assert env["strategies"]["coordination"]["preferred"] == "breakout_retest"
    result = proposal(env, "breakout_retest")
    assert result["status"] == "APPROVED_FOR_MANUAL_REVIEW", check_ids(result)
    assert result["setup"]["setup"] == "breakout_retest"
    auth = authorisation(result)
    assert auth["authorised"] is True and auth["coordinator_state"] == AUTHORISING_STATE
    atr = env["result"]["features"]["latest"]["ATR14"]["value"]
    expected_stop = math.floor((1.23455 - RISK_POLICY.stop_buffer_atr * atr) / 0.00001) * 0.00001
    assert result["proposal"]["stop_loss"] == pytest.approx(expected_stop, abs=1e-9)
    assert result["proposal"]["take_profit"] == pytest.approx(BUY_LEVEL[0], abs=1e-9)


def test_production_costs_keep_every_strategy_unverified() -> None:
    env = with_breakout(envelope(level=BUY_LEVEL))
    result = proposal(env, "breakout_retest", costs=PRODUCTION_COSTS)
    assert result["status"] == "UNVERIFIED"


def test_a_not_qualified_strategy_gets_no_construction() -> None:
    env = with_breakout(envelope(level=BUY_LEVEL), status="not_qualified")
    result = proposal(env, "breakout_retest")
    assert result["status"] == "REJECTED" and "strategy_candidate" in check_ids(result)
    assert result["proposal"] is None


def test_a_wide_strategy_reference_fails_the_unchanged_ratio_check() -> None:
    # authorised by the coordinator's estimate (before spread), refused by Phase 4's exact
    # ratio: the coordinator never replaces Phase 4's own checks
    env = with_breakout(envelope(level=BUY_LEVEL), reference=REFERENCE_NEAR_MINIMUM)
    coordination = env["strategies"]["coordination"]
    assert coordination["preferred"] == "breakout_retest"
    assert coordination["estimates"]["breakout_retest"]["meets_minimum"] is True
    result = proposal(env, "breakout_retest")
    assert result["status"] == "REJECTED" and "reward_risk" in check_ids(result)
    assert authorisation(result)["authorised"] is True


# ---------------------------------------------------------------- D-1: coordinator enforcement
def both_bullish(reference=1.23455) -> dict:
    """Trend continuation (genuine, ratio ~6.7) and a breakout (ratio ~2.2) both qualified:
    trend continuation is preferred, breakout deferred (same risk budget)."""
    return record(
        envelope(level=BUY_LEVEL), "breakout_retest", reference=reference, level=br_level()
    )


def test_d1_the_preferred_candidate_proceeds() -> None:
    env = both_bullish()
    coordination = env["strategies"]["coordination"]
    assert coordination["final"]["state"] == AUTHORISING_STATE
    assert coordination["preferred"] == "trend_continuation"
    result = proposal(env, "trend_continuation")
    assert result["status"] == "APPROVED_FOR_MANUAL_REVIEW", check_ids(result)
    assert authorisation(result) == {
        "strategy_id": "trend_continuation",
        "authorised": True,
        "coordinator_state": AUTHORISING_STATE,
        "preferred": "trend_continuation",
        "check": "strategy_authorisation",
        "reason": "trend_continuation is the coordinator-authorised candidate for this candle",
    }


def test_d1_a_deferred_candidate_is_refused_with_the_coordinator_reason() -> None:
    env = both_bullish()
    assert {
        "strategy_id": "breakout_retest",
        "reason": "competing for the same risk budget on this candle",
    } in env["strategies"]["coordination"]["deferred"]
    auth = refused(proposal(env, "breakout_retest"))
    assert auth["preferred"] == "trend_continuation"
    assert auth["reason"] == (
        "breakout_retest is not authorised by the coordinator: deferred: competing for the "
        "same risk budget on this candle"
    )


def test_d1_tied_candidates_are_all_refused_no_identity_tie_break() -> None:
    # identical estimate inputs and cautions: equal on every ranking criterion
    env = record(
        envelope(level=BUY_LEVEL), "breakout_retest", kind="last_confirmed_swing", level=TC_LEVEL
    )
    coordination = env["strategies"]["coordination"]
    assert coordination["final"]["state"] == "CANDIDATES_TIED"
    assert coordination["preferred"] is None
    for sid in ("trend_continuation", "breakout_retest"):
        auth = refused(proposal(env, sid))
        assert auth["coordinator_state"] == "CANDIDATES_TIED"
        assert "no tie-breaking by strategy identity" in auth["reason"]
        assert "tied on every ranking criterion" in auth["reason"]


def test_d1_a_below_minimum_candidate_is_refused() -> None:
    near = {"low": 1.2390, "high": 1.2392, "level": 1.2391, "strength": 3}
    env = record(
        record(envelope(level=BUY_LEVEL), "trend_continuation", "not_qualified"),
        "breakout_retest",
        level=near,
    )
    assert env["strategies"]["coordination"]["final"]["state"] == "BELOW_ESTIMATED_MINIMUM"
    auth = refused(proposal(env, "breakout_retest"))
    assert auth["coordinator_state"] == "BELOW_ESTIMATED_MINIMUM"
    assert "below the Phase 4 minimum" in auth["reason"]


def test_d1_opposing_candidates_block_every_proposal() -> None:
    bearish = {"low": 1.2300, "high": 1.2302, "level": 1.2301, "strength": 3}
    env = record(
        envelope(level=BUY_LEVEL),
        "liquidity_sweep_reversal",
        direction="bearish",
        kind="sweep_extreme",
        reference=1.2400,
        level=bearish,
    )
    assert env["strategies"]["coordination"]["final"]["state"] == "CONFLICT_NO_PREFERENCE"
    for sid in ("trend_continuation", "liquidity_sweep_reversal"):
        auth = refused(proposal(env, sid), "strategy_conflict")
        assert auth["coordinator_state"] == "CONFLICT_NO_PREFERENCE"


@pytest.mark.parametrize(
    "state, expected",
    [("NO_CANDIDATE", "no qualified candidate"), ("NOT_EVALUABLE", "could not evaluate")],
)
def test_d1_non_authorising_states_never_permit_construction(state, expected) -> None:
    env = envelope(level=BUY_LEVEL)  # T6 still says R7 trade candidate
    if state == "NO_CANDIDATE":
        env = record(env, "trend_continuation", "not_qualified")
    else:
        env["strategies"]["suite"]["context_available"] = False
        env["strategies"]["suite"]["context_reason"] = "test: context refused"
        env = coordinated(env)
    assert env["strategies"]["coordination"]["final"]["state"] == state
    auth = refused(proposal(env, "trend_continuation"))
    assert auth["coordinator_state"] == state and expected in auth["reason"]


@pytest.mark.parametrize("status", ["unavailable", "error", None])
def test_d1_an_unavailable_suite_fails_closed_even_for_trend_continuation(status) -> None:
    env = envelope(level=BUY_LEVEL)
    env["strategies"] = {"status": status, "reason": "test"} if status else None
    auth = refused(proposal(env, "trend_continuation"))
    assert "coordination unavailable" in auth["reason"]


def test_d1_a_suite_from_another_analysis_fails_closed() -> None:
    env = both_bullish()
    env["strategies"]["suite"]["snapshot_id"] = "another-snapshot"
    auth = refused(proposal(env, "trend_continuation"))
    assert "not from this analysis" in auth["reason"]
    env = both_bullish()
    env["strategies"]["suite"]["as_of_utc"] = "2001-01-01T00:00:00Z"
    refused(proposal(env, "trend_continuation"))


def test_d1_an_edited_coordination_cannot_authorise_a_deferred_strategy() -> None:
    env = both_bullish()
    env["strategies"]["coordination"]["preferred"] = "breakout_retest"  # forged / stale
    env["strategies"]["coordination"]["deferred"] = []
    for sid in ("breakout_retest", "trend_continuation"):
        auth = refused(proposal(env, sid))
        assert "does not match its recomputation" in auth["reason"]


def test_d1_a_stale_conflict_claim_is_not_silently_ignored() -> None:
    env = envelope(level=BUY_LEVEL)
    env["strategies"]["coordination"]["final"]["state"] = "CONFLICT_NO_PREFERENCE"
    auth = refused(proposal(env, "trend_continuation"))
    assert "does not match its recomputation" in auth["reason"]


def test_d1_supplying_a_strategy_id_cannot_bypass_the_coordinator() -> None:
    env = both_bullish()
    for sid in ("range_reversal", "liquidity_sweep_reversal"):  # not qualified at all
        result = proposal(env, sid)
        assert result["status"] == "REJECTED" and "strategy_candidate" in check_ids(result)
        assert result["proposal"] is None
    refused(proposal(env, "breakout_retest"))  # qualified but deferred


def test_d1_the_refusal_reason_is_journalled() -> None:
    result = proposal(both_bullish(), "breakout_retest")
    evidence = risk_record(result)["risk_evidence"]
    assert evidence["strategy_authorisation"]["authorised"] is False
    assert evidence["strategy_authorisation"]["check"] == "strategy_authorisation"
    assert "deferred" in evidence["strategy_authorisation"]["reason"]
    assert {"area": "data", "id": "strategy_authorisation"} in evidence["rejections"]


def test_d1_the_coordinator_ranking_is_unchanged() -> None:
    assert RANKING_CRITERIA == [
        "estimated structural ratio meets the Phase 4 minimum (estimate, before spread/costs)",
        "higher estimated structural ratio",
        "fewer strategy cautions",
        "a remaining tie gives no preference (strategy identity is never a tie-breaker)",
    ]


# ---------------------------------------------------------------- H-1: no uncoordinated path
def direct_plan(env: dict, strategy: str = "trend_continuation"):
    """The exact ``RiskInputs`` the service would build (real fake-broker account and
    instrument data), for calling ``plan_trade`` directly as a Python caller would."""
    import johanna.backend.risk_service as service_module  # noqa: PLC0415

    _, _, risk = stack(make_fake(), StubAnalysis(env), costs=VERIFIED_COSTS)
    captured = []
    saved = service_module.plan_trade

    def capture(inputs):
        captured.append(inputs)
        return saved(inputs)

    service_module.plan_trade = capture
    try:
        risk.proposal("EURUSD", "H1", strategy)
    finally:
        service_module.plan_trade = saved
    return captured[0]


def direct(inputs) -> dict:
    """``plan_trade`` + ``finalise`` called directly (no MT5 calculator results)."""
    return risk_engine.finalise(risk_engine.plan_trade(inputs), None, "direct_test")


def test_h1_a_suite_less_trend_continuation_proposal_is_refused() -> None:
    env = envelope(level=BUY_LEVEL)
    del env["strategies"]
    auth = refused(proposal(env, "trend_continuation"))
    assert "carries no strategy suite" in auth["reason"]


def test_h1_a_valid_coordinated_trend_continuation_proposal_is_approved() -> None:
    result = proposal(envelope(level=BUY_LEVEL), "trend_continuation")
    assert result["status"] == "APPROVED_FOR_MANUAL_REVIEW", check_ids(result)
    assert authorisation(result)["authorised"] is True


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (lambda e: e.pop("strategies"), "carries no strategy suite"),
        (lambda e: e.update(strategies="corrupt"), "coordination unavailable"),
        (lambda e: e["strategies"].update(status="unavailable"), "coordination unavailable"),
        (lambda e: e["strategies"].update(suite=None), "suite is malformed"),
        (lambda e: e["strategies"]["suite"].update(results=None), "suite is malformed"),
        (lambda e: e["strategies"]["suite"].update(results={"x": 1}), "suite is malformed"),
        (
            lambda e: e["strategies"]["suite"]["results"]["trend_continuation"].update(
                setup_status="qualified", direction="sideways"
            ),
            # coordinator v2 (K1): classified as an evaluation defect (v1 crashed -> malformed)
            "evaluation incomplete",
        ),
        (lambda e: e["strategies"].pop("coordination"), "no coordination to confirm"),
        (lambda e: e["strategies"].update(coordination="x"), "no coordination to confirm"),
        (
            lambda e: e["strategies"]["coordination"].update(preferred="breakout_retest"),
            "does not match its recomputation",
        ),
        (lambda e: e["strategies"]["suite"].pop("snapshot_id"), "not from this analysis"),
        (
            lambda e: (
                e["strategies"]["suite"].pop("as_of_utc"),
                e["result"].pop("as_of_utc"),
            ),
            "not from this analysis",
        ),
    ],
)
def test_h1_direct_python_callers_cannot_bypass_coordination(mutate, expected) -> None:
    """``plan_trade`` called directly (no RiskService) with missing, malformed, stale or
    inconsistent coordination always fails closed: the engine itself recomputes."""
    inputs = direct_plan(envelope(level=BUY_LEVEL))
    control = direct(inputs)  # unchanged inputs: authorised and constructed
    assert authorisation(control)["authorised"] is True and control["proposal"] is not None
    env = copy.deepcopy(inputs.analysis)
    mutate(env)
    result = direct(replace(inputs, analysis=env))
    check = "evaluation_integrity" if expected == "evaluation incomplete" else None
    auth = refused(result, check) if check else refused(result)
    assert expected in auth["reason"], auth["reason"]


def test_h1_a_direct_caller_cannot_authorise_a_deferred_strategy() -> None:
    inputs = direct_plan(both_bullish(), "breakout_retest")
    env = copy.deepcopy(inputs.analysis)
    # forge a coordination that prefers the breakout -- and make it look consistent
    env["strategies"]["coordination"]["preferred"] = "breakout_retest"
    auth = refused(direct(replace(inputs, analysis=env)))
    assert "does not match its recomputation" in auth["reason"]
    # and with the genuine coordination the breakout is still deferred
    auth = refused(direct(inputs))
    assert "deferred" in auth["reason"]


def test_h1_the_refusal_is_journalled_for_a_suite_less_analysis() -> None:
    env = envelope(level=BUY_LEVEL)
    del env["strategies"]
    evidence = risk_record(proposal(env, "trend_continuation"))["risk_evidence"]
    assert evidence["strategy_authorisation"]["authorised"] is False
    assert "carries no strategy suite" in evidence["strategy_authorisation"]["reason"]
    assert {"area": "data", "id": "strategy_authorisation"} in evidence["rejections"]


def test_unknown_strategy_is_refused() -> None:
    _, _, risk = stack(make_fake(), StubAnalysis(envelope()), costs=VERIFIED_COSTS)
    with pytest.raises(ValueError, match="unknown strategy"):
        risk.proposal("EURUSD", "H1", "momentum_scalp")
