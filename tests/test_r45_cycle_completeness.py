"""R-Phase 4/5: cycle completeness for actionable resolution uses M15 members only (DD-06).

The real pipeline (genuine re-labelled Phase 3 envelopes, the real RE over FakeMT5, the real
``DecisionCycleService``, the opportunity set and the resolver). A failed or incomplete research
member (H1, H4, D1) is recorded and shown but never blocks, downgrades or vetoes an M15 decision;
genuine M15 uncertainty still fails closed. Cost terms are SYNTHETIC test-only terms.
"""

from __future__ import annotations

import pytest
from r45_fixtures import AT, M15, buy, run, sell

from johanna.intelligence.final_decision import NO_TRADE, REVIEW_MANUAL, WAIT, resolve
from johanna.intelligence.opportunities import ACTIONABLE, decision_completeness

RESEARCH = ("H1", "H4", "D1")
PAIR = "EURUSD"


def _members(*timeframes):
    return [{"symbol": PAIR, "timeframe": tf} for tf in timeframes]


def _codes(decision):
    return {r["code"] for r in decision["reasons"]}


@pytest.fixture(scope="module")
def m15_alone():
    return run({(PAIR, "M15"): buy("M15")}, M15)


def test_a_complete_m15_member_alone_reaches_review_manual(m15_alone) -> None:
    d = m15_alone["final_decision"]
    assert d["state"] == REVIEW_MANUAL
    assert _codes(d) == {"RE_APPROVED_AND_UNRESTRICTED"}
    c = m15_alone["opportunity_set"]["completeness"]
    assert c["decision_complete"] is True
    assert c["incomplete_decision"] == c["incomplete_research"] == []
    assert d["research_notes"] == []
    assert "incomplete" not in d["explanation"].lower()


@pytest.mark.parametrize("research", RESEARCH)
def test_a_failed_research_member_keeps_the_m15_decision(m15_alone, research) -> None:
    """M15 + a failed D1 / H1 / H4 member: same final decision, same presented opportunity."""
    envs = {(PAIR, "M15"): buy("M15"), (PAIR, research): RuntimeError("research feed down")}
    out = run(envs, _members("M15", research))
    d, base = out["final_decision"], m15_alone["final_decision"]
    assert d["state"] == base["state"] == REVIEW_MANUAL
    assert _codes(d) == _codes(base) == {"RE_APPROVED_AND_UNRESTRICTED"}
    subject = [o for o in d["opportunities"] if o["opportunity_id"] in d["presented"]]
    assert [(o["strategy_id"], o["timeframe"]) for o in subject] == [
        (o["strategy_id"], o["timeframe"])
        for o in base["opportunities"]
        if o["opportunity_id"] in base["presented"]
    ]
    assert "CYCLE_INCOMPLETE" not in {
        r["code"] for o in d["opportunities"] for r in o["restrictions"]
    }
    oset = out["opportunity_set"]
    # research incompleteness is visible, recorded and distinct from M15 incompleteness
    assert oset["complete"] is False
    assert oset["completeness"]["decision_complete"] is True
    assert oset["completeness"]["incomplete_decision"] == []
    assert [m["timeframe"] for m in oset["completeness"]["incomplete_research"]] == [research]
    row = next(m for m in oset["members"] if m["timeframe"] == research)
    assert row["status"] == "incomplete" and row["role"] == "research_only"
    assert "RuntimeError" in row["reason"]
    assert [n["code"] for n in d["research_notes"]] == ["RESEARCH_MEMBER_INCOMPLETE"]
    assert "does not affect the decision" in d["research_notes"][0]["reason"]
    assert f"{PAIR} {research}" in d["explanation"]
    assert "informational, not part of the decision" in d["explanation"]
    assert d["state"] == REVIEW_MANUAL and "A human may review it" in d["explanation"]


def test_all_three_research_members_failing_keeps_the_m15_decision() -> None:
    envs = {(PAIR, "M15"): buy("M15"), **{(PAIR, tf): RuntimeError("down") for tf in RESEARCH}}
    out = run(envs, _members("M15", *RESEARCH))
    assert out["final_decision"]["state"] == REVIEW_MANUAL
    assert len(out["final_decision"]["research_notes"]) == 3


def test_an_incomplete_m15_member_fails_closed() -> None:
    envs = {(PAIR, "M15"): buy("M15"), ("GBPUSD", "M15"): RuntimeError("m15 feed down")}
    out = run(
        envs, [{"symbol": PAIR, "timeframe": "M15"}, {"symbol": "GBPUSD", "timeframe": "M15"}]
    )
    d = out["final_decision"]
    assert d["state"] == WAIT
    assert "CYCLE_INCOMPLETE" in _codes(d)
    c = out["opportunity_set"]["completeness"]
    assert c["decision_complete"] is False
    assert [m["symbol"] for m in c["incomplete_decision"]] == ["GBPUSD"]
    assert c["incomplete_research"] == []
    assert "M15 decision members are incomplete" in next(
        r["reason"] for r in d["reasons"] if r["code"] == "CYCLE_INCOMPLETE"
    )
    assert "CYCLE_INCOMPLETE" in d["explanation"]


