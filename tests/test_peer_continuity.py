"""Phase 2 Day 4: peer-aware T3 continuity and gap_unknown (synthetic data only).

Peers refine an unexplained gap (``symbol_missing`` / ``market_wide_unverified``) only with
independently validated, time-aligned evidence; otherwise the gap stays ``unknown`` and T4
reports ``gap_unknown`` (FAIL). Peers never turn a gap into a closure. Synthetic candles prove
software behaviour, not the completeness of any real market calendar.
"""

from __future__ import annotations

import copy
from datetime import timedelta

import pytest
from htf_fixtures import bars, iso, utc

from johanna.intelligence import market_analysis
from johanna.intelligence.analysis.continuity import (
    CONFIGURED_CLOSURE,
    MARKET_WIDE_UNVERIFIED,
    SYMBOL_MISSING,
    UNKNOWN,
    analyse_continuity,
    peer_evidence,
)
from johanna.intelligence.analysis.decision import (
    capture_analysis,
    evaluate_market_snapshot_with_validation,
)
from johanna.intelligence.analysis.strategies import evaluate_strategies
from johanna.intelligence.analysis.timeframes import historical_snapshot
from johanna.intelligence.analysis.window import validate_window
from johanna.intelligence.market_analysis import MarketAnalysisService
from johanna.intelligence.strategy_coordination import coordinate

WED = utc(2026, 6, 17, 12)  # a mid-week H1 decision time (US summer time)
HOLE = utc(2026, 6, 16, 9)  # a mid-week H1 slot removed from the evaluated symbol
WINDOW = 661


def snap(symbol, source, decision=WED, timeframe="H1"):
    s, at = historical_snapshot(
        source, symbol=symbol, timeframe=timeframe, decision_time=decision,
        broker_symbol=f"{symbol}c", digits=5, point=0.00001,
    )  # fmt: skip
    return s, at


def evidence(symbol, source, *, decision=WED, timeframe="H1", evaluated="EURUSD", at=None):
    s, default_at = snap(symbol, source, decision, timeframe)
    return peer_evidence(
        s, symbol=symbol, timeframe=timeframe, analysed_at=at or default_at,
        evaluated_symbol=evaluated,
    )  # fmt: skip


def gaps(candles, timeframe="H1", peers=None):
    return analyse_continuity(candles, timeframe, symbol="EURUSD", peers=peers)["gaps"]


def only(candles, timeframe="H1", peers=None):
    unexplained = [
        g for g in gaps(candles, timeframe, peers) if g["classification"] != CONFIGURED_CLOSURE
    ]
    assert len(unexplained) == 1, unexplained
    return unexplained[0]


def series(n=120, *, decision=WED, drop=(), timeframe="H1"):
    return bars(timeframe, decision, n, drop=drop)


# ====================================================================== peer validation
def test_a_valid_peer_snapshot_is_usable_evidence() -> None:
    e = evidence("GBPUSD", series())
    assert e["usable"] and e["reasons"] == [] and e["unusable"] == []
    assert len(e["times"]) == 120 and e["times"][-1] == iso(WED - timedelta(hours=1))


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda s: s.update(symbol="USDJPY"), "peer_identity_mismatch"),
        (lambda s: s.update(timeframe="H4"), "peer_timeframe_mismatch"),
    ],
)
def test_a_peer_with_another_identity_is_rejected(change, reason) -> None:
    s, at = snap("GBPUSD", series())
    change(s)
    e = peer_evidence(s, symbol="GBPUSD", timeframe="H1", analysed_at=at, evaluated_symbol="EURUSD")
    assert not e["usable"] and reason in e["reasons"] and e["times"] == []


def test_the_evaluated_symbol_cannot_be_its_own_peer() -> None:
    e = evidence("EURUSD", series(), evaluated="EURUSD")
    assert not e["usable"] and "peer_is_evaluated_symbol" in e["reasons"]


def test_a_stale_peer_snapshot_is_rejected() -> None:
    s, at = snap("GBPUSD", series())
    e = peer_evidence(
        s, symbol="GBPUSD", timeframe="H1", analysed_at=at + timedelta(seconds=30),
        evaluated_symbol="EURUSD",
    )  # fmt: skip
    assert not e["usable"] and e["reasons"][0].startswith("peer_snapshot_")
    assert e["reasons"][0] != "peer_snapshot_live"


