"""DD-06 timeframe eligibility: backend enforcement evidence for the timeframe-eligibility
visibility enhancement (2026-12-04).

Only M15 is decision-eligible; H1, H4 and D1 are research-only. These tests exercise the backend's
own R-Phase 4/5 functions -- ``classify_opportunity``, ``rank``, ``link_opportunities`` and the
final-decision ``resolve`` -- directly, with hand-built inputs (test data only). They verify that a
research-only record cannot become actionable, cannot enter the actionable ranking and cannot
veto an actionable M15 opportunity, and that the read-only cycle status exposes the policy the
frontend displays. Nothing here changes the policy or the functions under test.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from johanna.intelligence.decision_cycle import DecisionCycleService
from johanna.intelligence.final_decision import NO_TRADE, REVIEW_MANUAL, resolve
from johanna.intelligence.opportunities import (
    ACTIONABLE,
    APPROVED_RESEARCH_ONLY,
    DECISION_TIMEFRAME,
    classify_opportunity,
    link_opportunities,
    rank,
)
from johanna.risk.risk_engine import APPROVED, MANDATORY_AREAS

NOW = datetime(2026, 11, 18, 12, 0, 30, tzinfo=UTC)
VALID_UNTIL = (NOW + timedelta(minutes=10)).isoformat().replace("+00:00", "Z")
AS_OF = "2026-11-18T12:00:00Z"
RESEARCH = ("H1", "H4", "D1")


def _member(timeframe: str) -> dict:
    return {"symbol": "EURUSDc", "timeframe": timeframe, "snapshot_id": "snap", "as_of_utc": AS_OF}


def _approved_re(timeframe: str, strategy_id: str = "trend_continuation") -> dict:
    """An RE result that is APPROVED, internally consistent and bound to its member."""
    return {
        "status": APPROVED,
        "symbol": "EURUSDc",
        "timeframe": timeframe,
        "setup": {"snapshot_id": "snap", "as_of_utc": AS_OF, "setup_id": f"s-{timeframe}"},
        "strategy_authorisation": {"strategy_id": strategy_id, "authorised": True},
        "validations": {area: {"status": "passed", "checks": []} for area in MANDATORY_AREAS},
        "proposal": {"valid_until_utc": VALID_UNTIL},
        "gross_reward_risk": 2.6,
        "net_reward_risk": {"status": "estimated", "value": 2.4},
        "rejection_reasons": [],
        "unverified": [],
    }


def _opportunity(oid: str, timeframe: str, direction: str, *, net: float = 2.4) -> dict:
    """An opportunity record classified by the backend's own ``classify_opportunity``."""
    classification, reasons = classify_opportunity(
        _approved_re(timeframe), _member(timeframe), "trend_continuation"
    )
    return {
        "opportunity_id": oid,
        "strategy_id": "trend_continuation",
        "symbol": "EURUSDc",
        "timeframe": timeframe,
        "direction": direction,
        "duplicate_key": f"{oid}-key",
        "decision_eligible_timeframe": timeframe == DECISION_TIMEFRAME,
        "classification": classification,
        "classification_reasons": reasons,
        "actionable": classification == ACTIONABLE,
        "cautions": [],
        "exposure": {"tier": 0, "unclassified": []},
        "re": {
            "status": APPROVED,
            "valid_until_utc": VALID_UNTIL,
            "gross_reward_risk": net + 0.2,
            "net_reward_risk": net,
            "net_reward_risk_status": "estimated",
            "rejection_reasons": [],
            "unverified_reasons": [],
        },
    }


def _set(opps: list[dict]) -> dict:
    timeframes = sorted({o["timeframe"] for o in opps})
    return {
        "complete": True,
        "members": [
            {"symbol": "EURUSDc", "timeframe": tf, "status": "complete", "strategies": []}
            for tf in timeframes
        ],
        "opportunities": opps,
        "links": link_opportunities(opps),
        "exposure": {"status": "trusted", "reason": "test"},
        "ranking": rank(opps),
    }


def _calendar(opps: list[dict]) -> dict:
    return {"opportunities": {o["opportunity_id"]: {"restrictions": []} for o in opps}}


def test_the_policy_constant_is_m15() -> None:
    assert DECISION_TIMEFRAME == "M15"


def test_the_read_only_cycle_status_exposes_the_policy_the_frontend_shows() -> None:
    service = DecisionCycleService(None, None, None, None, None, None)
    status = service.status()
    assert status["decision_timeframe"] == DECISION_TIMEFRAME
    assert status["research_timeframes"] == list(RESEARCH)
    assert status["execution"] == "DISABLED"
    assert service.runs == 0  # reading the status evaluates nothing


def test_m15_approval_is_actionable() -> None:
    classification, _ = classify_opportunity(
        _approved_re("M15"), _member("M15"), "trend_continuation"
    )
    assert classification == ACTIONABLE


@pytest.mark.parametrize("timeframe", RESEARCH)
def test_a_research_approval_is_never_actionable(timeframe) -> None:
    classification, reasons = classify_opportunity(
        _approved_re(timeframe), _member(timeframe), "trend_continuation"
    )
    assert classification == APPROVED_RESEARCH_ONLY
    assert "research-only" in reasons[0] and "M15 is decision-eligible" in reasons[0]


@pytest.mark.parametrize("timeframe", RESEARCH)
def test_research_records_never_enter_the_actionable_ranking(timeframe) -> None:
    # the research record has a far better ratio; it still cannot be ranked
    opps = [
        _opportunity("m15", "M15", "bullish", net=2.1),
        _opportunity("research", timeframe, "bullish", net=9.0),
    ]
    ranking = rank(opps)
    assert [g["opportunity_ids"] for g in ranking] == [["m15"]]
    assert rank([_opportunity("research", timeframe, "bullish", net=9.0)]) == []


@pytest.mark.parametrize("timeframe", RESEARCH)
def test_an_opposing_research_record_does_not_veto_m15(timeframe) -> None:
    m15 = _opportunity("m15", "M15", "bullish")
    alone = resolve(_set([m15]), _calendar([m15]), instant=NOW)
    assert alone["state"] == REVIEW_MANUAL and alone["presented"] == ["m15"]

    opposing = _opportunity("research", timeframe, "bearish", net=9.0)
    combined_set = _set([_opportunity("m15", "M15", "bullish"), opposing])
    conflict = combined_set["links"]["conflicts"]
    assert len(conflict) == 1 and conflict[0]["actionable_conflict"] is False
    combined = resolve(combined_set, _calendar(combined_set["opportunities"]), instant=NOW)
    # the M15 decision is unchanged: same state, same presented opportunity, no conflict code
    assert combined["state"] == alone["state"] == REVIEW_MANUAL
    assert combined["presented"] == ["m15"]
    outcomes = {o["opportunity_id"]: o for o in combined["opportunities"]}
    assert outcomes["m15"]["state"] == REVIEW_MANUAL
    assert not [r for r in outcomes["m15"]["restrictions"] if r["code"] == "UNRESOLVED_CONFLICT"]
    assert outcomes["research"]["state"] == NO_TRADE  # recorded, never actionable


@pytest.mark.parametrize("timeframe", RESEARCH)
def test_a_research_only_cycle_cannot_produce_an_actionable_decision(timeframe) -> None:
    research = _opportunity("research", timeframe, "bullish", net=9.0)
    decision = resolve(_set([research]), _calendar([research]), instant=NOW)
    assert decision["state"] == NO_TRADE and decision["presented"] == []
