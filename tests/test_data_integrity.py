"""Phase 2 (5 Dec task): stale data, incomplete history and timeframe alignment, end to end.

The component rules already have their own tests (T2 ``test_snapshot`` / ``test_t6_freshness``,
T3/T4 ``test_window_validation`` / ``test_recency`` / ``test_sessions_continuity``, HTF
``test_htf_context``, peers ``test_peer_continuity``). This module checks the **pipeline as a
whole** -- T2 -> T4 -> T5/T6 -> the four strategies -> the coordinator, the dashboard and the
scheduled service paths, peer evidence and the HTF accessors -- at exact boundaries, and that
unreliable data always ends fail closed: NO_TRADE (R1, or R2 for a provisional window), every
strategy ``not_evaluable`` with no direction, coordinator ``NOT_EVALUABLE``.

Expected values are fixed here independently of the implementation (the T2 age limit of 5 s,
the 661-candle T6 window, the UTC grid). Synthetic data only: software behaviour, not market
coverage.
"""

from __future__ import annotations

import copy
import dataclasses
from datetime import datetime, timedelta, timezone

import pytest
from htf_fixtures import UTC_CLOCK, bars, iso, snapshot_at, utc

import johanna.intelligence.analysis.strategy_interface as si
from johanna.intelligence.analysis.continuity import peer_evidence
from johanna.intelligence.analysis.decision import (
    capture_analysis,
    evaluate_market_snapshot_with_validation,
)
from johanna.intelligence.analysis.features import required_candles
from johanna.intelligence.analysis.snapshot import DEFAULT_LIMITS
from johanna.intelligence.analysis.strategies import evaluate_strategies
from johanna.intelligence.analysis.strategy_context import build_context
from johanna.intelligence.analysis.strategy_contract import NOT_EVALUABLE, STRATEGY_IDS
from johanna.intelligence.analysis.timeframes import (
    HTF_ALIGNMENT_INVALID,
    HTF_STALE,
    TimeframeRequirement,
    build_multi_timeframe_context,
    build_timeframe_view,
    check_requirements,
    htf_closed_by,
    htf_state,
    is_unavailable,
    multi_timeframe_context_id,
)
from johanna.intelligence.market_analysis import MarketAnalysisService
from johanna.intelligence.strategy_coordination import coordinate

AGE_LIMIT = 5.0  # T2 max snapshot age (seconds): one dashboard refresh interval
WINDOW = 661  # T6 closed-candle requirement (EMA200 warm-up chain)
WED = utc(2026, 6, 17, 12)  # mid-week H1 decision time; H1 and H4 close together
HOLE = utc(2026, 6, 16, 9)  # a mid-week H1 slot
FULL = bars("H1", WED, WINDOW + 5)
PLUS2 = timezone(timedelta(hours=2))
MINUS5 = timezone(timedelta(hours=-5))
FAIL_RULES = ("R1", "R2")


