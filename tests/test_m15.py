"""M15 as the primary analysis timeframe with H4 as context (2026-12-03).

ALL DATA HERE IS SYNTHETIC (``htf_fixtures``, ``risk_fixtures``): these tests prove software
behaviour -- gating, alignment, causality, fail-closed paths -- not market coverage, strategy
performance or the suitability of any parameter on M15. No MT5, broker, production data,
journal, dataset registration or historical replay is involved.

Scope (docs/JOHANNA_M15_IMPLEMENTATION.md):
- M15 passes the T5 gate and runs the unchanged T1-T6 pipeline and the four strategies with
  their unchanged rules and versions (parameters are candle counts and ATR multiples).
- H4 is read beside an M15 analysis and reported as ``htf_context`` (context only): it never
  changes the T6 decision, the strategy suite, the coordination or a risk proposal.
- H4 alignment follows design A1-A12: closed candles only, lag 0, no partial-session candle,
  a UTC-proven server clock; anything else is ``unavailable`` with reasons, never a default.
- Risk: one-candle entry validity (the existing convention) gives an M15 proposal a 15-minute
  expiry; a timeframe without a candle length is refused (fail closed).
- M5 and M1 stay unsupported.
"""

from __future__ import annotations

import copy
import dataclasses
from datetime import timedelta

import pytest
from htf_fixtures import UTC_CLOCK, WINDOW, bars, iso, snapshot_at, utc
from risk_fixtures import BUY_LEVEL, PINNED_AT, PRODUCTION_COSTS, bind_record, envelope, propose

import johanna.intelligence.market_analysis as market_analysis
from johanna.integrations.adapters.mt5 import ServerClock
from johanna.intelligence.analysis import engine
from johanna.intelligence.analysis import strategy_range as rr
from johanna.intelligence.analysis.decision import (
    capture_analysis,
    evaluate_market_snapshot_with_validation,
)
from johanna.intelligence.analysis.strategy_context import build_context
from johanna.intelligence.analysis.strategy_contract import NOT_APPLICABLE_STATUS
from johanna.intelligence.analysis.timeframes import HTF_NO_SNAPSHOT, HTF_PARTIAL_SESSION, HTF_STALE
from johanna.intelligence.market_analysis import MarketAnalysisService
from johanna.risk import risk_engine

WED_1215 = utc(2026, 6, 17, 12, 15)  # mid H4 candle: the newest closed H4 closed at 12:00
WED_1200 = utc(2026, 6, 17, 12, 0)  # M15 and H4 close together (A9: that H4 is usable)
MON_0200 = utc(2026, 6, 15, 2, 0)  # the newest closed H4 is Sunday's partial-session candle
T6_OUTCOMES = {"NO_TRADE", "MARKET_CONDITION", "TRADE_CANDIDATE"}
FINAL_STATES = {
    "NOT_EVALUABLE",
    "NO_CANDIDATE",
    "CONFLICT_NO_PREFERENCE",
    "CANDIDATES_TIED",
    "BELOW_ESTIMATED_MINIMUM",
    "CANDIDATE_FOR_PHASE4_REVIEW",
}


class Live:
    """Synthetic stand-in for LiveMarketService: historical snapshots at a decision time."""

    def __init__(
        self, decision, *, h4=None, fail_h4=None, server_clock=UTC_CLOCK, future=0, m15=None
    ) -> None:
        self.decision, self.h4, self.fail_h4 = decision, h4, fail_h4
        self.server_clock, self.future, self.m15 = server_clock, future, m15
        self.calls: list[tuple[str, str, int]] = []

    def snapshot(self, symbol, timeframe, count):
        self.calls.append((symbol, timeframe, count))
        if timeframe == "H4" and self.fail_h4 is not None:
            raise self.fail_h4
        source = self.h4 if timeframe == "H4" and self.h4 is not None else None
        if source is None:  # ``future``: candles after the decision close (never observable)
            source = bars(timeframe, self.decision, count + 5, extra_after=self.future)
        if timeframe == "M15" and self.m15 is not None:
            source = self.m15(source)  # a synthetic defect in the base window
        return snapshot_at(timeframe, source, self.decision)[0]