def test_a_missing_peer_snapshot_is_rejected() -> None:
    e = peer_evidence(None, symbol="GBPUSD", timeframe="H1", analysed_at=WED, evaluated_symbol="X")
    assert not e["usable"] and e["reasons"] == ["peer_unavailable"]


def test_future_peer_candles_are_dropped() -> None:
    s, at = snap("GBPUSD", series())
    future = dict(s["bars"]["items"][-1], t=iso(WED))  # closes at WED + 1h > analysed_at
    s["bars"]["items"].append(future)
    e = peer_evidence(s, symbol="GBPUSD", timeframe="H1", analysed_at=at, evaluated_symbol="EURUSD")
    assert e["dropped_future"] == 1 and iso(WED) not in e["times"] + e["unusable"]


@pytest.mark.parametrize(
    "change",
    [{"closure": "forming"}, {"closure": "clock_only"}, {"closure": "unknown"}, {"valid": False},
     {"issues": ["invalid_ohlc"]}],
)  # fmt: skip
def test_incomplete_or_invalid_peer_candles_are_unusable_not_data(change) -> None:
    s, at = snap("GBPUSD", series())
    target = s["bars"]["items"][-10]
    target.update(change)
    e = peer_evidence(s, symbol="GBPUSD", timeframe="H1", analysed_at=at, evaluated_symbol="EURUSD")
    assert e["usable"] and target["t"] in e["unusable"] and target["t"] not in e["times"]


def test_off_grid_peer_timestamps_are_rejected() -> None:
    s, at = snap("GBPUSD", series())
    s["bars"]["items"][-10]["t"] = iso(WED - timedelta(hours=10, minutes=30))
    e = peer_evidence(s, symbol="GBPUSD", timeframe="H1", analysed_at=at, evaluated_symbol="EURUSD")
    assert "peer_candle_timestamp_invalid" in e["reasons"]
    assert iso(WED - timedelta(hours=10, minutes=30)) not in e["times"]


def test_t1_rejected_duplicates_make_the_peer_or_the_candle_unusable() -> None:
    """A conflicting duplicate fails the peer's own T2 integrity (the whole peer is rejected);
    an identical duplicate T1 collapsed leaves that candle unusable, never data."""
    s, at = snap("GBPUSD", series())
    t = s["bars"]["items"][-5]["t"]
    conflicting = copy.deepcopy(s)
    conflicting["bars"]["rejected"] = [{"t": t, "identical_to_kept": False}]
    e = peer_evidence(
        conflicting, symbol="GBPUSD", timeframe="H1", analysed_at=at, evaluated_symbol="EURUSD"
    )
    assert not e["usable"] and e["reasons"][0].startswith("peer_snapshot_")
    identical = copy.deepcopy(s)
    identical["bars"]["rejected"] = [{"t": t, "identical_to_kept": True}]
    e = peer_evidence(
        identical, symbol="GBPUSD", timeframe="H1", analysed_at=at, evaluated_symbol="EURUSD"
    )
    if e["usable"]:
        assert t in e["unusable"] and t not in e["times"]
    else:  # T2 may also treat it as not live: then nothing of the peer is used
        assert e["times"] == []


# ====================================================================== classification
def test_no_peers_leaves_the_gap_unknown() -> None:
    g = only(series(drop=[HOLE]))
    assert g["classification"] == UNKNOWN and g["peer_status"] == "none_supplied"


def test_a_valid_peer_with_data_confirms_a_symbol_specific_gap() -> None:
    g = only(series(drop=[HOLE]), peers={"GBPUSD": evidence("GBPUSD", series())})
    assert g["classification"] == SYMBOL_MISSING and g["peer_status"] == "informative"
    assert g["peers_with_data"] == ["GBPUSD"] and g["peer_agreement"] == "consistent"


