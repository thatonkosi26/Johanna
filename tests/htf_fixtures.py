"""Synthetic, calendar-aware candles for the higher-timeframe tests (test-only).

Prices are a deterministic function of the candle's open time only, so a series extended into
the future never changes an earlier candle (what prefix-invariance tests need). Candles exist
exactly for the slots the session calendar schedules as open (``continuity.slot_required``):
weekend/holiday closures are configured gaps, Sunday/Friday partial-session candles exist.
Synthetic data proves software behaviour only -- not market coverage or strategy performance.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from johanna.integrations.adapters.mt5 import ServerClock
from johanna.intelligence.analysis.continuity import TIMEFRAME_SECONDS, slot_required
from johanna.intelligence.analysis.decision import (
    capture_analysis,
    evaluate_market_snapshot_with_validation,
)
from johanna.intelligence.analysis.features import required_candles
from johanna.intelligence.analysis.sessions import EXNESS_T0_PROVISIONAL, closures_overlapping
from johanna.intelligence.analysis.strategy_context import build_context
from johanna.intelligence.analysis.timeframes import historical_snapshot

UTC_CLOCK = ServerClock()
WINDOW = required_candles()  # 661: the base pipeline's own requirement (tests choose it for HTF)


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def price(open_t: datetime, drift: float = 0.0000004) -> tuple[float, float, float, float]:
    """A rising, gently oscillating synthetic price (a function of time only)."""
    hours = open_t.timestamp() / 3600.0
    mid = 1.10 + drift * hours % 0.2 + 0.004 * math.sin(hours / 37.0)
    o = round(mid, 5)
    c = round(mid + 0.0004 * math.sin(hours / 5.0) + 0.0002, 5)
    return o, round(max(o, c) + 0.0006, 5), round(min(o, c) - 0.0006, 5), c


def bars(timeframe: str, until: datetime, count: int, *, drop=(), extra_after=0) -> list[dict]:
    """``count`` scheduled-open candles closing at or before ``until`` (+ ``extra_after`` later
    candles, i.e. future data relative to ``until``); ``drop``: open times to omit."""
    step = timedelta(seconds=TIMEFRAME_SECONDS[timeframe])
    seconds = int(step.total_seconds())
    last_close = datetime.fromtimestamp(int(until.timestamp()) // seconds * seconds, tz=UTC)
    horizon = last_close + step * (extra_after + 1)
    closures = closures_overlapping(
        last_close - step * (count * 3 + 50), horizon, EXNESS_T0_PROVISIONAL
    )
    opens, slot = [], last_close - step
    while len(opens) < count:
        if slot_required(slot, step, closures):
            opens.append(slot)
        slot -= step
    opens.reverse()
    later, slot = [], last_close
    while len(later) < extra_after:
        if slot_required(slot, step, closures):
            later.append(slot)
        slot += step
    out = []
    for o_t in opens + later:
        if iso(o_t) in {iso(d) for d in drop}:
            continue
        o, h, low, c = price(o_t)
        out.append({"t": iso(o_t), "o": o, "h": h, "l": low, "c": c, "v": 100})
    return out


def snapshot_at(timeframe: str, source: list[dict], decision_time: datetime):
    return historical_snapshot(
        source,
        symbol="EURUSD",
        timeframe=timeframe,
        decision_time=decision_time,
        broker_symbol="EURUSDc",
        digits=5,
        point=0.00001,
    )


def base_context(decision_time: datetime, timeframe: str = "H1"):
    """The real base StrategyContext at ``decision_time`` (existing pipeline, unchanged)."""
    snap, analysed_at = snapshot_at(
        timeframe, bars(timeframe, decision_time, WINDOW + 5), decision_time
    )
    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(snap, analysed_at=analysed_at)
    ctx = build_context(evaluated["result"], cap.get("t6"), cap.get("analysis"))
    return ctx, analysed_at
