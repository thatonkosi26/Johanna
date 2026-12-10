"""L-P1 evidence (Phase 2 Day 8): the 60 s closure grace never decides whether an analysis is
trusted. SYNTHETIC DATA ONLY; no thresholds are changed by this file.

L-P1 (Day 1 audit): T1b's ``COMPLETION_GRACE`` (60 s) is shorter than the positive tick-age
tolerance T2 accepts as a verified clock (``clock_max_tick_age_seconds`` = 120 s). With the PC
clock 60-120 s ahead of the trade server, a candle the server has not yet closed can be
labelled ``clock_only`` (``test_lp1_clock_only_under_60_to_120_s_skew_is_contained``).

The contract these tests pin:
- C1: ``tick_observed`` depends only on server evidence (a server tick at or after the close),
  never on the PC clock. The grace only separates ``forming`` from ``clock_only``.
- C2: T4 accepts a window only when every candle in it is ``tick_observed``; ``clock_only`` makes
  it provisional (R2: diagnostic only, never a candidate, every strategy ``not_evaluable``).
- C3 (consequence): for ANY PC/server skew, an accepted window contains only candles the server
  has closed. The skew affects availability (accepted on the previous candle vs provisional),
  never the integrity of a trusted analysis.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from feature_harness import STEP, _parse, evaluate
from htf_fixtures import WINDOW, bars, iso, utc

from johanna.intelligence.analysis.closure import COMPLETION_GRACE, classify_closure
from johanna.intelligence.analysis.snapshot import DEFAULT_LIMITS, build_snapshot

CLOSE = utc(2026, 6, 17, 12)  # the newest H1 candle closes here (server time, UTC)
SKEWS = [0, 30, 59, 60, 61, 75, 90, 105, 119, 120, 121, 150, 240]  # PC ahead of server, s
SERVER_TICKS = [-30, -20, -1, 0, 1, 20]  # server's latest tick relative to CLOSE, s


def test_the_values_l_p1_concerns_are_unchanged() -> None:
    assert COMPLETION_GRACE == timedelta(seconds=60)
    assert DEFAULT_LIMITS.clock_max_tick_age_seconds == 120.0
    assert DEFAULT_LIMITS.clock_min_tick_age_seconds == -60.0


@pytest.mark.parametrize("skew", SKEWS)
@pytest.mark.parametrize("tick_offset", SERVER_TICKS)
def test_c1_tick_observed_depends_on_server_evidence_only(skew, tick_offset) -> None:
    server_tick = CLOSE + timedelta(seconds=tick_offset)
    for after in (0, 1, 30, 59, 60, 61, 300):  # the server clock moving on, PC = server + skew
        pc_now = server_tick + timedelta(seconds=after + skew)
        label = classify_closure(CLOSE, server_tick, pc_now)
        assert (label == "tick_observed") == (server_tick >= CLOSE)
        if server_tick < CLOSE:  # the grace decides forming vs clock_only only
            expected = "clock_only" if pc_now >= CLOSE + COMPLETION_GRACE else "forming"
            assert label == expected


def _snapshot(server_tick, pc_now):
    """A consistent T1/T2 snapshot at ``pc_now`` (labels from T1's own rule)."""
    candles = bars("H1", CLOSE, WINDOW + 5)
    return build_snapshot(
        {
            "symbol": "EURUSD", "broker_symbol": "EURUSDc", "timeframe": "H1", "digits": 5,
            "point": 0.00001, "pip_size": 0.0001,
            "bars": [
                {**c, "spread_points": None, "close_t": iso(_parse(c["t"]) + STEP["H1"]),
                 "closure": (label := classify_closure(_parse(c["t"]) + STEP["H1"],
                                                       server_tick, pc_now)),
                 "complete": label != "forming", "valid": True, "issues": []}
                for c in candles
            ],
            "rejected_bars": [],
            "quality": {"bars_received": len(candles), "bars_returned": len(candles),
                        "invalid_bars": 0, "duplicates_rejected": 0, "out_of_order": 0},
            "latest_tick_utc": iso(server_tick),
            "tick": {"bid": candles[-1]["c"], "ask": candles[-1]["c"],
                     "time_utc": iso(server_tick),
                     "retrieved_at_utc": iso(pc_now - timedelta(seconds=0.2))},
            "retrieved_at_utc": iso(pc_now),
            "requested_at_utc": iso(pc_now + timedelta(seconds=0.1)),
            "served_from_cache": False, "source": "mt5", "time_basis": "utc",
            "status": "LIVE", "reason": None, "message": None,
        },
        snapshot_id=f"lp1-{server_tick:%H%M%S}-{pc_now:%H%M%S}",
        assembled_at=pc_now + timedelta(seconds=0.3),
    )  # fmt: skip


@pytest.mark.parametrize("skew", SKEWS)
@pytest.mark.parametrize("tick_offset", [-20, 5])
def test_c2_c3_an_accepted_window_holds_only_server_closed_candles(skew, tick_offset) -> None:
    """End to end through T1 labels, T2, T4/E1 and T6, for every skew: either the window is
    not accepted (provisional/refused: never trusted), or every candle in it closed on the
    server (close <= the server's latest tick)."""
    server_tick = CLOSE + timedelta(seconds=tick_offset)
    pc_now = server_tick + timedelta(seconds=skew)
    snap = _snapshot(server_tick, pc_now)
    got = evaluate(snap, pc_now + timedelta(seconds=2))
    verdict = got["validation"]["verdict"]["state"]
    decision = got["result"]["decision"]
    window = got["validation"].get("window") or {}
    if verdict == "accepted":
        last_close = _parse(window["last_t"]) + STEP["H1"]
        assert last_close <= server_tick  # C3: server-closed candles only
        assert all(
            c["closure"] == "tick_observed"
            for c in snap["bars"]["items"]
            if window["first_t"] <= c["t"] <= window["last_t"]
        )  # C2
    else:
        assert decision["outcome"] == "NO_TRADE"  # never trusted, never a candidate
        assert decision["rule"] in ("R1", "R2")
    if tick_offset < 0 and skew >= COMPLETION_GRACE.total_seconds() - tick_offset:
        # the L-P1 case: the server-forming candle is labelled clock_only -> provisional (R2)
        assert snap["bars"]["items"][-1]["closure"] == "clock_only"
        assert verdict != "accepted" and decision["rule"] in ("R1", "R2")


def test_l_p1_effect_is_availability_not_integrity() -> None:
    """Same server state, PC 30 s vs 90 s ahead: 30 s -> the forming candle is excluded and the
    previous candles are accepted; 90 s -> clock_only -> provisional. Neither trusts it."""
    server_tick = CLOSE - timedelta(seconds=20)
    small = evaluate(_snapshot(server_tick, server_tick + timedelta(seconds=30)),
                     server_tick + timedelta(seconds=32))  # fmt: skip
    large = evaluate(_snapshot(server_tick, server_tick + timedelta(seconds=90)),
                     server_tick + timedelta(seconds=92))  # fmt: skip
    assert small["validation"]["verdict"]["state"] == "accepted"
    assert _parse(small["validation"]["window"]["last_t"]) + STEP["H1"] <= server_tick
    assert large["validation"]["verdict"]["state"] == "provisional"
    assert large["result"]["decision"]["rule"] == "R2"
