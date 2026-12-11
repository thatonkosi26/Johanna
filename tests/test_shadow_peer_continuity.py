"""Phase 2 Day 4 remediation: peer-aware continuity on the scheduled shadow path.

Contract under test:

- An attempt that the scheduler retries for history sync reads **no** peer (a fresh base read is
  what P6.1.1 retries for). Only an attempt that completes with ``gap_unknown`` re-evaluates the
  same base snapshot once with peer evidence: one read per other pair, inside the attempt's
  ``background_reads``.
- A deferred or failed peer read is the attempt's contention / backoff (unchanged rules); any
  other peer failure leaves the peer unusable and the gap ``gap_unknown`` (fail closed).
- Peers only refine the gap: ``gap_symbol_missing`` (FAIL) or market-wide (PROVISIONAL, R2).
  A refined window is never accepted, never a candidate, and never "recovered".

Synthetic data and temporary journals only: no MT5, no ``data/``, the scheduler is driven by
``run_once`` on a deterministic clock (never started).
"""

from __future__ import annotations

import ast
import copy
import json
from datetime import timedelta
from pathlib import Path

import pytest
from htf_fixtures import bars, utc
from test_peer_continuity import CHRISTMAS, HOLE, MON_SUMMER, MON_WINTER, WED, WINDOW, snap
from test_shadow_history_sync import (
    CLOSE,
    COMPLETE,
    GAP_SLOT,
    ONE_GAP,
    PEERS,
    SHORT_WITH_GAP,
    envelope_for,
    gates_named,
    next_attempt,
    only_cycle,
    run_to_end,
    scheduler,
)

from johanna.integrations.live_market import BACKGROUND_DEFERRED, MarketUnavailable
from johanna.intelligence import market_analysis
from johanna.intelligence import shadow_evaluation as se
from johanna.intelligence.market_analysis import MarketAnalysisService
from johanna.intelligence.shadow_evaluation import DATA_RETRY

DEADLINE = CLOSE + se.DEADLINES["H1"]
FINAL = DEADLINE - timedelta(seconds=12)  # no 15 s data retry fits; a 5 s contention retry does


def _final_window(tmp_path, monkeypatch, script=(ONE_GAP,), **kw):
    service_, clock, broker = scheduler(tmp_path, monkeypatch, list(script), **kw)
    clock["now"] = FINAL
    return service_, clock, broker


def _sync(cycle):
    return [(g["result"], g["reason_code"]) for g in gates_named(cycle, se.HISTORY_SYNC_GATE)]


def _t4(cycle):
    (t4,) = gates_named(cycle, "T4.window_validation")
    return t4


# ====================================================================== read pacing
def test_pacing_constants_are_unchanged() -> None:
    assert se.DATA_RETRY == (15, 30, 60, 120)
    assert se.CONTENTION_RETRY == timedelta(seconds=5)
    assert se.FAILURE_PAUSE == timedelta(minutes=5)
    assert se.DEADLINES["H1"] == timedelta(minutes=10)
    assert se.HISTORY_SYNC_CODES == {
        "closed_history_gap",
        "closed_history_behind_tick",
        "gap_unknown",
    }
    assert se.PEER_CONTENTION_CODES == {BACKGROUND_DEFERRED} | se._WORKER_FAILURES


def test_retries_keep_their_schedule_and_only_the_final_attempt_reads_peers(
    tmp_path, monkeypatch
) -> None:
    service_, clock, broker = scheduler(tmp_path, monkeypatch, [ONE_GAP])
    cycle = run_to_end(service_, clock)
    expected, at, attempts = [], timedelta(seconds=30), 0
    while True:  # the unchanged data retry schedule from the first attempt at +30 s
        expected.append(CLOSE + at)
        step = timedelta(seconds=DATA_RETRY[min(attempts, len(DATA_RETRY) - 1)])
        attempts += 1
        if at + step >= se.DEADLINES["H1"]:
            break
        at += step
    assert broker.reads == expected  # base reads: exactly the pre-Day-4 schedule
    assert broker.peer_reads == [(p, expected[-1], True) for p in PEERS]  # once, final, background
    assert cycle["attempts"] == len(expected)
    assert _sync(cycle)[-1] == ("FAIL", "retries_exhausted")