def _parse(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def run(snap, at, peers=None):
    """The real single-timeframe pipeline plus the four strategies and the coordinator."""
    with capture_analysis() as cap:
        ev = evaluate_market_snapshot_with_validation(
            snap, analysed_at=at, **({"peers": peers} if peers else {})
        )
    result = ev["result"] or {}
    suite = evaluate_strategies(result, cap.get("t6"), cap.get("analysis"))
    validation = ev["validation"] or {}
    return {
        "state": (validation.get("verdict") or {}).get("state"),
        "codes": [r.get("code") for r in (validation.get("verdict") or {}).get("reasons") or []],
        "window": list(((validation.get("window") or {}).get("candles")) or []),
        "outcome": (result.get("decision") or {}).get("outcome"),
        "rule": (result.get("decision") or {}).get("rule"),
        "suite": suite,
        "final": coordinate(suite)["final"]["state"],
    }


def assert_fail_closed(out, *, rules=FAIL_RULES):
    assert out["state"] != "accepted"
    assert out["outcome"] == "NO_TRADE" and out["rule"] in rules
    assert out["suite"]["context_available"] is False
    assert set(out["suite"]["results"]) == set(STRATEGY_IDS)  # all four, none dropped
    for sid, r in out["suite"]["results"].items():
        assert r["setup_status"] == NOT_EVALUABLE, sid
        assert r["direction"] is None and r.get("candidate") is None, sid
    assert out["final"] == "NOT_EVALUABLE"


def assert_usable(out):
    assert out["state"] == "accepted" and out["rule"] not in FAIL_RULES
    assert out["suite"]["context_available"] is True
    assert all(r["setup_status"] != NOT_EVALUABLE for r in out["suite"]["results"].values())


def base(source=FULL, decision=WED, timeframe="H1"):
    snap, at = snapshot_at(timeframe, source, decision)
    return snap, at, _parse(snap["bars"]["retrieved_at_utc"])


# ====================================================================== 1. stale data (T2)
def test_the_pinned_limits_are_the_ones_the_pipeline_uses() -> None:
    assert DEFAULT_LIMITS.max_snapshot_age_seconds == AGE_LIMIT
    assert required_candles() == WINDOW


@pytest.mark.parametrize("age", [0.0, 2.5, AGE_LIMIT])
def test_data_inside_or_exactly_at_the_freshness_limit_is_current(age) -> None:
    snap, _, read = base()
    assert_usable(run(snap, read + timedelta(seconds=age)))


@pytest.mark.parametrize("age", [AGE_LIMIT + 0.001, 6.0, 3600.0])
def test_data_beyond_the_freshness_limit_is_never_current(age) -> None:
    snap, _, read = base()
    out = run(snap, read + timedelta(seconds=age))
    assert "snapshot_refused" in out["codes"]
    assert_fail_closed(out, rules=("R1",))


def test_an_evaluation_before_the_data_was_retrieved_is_refused() -> None:
    """Data 'from the future' relative to the analysis time (delayed clock) is not current."""
    snap, _, read = base()
    assert_fail_closed(run(snap, read - timedelta(milliseconds=1)), rules=("R1",))


@pytest.mark.parametrize("zone", [PLUS2, MINUS5])
def test_freshness_is_judged_on_the_instant_not_the_timezone(zone) -> None:
    snap, at, read = base()
    for moment in (at, read + timedelta(seconds=AGE_LIMIT + 0.001)):
        utc_out, local_out = run(snap, moment), run(snap, moment.astimezone(zone))
        assert (local_out["state"], local_out["rule"]) == (utc_out["state"], utc_out["rule"])
        assert local_out["final"] == utc_out["final"]


def test_a_naive_analysis_time_is_refused() -> None:
    """A time without a zone has no instant to judge freshness against: R1, never a guess."""
    snap, at, _ = base()
    assert_fail_closed(run(snap, at.replace(tzinfo=None)), rules=("R1",))


@pytest.mark.parametrize(
    "breaks",
    [
        lambda s: s["bars"].__setitem__("retrieved_at_utc", None),
        lambda s: s["bars"].__setitem__("retrieved_at_utc", "not-a-time"),
        lambda s: s.__setitem__("tick", None),
        lambda s: s["tick"].__setitem__("retrieved_at_utc", None),
    ],
    ids=["no_bars_time", "garbled_bars_time", "no_tick", "no_tick_time"],
)
def test_unverifiable_freshness_fails_closed(breaks) -> None:
    snap, at, _ = base()
    broken = copy.deepcopy(snap)
    breaks(broken)
    assert_fail_closed(run(broken, at), rules=("R1",))


def test_a_future_dated_closed_candle_rejects_the_window() -> None:
    snap, at, _ = base()
    future = copy.deepcopy(snap)
    last = copy.deepcopy(future["bars"]["items"][-1])
    last["t"] = iso(_parse(last["t"]) + timedelta(hours=1))  # closes after the analysis time
    future["bars"]["items"].append(last)
    future["bars"]["count"] = len(future["bars"]["items"])
    out = run(future, at)
    assert last["t"] not in out["window"] or out["state"] != "accepted"
    assert_fail_closed(out)


def test_a_conflicting_duplicate_timestamp_fails_closed() -> None:
    snap, at, _ = base()
    dup = copy.deepcopy(snap)
    twin = copy.deepcopy(dup["bars"]["items"][-10])
    twin["c"] = round(twin["c"] + 0.001, 5)  # same slot, different price
    dup["bars"]["items"].insert(-9, twin)
    dup["bars"]["count"] = len(dup["bars"]["items"])
    assert_fail_closed(run(dup, at))


def test_a_non_canonical_utc_offset_timestamp_still_ends_fail_closed() -> None:
    """Finding (not changed): T4 normalises '+02:00' to the same UTC instant and accepts the
    window, but T6 provenance check P9 cannot find that candle's text in the snapshot and
    refuses (R1). The live T1 builder always emits '...Z'; the end result is fail closed."""
    snap, at, _ = base()
    shifted = copy.deepcopy(snap)
    item = shifted["bars"]["items"][-5]
    item["t"] = _parse(item["t"]).astimezone(PLUS2).isoformat()
    out = run(shifted, at)
    assert out["outcome"] == "NO_TRADE" and out["rule"] == "R1"
    assert all(r["direction"] is None for r in out["suite"]["results"].values())
    assert out["final"] == "NOT_EVALUABLE"


class _Live:
    """Serves prepared snapshots; ``on_read`` runs before each read (e.g. a slow read)."""

    def __init__(self, snaps, on_read=None):
        self.snaps, self.on_read, self.calls = snaps, on_read, []

    def snapshot(self, pair, timeframe, count):
        self.calls.append(pair)
        if self.on_read:
            self.on_read(pair)
        return copy.deepcopy(self.snaps[pair])


@pytest.mark.parametrize(("age", "current"), [(AGE_LIMIT, True), (AGE_LIMIT + 0.001, False)])
def test_both_service_paths_judge_freshness_at_their_one_analysis_time(age, current) -> None:
    snap, _, read = base()
    for background in (False, True):
        service = MarketAnalysisService(
            _Live({"EURUSD": snap}), clock=lambda: read + timedelta(seconds=age)
        )
        env = (
            service.analyse_background("EURUSD", "H1")[0]
            if background
            else service.analyse("EURUSD", "H1")
        )
        state = env["window_validation"]["verdict"]["state"]
        coordination = env["strategies"]["coordination"]["final"]["state"]
        assert (state == "accepted") is current, background
        if not current:
            assert env["result"]["decision"]["rule"] == "R1"
            assert coordination == "NOT_EVALUABLE"


def test_a_slow_peer_read_cannot_get_a_stale_base_accepted_on_the_dashboard_path() -> None:
    hole = bars("H1", WED, WINDOW + 5, drop=[HOLE])
    snaps = {}
    for pair in ("EURUSD", "GBPUSD", "USDJPY"):
        s, at = snapshot_at("H1", hole, WED)
        s["symbol"] = pair
        snaps[pair] = s
    clock = {"now": at}

    def fast_service(on_read=None):
        live = _Live(snaps, on_read)
        return MarketAnalysisService(live, clock=lambda: clock["now"]), live

    fast, _ = fast_service()
    assert fast.analyse("EURUSD", "H1")["window_validation"]["verdict"]["state"] == "provisional"

    def slow(_pair):
        if _pair != "EURUSD":
            clock["now"] += timedelta(seconds=3)

    slow_service, live = fast_service(slow)
    env = slow_service.analyse("EURUSD", "H1")
    assert live.calls == ["EURUSD", "GBPUSD", "USDJPY"]
    assert env["window_validation"]["verdict"]["state"] == "rejected"
    assert "snapshot_refused" in env["window_validation"]["reason_codes"]
    assert env["strategies"]["coordination"]["final"]["state"] == "NOT_EVALUABLE"


@pytest.mark.parametrize(("age", "usable"), [(AGE_LIMIT, True), (AGE_LIMIT + 0.001, False)])
def test_peer_evidence_freshness_boundary(age, usable) -> None:
    peer, _ = snapshot_at("H1", FULL, WED)
    peer["symbol"] = "GBPUSD"
    at = _parse(peer["bars"]["retrieved_at_utc"]) + timedelta(seconds=age)
    record = peer_evidence(
        peer, symbol="GBPUSD", timeframe="H1", analysed_at=at, evaluated_symbol="EURUSD"
    )
    assert record["usable"] is usable
    if not usable:
        assert record["reasons"] == ["peer_snapshot_refused"]


def test_stale_peer_evidence_cannot_resolve_an_unexplained_gap() -> None:
    snap, at, _ = snapshot_at("H1", bars("H1", WED, WINDOW + 5, drop=[HOLE]), WED) + (None,)
    peer, _ = snapshot_at("H1", FULL, WED)
    peer["symbol"] = "GBPUSD"
    fresh = peer_evidence(
        peer, symbol="GBPUSD", timeframe="H1", analysed_at=at, evaluated_symbol="EURUSD"
    )
    stale = peer_evidence(
        peer,
        symbol="GBPUSD",
        timeframe="H1",
        analysed_at=at + timedelta(seconds=10),
        evaluated_symbol="EURUSD",
    )
    assert "gap_symbol_missing" in run(snap, at, {"GBPUSD": fresh})["codes"]
    out = run(snap, at, {"GBPUSD": stale})
    assert "gap_unknown" in out["codes"] and "gap_symbol_missing" not in out["codes"]
    assert_fail_closed(out, rules=("R1",))


# ====================================================================== 2. incomplete history
@pytest.mark.parametrize(("count", "enough"), [(WINDOW, True), (WINDOW - 1, False)])
def test_indicator_warm_up_boundary(count, enough) -> None:
    out = run(*base(bars("H1", WED, count))[:2])
    if enough:
        assert_usable(out)
    else:
        assert "insufficient_history" in out["codes"]
        assert_fail_closed(out, rules=("R1",))


@pytest.mark.parametrize("count", [0, 1, 50])
def test_empty_or_partially_populated_history_fails_closed(count) -> None:
    out = run(*base(bars("H1", WED, count) if count else [])[:2])
    assert_fail_closed(out, rules=("R1",))


@pytest.mark.parametrize(
    "position",
    [-WINDOW, -330, -2],  # first candle of the window, the middle, the newest but one
    ids=["initial", "intermediate", "recent"],
)
def test_a_missing_candle_anywhere_in_the_window_fails_closed(position) -> None:
    slot = _parse(FULL[position]["t"])
    out = run(*base(bars("H1", WED, WINDOW + 5, drop=[slot]))[:2])
    assert "gap_unknown" in out["codes"]
    assert iso(slot) not in out["window"]  # never filled with an invented candle
    assert_fail_closed(out, rules=("R1",))


def test_missing_newest_candles_are_behind_the_tick_not_silently_older_history() -> None:
    snap, at, _ = base()
    behind = copy.deepcopy(snap)
    del behind["bars"]["items"][-2:]  # the two newest closed candles never arrived
    behind["bars"]["count"] = len(behind["bars"]["items"])
    out = run(behind, at)
    assert "closed_history_behind_tick" in out["codes"]
    assert_fail_closed(out, rules=("R1",))


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"closure": "clock_only"}, None),
        ({"closure": "unknown"}, None),
        ({"valid": False, "issues": ["high_below_open_close_or_low"]}, "invalid_ohlc"),
        # regression (defect corrected in T4): an inconsistent T1 quality record
        ({"valid": False, "issues": []}, "quality_unknown"),
        ({"valid": False, "issues": ["high_below_low"]}, "quality_unknown"),
        ({"valid": True, "issues": ["unrecognised_issue"]}, "quality_unknown"),
    ],
    ids=["clock_only", "unknown_closure", "invalid_price", "invalid_no_code", "unknown_code",
         "unknown_code_marked_valid"],
)  # fmt: skip
def test_unobservable_or_invalid_candle_slots_never_count_as_history(change, code) -> None:
    snap, at, _ = base()
    bad = copy.deepcopy(snap)
    bad["bars"]["items"][-20].update(change)
    out = run(bad, at)
    if code:
        assert code in out["codes"]
    assert_fail_closed(out)


