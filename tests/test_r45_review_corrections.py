"""Regression tests for the independent review findings (R-Phase 4/5 correction cycle).

H1  an idempotent replay must never return a stored decision that a fresh evaluation contradicts
M1  journal idempotency must never hide a changed decision
M2  M15 incompleteness is stated in the decision's reasons and explanation
M3  a SQLite error while journalling is reported, never a 500
L1  the "cannot rank" fallback carries a reason
L3  an evaluation failure outside the resolver gives the safe default, never a 500
"""

from __future__ import annotations

import sqlite3
from datetime import timedelta

from r45_fixtures import AT, M15, StubCalendar, build, buy, event, run, snapshot
from test_journal_store import started
from test_r45_final_decision import NOW, _cal, _opp, _set

from johanna.intelligence import decision_cycle as dc
from johanna.intelligence.decision_cycle import DecisionCycleJournal
from johanna.intelligence.final_decision import resolve
from johanna.persistence import journal_store as js
from johanna.risk.cost_evidence import CostTerms

PAIR = "EURUSD"


def _codes(d):
    return {r["code"] for r in d["reasons"]}


# ---------------------------------------------------------------- H1 / M1
def test_a_changed_re_result_on_the_same_candle_is_not_replayed() -> None:
    service, _, _ = build({(PAIR, "M15"): buy("M15")})
    first = service.run(M15)
    assert first["final_decision"]["state"] == "REVIEW_MANUAL"
    service.risk.costs = CostTerms()  # the RE now cannot verify costs (UNVERIFIED)
    second = service.run(M15)
    assert second["idempotent_replay"] is False
    assert second["final_decision"]["state"] == "NO_TRADE"
    assert second["cycle_id"] != first["cycle_id"]
    assert second["opportunity_set"]["input_id"] == first["opportunity_set"]["input_id"]


def test_a_changed_calendar_on_the_same_candle_is_re_assessed() -> None:
    cal = StubCalendar()
    service, _, _ = build({(PAIR, "M15"): buy("M15")}, calendar=cal)
    first = service.run(M15)
    cal.snap = snapshot([event("CPI", "USD", "High", AT + timedelta(minutes=10))])
    second = service.run(M15)
    assert (first["final_decision"]["state"], second["final_decision"]["state"]) == (
        "REVIEW_MANUAL",
        "WAIT",
    )
    assert cal.calls == 2 and second["idempotent_replay"] is False


def test_an_identical_evaluation_is_still_a_replay() -> None:
    service, _, _ = build({(PAIR, "M15"): buy("M15")})
    first, second = service.run(M15), service.run(M15)
    assert second["idempotent_replay"] is True and second["cycle_id"] == first["cycle_id"]
    assert second["final_decision"] == first["final_decision"]


def test_a_stalled_feed_after_expiry_never_replays_review_manual() -> None:
    envs = {(PAIR, "M15"): buy("M15")}
    first = run(envs, M15)
    later = run(envs, M15, at=AT + timedelta(minutes=20))  # same candle, proposal expired
    assert first["final_decision"]["state"] == "REVIEW_MANUAL"
    assert later["final_decision"]["state"] != "REVIEW_MANUAL"
    assert later["cycle_id"] != first["cycle_id"]


def test_the_journal_records_a_changed_decision_as_its_own_cycle(tmp_path) -> None:
    store = started(tmp_path, migrations=js.MIGRATIONS_V7)
    journal = DecisionCycleJournal(store)
    envs = {(PAIR, "M15"): buy("M15")}
    a, _, _ = build(envs, journal=journal)
    first = a.run(M15)
    b, _, _ = build(envs, journal=journal)  # a fresh service (e.g. after a restart)
    same = b.run(M15)
    assert same["journal"]["status"] == "observed_again"
    assert same["final_decision"] == first["final_decision"]  # the recorded decision
    b.risk.costs = CostTerms()
    changed = b.run(M15)
    assert changed["journal"]["status"] == "recorded"
    assert changed["transition"]["from_state"] == "REVIEW_MANUAL"
    assert changed["transition"]["to_state"] == "NO_TRADE"
    with sqlite3.connect(tmp_path / js.DB_NAME) as conn:
        states = [r[0] for r in conn.execute("SELECT state FROM final_decision ORDER BY rowid")]
    assert states == ["REVIEW_MANUAL", "NO_TRADE"]


