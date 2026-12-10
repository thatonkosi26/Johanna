"""Historical candle input for offline replay: strict validation, never repair.

Accepted candle: a mapping with
- ``t``: the bar **open** time as an ISO-8601 UTC string ending in ``Z``, aligned to the
  timeframe (H1 on the hour, H4 on 00/04/08/12/16/20 UTC, D1 at 00:00 UTC). The Exness MT5
  server Johanna uses reports UTC (``docs/JOHANNA_CURRENT_STATUS.md`` §8); a dataset from a
  server on another time base must be converted *before* replay -- it is never shifted here.
- ``o``, ``h``, ``l``, ``c``: finite positive real numbers with ``l <= min(o, c)`` and
  ``h >= max(o, c)``. Prices are taken as **bid** prices (the MT5 bar convention).
- optional ``v`` (tick volume) and ``spread_points``: finite non-negative numbers or null.

Timestamps must be strictly increasing (no duplicates, no reordering). Gaps are *reported*, not
filled: weekends and holidays are normal; whether a gap is acceptable inside an evaluation
window is decided by the unchanged T3/T4 session-continuity rules at each step.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

REPLAY_TIMEFRAMES: dict[str, int] = {"H1": 3600, "H4": 14400, "D1": 86400}
REQUIRED_KEYS = ("t", "o", "h", "l", "c")
MAX_REPORTED_PROBLEMS = 50


class DatasetError(ValueError):
    """The dataset is invalid; ``problems`` lists every detected defect (first 50)."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__(f"{len(problems)} dataset problem(s): " + "; ".join(problems[:5]))


def _real(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int | float) and math.isfinite(value)


def parse_utc(value: Any) -> datetime | None:
    """An ISO-8601 string ending in ``Z`` as an aware UTC datetime, else None."""
    if not isinstance(value, str) or not value.endswith("Z"):
        return None
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return None
    return parsed.astimezone(UTC)


def iso_utc(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def validate_candles(candles: Any, timeframe: str) -> dict[str, Any]:
    """Validate a candle dataset; return a report or raise ``DatasetError``. Input unchanged.

    Report: count, first/last open time, step seconds, gaps (count, largest in steps, the
    first 20), and a SHA-256 fingerprint of the exact candle values (reproducibility id).
    """
    if timeframe not in REPLAY_TIMEFRAMES:
        raise DatasetError([f"unsupported timeframe {timeframe!r} (H1, H4, D1)"])
    if not isinstance(candles, Sequence) or isinstance(candles, str | bytes):
        raise DatasetError(["candles must be a sequence of mappings"])
    step = REPLAY_TIMEFRAMES[timeframe]
    problems: list[str] = []
    times: list[datetime | None] = []
    for i, candle in enumerate(candles):
        if not isinstance(candle, Mapping):
            problems.append(f"#{i}: not a mapping")
            times.append(None)
            continue
        missing = [k for k in REQUIRED_KEYS if k not in candle]
        if missing:
            problems.append(f"#{i}: missing {missing}")
        moment = parse_utc(candle.get("t"))
        times.append(moment)
        if moment is None:
            problems.append(f"#{i}: t {candle.get('t')!r} is not an ISO-8601 UTC time ending in Z")
        elif moment.timestamp() % step:
            problems.append(f"#{i}: t {candle['t']} is not aligned to {timeframe}")
        prices = [candle.get(k) for k in ("o", "h", "l", "c")]
        if not all(_real(p) and p > 0 for p in prices):
            problems.append(f"#{i}: o/h/l/c must be finite positive numbers")
        else:
            o, h, low, c = prices
            if not (low <= min(o, c) and h >= max(o, c) and low <= h):
                problems.append(f"#{i}: inconsistent OHLC (o {o}, h {h}, l {low}, c {c})")
        for key in ("v", "spread_points"):
            value = candle.get(key)
            if value is not None and not (_real(value) and value >= 0):
                problems.append(f"#{i}: {key} must be a finite non-negative number or null")
    gaps = []
    for i in range(1, len(times)):
        a, b = times[i - 1], times[i]
        if a is None or b is None:
            continue
        if b == a:
            problems.append(f"#{i}: duplicate candle {iso_utc(b)}")
        elif b < a:
            problems.append(f"#{i}: out of order ({iso_utc(b)} after {iso_utc(a)})")
        elif b - a > timedelta(seconds=step):
            gaps.append(
                {"after_t": iso_utc(a), "missing_steps": int((b - a).total_seconds() // step) - 1}
            )
    if problems:
        raise DatasetError(problems[:MAX_REPORTED_PROBLEMS])
    if not candles:
        raise DatasetError(["dataset is empty"])
    return {
        "count": len(candles),
        "timeframe": timeframe,
        "step_seconds": step,
        "first_t": candles[0]["t"],
        "last_t": candles[-1]["t"],
        "time_basis": "UTC bar open times; prices taken as bid",
        "gaps": {
            "count": len(gaps),
            "largest_missing_steps": max((g["missing_steps"] for g in gaps), default=0),
            "first": gaps[:20],
        },
        "fingerprint": dataset_fingerprint(candles),
    }


def dataset_fingerprint(candles: Sequence[Mapping[str, Any]]) -> str:
    rows = [
        [c["t"], c["o"], c["h"], c["l"], c["c"], c.get("v"), c.get("spread_points")]
        for c in candles
    ]
    return "sha256:" + hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()