def test_timestamp_only_issues_are_not_mistaken_for_unknown_quality() -> None:
    """The T4 correction must not catch T1's legitimate timestamp flags: an identical
    duplicate (``valid: False`` with ``duplicate_timestamp`` only) stays a timestamp matter."""
    snap, at, _ = base()
    flagged = copy.deepcopy(snap)
    item = flagged["bars"]["items"][-20]
    item["valid"], item["issues"] = False, ["duplicate_timestamp"]
    assert "quality_unknown" not in run(flagged, at)["codes"]


MON_SUMMER = utc(2026, 6, 15, 12)
MON_WINTER = utc(2026, 11, 30, 12)
CHRISTMAS = utc(2026, 12, 28, 12)


@pytest.mark.parametrize("decision", [MON_SUMMER, MON_WINTER, CHRISTMAS])
def test_weekends_partial_sundays_and_configured_holidays_are_not_incomplete(decision) -> None:
    source = bars("H1", decision, WINDOW + 5)
    sunday_partial = [c["t"] for c in source if _parse(c["t"]).weekday() == 6]
    assert sunday_partial  # the partial Sunday session candles are present and required
    assert_usable(run(*base(source, decision)[:2]))


def test_a_missing_sunday_reopen_candle_is_incomplete_not_a_closure() -> None:
    reopen = utc(2026, 6, 14, 21)
    out = run(*base(bars("H1", MON_SUMMER, WINDOW + 5, drop=[reopen]), MON_SUMMER)[:2])
    assert "gap_unknown" in out["codes"]
    assert_fail_closed(out, rules=("R1",))


