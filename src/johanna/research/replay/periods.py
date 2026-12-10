"""Strict evaluation-period boundaries: which candles a replay is allowed to read.

A period is ``[start_utc, end_utc)`` on **decision times** (candle closes). For that period a
replay may read exactly:

- the ``window - 1`` candles before the first decision candle (indicator warm-up, never
  evaluated), and
- candles whose **close is at or before** ``end_utc`` (a trade may run until the period ends,
  never beyond it).

The scan stops at the first candle closing after ``end_utc``: of that candle only its open time
is read (to learn that it lies beyond the boundary), and no later candle is touched at all.
Candles before the warm-up are only scanned for their open time. A trade still open at the
last readable candle is *unresolved* (censored) -- the period is never silently extended to
finish it.

Pure: no I/O, no clock.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from johanna.research.replay.dataset import REPLAY_TIMEFRAMES, DatasetError, iso_utc, parse_utc

CENSOR_PERIOD_END = "period_end"  # the registered period ended with the trade still open
CENSOR_DATA_END = "data_end"  # the input ended before the period did (or no period end)


@dataclass(frozen=True)
class PeriodPlan:
    """Readable slice ``candles[lo : hi + 1]`` and the first decision index (or None)."""

    timeframe: str
    step_seconds: int
    window: int
    start: datetime | None
    end: datetime | None
    lo: int
    hi: int
    first_decision: int | None
    input_extends_beyond_end: bool  # a candle closing after ``end`` exists (only its time read)
    last_readable_close: datetime | None

    @property
    def readable_count(self) -> int:
        return max(0, self.hi - self.lo + 1)

    @property
    def reaches_period_end(self) -> bool | None:
        """Whether the input covers the period up to its end (None without a period end)."""
        if self.end is None:
            return None
        return self.input_extends_beyond_end or self.last_readable_close == self.end

    @property
    def censor_reason(self) -> str:
        return CENSOR_PERIOD_END if self.reaches_period_end else CENSOR_DATA_END

    def describe(self, candles: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """JSON-safe description; reads only the open times of readable candles."""
        readable = self.readable_count > 0
        return {
            "start_utc": iso_utc(self.start) if self.start else None,
            "end_utc": iso_utc(self.end) if self.end else None,
            "boundary_semantics": "decision times (candle closes); start inclusive, end "
            "exclusive; candles closing after end are never read",
            "warmup_candles": self.window - 1,
            "first_readable_candle_t": candles[self.lo]["t"] if readable else None,
            "first_decision_candle_t": (
                candles[self.first_decision]["t"] if self.first_decision is not None else None
            ),
            "last_readable_candle_t": candles[self.hi]["t"] if readable else None,
            "readable_candles": self.readable_count,
            "input_extends_beyond_end": self.input_extends_beyond_end,
            "reaches_period_end": self.reaches_period_end,
            "unresolved_trade_censor_reason": self.censor_reason,
        }


def plan_period(
    candles: Sequence[Mapping[str, Any]],
    timeframe: str,
    start_utc: str | None,
    end_utc: str | None,
    window: int,
) -> PeriodPlan:
    """Plan the readable slice for a period. Raises ``DatasetError`` for an unreadable time."""
    if timeframe not in REPLAY_TIMEFRAMES:
        raise DatasetError([f"unsupported timeframe {timeframe!r} (H1, H4, D1)"])
    step = REPLAY_TIMEFRAMES[timeframe]
    start = parse_utc(start_utc) if start_utc else None
    end = parse_utc(end_utc) if end_utc else None
    if (start_utc and start is None) or (end_utc and end is None):
        raise DatasetError(["period boundaries must be ISO-8601 UTC times ending in Z"])
    hi = len(candles) - 1
    beyond = False
    first_decision = None
    for k in range(len(candles)):
        candle = candles[k]
        opened = parse_utc(candle.get("t")) if isinstance(candle, Mapping) else None
        if opened is None:
            raise DatasetError([f"#{k}: t is not an ISO-8601 UTC time ending in Z"])
        close = opened + timedelta(seconds=step)
        if end is not None and close > end:
            hi, beyond = k - 1, True
            break  # nothing after this candle is read
        if first_decision is None and k >= window - 1 and (start is None or close >= start):
            first_decision = k
    if first_decision is not None and end is not None:
        first_close = parse_utc(candles[first_decision]["t"]) + timedelta(seconds=step)
        if first_close >= end:
            first_decision = None  # no decision time inside the period
    lo = 0 if first_decision is None else first_decision - (window - 1)
    last_close = (
        parse_utc(candles[hi]["t"]) + timedelta(seconds=step) if hi >= lo and hi >= 0 else None
    )
    return PeriodPlan(
        timeframe=timeframe,
        step_seconds=step,
        window=window,
        start=start,
        end=end,
        lo=lo,
        hi=hi,
        first_decision=first_decision,
        input_extends_beyond_end=beyond,
        last_readable_close=last_close,
    )
