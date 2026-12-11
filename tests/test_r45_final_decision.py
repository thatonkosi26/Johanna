"""R-Phase 5: the single final-decision resolver (pure; hand-built inputs) and mutation checks.

Criteria: R5-D1 (states, transitions, reasons), R5-D2 (agreement and conflict explanations),
R5-D5 (WAIT, REJECT, NO_TRADE reachable; NO_TRADE the safe default). The mutation section
weakens one safeguard at a time (monkeypatch, test-local) and shows a canonical scenario detects
it: each guard is load-bearing, not decorative.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from johanna.intelligence import final_decision as fd
from johanna.intelligence import opportunities as op
from johanna.intelligence.final_decision import (
    NO_TRADE,
    NON_TEMPORARY,
    REJECT,
    REVIEW_MANUAL,
    SAFE_DEFAULT,
    STATES,
    TEMPORARY,
    TRANSITION_RULES,
    WAIT,
    resolve,
    transition,
)
from johanna.intelligence.opportunities import ACTIONABLE, CANDIDATE_ONLY, link_opportunities, rank
from johanna.risk.risk_engine import APPROVED

NOW = datetime(2026, 11, 18, 12, 0, 30, tzinfo=UTC)
VALID = "2026-11-18T12:15:00Z"


def _opp(oid="a", *, symbol="EURUSD", tf="M15", direction="bullish", net=2.4, actionable=True,
         valid=VALID, sid="trend_continuation", unclassified=()):  # fmt: skip
    return {
        "opportunity_id": oid,
        "strategy_id": sid,
        "symbol": symbol,
        "timeframe": tf,
        "direction": direction,
        "duplicate_key": f"{oid}-key",
        "classification": ACTIONABLE if actionable else CANDIDATE_ONLY,
        "classification_reasons": [] if actionable else ["refused before RE proposal: deferred"],
        "actionable": actionable,
        "cautions": [],
        "exposure": {"tier": 0, "unclassified": list(unclassified)},
        "re": {
            "status": APPROVED if actionable else None,
            "valid_until_utc": valid,
            "gross_reward_risk": net + 0.2,
            "net_reward_risk": net,
            "net_reward_risk_status": "estimated",
            "rejection_reasons": [],
            "unverified_reasons": [],
        },
    }


def _set(opps, *, exposure="trusted", members=None, strategies=None):
    members = (
        members or sorted({(o["symbol"], o["timeframe"]) for o in opps}) or [("EURUSD", "M15")]
    )
    rows = [
        {"symbol": s, "timeframe": tf, "status": "complete",
         "strategies": (strategies or {}).get((s, tf), []), "coordinator_state": "X"}
        for s, tf in members
    ]  # fmt: skip
    return {
        "complete": True,
        "members": rows,
        "opportunities": opps,
        "links": link_opportunities(opps),
        "exposure": {"status": exposure, "reason": f"exposure {exposure} (test)"},
        "ranking": rank(opps),
    }


def _cal(opps, restrictions=None):
    return {
        "opportunities": {
            o["opportunity_id"]: {"restrictions": (restrictions or {}).get(o["opportunity_id"], [])}
            for o in opps
            if o["actionable"]
        }
    }


def _codes(d):
    return {r["code"] for r in d["reasons"]}


# ================================================================ R5-D1 / R5-D5 states
def test_the_four_states_and_the_safe_default() -> None:  # R5-D1-AC1, R5-D5-AC2
    assert STATES == ("NO_TRADE", "WAIT", "REJECT", "REVIEW_MANUAL")
    assert SAFE_DEFAULT == NO_TRADE
    assert not TEMPORARY & NON_TEMPORARY


def test_review_manual_is_reachable() -> None:
    opps = [_opp()]
    d = resolve(_set(opps), _cal(opps), instant=NOW)
    assert d["state"] == REVIEW_MANUAL and d["presented"] == ["a"]
    assert _codes(d) == {"RE_APPROVED_AND_UNRESTRICTED"}
    assert d["execution"] == "DISABLED" and "will not place any order" in d["note"]


def test_no_trade_with_no_candidates() -> None:  # R5-D5-AC1
    d = resolve(_set([]), {"opportunities": {}}, instant=NOW)
    assert d["state"] == NO_TRADE and _codes(d) == {"NO_QUALIFIED_CANDIDATE"}


def test_no_trade_when_only_non_actionable_records_exist() -> None:
    opps = [_opp(actionable=False)]
    d = resolve(_set(opps), _cal(opps), instant=NOW)
    assert d["state"] == NO_TRADE and _codes(d) == {"NOT_ACTIONABLE_CANDIDATE_ONLY"}


@pytest.mark.parametrize(
    "code",
    ["CALENDAR_EVENT_WINDOW", "CALENDAR_UNAVAILABLE", "CALENDAR_STALE", "CALENDAR_MALFORMED",
     "CALENDAR_COVERAGE_INCOMPLETE", "CALENDAR_UNCLASSIFIED_EVENT"],
)  # fmt: skip
def test_calendar_restrictions_give_wait_with_the_reason(code) -> None:  # R5-D4-AC2
    opps = [_opp()]
    d = resolve(_set(opps), _cal(opps, {"a": [{"code": code, "reason": "why"}]}), instant=NOW)
    assert d["state"] == WAIT and code in _codes(d)
    assert any(r["reason"].endswith("why") for r in d["reasons"])


def test_a_missing_calendar_assessment_gives_wait() -> None:
    opps = [_opp()]
    for calendar in (None, {"opportunities": {}}):
        d = resolve(_set(opps), calendar, instant=NOW)
        assert d["state"] == WAIT and "CALENDAR_NOT_ASSESSED" in _codes(d)


@pytest.mark.parametrize(
    ("exposure", "code"),
    [("unavailable", "EXPOSURE_UNAVAILABLE"), ("untrusted", "EXPOSURE_UNTRUSTED")],
)
def test_exposure_uncertainty_gives_wait(exposure, code) -> None:
    opps = [_opp()]
    d = resolve(_set(opps, exposure=exposure), _cal(opps), instant=NOW)
    assert d["state"] == WAIT and code in _codes(d)


def test_unclassified_exposure_gives_wait() -> None:
    opps = [_opp(unclassified=["US30"])]
    d = resolve(_set(opps), _cal(opps), instant=NOW)
    assert d["state"] == WAIT and "EXPOSURE_UNCLASSIFIED" in _codes(d)


def test_an_actionable_conflict_gives_reject() -> None:  # R5-D5-AC1
    opps = [_opp("a"), _opp("b", direction="bearish", sid="range_reversal")]
    d = resolve(_set(opps), _cal(opps), instant=NOW)
    assert d["state"] == REJECT and "UNRESOLVED_CONFLICT" in _codes(d)
    assert sorted(d["presented"]) == ["a", "b"]


def test_an_expired_proposal_gives_reject() -> None:
    opps = [_opp(valid="2026-11-18T12:00:00Z")]
    d = resolve(_set(opps), _cal(opps), instant=NOW)
    assert d["state"] == REJECT and "PROPOSAL_EXPIRED" in _codes(d)


def test_wait_outranks_reject_and_review_outranks_both() -> None:
    a, b = _opp("a"), _opp("b", symbol="GBPUSD", valid="2026-11-18T11:00:00Z")
    d = resolve(_set([a, b]), _cal([a, b]), instant=NOW)
    assert d["state"] == REVIEW_MANUAL and d["presented"] == ["a"]
    c = _opp("c", symbol="USDJPY")
    cal = _cal([b, c], {"c": [{"code": "CALENDAR_EVENT_WINDOW", "reason": "x"}]})
    assert resolve(_set([b, c]), cal, instant=NOW)["state"] == WAIT


def test_tied_best_opportunities_are_presented_together() -> None:
    opps = [_opp("a"), _opp("b", symbol="USDJPY")]
    d = resolve(_set(opps), _cal(opps), instant=NOW)
    assert d["state"] == REVIEW_MANUAL and d["presented"] == ["a", "b"]
    assert d["explanation"].startswith("Available for manual review (not an order). Tied: ")


def test_an_unrecognised_restriction_is_never_clear() -> None:
    opps = [_opp()]
    d = resolve(_set(opps), _cal(opps, {"a": [{"code": "NEW_THING", "reason": "x"}]}), instant=NOW)
    assert d["state"] == WAIT and "UNRECOGNISED_RESTRICTION" in str(d["opportunities"])


@pytest.mark.parametrize("bad", [None, {}, {"opportunities": "x"}, {"opportunities": [{}]}])
def test_malformed_inputs_fall_back_to_the_safe_default(bad) -> None:  # R5-D5-AC2
    d = resolve(bad, None, instant=NOW)
    assert d["state"] == NO_TRADE and d["reasons"]


def test_every_decision_carries_at_least_one_reason() -> None:  # R5-D1-AC3, R5-D5-AC3
    scenarios = [
        (_set([]), {"opportunities": {}}),
        (_set([_opp()]), _cal([_opp()])),
        (_set([_opp()], exposure="untrusted"), _cal([_opp()])),
        (_set([_opp(valid="2026-11-18T11:00:00Z")]), _cal([_opp()])),
        (None, None),
    ]
    for oset, cal in scenarios:
        d = resolve(oset, cal, instant=NOW)
        assert d["reasons"] and all(r["code"] and r["reason"] for r in d["reasons"])


# ================================================================ transitions
def test_transitions_are_audit_records_never_inputs() -> None:  # R5-D1-AC2
    opps = [_opp()]
    d = resolve(_set(opps), _cal(opps), instant=NOW)
    t = transition("WAIT", d)
    assert t == {"from_state": "WAIT", "to_state": REVIEW_MANUAL, "changed": True,
                 "reasons": ["RE_APPROVED_AND_UNRESTRICTED"],
                 "rules": TRANSITION_RULES}  # fmt: skip
    assert transition(None, d)["from_state"] == "NONE"
    assert transition(REVIEW_MANUAL, d)["changed"] is False
    assert "previous_state" not in resolve.__code__.co_varnames


def test_wait_does_not_become_review_without_fresh_inputs() -> None:
    opps = [_opp()]
    cal = _cal(opps, {"a": [{"code": "CALENDAR_EVENT_WINDOW", "reason": "x"}]})
    first = resolve(_set(opps), cal, instant=NOW)
    again = resolve(_set(opps), cal, instant=NOW + timedelta(minutes=5))
    assert first["state"] == again["state"] == WAIT


# ================================================================ R5-D2 explanations
def test_agreeing_and_conflicting_strategies_are_named() -> None:  # R5-D2-AC1
    strategies = {
        ("EURUSD", "M15"): [
            {"strategy_id": "trend_continuation", "setup_status": "qualified",
             "direction": "bullish"},
            {"strategy_id": "breakout_retest", "setup_status": "qualified", "direction": "bullish"},
            {"strategy_id": "range_reversal", "setup_status": "qualified", "direction": "bearish"},
            {"strategy_id": "liquidity_sweep_reversal", "setup_status": "not_qualified",
             "direction": None},
        ]
    }  # fmt: skip
    opps = [_opp()]
    d = resolve(_set(opps, strategies=strategies), _cal(opps), instant=NOW)
    assert d["agreeing_strategies"] == [
        "EURUSD breakout_retest@M15",
        "EURUSD trend_continuation@M15",
    ]
    assert d["conflicting_strategies"] == ["EURUSD range_reversal@M15"]
    assert "Conflicting strategies: EURUSD range_reversal@M15." in d["explanation"]


def test_the_explanation_is_built_only_from_the_structured_reasons() -> None:  # R5-D2-AC2
    opps = [_opp()]
    cal = _cal(opps, {"a": [{"code": "CALENDAR_EVENT_WINDOW", "reason": "CPI at 12:30"}]})
    d = resolve(_set(opps), cal, instant=NOW)
    listed = d["explanation"].split("Reason codes: ")[1].split(".")[0].split(", ")
    assert set(listed) == _codes(d)
    assert d["explanation"].startswith("Wait. Subject: trend_continuation on EURUSD M15 (bullish).")


def test_several_reject_subjects_are_listed_not_called_a_tie() -> None:  # R5-D8-AC2
    opps = [_opp("a"), _opp("b", direction="bearish", sid="range_reversal")]
    d = resolve(_set(opps), _cal(opps), instant=NOW)
    assert d["state"] == REJECT
    assert d["explanation"].startswith("Rejected. Subjects: ")
    assert "Tied" not in d["explanation"]


def test_missing_strategy_rows_are_not_described_as_no_qualified_strategy() -> None:
    opps = [_opp(valid="2026-11-18T12:00:00Z")]  # subject present, no strategy rows recorded
    d = resolve(_set(opps), _cal(opps), instant=NOW)
    assert "No recorded strategy decision shows a qualified direction" not in d["explanation"]
    assert "Agreement could not be established" in d["explanation"]
    empty = resolve(_set([]), {"opportunities": {}}, instant=NOW)
    assert "No recorded strategy decision shows a qualified direction" in empty["explanation"]


# ================================================================ mutation checks
# Each test weakens one safeguard (test-local monkeypatch) and shows a canonical scenario
# detects it. Where two independent layers guard the same property, weakening one layer alone is
# shown to be absorbed by the other, and weakening both is detected.


def _drop(prefix):
    """A ``_restrictions`` mutant that silently drops every restriction code with ``prefix``."""
    orig = fd._restrictions

    def mutant(*args):
        return [r for r in orig(*args) if not r["code"].startswith(prefix)]

    return mutant


def _calendar_window():
    opps = [_opp()]
    return _set(opps), _cal(opps, {"a": [{"code": "CALENDAR_EVENT_WINDOW", "reason": "x"}]})


def test_mutant_calendar_uncertainty_treated_as_clear(monkeypatch) -> None:
    oset, cal = _calendar_window()
    assert resolve(oset, cal, instant=NOW)["state"] == WAIT
    # layer 1 alone: an unrecognised code still fails closed (WAIT), never clear
    monkeypatch.setattr(fd, "TEMPORARY", set())
    assert resolve(oset, cal, instant=NOW)["state"] == WAIT
    # dropping the calendar restriction itself is detected
    monkeypatch.setattr(fd, "_restrictions", _drop("CALENDAR"))
    assert resolve(oset, cal, instant=NOW)["state"] == REVIEW_MANUAL


def test_mutant_exposure_uncertainty_treated_as_clear(monkeypatch) -> None:
    opps = [_opp()]
    oset, cal = _set(opps, exposure="untrusted"), _cal(opps)
    assert resolve(oset, cal, instant=NOW)["state"] == WAIT
    monkeypatch.setattr(fd, "_restrictions", _drop("EXPOSURE"))
    d = resolve(oset, cal, instant=NOW)
    assert d["state"] == WAIT and "exposure not trusted" in str(d["opportunities"])  # guard
    monkeypatch.setattr(fd, "_review_guard", lambda *a: [])
    assert resolve(oset, cal, instant=NOW)["state"] == REVIEW_MANUAL  # both layers: detected


def test_mutant_incomplete_m15_cycle_reaches_review(monkeypatch) -> None:
    opps = [_opp()]
    oset = _set(opps, members=[("EURUSD", "M15"), ("GBPUSD", "M15")])
    oset["members"][1].update(status="incomplete", reason="feed down")
    assert resolve(oset, _cal(opps), instant=NOW)["state"] == WAIT
    monkeypatch.setattr(
        fd,
        "decision_completeness",
        lambda rows: {"decision_complete": True, "incomplete_decision": [],
                      "incomplete_research": []},
    )  # fmt: skip
    assert resolve(oset, _cal(opps), instant=NOW)["state"] == REVIEW_MANUAL


def test_mutant_lower_only_review_guard_removed(monkeypatch) -> None:
    """A forged record claiming ACTIONABLE on H1 is withheld only by the guard (defence in
    depth: classification never produces it, so the guard is its last line)."""
    forged = [_opp(tf="H1")]
    oset, cal = _set(forged, members=[("EURUSD", "M15"), ("EURUSD", "H1")]), _cal(forged)
    d = resolve(oset, cal, instant=NOW)
    assert d["state"] == WAIT and "not on the decision timeframe" in str(d["opportunities"])
    monkeypatch.setattr(fd, "_review_guard", lambda *a: [])
    assert resolve(oset, cal, instant=NOW)["state"] == REVIEW_MANUAL


def test_mutant_unverified_promoted_to_actionable(monkeypatch) -> None:
    member = {"symbol": "EURUSD", "timeframe": "M15", "snapshot_id": "s", "as_of_utc": "t"}
    unverified = {"status": "UNVERIFIED", "unverified": [{"reason": "costs"}]}
    assert op.classify_opportunity(unverified, member, "trend_continuation")[0] != ACTIONABLE
    monkeypatch.setattr(op, "classify_opportunity", lambda re, m, s: (ACTIONABLE, ["promoted"]))
    assert op.classify_opportunity(unverified, member, "trend_continuation")[0] == ACTIONABLE


def test_mutant_tie_rule_removed(monkeypatch) -> None:
    opps = [_opp("z"), _opp("a", symbol="USDJPY")]
    assert rank(opps)[0]["tied"] is True
    monkeypatch.setattr(op, "rank_key", lambda o: (o["opportunity_id"], 0.0, 0.0, 0))
    assert op.rank(opps)[0]["tied"] is False  # the mutant breaks the tie by identity: detected