GOOD_FRIDAY = [utc(2026, 4, 3, h) for h in range(0, 21)]  # not in the configured calendar
EASTER_WED = utc(2026, 4, 8, 12)


def test_an_unconfigured_holiday_is_incomplete_history_or_at_best_market_wide() -> None:
    hole = bars("H1", EASTER_WED, WINDOW + 30, drop=GOOD_FRIDAY)
    snap, at, _ = base(hole, EASTER_WED)
    alone = run(snap, at)
    assert "gap_unknown" in alone["codes"]
    assert_fail_closed(alone, rules=("R1",))
    peers = {}
    for pair in ("GBPUSD", "USDJPY"):
        p, _ = snapshot_at("H1", hole, EASTER_WED)
        p["symbol"] = pair
        peers[pair] = peer_evidence(
            p, symbol=pair, timeframe="H1", analysed_at=at, evaluated_symbol="EURUSD"
        )
    market_wide = run(snap, at, peers)
    assert market_wide["state"] == "provisional"  # verified only as market-wide, never closed
    assert_fail_closed(market_wide, rules=("R2",))


def test_missing_peer_history_leaves_the_gap_unknown() -> None:
    snap, at, _ = base(bars("H1", WED, WINDOW + 5, drop=[HOLE]))
    empty, _ = snapshot_at("H1", [], WED)
    empty["symbol"] = "GBPUSD"
    record = peer_evidence(
        empty, symbol="GBPUSD", timeframe="H1", analysed_at=at, evaluated_symbol="EURUSD"
    )
    assert record["usable"] is False
    out = run(snap, at, {"GBPUSD": record})
    assert "gap_unknown" in out["codes"]
    assert_fail_closed(out, rules=("R1",))


