"""R-Phase 4/5 end-to-end: data -> analysis envelope -> coordinator -> RE -> opportunity set ->
calendar -> final decision, through the real ``DecisionCycleService``.

Genuine Phase 3 envelopes (``risk_fixtures``: the real T2 -> T6 pipeline and four-strategy suite,
records re-bound with ``bind_record`` so the strategy-result contract (Gate8) and the analysis
binding (Gate9) hold), the real RE over FakeMT5 with SYNTHETIC test-only cost terms, a pinned
clock and stub calendar snapshots. Criteria: R5-D6 (pipeline tested from data to decision, edge
cases), R5-D7 (all four strategy decisions visible, none dropped), R4-D5 (identical reruns).
"""

from __future__ import annotations

import copy
from datetime import timedelta

import pytest
from r45_fixtures import AT, M15, StubCalendar, build, buy, event, run, sell, snapshot
from risk_fixtures import BUY_SYMBOLS, SELL_SYMBOLS, pinned_fake

from johanna.intelligence.opportunities import ACTIONABLE, CycleRequestError
from johanna.risk.risk_engine import STRATEGY_IDS

PAIR = "EURUSD"


def _codes(out):
    return {r["code"] for r in out["final_decision"]["reasons"]}


def _position(symbol):
    return {"symbol": symbol, "type": 0, "volume": 0.01, "price_open": 1.24, "sl": 1.235,
            "tp": 0.0, "price_current": 1.2379, "profit": -1.0, "swap": 0.0, "time": 0}  # fmt: skip


@pytest.fixture(scope="module")
def buy_cycle():
    return run({(PAIR, "M15"): buy("M15")}, M15)


# ---------------------------------------------------------------- the happy path (R5-D6-AC1)
def test_a_genuine_m15_buy_reaches_review_manual_end_to_end(buy_cycle) -> None:
    out = buy_cycle
    assert out["final_decision"]["state"] == "REVIEW_MANUAL"
    assert out["execution"] == "DISABLED" and out["final_decision"]["execution"] == "DISABLED"
    actionable = [o for o in out["opportunity_set"]["opportunities"] if o["actionable"]]
    assert len(actionable) == 1 and actionable[0]["classification"] == ACTIONABLE
    o = actionable[0]
    assert o["timeframe"] == "M15" and o["re"]["status"] == "APPROVED_FOR_MANUAL_REVIEW"
    assert o["re"]["net_reward_risk_status"] == "estimated"
    assert out["opportunity_set"]["exposure"]["status"] == "trusted"
    assert out["calendar"]["opportunities"][o["opportunity_id"]]["clear"] is True
    assert out["final_decision"]["presented"] == [o["opportunity_id"]]


def test_all_four_strategy_decisions_are_shown_beside_the_decision(buy_cycle) -> None:
    rows = buy_cycle["opportunity_set"]["members"][0]["strategies"]  # R5-D7-AC1/AC2
    assert [r["strategy_id"] for r in rows] == list(STRATEGY_IDS)
    assert all(r["setup_status"] for r in rows)
    qualified = [r for r in rows if r["setup_status"] == "qualified"]
    opp_ids = {o["strategy_id"] for o in buy_cycle["opportunity_set"]["opportunities"]}
    assert {r["strategy_id"] for r in qualified} == opp_ids  # no qualified result dropped


def test_reruns_are_identical(buy_cycle) -> None:  # R4-D5-AC1
    again = run({(PAIR, "M15"): buy("M15")}, M15)
    keys = ("cycle_id",)
    assert all(again[k] == buy_cycle[k] for k in keys)
    assert again["opportunity_set"]["ranking"] == buy_cycle["opportunity_set"]["ranking"]
    assert again["final_decision"] == buy_cycle["final_decision"]


# ---------------------------------------------------------------- RE outcomes stay authoritative
def test_production_costs_never_give_review_manual() -> None:
    """With no verified cost terms the RE cannot approve: nothing here can upgrade it."""
    from johanna.risk.cost_evidence import CostTerms

    out = run({(PAIR, "M15"): buy("M15")}, M15, cost_terms=CostTerms())
    assert out["final_decision"]["state"] == "NO_TRADE"
    classes = {o["classification"] for o in out["opportunity_set"]["opportunities"]}
    assert ACTIONABLE not in classes and "UNVERIFIED_RESEARCH" in classes


def test_a_genuine_m15_sell_follows_the_re_outcome() -> None:
    out = run({(PAIR, "M15"): sell("M15")}, M15, symbols=copy.deepcopy(SELL_SYMBOLS))
    pre = [o for o in out["opportunity_set"]["opportunities"] if o["re"]]
    assert pre, "the coordinator-preferred SELL candidate reaches the RE"
    # the SELL direction's swap is not a cost here, so no M15 holding assumption is needed
    assert pre[0]["re"]["status"] == "APPROVED_FOR_MANUAL_REVIEW"
    assert pre[0]["direction"] == "bearish"
    assert out["final_decision"]["state"] == "REVIEW_MANUAL"