def test_valid_peers_all_missing_is_market_wide_not_a_closure() -> None:
    peers = {
        "GBPUSD": evidence("GBPUSD", series(drop=[HOLE])),
        "USDJPY": evidence("USDJPY", series(drop=[HOLE])),
    }
    g = only(series(drop=[HOLE]), peers=peers)
    assert g["classification"] == MARKET_WIDE_UNVERIFIED != CONFIGURED_CLOSURE
    assert g["peers_without_data"] == ["GBPUSD", "USDJPY"]


def test_conflicting_peers_never_create_continuity() -> None:
    """One peer has the slot, one lacks it: the evaluated symbol is still missing a slot the
    market evidently traded -> symbol_missing (FAIL), with the conflict recorded."""
    peers = {
        "GBPUSD": evidence("GBPUSD", series()),
        "USDJPY": evidence("USDJPY", series(drop=[HOLE])),
    }
    g = only(series(drop=[HOLE]), peers=peers)
    assert g["classification"] == SYMBOL_MISSING and g["peer_agreement"] == "conflicting"


def test_rejected_peers_leave_the_gap_unknown_with_reasons() -> None:
    s, at = snap("GBPUSD", series())
    stale = peer_evidence(
        s, symbol="GBPUSD", timeframe="H1", analysed_at=at + timedelta(seconds=60),
        evaluated_symbol="EURUSD",
    )  # fmt: skip
    g = only(series(drop=[HOLE]), peers={"GBPUSD": stale})
    assert g["classification"] == UNKNOWN and g["peer_status"] == "none_valid"
    assert g["peers_rejected"]["GBPUSD"][0].startswith("peer_snapshot_")


def test_a_peer_not_covering_the_gap_interval_is_ignored() -> None:
    short = bars("H1", WED, 10)  # the peer starts after the hole
    g = only(series(drop=[HOLE]), peers={"GBPUSD": evidence("GBPUSD", short)})
    assert g["classification"] == UNKNOWN and g["peer_status"] == "not_covering"


def test_an_unusable_peer_candle_in_the_gap_says_nothing_about_it() -> None:
    s, at = snap("GBPUSD", series())
    for item in s["bars"]["items"]:
        if item["t"] == iso(HOLE):
            item["closure"] = "clock_only"
    e = peer_evidence(s, symbol="GBPUSD", timeframe="H1", analysed_at=at, evaluated_symbol="EURUSD")
    g = only(series(drop=[HOLE]), peers={"GBPUSD": e})
    assert g["classification"] == UNKNOWN  # neither "peer has data" nor "peer also missing"
    assert g["peers_not_informative"] == ["GBPUSD"]


def test_the_original_list_form_of_peers_still_works() -> None:
    full = [b["t"] for b in series()]
    g = only(series(drop=[HOLE]), peers={"GBPUSD": full})
    assert g["classification"] == SYMBOL_MISSING


def test_one_peer_is_never_authoritative_over_its_own_gaps() -> None:
    """A peer missing the slot only counts with every informative peer: one peer's absence plus
    another's data is a conflict (above), and a single missing peer is market-wide unverified,
    never a confirmed closure."""
    g = only(series(drop=[HOLE]), peers={"GBPUSD": evidence("GBPUSD", series(drop=[HOLE]))})
    assert g["classification"] == MARKET_WIDE_UNVERIFIED
    assert g["certainty"] == "uncertain"


# ====================================================================== weekends and holidays
MON_SUMMER = utc(2026, 6, 15, 12)
MON_WINTER = utc(2026, 11, 30, 12)


@pytest.mark.parametrize("decision", [MON_SUMMER, MON_WINTER])  # US summer and winter time
def test_the_friday_to_monday_weekend_is_a_configured_closure(decision) -> None:
    found = gaps(series(decision=decision))
    weekend = [g for g in found if "weekly" in g["closure_kinds"]]
    assert weekend and all(g["classification"] == CONFIGURED_CLOSURE for g in weekend)
    assert not [g for g in found if g["classification"] != CONFIGURED_CLOSURE]


def test_a_weekend_needs_no_peer_read_on_the_request_path() -> None:
    s, _ = snap("EURUSD", bars("H1", MON_SUMMER, WINDOW + 5), MON_SUMMER)
    assert market_analysis._has_unexplained_gap(s, "H1") is False