def test_peer_candles_never_fill_the_evaluated_instruments_missing_slot() -> None:
    snap, at, _ = base(bars("H1", WED, WINDOW + 5, drop=[HOLE]))
    peer, _ = snapshot_at("H1", FULL, WED)
    peer["symbol"] = "GBPUSD"
    record = peer_evidence(
        peer, symbol="GBPUSD", timeframe="H1", analysed_at=at, evaluated_symbol="EURUSD"
    )
    assert iso(HOLE) in record["times"]  # the peer does have the slot ...
    out = run(snap, at, {"GBPUSD": record})
    assert iso(HOLE) not in out["window"]  # ... and it is never used as ours
    assert "gap_symbol_missing" in out["codes"]
    assert_fail_closed(out, rules=("R1",))


@pytest.mark.parametrize(("timeframe", "decision"), [("H4", WED), ("D1", utc(2026, 6, 17))])
def test_incomplete_history_at_higher_timeframe_boundaries_fails_closed(timeframe, decision):
    source = bars(timeframe, decision, WINDOW + 5)
    boundary = _parse(source[-3]["t"])  # an H4 / D1 candle boundary inside the window
    holed = bars(timeframe, decision, WINDOW + 5, drop=[boundary])
    out = run(*base(holed, decision, timeframe)[:2])
    assert "gap_unknown" in out["codes"]
    assert_fail_closed(out, rules=("R1",))


