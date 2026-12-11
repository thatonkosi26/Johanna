"""Synthetic replay datasets placed at chosen calendar positions (tests only).

``trend_bars`` prices depend only on the candle index (and count), so the same strategy
candidate appears at the same index whatever the dates: the 760-candle path has a T6 R7
candidate decided at index 666 and entered at index 667 (an unresolved long that never
reaches its distant structural target on its own).
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from t6_fixtures import EXNESS_T0_PROVISIONAL, session_candle_check, trend_bars

COUNT = 760
DECISION = 666
ENTRY = 667


def _slots(first_open: datetime, count: int) -> list[datetime]:
    out, moment = [], first_open
    while len(out) < count:
        if not session_candle_check([moment], 3600, EXNESS_T0_PROVISIONAL)["unexpected"]:
            out.append(moment)
        moment += timedelta(hours=1)
    return out


def bars_with(index: int, open_iso: str, count: int = COUNT) -> list[dict[str, Any]]:
    """``trend_bars(count)`` whose candle ``index`` opens at ``open_iso`` (UTC, ``Z``)."""
    target = datetime.fromisoformat(open_iso.replace("Z", "+00:00")).astimezone(UTC)
    after = _slots(target, count - index)
    end = after[-1] + timedelta(hours=1)
    candles = [
        {k: b[k] for k in ("t", "o", "h", "l", "c", "v")} for b in trend_bars(count, end=end)
    ]
    assert candles[index]["t"] == open_iso, (candles[index]["t"], open_iso)
    return candles


class Sealed(Mapping):
    """A candle the replay must not read: only ``t`` may be read, and only if allowed."""

    def __init__(self, data: Mapping[str, Any], *, allow_t: bool) -> None:
        self._data = dict(data)
        self.allow_t = allow_t
        self.reads: list[str] = []

    def __getitem__(self, key: str) -> Any:
        self.reads.append(key)
        if key == "t" and self.allow_t:
            return self._data[key]
        raise AssertionError(f"read {key!r} of a candle the replay may not read")

    def __iter__(self) -> Iterator[str]:
        raise AssertionError("iterated a candle the replay may not read")

    def __len__(self) -> int:
        raise AssertionError("measured a candle the replay may not read")