def test_a_missing_m15_member_gives_no_trade() -> None:
    out = run({(PAIR, "M15"): RuntimeError("m15 feed down")}, M15)
    d = out["final_decision"]
    assert d["state"] == NO_TRADE
    assert out["opportunity_set"]["completeness"]["decision_complete"] is False
    assert "incomplete" in d["reasons"][0]["reason"]


def test_research_incompleteness_is_distinguishable_from_m15_incompleteness() -> None:
    research_fail = run(
        {(PAIR, "M15"): buy("M15"), (PAIR, "H1"): RuntimeError("down")}, _members("M15", "H1")
    )
    m15_fail = run(
        {(PAIR, "M15"): RuntimeError("down"), (PAIR, "H1"): buy("H1")}, _members("M15", "H1")
    )
    a, b = (
        research_fail["opportunity_set"]["completeness"],
        m15_fail["opportunity_set"]["completeness"],
    )
    assert (
        research_fail["opportunity_set"]["complete"]
        is m15_fail["opportunity_set"]["complete"]
        is False
    )
    assert (a["decision_complete"], b["decision_complete"]) == (True, False)
    assert a["incomplete_research"] and not a["incomplete_decision"]
    assert b["incomplete_decision"] and not b["incomplete_research"]
    assert research_fail["final_decision"]["state"] == REVIEW_MANUAL
    assert (
        m15_fail["final_decision"]["state"] == NO_TRADE
    )  # no M15 opportunity, and H1 never actionable


@pytest.mark.parametrize("research", RESEARCH)
def test_research_members_stay_visible_but_are_never_ranked(research) -> None:
    out = run(
        {(PAIR, "M15"): buy("M15"), (PAIR, research): buy(research)}, _members("M15", research)
    )
    oset = out["opportunity_set"]
    research_opps = [o for o in oset["opportunities"] if o["timeframe"] == research]
    assert research_opps, "research records must stay visible"
    assert all(
        o["classification"] != ACTIONABLE and o["actionable"] is False for o in research_opps
    )
    ranked = {i for g in oset["ranking"] for i in g["opportunity_ids"]}
    assert not ranked & {o["opportunity_id"] for o in research_opps}
    row = next(m for m in oset["members"] if m["timeframe"] == research)
    assert row["role"] == "research_only" and row["strategies"]
    assert out["final_decision"]["state"] == REVIEW_MANUAL


@pytest.mark.parametrize("research", RESEARCH)
def test_opposing_research_cannot_veto_m15(research) -> None:
    out = run(
        {(PAIR, "M15"): buy("M15"), (PAIR, research): sell(research)}, _members("M15", research)
    )
    d = out["final_decision"]
    assert d["state"] == REVIEW_MANUAL
    assert not any(g["actionable_conflict"] for g in out["opportunity_set"]["links"]["conflicts"])
    assert all(s.endswith("@M15") for s in d["conflicting_strategies"])
    assert all(f"@{research}" in s for s in d["research_conflicting_strategies"])
    assert d["research_conflicting_strategies"], "the opposing research record must be shown"
    assert "not a veto" in d["explanation"]


@pytest.mark.parametrize("research", [("H1",), ("H4",), ("D1",), RESEARCH])
def test_a_research_only_cycle_never_reaches_review_manual(research) -> None:
    envs = {(PAIR, tf): buy(tf) for tf in research}
    out = run(envs, _members(*research))
    assert out["final_decision"]["state"] != REVIEW_MANUAL
    assert out["final_decision"]["state"] == NO_TRADE
    c = out["opportunity_set"]["completeness"]
    assert c["decision_members"] == 0 and c["decision_complete"] is False


# ------------------------------------------------------------------ resolver-level fail-closed
def test_the_resolver_ignores_a_forged_complete_flag() -> None:
    """A forged ``complete`` / ``completeness`` flag cannot hide an incomplete M15 member: the
    resolver re-derives M15 completeness from the member rows."""
    out = run(
        {(PAIR, "M15"): buy("M15"), ("GBPUSD", "M15"): RuntimeError("down")},
        [{"symbol": PAIR, "timeframe": "M15"}, {"symbol": "GBPUSD", "timeframe": "M15"}],
    )
    oset = dict(out["opportunity_set"])
    oset["complete"] = True
    oset["completeness"] = {
        **oset["completeness"],
        "decision_complete": True,
        "incomplete_decision": [],
    }
    d = resolve(oset, out["calendar"], instant=AT)
    assert d["state"] == WAIT and "CYCLE_INCOMPLETE" in _codes(d)


def test_decision_completeness_takes_the_role_from_the_timeframe() -> None:
    rows = [
        {"symbol": PAIR, "timeframe": "M15", "status": "complete", "role": "research_only"},
        {
            "symbol": PAIR,
            "timeframe": "H1",
            "status": "incomplete",
            "role": "decision",
            "reason": "x",
        },
    ]
    c = decision_completeness(rows)
    assert c["decision_complete"] is True
    assert [m["timeframe"] for m in c["incomplete_research"]] == ["H1"]
    assert decision_completeness([])["decision_complete"] is False