# ====================================================================== 3. timeframe alignment
def _view(timeframe, decision, source=None, *, analysed_at=None, mutate=None):
    source = bars(timeframe, decision, WINDOW + 5) if source is None else source
    snap, at = snapshot_at(timeframe, source, decision)
    if mutate:
        mutate(snap)
    return build_timeframe_view(
        snap,
        base_timeframe="H1",
        decision_time=decision,
        analysed_at=at if analysed_at is None else analysed_at,
        required_count=WINDOW,
        server_clock=UTC_CLOCK,
    ), at


def _req(timeframe="H4", lag=0, role="gate"):
    return TimeframeRequirement("H1", timeframe, role, ("conditions.trend_regime",), lag)


def _mctx(decision, views, requirements, at):
    snap, base_at = snapshot_at("H1", bars("H1", decision, WINDOW + 5), decision)
    with capture_analysis() as cap:
        ev = evaluate_market_snapshot_with_validation(snap, analysed_at=base_at)
    ctx = build_context(ev["result"], cap.get("t6"), cap.get("analysis"))
    return build_multi_timeframe_context(ctx, views, requirements, analysed_at=at), ctx, ev


def test_simultaneous_h1_h4_and_d1_closures_select_the_candles_closing_at_decision_time():
    midnight = utc(2026, 6, 17)  # Wednesday 00:00 UTC: H1, H4 and D1 all close here
    for timeframe in ("H4", "D1"):
        view, _ = _view(timeframe, midnight)
        assert view.available, (timeframe, view.reasons)
        assert view.alignment["selected_close_t"] == iso(midnight)
        assert view.alignment["lag_candles"] == 0


def test_the_htf_candle_containing_the_decision_time_is_never_selected() -> None:
    thirteen = utc(2026, 6, 17, 13)  # inside the 12:00-16:00 H4 candle
    view, _ = _view("H4", thirteen)
    assert view.available
    assert view.alignment["selected_close_t"] == iso(utc(2026, 6, 17, 12))


def test_a_decision_time_in_another_timezone_is_the_same_instant_and_the_same_view() -> None:
    utc_view, at = _view("H4", WED)
    local_view, _ = _view("H4", WED.astimezone(PLUS2), analysed_at=at.astimezone(MINUS5))
    assert local_view.status == utc_view.status == "available"
    assert local_view.alignment == utc_view.alignment


@pytest.mark.parametrize(("extra", "available"), [(0.0, True), (4.6, True), (4.601, False)])
def test_htf_snapshot_freshness_uses_the_same_limit_at_the_shared_analysis_time(extra, available):
    snap, at = snapshot_at("H4", bars("H4", WED, WINDOW + 5), WED)
    read = _parse(snap["bars"]["retrieved_at_utc"])
    assert at - read == timedelta(seconds=0.4)  # so extra 4.6 s is exactly the 5 s limit
    view = build_timeframe_view(
        snap,
        base_timeframe="H1",
        decision_time=WED,
        analysed_at=at + timedelta(seconds=extra),
        required_count=WINDOW,
        server_clock=UTC_CLOCK,
    )
    assert view.available is available
    if not available:
        assert "snapshot_refused" in view.reasons