def analysed_at(decision):
    return snapshot_at("M15", bars("M15", decision, 10), decision)[1]


def analyse(decision, **live_kwargs):
    live = Live(decision, **live_kwargs)
    env = MarketAnalysisService(live, clock=lambda: analysed_at(decision)).analyse("EURUSD", "M15")
    return env, live


@pytest.fixture(scope="module")
def wed():
    return analyse(WED_1215)


def _without_htf(env):
    out = copy.deepcopy(env)
    out.pop("htf_context")
    for key in ("served_at_utc", "service"):
        out.pop(key, None)
    return out


# ====================================================================== A. gating
def test_m15_is_a_t6_timeframe_and_m5_m1_are_not() -> None:
    assert engine.SUPPORTED_TIMEFRAMES == ("M15", "H1", "H4", "D1")
    assert market_analysis.ANALYSIS_TIMEFRAMES == ("M15", "H1", "H4", "D1")
    assert market_analysis.HTF_CONTEXT == {"M15": "H4"}  # only M15 reads a context timeframe
    live = Live(WED_1215)
    for timeframe in ("M1", "M5"):
        with pytest.raises(ValueError):
            MarketAnalysisService(live, clock=lambda: analysed_at(WED_1215)).analyse(
                "EURUSD", timeframe
            )
    assert live.calls == []  # refused before any snapshot read


def test_risk_candle_lengths_cover_exactly_the_analysis_timeframes() -> None:
    assert risk_engine._TIMEFRAME_SECONDS == {"M15": 900, "H1": 3600, "H4": 14400, "D1": 86400}
    assert set(risk_engine._TIMEFRAME_SECONDS) == set(market_analysis.ANALYSIS_TIMEFRAMES)


# ====================================================================== B. T1-T6 on M15
def test_the_unchanged_pipeline_evaluates_an_m15_window() -> None:
    snap, at = snapshot_at("M15", bars("M15", WED_1215, WINDOW + 5), WED_1215)
    evaluated = evaluate_market_snapshot_with_validation(snap, analysed_at=at)
    result = evaluated["result"]
    assert result["timeframe"] == "M15"
    assert result["as_of_utc"] == "2026-06-17T12:15:00Z"  # the newest closed M15 candle
    assert result["decision"]["outcome"] in T6_OUTCOMES
    assert result["decision"]["actionable"] is False
    assert evaluated["validation"]["verdict"]["state"] == "accepted"


def test_m15_results_are_prefix_invariant_no_future_candle_is_read() -> None:
    """Future M15 candles (after the decision close) change nothing (no lookahead)."""
    plain = bars("M15", WED_1215, WINDOW + 5)
    future = bars("M15", WED_1215, WINDOW + 5, extra_after=12)
    assert len(future) == len(plain) + 12 and future[: len(plain)] == plain
    out = []
    for source in (plain, future):
        snap, at = snapshot_at("M15", source, WED_1215)
        out.append(evaluate_market_snapshot_with_validation(snap, analysed_at=at)["result"])
    assert out[0] == out[1]


# ====================================================================== C. service and H4
def test_an_m15_analysis_reads_the_base_then_h4_with_the_same_count(wed) -> None:
    env, live = wed
    count = live.calls[0][2]
    assert live.calls == [("EURUSD", "M15", count), ("EURUSD", "H4", count)]
    assert (env["symbol"], env["timeframe"]) == ("EURUSD", "M15")