def test_a_calendar_explained_window_reads_no_peer(tmp_path, monkeypatch) -> None:
    """COMPLETE spans four weekends: every gap is a configured closure, so nothing is read."""
    service_, clock, broker = scheduler(tmp_path, monkeypatch, [COMPLETE])
    cycle = run_to_end(service_, clock)
    assert cycle["data_quality"] == "accepted" and broker.peer_reads == []


def test_a_recovered_retry_reads_no_peer(tmp_path, monkeypatch) -> None:
    service_, clock, broker = scheduler(tmp_path, monkeypatch, [ONE_GAP, ONE_GAP, COMPLETE])
    cycle = run_to_end(service_, clock)
    assert (cycle["data_quality"], len(broker.reads), broker.peer_reads) == ("accepted", 3, [])
    assert _sync(cycle)[-1] == ("PASS", "recovered")


# ====================================================================== final verdicts
def test_peers_with_the_slot_make_the_final_verdict_symbol_specific(tmp_path, monkeypatch):
    service_, clock, broker = _final_window(tmp_path, monkeypatch)
    cycle = run_to_end(service_, clock)
    assert (cycle["status"], cycle["data_quality"], cycle["t6_outcome"], cycle["t6_rule"]) == (
        "COMPLETED",
        "rejected",
        "NO_TRADE",
        "R1",
    )
    assert cycle["risk_status"] is None
    assert broker.peers_read_at() == [(p, FINAL) for p in PEERS]
    detail = _t4(cycle)["detail"]
    assert "gap_symbol_missing" in detail and "gap_unknown" not in detail
    (sync,) = gates_named(cycle, se.HISTORY_SYNC_GATE)
    assert (sync["result"], sync["reason_code"]) == ("SKIPPED", "deadline_no_retry")
    assert "gap_symbol_missing" in json.loads(sync["detail"])["codes"]
    slots = [json.loads(g["detail"]) for g in gates_named(cycle, se.HISTORY_SLOTS_GATE)]
    assert {(s["source"], s["first"]) for s in slots} >= {("T3", GAP_SLOT), ("E1", GAP_SLOT)}


def test_peers_also_missing_the_slot_make_it_market_wide_never_recovered(tmp_path, monkeypatch):
    peers = {p: [ONE_GAP] for p in PEERS}
    service_, clock, broker = scheduler(tmp_path, monkeypatch, [ONE_GAP], peers=peers)
    cycle = run_to_end(service_, clock)  # retried, then final with peers
    assert (cycle["data_quality"], cycle["t6_outcome"], cycle["t6_rule"]) == (
        "provisional",
        "NO_TRADE",
        "R2",
    )
    assert cycle["risk_status"] is None  # never a candidate, never a risk proposal
    sync = _sync(cycle)
    assert sync[-1] == ("SKIPPED", "market_wide_unverified") and ("PASS", "recovered") not in sync
    last = json.loads(gates_named(cycle, se.HISTORY_SYNC_GATE)[-1]["detail"])
    assert last["provisional"] == [
        "closed_history_gap_market_wide_unverified",
        "gap_market_wide_unverified",
    ]
    diag = service_.diagnostics()
    assert diag["history_sync"]["provisional_market_wide_unverified"] == 1
    assert diag["history_sync"]["recovered_after_retry"] == 0
    assert diag["t4_verdicts"] == {"provisional": 1}


def test_conflicting_peers_keep_the_gap_symbol_specific(tmp_path, monkeypatch) -> None:
    peers = {"GBPUSD": [ONE_GAP], "USDJPY": [COMPLETE]}
    service_, clock, _ = _final_window(tmp_path, monkeypatch, peers=peers)
    cycle = run_to_end(service_, clock)
    assert cycle["data_quality"] == "rejected" and cycle["t6_rule"] == "R1"
    assert "gap_symbol_missing" in _t4(cycle)["detail"]