def test_the_missing_first_sunday_candle_after_the_reopen_is_not_a_closure() -> None:
    sunday_open = utc(2026, 6, 14, 21)  # 17:05 New York reopen falls in this H1 slot (summer)
    candles = series(decision=MON_SUMMER, drop=[sunday_open])
    g = only(candles)
    assert g["classification"] == UNKNOWN and "reopen_delay" in g["closure_kinds"]
    with_peers = only(
        candles,
        peers={"GBPUSD": evidence("GBPUSD", series(decision=MON_SUMMER), decision=MON_SUMMER)},
    )
    assert with_peers["classification"] == SYMBOL_MISSING


def test_a_missing_last_friday_candle_before_the_weekend_is_unknown_without_peers() -> None:
    friday_last = utc(2026, 6, 12, 20)  # last H1 before the 17:00 New York close (summer)
    g = only(series(decision=MON_SUMMER, drop=[friday_last]))
    assert g["classification"] == UNKNOWN


def test_partial_sunday_candles_are_not_closures_but_session_candles() -> None:
    """The Sunday 21:00 H1 slot is partly open (reopen 21:05): it is required, so its candle
    exists in the series and is not a closure-gap."""
    candles = series(decision=MON_SUMMER)
    assert iso(utc(2026, 6, 14, 21)) in {c["t"] for c in candles}


CHRISTMAS = utc(2026, 12, 28, 12)  # Monday after a Friday 25 Dec holiday


def test_a_configured_holiday_is_a_closure_whatever_the_peers_say() -> None:
    candles = series(400, decision=CHRISTMAS)
    peers = {"GBPUSD": evidence("GBPUSD", series(400, decision=CHRISTMAS), decision=CHRISTMAS)}
    holiday = [g for g in gaps(candles, peers=peers) if "holiday" in g["closure_kinds"]]
    assert holiday and all(g["classification"] == CONFIGURED_CLOSURE for g in holiday)


def test_a_missing_candle_adjacent_to_a_holiday_is_not_absorbed_by_it() -> None:
    eve = utc(2026, 12, 24, 20)  # the last H1 before the 24 Dec 17:00 New York closure
    candles = series(400, decision=CHRISTMAS, drop=[eve])
    g = only(candles)
    assert g["classification"] == UNKNOWN
    peers = {
        "GBPUSD": evidence(
            "GBPUSD", series(400, decision=CHRISTMAS, drop=[eve]), decision=CHRISTMAS
        ),
        "USDJPY": evidence(
            "USDJPY", series(400, decision=CHRISTMAS, drop=[eve]), decision=CHRISTMAS
        ),
    }
    assert only(candles, peers=peers)["classification"] == MARKET_WIDE_UNVERIFIED


def test_an_unconfigured_holiday_is_never_a_confirmed_closure() -> None:
    """Good Friday (3 Apr 2026) is not in the calendar: every symbol missing it is at best
    market-wide unverified, without peers unknown -- never configured_closure."""
    good_friday = [utc(2026, 4, 3, h) for h in range(0, 21)]
    decision = utc(2026, 4, 8, 12)
    candles = series(300, decision=decision, drop=good_friday)
    assert only(candles)["classification"] == UNKNOWN
    peers = {
        s: evidence(s, series(300, decision=decision, drop=good_friday), decision=decision)
        for s in ("GBPUSD", "USDJPY")
    }
    g = only(candles, peers=peers)
    assert g["classification"] == MARKET_WIDE_UNVERIFIED != CONFIGURED_CLOSURE


def test_peers_with_different_availability_on_a_holiday_conflict() -> None:
    good_friday = [utc(2026, 4, 3, h) for h in range(0, 21)]
    decision = utc(2026, 4, 8, 12)
    candles = series(300, decision=decision, drop=good_friday)
    peers = {
        "GBPUSD": evidence(
            "GBPUSD", series(300, decision=decision, drop=good_friday), decision=decision
        ),
        "USDJPY": evidence("USDJPY", series(300, decision=decision), decision=decision),  # traded
    }
    g = only(candles, peers=peers)
    assert g["classification"] == SYMBOL_MISSING and g["peer_agreement"] == "conflicting"