def test_h4_context_is_available_aligned_closed_and_context_only(wed) -> None:
    env, _ = wed
    htf = env["htf_context"]
    assert htf["status"] == "available" and htf["reasons"] == []
    assert (htf["timeframe"], htf["base_timeframe"], htf["role"]) == ("H4", "M15", "context")
    assert htf["used_by_decisions"] is False
    assert htf["decision_time"] == env["result"]["as_of_utc"] == "2026-06-17T12:15:00Z"
    # the H4 08:00-12:00 candle closed at 12:00 <= 12:15; the 12:00-16:00 one is still open
    assert htf["alignment"]["selected_open_t"] == "2026-06-17T08:00:00Z"
    assert htf["alignment"]["selected_close_t"] == htf["as_of_utc"] == "2026-06-17T12:00:00Z"
    assert htf["alignment"]["lag_candles"] == 0
    assert htf["validation"]["verdict"] == "accepted"
    assert set(htf["states"]) == {
        "trend_regime",
        "directional_bias",
        "swing_structure",
        "trend_strength",
        "volatility",
        "momentum",
    }


def test_an_h4_candle_closing_with_the_m15_decision_is_used() -> None:
    env, _ = analyse(WED_1200)
    htf = env["htf_context"]
    assert htf["status"] == "available"
    assert htf["alignment"]["selected_close_t"] == "2026-06-17T12:00:00Z"


def test_future_h4_candles_never_change_the_context() -> None:
    plain = bars("H4", WED_1215, WINDOW + 5)
    future = bars("H4", WED_1215, WINDOW + 5, extra_after=6)
    a, _ = analyse(WED_1215, h4=plain)
    b, _ = analyse(WED_1215, h4=future)
    assert a["htf_context"] == b["htf_context"]


def test_h4_never_changes_the_decision_strategies_or_coordination(wed) -> None:
    env, _ = wed
    failed, _ = analyse(WED_1215, fail_h4=RuntimeError("synthetic H4 read failure"))
    assert failed["htf_context"]["status"] == "unavailable"
    assert _without_htf(failed) == _without_htf(env)


def test_an_h4_read_failure_is_unavailable_with_reasons() -> None:
    env, _ = analyse(WED_1215, fail_h4=RuntimeError("boom"))
    htf = env["htf_context"]
    assert htf["status"] == "unavailable" and htf["states"] is None
    assert htf["reasons"][0] == HTF_NO_SNAPSHOT
    assert htf["reasons"][1].startswith("htf_read_failed:")


def test_a_missing_newest_h4_candle_is_refused_not_replaced_by_an_older_one() -> None:
    """The newest expected H4 candle (08:00) is absent: the window behind the tick is refused
    by T4 (recency) before alignment, so no older H4 candle is ever used (lag 0 policy)."""
    source = bars("H4", WED_1215, WINDOW + 5)
    assert source[-1]["t"] == "2026-06-17T08:00:00Z"
    env, _ = analyse(WED_1215, h4=source[:-1])
    htf = env["htf_context"]
    assert htf["status"] == "unavailable" and htf["states"] is None and htf["as_of_utc"] is None
    assert htf["reasons"]  # explicit reasons, never a default direction


def test_a_lagging_h4_selection_is_reported_stale(monkeypatch) -> None:
    """The service-level lag rule: an available view whose selected H4 candle is not the
    newest the calendar expects is refused with HTF_STALE (synthetic view, real rule)."""
    real = market_analysis.build_timeframe_view

    def lagging(*args, **kwargs):
        view = real(*args, **kwargs)
        assert view.status == "available"
        alignment = dict(view.alignment, lag_candles=1)
        return dataclasses.replace(view, alignment=alignment)

    monkeypatch.setattr(market_analysis, "build_timeframe_view", lagging)
    env, _ = analyse(WED_1215)
    htf = env["htf_context"]
    assert htf["status"] == "unavailable" and htf["states"] is None
    assert HTF_STALE in htf["reasons"]


def test_a_partial_session_h4_candle_is_refused() -> None:
    env, _ = analyse(MON_0200)
    htf = env["htf_context"]
    assert htf["status"] == "unavailable" and htf["states"] is None
    assert HTF_PARTIAL_SESSION in htf["reasons"]


