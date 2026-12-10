"""Edge analytics: where the trader's recorded results come from (pure; no I/O).

Input: trade summaries from the manual logbook (``TradeLogbook.list``). Every figure is computed
from closed trades with a calculated net result; nothing is estimated. Results are reported in
three forms so they stay comparable across accounts in different currencies:

- money in the trade's own account currency (never summed across currencies);
- R-multiples from prices (exit vs entry, in units of the initial stop distance);
- counts and win rates.

Each breakdown (strategy, instrument, session, weekday, direction) states its sample size and is
flagged ``insufficient`` below ``MIN_SAMPLE`` -- no conclusion is drawn from a handful of trades.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any

from johanna.risk.currency import CurrencyError, r_multiple

MIN_SAMPLE = 10
SESSIONS = (  # UTC hour ranges (start inclusive, end exclusive); overlaps resolve to the later
    ("Asia", 0, 7),
    ("London", 7, 12),
    ("London/New York overlap", 12, 16),
    ("New York", 16, 21),
    ("Late", 21, 24),
)
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def session_of(moment: datetime) -> str:
    hour = moment.hour
    for name, start, end in SESSIONS:
        if start <= hour < end:
            return name
    return "Late"


def trade_outcome(trade: Mapping[str, Any]) -> dict[str, Any] | None:
    """One closed trade's outcome, or None when it cannot be counted (not closed, no net)."""
    if trade.get("status") != "CLOSED":
        return None
    acc = trade.get("accounting") or {}
    net = acc.get("net_realised")
    if net is None:
        return None
    exits = acc.get("exits") or []
    entry = acc.get("average_entry_price")
    volume = sum(Decimal(str(e.get("volume") or 0)) for e in exits)
    exit_price = None
    if exits and volume > 0:
        exit_price = (
            sum(Decimal(str(e["exit_price"])) * Decimal(str(e["volume"])) for e in exits) / volume
        )
    stop = (trade.get("protection") or {}).get("initial_stop_loss")
    r_value = None
    r_status = "no initial stop recorded"
    if entry is not None and exit_price is not None and stop is not None:
        try:
            r_value = float(r_multiple(entry, exit_price, stop, trade.get("direction") or ""))
            r_status = "calculated from prices"
        except CurrencyError as exc:
            r_status = str(exc)
    opened = _parse(trade.get("first_entry_utc"))
    return {
        "id": trade.get("id"),
        "symbol": trade.get("canonical_symbol") or trade.get("symbol"),
        "direction": trade.get("direction"),
        "strategy": trade.get("strategy_tag") or "untagged",
        "currency": acc.get("currency"),
        "net": float(net),
        "r": r_value,
        "r_status": r_status,
        "session": session_of(opened) if opened else "unknown",
        "weekday": WEEKDAYS[opened.weekday()] if opened else "unknown",
        "opened_utc": trade.get("first_entry_utc"),
    }


def _group(rows: list[dict[str, Any]]) -> dict[str, Any]:
    wins = [r for r in rows if r["net"] > 0]
    losses = [r for r in rows if r["net"] < 0]
    with_r = [r["r"] for r in rows if r["r"] is not None]
    currencies = sorted({r["currency"] for r in rows if r["currency"]})
    money = None
    if len(currencies) == 1:
        money = {
            "currency": currencies[0],
            "net": round(sum(r["net"] for r in rows), 2),
            "average": round(sum(r["net"] for r in rows) / len(rows), 2),
        }
    return {
        "trades": len(rows),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(len(wins) / len(rows), 4) if rows else None,
        "money": money,
        "currencies": currencies,
        "r_trades": len(with_r),
        "average_r": round(sum(with_r) / len(with_r), 3) if with_r else None,
        "expectancy_r": round(sum(with_r) / len(with_r), 3) if with_r else None,
        "total_r": round(sum(with_r), 3) if with_r else None,
        "insufficient": len(rows) < MIN_SAMPLE,
    }


def edge_report(trades: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    all_trades = list(trades)
    rows = [o for o in (trade_outcome(t) for t in all_trades) if o is not None]
    breakdowns: dict[str, dict[str, Any]] = {}
    for key in ("strategy", "symbol", "session", "weekday", "direction"):
        groups: dict[str, list] = defaultdict(list)
        for row in rows:
            groups[str(row[key])].append(row)
        breakdowns[key] = {
            name: _group(items)
            for name, items in sorted(groups.items(), key=lambda kv: -len(kv[1]))
        }
    excluded = len([t for t in all_trades if t.get("status") == "CLOSED"]) - len(rows)
    return {
        "label": "Recorded results only; manual records are not broker-verified.",
        "min_sample": MIN_SAMPLE,
        "overall": _group(rows) if rows else None,
        "breakdowns": breakdowns,
        "counted": len(rows),
        "closed_without_net_result": excluded,
        "open_or_partial": len(
            [t for t in all_trades if t.get("status") in ("OPEN", "PARTIALLY_CLOSED")]
        ),
        "outcomes": rows[-200:],
    }