def test_d1_off_grid_peer_days_are_rejected() -> None:
    """A New-York-close (non-UTC) server's D1 days open at 21:00/22:00 UTC: not UTC-aligned."""
    days = bars("D1", WED, 30)
    shifted = [
        {**b, "t": iso(utc(*map(int, b["t"][:10].split("-"))) - timedelta(hours=2))} for b in days
    ]
    s, at = snap("GBPUSD", shifted, timeframe="D1")
    e = peer_evidence(s, symbol="GBPUSD", timeframe="D1", analysed_at=at, evaluated_symbol="EURUSD")
    assert not e["usable"] and "peer_candle_timestamp_invalid" in e["reasons"]


# ====================================================================== temporal integrity
def test_future_peer_data_cannot_change_an_earlier_classification() -> None:
    candles = series(drop=[HOLE])
    now = only(candles, peers={"GBPUSD": evidence("GBPUSD", series())})
    later_source = bars("H1", WED, 120, extra_after=48)
    later = only(candles, peers={"GBPUSD": evidence("GBPUSD", later_source)})
    assert later == now  # truncation at the evaluation time drops the 48 later candles


def test_peer_evidence_is_prefix_invariant() -> None:
    a = evidence("GBPUSD", bars("H1", WED, 120))
    b = evidence("GBPUSD", bars("H1", WED, 120, extra_after=10))
    assert a == b


# ====================================================================== downstream
def _evaluate(source, peers=None, decision=WED):
    s, at = snap("EURUSD", source, decision)
    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(s, analysed_at=at, peers=peers)
    suite = evaluate_strategies(evaluated["result"], cap.get("t6"), cap.get("analysis"))
    return evaluated, suite, coordinate(suite)


def test_gap_unknown_propagates_to_no_trade_and_not_evaluable() -> None:
    evaluated, suite, coordinated = _evaluate(bars("H1", WED, WINDOW + 5, drop=[HOLE]))
    validation = evaluated["validation"]
    reason = next(
        r for r in validation["dimensions"]["continuity"]["reasons"] if r["code"] == "gap_unknown"
    )
    assert reason["severity"] == "fail" and reason["gaps"][0]["peer_status"] == "none_supplied"
    assert validation["verdict"]["state"] == "rejected"
    assert evaluated["result"]["decision"]["outcome"] == "NO_TRADE"
    assert evaluated["result"]["decision"]["rule"] == "R1"
    assert suite["context_available"] is False
    assert all(r["setup_status"] == "not_evaluable" for r in suite["results"].values())
    assert all(r["direction"] is None for r in suite["results"].values())
    assert coordinated["final"]["state"] == "NOT_EVALUABLE"


def test_a_market_wide_gap_is_provisional_diagnostic_only() -> None:
    hole = bars("H1", WED, WINDOW + 5, drop=[HOLE])
    peers = {
        "GBPUSD": evidence("GBPUSD", bars("H1", WED, WINDOW + 5, drop=[HOLE])),
        "USDJPY": evidence("USDJPY", bars("H1", WED, WINDOW + 5, drop=[HOLE])),
    }
    evaluated, suite, coordinated = _evaluate(hole, peers)
    assert evaluated["validation"]["verdict"]["state"] == "provisional"
    assert evaluated["result"]["decision"]["rule"] == "R2"  # never trusted, never a candidate
    assert coordinated["final"]["state"] == "NOT_EVALUABLE"


def test_a_symbol_specific_gap_is_rejected() -> None:
    hole = bars("H1", WED, WINDOW + 5, drop=[HOLE])
    peers = {"GBPUSD": evidence("GBPUSD", bars("H1", WED, WINDOW + 5))}
    evaluated, _, _ = _evaluate(hole, peers)
    codes = [r["code"] for r in evaluated["validation"]["verdict"]["reasons"]]
    assert "gap_symbol_missing" in codes and evaluated["result"]["decision"]["rule"] == "R1"