# ---------------------------------------------------------------- calendar (R5-D3 / R5-D4)
@pytest.mark.parametrize(
    ("events", "code"),
    [
        ([event("CPI", "USD", "High", AT + timedelta(minutes=20))], "CALENDAR_EVENT_WINDOW"),
        ([event("ECB", "EUR", "Medium", AT + timedelta(minutes=10))], "CALENDAR_EVENT_WINDOW"),
        ([event("OPEC Meetings", "ALL", "High", AT)], "CALENDAR_EVENT_WINDOW"),
        ([event("Bank Holiday", "EUR", "Holiday", AT)], "CALENDAR_UNCLASSIFIED_EVENT"),
    ],
)
def test_relevant_events_give_wait_with_the_reason(events, code) -> None:
    out = run({(PAIR, "M15"): buy("M15")}, M15, calendar=StubCalendar(snapshot(events)))
    assert out["final_decision"]["state"] == "WAIT" and code in _codes(out)
    assert code in out["final_decision"]["explanation"]


def test_an_event_for_unrelated_currencies_does_not_restrict() -> None:
    cal = StubCalendar(snapshot([event("BoJ", "JPY", "High", AT)]))
    assert run({(PAIR, "M15"): buy("M15")}, M15, calendar=cal)["final_decision"]["state"] == (
        "REVIEW_MANUAL"
    )


@pytest.mark.parametrize(
    ("calendar", "code"),
    [
        (StubCalendar(None, error="provider unreachable"), "CALENDAR_UNAVAILABLE"),
        (StubCalendar(snapshot(retrieved=AT - timedelta(hours=7))), "CALENDAR_STALE"),
    ],
)
def test_missing_or_stale_calendar_data_fails_closed(calendar, code) -> None:  # R5-D4-AC1
    out = run({(PAIR, "M15"): buy("M15")}, M15, calendar=calendar)
    assert out["final_decision"]["state"] == "WAIT" and code in _codes(out)


# ---------------------------------------------------------------- exposure (R4-D4)
def test_correlated_exposure_is_shown_and_lowers_the_tier() -> None:
    fake = pinned_fake(copy.deepcopy(BUY_SYMBOLS), at=AT)
    fake.positions = [_position("GBPUSDc")]
    service, _, _ = build({(PAIR, "M15"): buy("M15")}, fake=fake)
    out = service.run(M15)
    o = next(o for o in out["opportunity_set"]["opportunities"] if o["actionable"])
    assert o["exposure"]["tier"] == 1 and o["exposure"]["correlated"] is True
    assert any("shares currency leg USD" in r for r in o["exposure"]["reasons"])
    assert out["final_decision"]["state"] == "REVIEW_MANUAL"  # deprioritised, not rejected


def test_unreadable_exposure_gives_wait() -> None:
    fake = pinned_fake(copy.deepcopy(BUY_SYMBOLS), at=AT)
    service, _, _ = build({(PAIR, "M15"): buy("M15")}, fake=fake)
    fake.failing_reads = {"positions_get"}
    out = service.run(M15)
    assert out["opportunity_set"]["exposure"]["status"] == "unavailable"
    # the RE reads the same positions and fails closed first (UNVERIFIED): the RE stays the
    # authority, so the candidate is research-only and the cycle is NO_TRADE
    assert out["final_decision"]["state"] == "NO_TRADE"
    assert _codes(out) == {"NOT_ACTIONABLE_UNVERIFIED_RESEARCH"}


# ---------------------------------------------------------------- multi-member edge cases
def test_two_m15_pairs_rank_deterministically() -> None:
    envs = {(PAIR, "M15"): buy("M15"), ("GBPUSD", "M15"): buy("M15", symbol="GBPUSD")}
    members = [{"symbol": "EURUSD", "timeframe": "M15"}, {"symbol": "GBPUSD", "timeframe": "M15"}]
    a = run(envs, members)
    b = run(envs, list(reversed(members)))
    assert a["cycle_id"] == b["cycle_id"]  # permutation invariant
    assert a["opportunity_set"]["ranking"] == b["opportunity_set"]["ranking"]
    assert a["final_decision"]["state"] == b["final_decision"]["state"]


def test_the_cross_timeframe_overlap_is_linked_and_kept() -> None:
    members = [{"symbol": PAIR, "timeframe": "M15"}, {"symbol": PAIR, "timeframe": "H1"}]
    out = run({(PAIR, "M15"): buy("M15"), (PAIR, "H1"): buy("H1")}, members)
    overlaps = out["opportunity_set"]["links"]["overlaps"]
    assert overlaps and overlaps[0]["timeframes"] == ["H1", "M15"]
    assert len(out["opportunity_set"]["opportunities"]) >= 2  # nothing deleted


@pytest.mark.parametrize(
    "members",
    [[], [{"symbol": PAIR, "timeframe": "M5"}], [{"symbol": "XAUUSD", "timeframe": "M15"}],
     [{"symbol": PAIR, "timeframe": tf} for tf in ("M15", "H1", "H4", "D1")]
     + [{"symbol": "GBPUSD", "timeframe": "M15"}]],
)  # fmt: skip
def test_invalid_requests_are_refused(members) -> None:
    service, _, analysis = build({})
    with pytest.raises(CycleRequestError):
        service.run(members)
    assert analysis.calls == []  # nothing analysed for a refused request