# ---------------------------------------------------------------- M2
def test_m15_failure_with_an_approved_research_member_states_the_m15_incompleteness() -> None:
    out = run(
        {(PAIR, "M15"): RuntimeError("feed down"), (PAIR, "H1"): buy("H1")},
        [{"symbol": PAIR, "timeframe": "M15"}, {"symbol": PAIR, "timeframe": "H1"}],
    )
    d = out["final_decision"]
    assert d["state"] == "NO_TRADE"
    assert "DECISION_MEMBER_INCOMPLETE" in _codes(d)
    assert "NOT_ACTIONABLE_APPROVED_RESEARCH_ONLY" in _codes(d)
    assert "DECISION_MEMBER_INCOMPLETE" in d["explanation"]


def test_a_failed_m15_member_is_not_reported_as_no_qualified_candidate() -> None:
    d = run({(PAIR, "M15"): RuntimeError("feed down")}, M15)["final_decision"]
    assert _codes(d) == {"DECISION_MEMBER_INCOMPLETE"}
    assert "unknown" in d["reasons"][0]["reason"]


def test_a_research_only_cycle_says_it_has_no_decision_member() -> None:
    d = run({(PAIR, "H4"): buy("H4")}, [{"symbol": PAIR, "timeframe": "H4"}])["final_decision"]
    assert d["state"] == "NO_TRADE" and "NO_DECISION_MEMBER" in _codes(d)


def test_a_complete_m15_with_no_candidate_still_says_no_qualified_candidate() -> None:
    d = resolve(_set([]), {"opportunities": {}}, instant=NOW)
    assert _codes(d) == {"NO_QUALIFIED_CANDIDATE"}


# ---------------------------------------------------------------- M3
class _BrokenJournal:
    def previous_state(self, scope):
        raise sqlite3.OperationalError("database is locked")

    def record(self, result):
        raise sqlite3.IntegrityError("CHECK constraint failed")

    def status(self):
        return {"state": "installed"}


def test_sqlite_errors_while_journalling_are_reported_not_raised() -> None:
    service, _, _ = build({(PAIR, "M15"): buy("M15")}, journal=_BrokenJournal())
    out = service.run(M15)
    assert out["final_decision"]["state"] == "REVIEW_MANUAL"
    assert out["journal"] == {"status": "error", "code": "IntegrityError"}
    assert out["transition"]["from_state"] == "NONE"


# ---------------------------------------------------------------- L1
def test_a_missing_ranking_withholds_review_with_a_reason() -> None:
    opps = [_opp()]
    oset = {**_set(opps), "ranking": []}
    d = resolve(oset, _cal(opps), instant=NOW)
    assert d["state"] == "WAIT" and d["reasons"]
    assert "RANKING_UNAVAILABLE" in _codes(d)


# ---------------------------------------------------------------- L3
def test_an_evaluation_failure_gives_the_safe_default(monkeypatch) -> None:
    service, _, _ = build({(PAIR, "M15"): buy("M15")})

    def broken(*args, **kwargs):
        raise TypeError("malformed member (test)")

    monkeypatch.setattr(dc, "build_opportunity_set", broken)
    out = service.run(M15)
    assert out["final_decision"]["state"] == "NO_TRADE"
    assert _codes(out["final_decision"]) == {"CYCLE_EVALUATION_FAILED"}
    assert out["execution"] == "DISABLED"


def test_a_malformed_re_reason_list_does_not_crash_the_view() -> None:
    from johanna.intelligence.opportunities import _re_view

    view = _re_view({"status": "REJECTED", "rejection_reasons": ["text", {"reason": "x"}]})
    assert view["rejection_reasons"] == [{"reason": "x"}]


def test_a_non_datetime_event_time_is_malformed() -> None:
    from johanna.intelligence.event_risk import CALENDAR_MALFORMED, snapshot_view

    snap = snapshot([event("CPI", "USD", "High", AT)])
    object.__setattr__(snap.events[0], "scheduled_at_utc", "2026-11-18T12:00:00Z")
    assert snapshot_view(snap, None, AT)["code"] == CALENDAR_MALFORMED