def test_a_mixed_rejection_completing_at_once_also_uses_peers(tmp_path, monkeypatch) -> None:
    service_, clock, broker = scheduler(tmp_path, monkeypatch, [SHORT_WITH_GAP])
    service_.run_once()
    cycle = only_cycle(service_)
    assert (cycle["status"], cycle["data_quality"]) == ("COMPLETED", "rejected")
    assert len(broker.peer_reads) == 2
    assert _sync(cycle) == [("SKIPPED", "not_retried_mixed")]
    assert "insufficient_history" in _t4(cycle)["detail"]


# ====================================================================== contention and failures
def test_a_deferred_peer_read_is_contention_retried_with_a_fresh_read(tmp_path, monkeypatch):
    busy = MarketUnavailable(BACKGROUND_DEFERRED, "the worker is busy")
    peers = {"GBPUSD": [busy, COMPLETE], "USDJPY": [COMPLETE]}
    service_, clock, broker = _final_window(tmp_path, monkeypatch, peers=peers)
    service_.run_once()
    cycle = only_cycle(service_)
    assert (cycle["status"], cycle["reason_code"]) == ("PENDING", "mt5_worker_busy")
    assert cycle["decision_id"] is None  # nothing recorded for the contended attempt
    assert next_attempt(service_) == clock["now"] + se.CONTENTION_RETRY
    assert broker.peers_read_at() == [("GBPUSD", FINAL)]  # no further read after a deferral
    clock["now"] = next_attempt(service_)
    final = run_to_end(service_, clock)
    assert (final["status"], final["data_quality"]) == ("COMPLETED", "rejected")
    second = FINAL + se.CONTENTION_RETRY
    assert broker.reads == [FINAL, second]  # the retry judged a fresh base read
    assert broker.peers_read_at() == [("GBPUSD", FINAL), ("GBPUSD", second), ("USDJPY", second)]
    assert "gap_symbol_missing" in _t4(final)["detail"]


def test_a_deferred_peer_read_at_the_deadline_skips_the_window(tmp_path, monkeypatch) -> None:
    busy = MarketUnavailable(BACKGROUND_DEFERRED, "the worker is busy")
    service_, clock, _ = scheduler(
        tmp_path, monkeypatch, [ONE_GAP], peers={"GBPUSD": [busy], "USDJPY": [COMPLETE]}
    )
    clock["now"] = DEADLINE - timedelta(seconds=3)  # a 5 s contention retry no longer fits
    service_.run_once()
    cycle = only_cycle(service_)
    assert (cycle["status"], cycle["reason_code"]) == ("SKIPPED", "mt5_worker_busy")
    assert cycle["decision_id"] is None


def test_a_worker_failure_on_a_peer_read_keeps_the_backoff(tmp_path, monkeypatch) -> None:
    failed = MarketUnavailable("timeout", "MT5 did not respond")
    peers = {"GBPUSD": [failed, COMPLETE], "USDJPY": [COMPLETE]}
    service_, clock, broker = scheduler(tmp_path, monkeypatch, [SHORT_WITH_GAP], peers=peers)
    service_.run_once()
    cycle = only_cycle(service_)
    assert (cycle["status"], cycle["reason_code"]) == ("PENDING", "worker_backoff")
    assert service_._pause_until == clock["now"] + se.FAILURE_PAUSE
    clock["now"] += timedelta(minutes=1)
    service_.run_once()  # paused: nothing read
    assert (len(broker.reads), len(broker.peer_reads)) == (1, 1)
    final = run_to_end(service_, clock)
    assert final["status"] == "COMPLETED" and len(broker.reads) == 2