@pytest.mark.parametrize(
    "server_clock", [None, ServerClock("Europe/Athens")], ids=["no_clock", "non_utc"]
)
def test_an_unproven_server_clock_fails_closed(server_clock) -> None:
    env, _ = analyse(WED_1215, server_clock=server_clock)
    htf = env["htf_context"]
    assert htf["status"] == "unavailable" and htf["states"] is None
    assert htf["reasons"] and htf["reasons"][0].startswith("htf_relation_unproven")


def test_other_timeframes_read_no_context() -> None:
    for timeframe in ("H1", "H4", "D1"):
        assert timeframe not in market_analysis.HTF_CONTEXT


# ====================================================================== D. strategies
def test_all_four_strategies_and_the_coordinator_run_on_the_m15_context(wed) -> None:
    env, _ = wed
    suite = env["strategies"]["suite"]
    assert suite["timeframe"] == "M15" and suite["as_of_utc"] == "2026-06-17T12:15:00Z"
    assert suite["context_available"] is True
    assert suite["order"] == [
        "trend_continuation",
        "breakout_retest",
        "range_reversal",
        "liquidity_sweep_reversal",
    ]
    assert set(suite["results"]) == set(suite["order"])
    coordination = env["strategies"]["coordination"]
    assert coordination["final"]["state"] in FINAL_STATES
    assert [s["strategy_id"] for s in coordination["strategies"]] == suite["order"]


def test_strategy_versions_are_unchanged_by_m15(wed) -> None:
    """No version bump: the rules are unchanged; the timeframe is part of the context."""
    env, _ = wed
    versions = {
        sid: r.get("strategy_version") for sid, r in env["strategies"]["suite"]["results"].items()
    }
    assert versions["range_reversal"] == 3  # the registered version (v2 stays reproducible)
    for sid, version in versions.items():
        assert isinstance(version, int) and version >= 1, sid


def test_outcomes_stay_distinct_on_m15(wed) -> None:
    env, _ = wed
    statuses = {r.get("setup_status") for r in env["strategies"]["suite"]["results"].values()}
    allowed = {"qualified", "not_qualified", NOT_APPLICABLE_STATUS, "not_evaluable"}
    assert statuses <= allowed


DECISIONS = [
    utc(2026, 6, 17, 12, 15),  # mid H4 candle
    utc(2026, 6, 17, 12, 45),  # last M15 of the H4 candle that is still open
    utc(2026, 6, 17, 16, 0),  # M15 and H4 close together
    utc(2026, 6, 19, 20, 30),  # Friday evening, near the weekly close
]


def _decisions(env):
    return {key: env[key] for key in ("result", "strategies", "htf_context", "window_validation")}


@pytest.mark.parametrize("decision", DECISIONS, ids=lambda d: d.strftime("%a%H%M"))
def test_future_candles_change_no_strategy_or_coordination_outcome(decision) -> None:
    """Prefix invariance through all four strategies and the coordinator: appending later M15
    and H4 candles (unobservable at the decision close) changes nothing."""
    plain, _ = analyse(decision)
    future, _ = analyse(decision, future=24)
    assert _decisions(plain) == _decisions(future)
    assert plain["result"]["as_of_utc"] == iso(decision)


def test_repeated_m15_evaluations_are_deterministic(wed) -> None:
    again, _ = analyse(WED_1215)
    assert _decisions(again) == _decisions(wed[0])


def _shorten(source):
    return source[-400:]  # fewer candles than the pipeline requires


def _duplicate(source):
    return source[:-30] + [source[-30]] + source[-30:]


def _misalign(source):
    out = [dict(c) for c in source]
    t = out[-10]["t"]
    out[-10]["t"] = t[:14] + "07" + t[16:]  # an open time off the M15 grid
    return out


def _drop_one(source):
    return source[:-10] + source[-9:]  # a missing candle inside an open session