def test_peers_never_make_a_rejected_window_accepted() -> None:
    hole = bars("H1", WED, WINDOW + 5, drop=[HOLE])
    for peers in (
        None,
        {"GBPUSD": evidence("GBPUSD", bars("H1", WED, WINDOW + 5))},
        {"GBPUSD": evidence("GBPUSD", bars("H1", WED, WINDOW + 5, drop=[HOLE]))},
    ):
        s, at = snap("EURUSD", hole)
        v = validate_window(s, required_count=WINDOW, analysed_at=at, peers=peers)
        assert v["verdict"]["state"] != "accepted"


# ====================================================================== request path
class Live:
    """A live service stand-in serving prepared snapshots (no MT5)."""

    def __init__(self, snapshots, failing=()):
        self.snapshots, self.failing, self.calls = snapshots, set(failing), []

    def snapshot(self, pair, timeframe, count):
        self.calls.append((pair, timeframe, count))
        if pair in self.failing:
            raise RuntimeError("peer read failed")
        return copy.deepcopy(self.snapshots[pair])


def _service(sources, failing=()):
    snaps, at = {}, None
    for pair, source in sources.items():
        snaps[pair], at = snap(pair, source)
    live = Live(snaps, failing)
    return MarketAnalysisService(live, clock=lambda: at), live


def test_the_peer_universe_is_the_configured_universe() -> None:
    from johanna.intelligence.shadow_evaluation import PAIRS  # noqa: PLC0415

    assert market_analysis.PEER_UNIVERSE == tuple(PAIRS)


def test_no_unexplained_gap_reads_no_peer() -> None:
    service, live = _service(
        {p: bars("H1", WED, WINDOW + 5) for p in ("EURUSD", "GBPUSD", "USDJPY")}
    )
    service.analyse("EURUSD", "H1")
    assert live.calls == [("EURUSD", "H1", WINDOW + 1)]


def test_peer_continuity_is_reached_through_the_request_path() -> None:
    service, live = _service(
        {
            "EURUSD": bars("H1", WED, WINDOW + 5, drop=[HOLE]),
            "GBPUSD": bars("H1", WED, WINDOW + 5),
            "USDJPY": bars("H1", WED, WINDOW + 5),
        }
    )
    envelope = service.analyse("EURUSD", "H1")
    assert [c[0] for c in live.calls] == ["EURUSD", "GBPUSD", "USDJPY"]
    codes = envelope["window_validation"]["reason_codes"]
    assert "gap_symbol_missing" in codes and "gap_unknown" not in codes
    reason = envelope["window_validation"]["dimensions"]["continuity"]["reasons"][0]
    assert reason["gaps"][0]["peer_status"] == "informative"
    assert envelope["result"]["decision"]["outcome"] == "NO_TRADE"


def test_a_failed_peer_read_leaves_the_gap_unknown_and_never_fails_the_analysis() -> None:
    service, live = _service(
        {"EURUSD": bars("H1", WED, WINDOW + 5, drop=[HOLE]), "GBPUSD": [], "USDJPY": []},
        failing=("GBPUSD", "USDJPY"),
    )
    envelope = service.analyse("EURUSD", "H1")
    assert "gap_unknown" in envelope["window_validation"]["reason_codes"]
    gap = envelope["window_validation"]["dimensions"]["continuity"]["reasons"][0]["gaps"][0]
    assert gap["peer_status"] == "none_valid"
    assert all(
        any(r.startswith("peer_read_failed") for r in reasons)
        for reasons in gap["peers_rejected"].values()
    )
    assert envelope["result"]["decision"]["outcome"] == "NO_TRADE"


def test_the_scheduled_background_path_reads_no_peer() -> None:
    """The shadow scheduler path keeps its own read pacing: no peer read, gap stays unknown."""
    service, live = _service(
        {
            "EURUSD": bars("H1", WED, WINDOW + 5, drop=[HOLE]),
            "GBPUSD": bars("H1", WED, WINDOW + 5),
            "USDJPY": bars("H1", WED, WINDOW + 5),
        }
    )
    envelope, _ = service.analyse_background("EURUSD", "H1")
    assert [c[0] for c in live.calls] == ["EURUSD"]
    assert "gap_unknown" in envelope["window_validation"]["reason_codes"]