def test_other_peer_failures_leave_the_gap_unknown(tmp_path, monkeypatch) -> None:
    peers = {
        "GBPUSD": [MarketUnavailable("symbol_unavailable", "not offered")],
        "USDJPY": [RuntimeError("unexpected")],
    }
    service_, clock, _ = _final_window(tmp_path, monkeypatch, peers=peers)
    cycle = run_to_end(service_, clock)
    assert (cycle["status"], cycle["data_quality"], cycle["t6_rule"]) == (
        "COMPLETED",
        "rejected",
        "R1",
    )
    assert "gap_unknown" in _t4(cycle)["detail"]
    assert _sync(cycle) == [("SKIPPED", "deadline_no_retry")]


def test_slow_peer_reads_cannot_get_a_stale_base_snapshot_accepted(tmp_path, monkeypatch):
    """Peers all missing would make the window provisional; reads slow enough to age the base
    snapshot past T2's 5 s limit leave it judged stale at the one evaluation time instead."""
    holder: dict = {}

    def slow(_symbol):
        holder["clock"]["now"] += timedelta(seconds=3)

    peers = {p: [ONE_GAP] for p in PEERS}
    service_, clock, broker = _final_window(tmp_path, monkeypatch, peers=peers, on_peer_read=slow)
    holder["clock"] = clock
    cycle = run_to_end(service_, clock)
    assert (cycle["status"], cycle["data_quality"]) == ("COMPLETED", "rejected")
    assert "snapshot_refused" in _t4(cycle)["detail"]  # the base aged past T2's limit
    assert (cycle["t6_outcome"], cycle["t6_rule"]) == ("NO_TRADE", "R1")
    assert cycle["risk_status"] is None
    assert broker.peers_read_at() == [
        ("GBPUSD", FINAL + timedelta(seconds=3)),
        ("USDJPY", FINAL + timedelta(seconds=6)),
    ]


def test_peers_that_would_accept_a_gap_window_fail_it_instead(tmp_path, monkeypatch) -> None:
    service_, clock, _ = _final_window(tmp_path, monkeypatch)
    accepted = envelope_for(COMPLETE)
    assert accepted["window_validation"]["verdict"]["state"] == "accepted"
    service_.analysis.analyse_background_with_peers = lambda *a, **k: copy.deepcopy(accepted)
    service_.run_once()
    cycle = only_cycle(service_)
    assert (cycle["status"], cycle["reason_code"]) == ("FAILED", "evaluation_error")
    assert cycle["decision_id"] is None and cycle["risk_status"] is None


# ====================================================================== the scheduled API
class Live:
    """Prepared snapshots per pair; ``errors`` raise instead (no MT5)."""

    def __init__(self, snapshots, errors=None):
        self.snapshots, self.errors, self.calls = snapshots, dict(errors or {}), []

    def snapshot(self, pair, timeframe, count):
        self.calls.append(pair)
        if pair in self.errors:
            raise self.errors[pair]
        return copy.deepcopy(self.snapshots[pair])


def _api(sources, decision=WED, errors=None, mutate=None):
    snaps, at = {}, None
    for pair, source in sources.items():
        snaps[pair], at = snap(pair, source, decision)
    if mutate:
        for pair, change in mutate.items():
            change(snaps[pair], at)
    live = Live(snaps, errors)
    return MarketAnalysisService(live, clock=lambda: at), live, snaps["EURUSD"]


def _gap(envelope):
    reasons = envelope["window_validation"]["dimensions"]["continuity"]["reasons"]
    return reasons[0]["gaps"][0]


def _not_evaluable(envelope):
    strategies = envelope["strategies"]
    assert strategies["status"] == "available"
    assert strategies["coordination"]["final"]["state"] == "NOT_EVALUABLE"
    for result in strategies["suite"]["results"].values():
        assert result["setup_status"] == "not_evaluable" and result["direction"] is None


@pytest.mark.parametrize("decision", [MON_SUMMER, MON_WINTER, CHRISTMAS])
def test_weekends_and_configured_holidays_read_no_peer(decision) -> None:
    full = bars("H1", decision, WINDOW + 5)
    service, live, base = _api({"EURUSD": full}, decision)
    assert service.analyse_background_with_peers("EURUSD", "H1", base) is None
    assert live.calls == []