def test_a_stale_htf_snapshot_cannot_satisfy_a_gate_and_only_cautions_as_context() -> None:
    stale, at = _view("H4", WED, analysed_at=None)
    stale, _ = _view("H4", WED, analysed_at=at + timedelta(minutes=5))
    assert not stale.available
    later = at + timedelta(minutes=5)
    gate, ctx, _ = _mctx(WED, [stale], {"breakout_retest": (_req(),)}, later)
    check = check_requirements(gate, "breakout_retest", (_req(),), ctx)
    assert check.blocking and not check.cautions
    assert is_unavailable(htf_state(gate, "breakout_retest", "H4", "conditions.trend_regime"))
    context, ctx2, _ = _mctx(WED, [stale], {"breakout_retest": (_req(role="context"),)}, later)
    check = check_requirements(context, "breakout_retest", (_req(role="context"),), ctx2)
    assert check.cautions and not check.blocking


def test_a_missing_newest_htf_candle_is_stale_never_replaced_by_the_older_one() -> None:
    source = bars("H4", WED, WINDOW + 5)
    lagging = [c for c in source if c["t"] != source[-1]["t"]]  # 08:00-12:00 never arrived
    view, at = _view("H4", WED, lagging)
    if view.available:
        assert view.alignment["selected_close_t"] != iso(WED)
        assert view.alignment["lag_candles"] >= 1
        mctx, _, _ = _mctx(WED, [view], {"breakout_retest": (_req(lag=0),)}, at)
        got = htf_state(mctx, "breakout_retest", "H4", "conditions.trend_regime")
        assert is_unavailable(got) and HTF_STALE in got.reasons
    else:  # the gap is also caught by the HTF window's own T4 validation
        assert view.reasons


def test_forming_and_after_decision_htf_candles_make_the_view_unavailable() -> None:
    def forming(snap):
        snap["bars"]["items"][-1]["closure"] = "forming"

    def after(snap):
        late = copy.deepcopy(snap["bars"]["items"][-1])
        late["t"] = iso(_parse(late["t"]) + timedelta(hours=4))  # closes 16:00, after D
        snap["bars"]["items"].append(late)
        snap["bars"]["count"] = len(snap["bars"]["items"])

    for mutate in (forming, after):
        view, _ = _view("H4", WED, mutate=mutate)
        assert not view.available, mutate.__name__
        assert view.context is None


@pytest.mark.parametrize("minutes", [60, 120])
def test_overlapping_off_grid_htf_intervals_are_misaligned(minutes) -> None:
    def shift(snap):
        item = snap["bars"]["items"][-3]
        item["t"] = iso(_parse(item["t"]) + timedelta(minutes=minutes))  # overlaps neighbours

    view, _ = _view("H4", WED, mutate=shift)
    assert not view.available
    assert HTF_ALIGNMENT_INVALID in view.reasons or view.reasons


def test_htf_reads_after_the_decision_time_are_refused_and_closed_by_is_causal() -> None:
    view, at = _view("H4", WED)
    req = TimeframeRequirement("H1", "H4", "gate", ("candles",), 0)
    mctx, _, _ = _mctx(WED, [view], {"breakout_retest": (req,)}, at)
    earlier = htf_closed_by(mctx, "breakout_retest", "H4", WED - timedelta(hours=8))
    assert not is_unavailable(earlier)
    assert all(_parse(c.t) + timedelta(hours=4) <= WED - timedelta(hours=8) for c in earlier)
    with pytest.raises(ValueError):
        htf_closed_by(mctx, "breakout_retest", "H4", WED + timedelta(hours=1))


def test_the_combined_context_is_prefix_invariant_when_future_candles_are_appended() -> None:
    plain, at = _view("H4", WED)
    extended, at2 = _view("H4", WED, bars("H4", WED, WINDOW + 5, extra_after=12))
    assert at == at2
    req = {"breakout_retest": (_req(),)}
    a, _, _ = _mctx(WED, [plain], req, at)
    b, _, _ = _mctx(WED, [extended], req, at)
    assert multi_timeframe_context_id(a) == multi_timeframe_context_id(b)