@pytest.mark.parametrize(
    ("defect", "rule"),
    [(_shorten, "R1"), (_duplicate, "R2"), (_misalign, "R1"), (_drop_one, "R1")],
    ids=["missing_history", "duplicated", "misaligned", "gap"],
)
def test_defective_m15_windows_fail_closed_in_every_strategy(defect, rule) -> None:
    env, _ = analyse(WED_1215, m15=defect)
    assert env["result"]["decision"]["outcome"] == "NO_TRADE"
    assert env["result"]["decision"]["rule"] == rule
    results = env["strategies"]["suite"]["results"]
    assert {r["setup_status"] for r in results.values()} == {"not_evaluable"}
    # NOT_EVALUABLE, not a rejection and not a qualified opportunity
    assert env["strategies"]["coordination"]["final"]["state"] == "NOT_EVALUABLE"


def test_range_reversal_v2_and_v3_coexist_on_an_m15_context() -> None:
    """v3 is registered; v2 stays reproducible for its historical records (identity kept)."""
    snap, at = snapshot_at("M15", bars("M15", WED_1215, WINDOW + 5), WED_1215)
    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(snap, analysed_at=at)
    ctx = build_context(evaluated["result"], cap.get("t6"), cap.get("analysis"))
    assert ctx.timeframe == "M15"
    v2, v3 = rr.evaluate(ctx, version=2), rr.evaluate(ctx)
    assert (v2["strategy_version"], v3["strategy_version"]) == (2, 3)
    assert v2["strategy_id"] == v3["strategy_id"] == "range_reversal"
    for bad in (1, 4, 3.0, True, "3"):
        with pytest.raises(ValueError):
            rr.evaluate(ctx, version=bad)


# ====================================================================== E. risk
def _m15_envelope(at):
    env = envelope(level=BUY_LEVEL, evaluated_at=at)
    as_of = iso(at.replace(second=0, microsecond=0))
    env["timeframe"] = env["result"]["timeframe"] = "M15"
    env["result"]["as_of_utc"] = as_of
    suite = env["strategies"]["suite"]
    suite["timeframe"], suite["as_of_utc"] = "M15", as_of
    for record in suite["results"].values():
        # Gate9: the records are bound to the re-labelled analysis (time and timeframe), as
        # Phase 4 now requires; the context id and the strategies' decisions are unchanged
        bind_record(record, as_of_utc=as_of, timeframe="M15")
    return env


def test_an_m15_proposal_expires_at_the_next_m15_close() -> None:
    out = propose(env=_m15_envelope(PINNED_AT), timeframe="M15", at=PINNED_AT)
    assert out["status"] == "APPROVED_FOR_MANUAL_REVIEW"
    as_of = PINNED_AT.replace(second=0, microsecond=0)
    assert out["proposal"]["valid_until_utc"] == iso(as_of + timedelta(minutes=15))
    assert out["costs"]["terms"]["holding"]["timeframe"] == "M15"


def test_m15_with_production_cost_terms_is_never_approved() -> None:
    """No holding-period assumption exists for M15 (none is invented): the net reward:risk is
    unverified, exactly as for H1 today, so the proposal cannot be approved (fail closed)."""
    out = propose(
        env=_m15_envelope(PINNED_AT), timeframe="M15", at=PINNED_AT, costs=PRODUCTION_COSTS
    )
    assert out["status"] != "APPROVED_FOR_MANUAL_REVIEW"
    assert out["costs"]["terms"]["holding"]["status"] == "MISSING"
    assert "net_reward_risk" in [u.get("id") for u in out["unverified"]]


@pytest.mark.parametrize("timeframe", ["M5", "M1", "M30"])
def test_a_timeframe_without_a_candle_length_is_refused(timeframe) -> None:
    out = propose(env=_m15_envelope(PINNED_AT), timeframe=timeframe, at=PINNED_AT)
    assert out["status"] == "REJECTED"
    assert [r["id"] for r in out["rejection_reasons"]] == ["analysis_timeframe"]
    assert out["proposal"] is None