def test_a_missing_sunday_reopen_candle_is_refined_by_peers() -> None:
    sunday_open = utc(2026, 6, 14, 21)
    service, live, base = _api(
        {
            "EURUSD": bars("H1", MON_SUMMER, WINDOW + 5, drop=[sunday_open]),
            "GBPUSD": bars("H1", MON_SUMMER, WINDOW + 5),
            "USDJPY": bars("H1", MON_SUMMER, WINDOW + 5),
        },
        MON_SUMMER,
    )
    envelope = service.analyse_background_with_peers("EURUSD", "H1", base)
    assert live.calls == ["GBPUSD", "USDJPY"]  # no new base read
    assert "gap_symbol_missing" in envelope["window_validation"]["reason_codes"]
    assert envelope["snapshot"]["snapshot_id"] == base["snapshot_id"]  # the same base snapshot
    assert envelope["result"]["decision"]["rule"] == "R1"
    _not_evaluable(envelope)


GOOD_FRIDAY = [utc(2026, 4, 3, h) for h in range(0, 21)]  # not in the configured calendar
EASTER_WED = utc(2026, 4, 8, 12)


def test_an_unconfigured_holiday_is_market_wide_at_best_never_a_closure() -> None:
    hole = bars("H1", EASTER_WED, WINDOW + 30, drop=GOOD_FRIDAY)  # enough history left
    service, _, base = _api({"EURUSD": hole, "GBPUSD": hole, "USDJPY": hole}, EASTER_WED)
    envelope = service.analyse_background_with_peers("EURUSD", "H1", base)
    assert envelope["window_validation"]["verdict"]["state"] == "provisional"
    assert not [
        r for r in envelope["window_validation"]["verdict"]["reasons"] if r["severity"] == "fail"
    ]
    assert envelope["result"]["decision"]["rule"] == "R2"
    assert _gap(envelope)["classification"] == "market_wide_unverified"
    _not_evaluable(envelope)


def test_peers_with_different_sessions_conflict_and_stay_rejected() -> None:
    hole = bars("H1", EASTER_WED, WINDOW + 30, drop=GOOD_FRIDAY)
    traded = bars("H1", EASTER_WED, WINDOW + 30)
    service, _, base = _api({"EURUSD": hole, "GBPUSD": hole, "USDJPY": traded}, EASTER_WED)
    envelope = service.analyse_background_with_peers("EURUSD", "H1", base)
    gap = _gap(envelope)
    assert (gap["classification"], gap["peer_agreement"]) == ("symbol_missing", "conflicting")
    assert envelope["window_validation"]["verdict"]["state"] == "rejected"
    fails = {
        r["code"]
        for r in envelope["window_validation"]["verdict"]["reasons"]
        if r["severity"] == "fail"
    }
    assert fails == {"gap_symbol_missing", "closed_history_gap"}  # rejected for the gap only
    _not_evaluable(envelope)


def _stale(s, at):
    s["bars"]["retrieved_at_utc"] = (at - timedelta(seconds=60)).isoformat()


def _incomplete(s, _at):
    for item in s["bars"]["items"]:
        item["closure"] = "clock_only"


def _invalid(s, _at):
    for item in s["bars"]["items"]:
        item["valid"] = False


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (_stale, "peer_snapshot_refused"),
        (_incomplete, "peer_no_usable_candles"),
        (_invalid, "peer_no_usable_candles"),
    ],
)
def test_unusable_peer_evidence_leaves_the_gap_unknown_on_the_scheduled_path(change, reason):
    hole = bars("H1", WED, WINDOW + 5, drop=[HOLE])
    full = bars("H1", WED, WINDOW + 5)
    service, _, base = _api(
        {"EURUSD": hole, "GBPUSD": full, "USDJPY": full},
        mutate={"GBPUSD": change, "USDJPY": change},
    )
    envelope = service.analyse_background_with_peers("EURUSD", "H1", base)
    assert "gap_unknown" in envelope["window_validation"]["reason_codes"]
    gap = _gap(envelope)
    assert gap["peer_status"] == "none_valid" and gap["peers_with_data"] == []
    assert gap["peers_rejected"] == {"GBPUSD": [reason], "USDJPY": [reason]}
    assert envelope["result"]["decision"]["rule"] == "R1"