def test_the_base_pipeline_is_prefix_invariant_when_future_candles_are_appended() -> None:
    plain = run(*base()[:2])
    extended = run(*base(bars("H1", WED, WINDOW + 5, extra_after=48))[:2])
    assert plain["window"] == extended["window"]
    assert (plain["state"], plain["rule"], plain["final"]) == (
        extended["state"],
        extended["rule"],
        extended["final"],
    )
    for sid in STRATEGY_IDS:
        a, b = plain["suite"]["results"][sid], extended["suite"]["results"][sid]
        assert (a["setup_status"], a["direction"], a["reason_codes"]) == (
            b["setup_status"],
            b["direction"],
            b["reason_codes"],
        )


# ====================================================================== 4. four strategies
GATED = ("breakout_retest", "range_reversal", "liquidity_sweep_reversal")


@pytest.mark.parametrize("sid", GATED)
def test_a_stale_htf_gate_makes_each_gateable_strategy_not_evaluable(sid, monkeypatch) -> None:
    """Test-only declaration (no strategy declares an HTF requirement in production)."""
    req = _req()
    declared = dataclasses.replace(si.spec(sid), timeframe_requirements=(req,))
    original = si.spec
    monkeypatch.setattr(si, "spec", lambda s: declared if s == sid else original(s))
    stale, at = _view("H4", WED)
    later = at + timedelta(minutes=5)
    stale, _ = _view("H4", WED, analysed_at=later)
    mctx, ctx, ev = _mctx(WED, [stale], {sid: (req,)}, later)
    out = si.evaluate_strategy(sid, ctx, si.EvaluationInputs(t6_result=ev["result"], mtf=mctx))
    assert out["setup_status"] == NOT_EVALUABLE
    assert out["reason_codes"][-1].endswith("htf_unavailable")
    assert out["direction"] is None and out["candidate"] is None


def test_trend_continuation_cannot_be_given_an_htf_gate() -> None:
    class FakeTrend:
        STRATEGY_ID = "trend_continuation"
        TIMEFRAME_REQUIREMENTS = (_req(),)

    with pytest.raises(si.ContractError):
        si._requirements(FakeTrend)


def test_no_strategy_declares_an_htf_requirement_in_production() -> None:
    for sid in STRATEGY_IDS:
        assert si.spec(sid).timeframe_requirements == ()


SCENARIOS = {
    "stale": lambda: (lambda s, a, r: (s, r + timedelta(seconds=AGE_LIMIT + 1)))(*base()),
    "insufficient": lambda: base(bars("H1", WED, WINDOW - 1))[:2],
    "gap": lambda: base(bars("H1", WED, WINDOW + 5, drop=[HOLE]))[:2],
    "behind_tick": lambda: (lambda s, a: (_trim(s), a))(*base()[:2]),
    "future_candle": lambda: (lambda s, a: (_future(s), a))(*base()[:2]),
}


def _trim(snap):
    out = copy.deepcopy(snap)
    del out["bars"]["items"][-1]
    out["bars"]["count"] = len(out["bars"]["items"])
    return out


def _future(snap):
    out = copy.deepcopy(snap)
    late = copy.deepcopy(out["bars"]["items"][-1])
    late["t"] = iso(_parse(late["t"]) + timedelta(hours=1))
    out["bars"]["items"].append(late)
    out["bars"]["count"] = len(out["bars"]["items"])
    return out


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_unreliable_data_never_lets_any_of_the_four_strategies_qualify(scenario) -> None:
    out = run(*SCENARIOS[scenario]())
    assert_fail_closed(out)
    for sid in STRATEGY_IDS:
        result = out["suite"]["results"][sid]
        assert result["setup_status"] not in ("qualified", "candidate")
        assert result["reason_codes"], sid  # an explicit reason, never a silent default
