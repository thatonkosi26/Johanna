"""Rules for managing an open position from Johanna (Milestone A, manual real-account trading,
2026-12-10). Pure: no I/O, no broker access.

Stop-loss protection is never weakened by a modification in this version:

- the stop-loss can never be removed (an empty or zero stop-loss is refused);
- it can only move closer to the current price (tightening lowers the risk); moving it
  further away would raise the risk of an open position, which needs a Risk Engine
  re-evaluation of open positions that does not exist yet, so it is refused;
- a position without any stop-loss may only gain one (never lose a take-profit for nothing);
- every level must be on the protective side of the closing price, outside the broker's
  stops/freeze level, and on the price grid.

A full close is always risk-reducing; it is validated for identity only (the exact ticket,
symbol, side and volume the user saw), so an unrelated position can never be closed.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any


def _price(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) and number > 0 else None


def _on_grid(price: float, tick: float) -> bool:
    return tick > 0 and abs(price / tick - round(price / tick)) < 1e-6


def check_modification(
    position: Mapping[str, Any],
    instrument: Mapping[str, Any],
    *,
    stop_loss: Any,
    take_profit: Any,
) -> list[str]:
    """Problems with changing ``position`` to the given levels (empty: permitted).

    ``position``: {"side": "buy"|"sell", "sl": float|0, "tp": float|0}; ``instrument``:
    {"bid", "ask", "point", "tick_size", "stops_level", "freeze_level"} (verified values)."""
    problems: list[str] = []
    side = position.get("side")
    if side not in ("buy", "sell"):
        return ["the position's direction is unknown"]
    buy = side == "buy"
    bid, ask = _price(instrument.get("bid")), _price(instrument.get("ask"))
    point, tick = _price(instrument.get("point")), _price(instrument.get("tick_size"))
    if None in (bid, ask, point, tick):
        return ["the current price or the instrument's specification is unavailable"]
    trigger = bid if buy else ask  # a BUY position closes at the bid, a SELL at the ask
    levels = [instrument.get("stops_level"), instrument.get("freeze_level")]
    if not all(isinstance(v, int | float) and v >= 0 for v in levels):
        return ["the broker's minimum stop distance is unavailable"]
    minimum = max(levels) * point
    current_sl = _price(position.get("sl"))
    new_sl = _price(stop_loss)
    if new_sl is None:
        problems.append("removing the stop-loss is not permitted")
    else:
        protective = new_sl < trigger if buy else new_sl > trigger
        if not protective:
            problems.append(
                f"the stop-loss must be {'below' if buy else 'above'} the current "
                f"{'bid' if buy else 'ask'} ({trigger})"
            )
        elif abs(trigger - new_sl) < minimum - 1e-12:
            problems.append("the stop-loss is closer than the broker's minimum distance")
        if not _on_grid(new_sl, tick):
            problems.append("the stop-loss is not on the instrument's price grid")
        if current_sl is not None:
            looser = new_sl < current_sl - 1e-12 if buy else new_sl > current_sl + 1e-12
            if looser:
                problems.append(
                    "moving the stop-loss further away would increase the risk of this "
                    "position; only tightening is permitted"
                )
    if take_profit not in (None, 0, 0.0):
        new_tp = _price(take_profit)
        if new_tp is None:
            problems.append("the take-profit is not a valid price")
        else:
            beyond = new_tp > trigger if buy else new_tp < trigger
            if not beyond:
                problems.append(
                    f"the take-profit must be {'above' if buy else 'below'} the current "
                    f"{'bid' if buy else 'ask'} ({trigger})"
                )
            elif abs(new_tp - trigger) < minimum - 1e-12:
                problems.append("the take-profit is closer than the broker's minimum distance")
            if not _on_grid(new_tp, tick):
                problems.append("the take-profit is not on the instrument's price grid")
    return problems


def check_close(
    position: Mapping[str, Any] | None, *, ticket: Any, symbol: Any, side: Any, volume: Any
) -> list[str]:
    """Problems with closing ``position`` in full as the user saw it (empty: permitted)."""
    if position is None:
        return ["the position was not found at the broker"]
    problems = []
    if position.get("ticket") != ticket:
        problems.append("the position ticket does not match")
    if position.get("symbol") != symbol or position.get("side") != side:
        problems.append("the position's instrument or direction does not match")
    shown, actual = _price(volume), _price(position.get("volume"))
    if shown is None or actual is None or abs(shown - actual) > 1e-9:
        problems.append("the position's volume changed since you reviewed it; review it again")
    return problems