def test_peer_evidence_is_judged_at_the_one_time_read_after_the_peer_reads(monkeypatch):
    hole = bars("H1", WED, WINDOW + 5, drop=[HOLE])
    full = bars("H1", WED, WINDOW + 5)
    service, live, base = _api({"EURUSD": hole, "GBPUSD": full, "USDJPY": full})
    times, order = [], []
    real_clock, real_evidence = service._clock, market_analysis.peer_evidence
    service._clock = lambda: (order.append("clock"), real_clock())[1]

    def spy(snapshot, **kw):
        times.append(kw["analysed_at"])
        return real_evidence(snapshot, **kw)

    monkeypatch.setattr(market_analysis, "peer_evidence", spy)
    real_snapshot = live.snapshot
    live.snapshot = lambda *a: (order.append("read"), real_snapshot(*a))[1]
    service.analyse_background_with_peers("EURUSD", "H1", base)
    assert order[:3] == ["read", "read", "clock"]  # analysed_at after the last peer read
    assert times == [real_clock(), real_clock()]  # both peers at that one time (future dropped)


def test_contention_propagates_on_the_scheduled_path_but_not_on_the_dashboard() -> None:
    hole = bars("H1", WED, WINDOW + 5, drop=[HOLE])
    full = bars("H1", WED, WINDOW + 5)
    sources = {"EURUSD": hole, "GBPUSD": full, "USDJPY": full}
    busy = {"GBPUSD": MarketUnavailable(BACKGROUND_DEFERRED, "busy")}
    service, live, base = _api(sources, errors=busy)
    with pytest.raises(MarketUnavailable):
        service.analyse_background_with_peers(
            "EURUSD", "H1", base, contention_codes=se.PEER_CONTENTION_CODES
        )
    assert live.calls == ["GBPUSD"]  # stopped at the deferral: no competing read
    dashboard, dlive, _ = _api(sources, errors=busy)
    envelope = dashboard.analyse("EURUSD", "H1")  # dashboard behaviour unchanged
    assert dlive.calls == ["EURUSD", "GBPUSD", "USDJPY"]
    assert "gap_symbol_missing" in envelope["window_validation"]["reason_codes"]
    assert _gap(envelope)["peers_rejected"]["GBPUSD"][-1] == "peer_read_failed:background_deferred"


def test_the_scheduled_api_checks_the_snapshot_key_and_timeframe() -> None:
    service, live, base = _api({"EURUSD": bars("H1", WED, WINDOW + 5, drop=[HOLE])})
    with pytest.raises(ValueError):
        service.analyse_background_with_peers("GBPUSD", "H1", base)
    with pytest.raises(ValueError):
        service.analyse_background_with_peers("EURUSD", "M15", base)
    assert live.calls == []


def test_the_refined_envelope_has_the_existing_shape_and_no_htf_requirement() -> None:
    hole = bars("H1", WED, WINDOW + 5, drop=[HOLE])
    full = bars("H1", WED, WINDOW + 5)
    service, _, base = _api({"EURUSD": hole, "GBPUSD": full, "USDJPY": full})
    refined = service.analyse_background_with_peers("EURUSD", "H1", base)
    plain = service.analyse("EURUSD", "H1")
    assert set(refined) == set(plain)  # the scheduled path adds no envelope keys
    # M15 (2026-12-03): the analysis service reads H4 context only for an M15 base; the shadow
    # path's H1/H4/D1 evaluations carry none, and the shadow scheduler itself uses no HTF code.
    assert refined["htf_context"] is None and plain["htf_context"] is None
    assert "M15" not in se.TIMEFRAMES  # the shadow scope is unchanged (H1/H4/D1)
    tree = ast.parse(Path(se.__file__).read_text(encoding="utf-8"))
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert (
        "johanna.intelligence.analysis.timeframes" not in imported
    )  # no HTF in the shadow scheduler
