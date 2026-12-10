"""Opt-in, read-only cost view of an existing replay result (inert by default).

Nothing calls this automatically: the replay framework, its results and the gross-only
baseline are unchanged. Given a replay result and, optionally, one ``CostEstimate`` per
completed trade (keyed by the trade's ``decision_candle_t``), ``cost_aware_view`` returns:

- the gross metrics, copied unchanged;
- cost completeness per trade and overall; the known, estimated and unknown components;
- net R per trade and net statistics **only** when every completed trade has a net-evaluable
  estimate with a cost in R; otherwise ``net`` is ``None`` with the reasons -- zero is never
  subtracted for an unknown cost.

``request_for_replay_trade`` builds a ``TradeCostRequest`` from a completed replay trade; the
caller must state the volume, account currency and account type explicitly (nothing is
assumed). Results stay labelled as research estimates, not validated performance.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any

from johanna.risk.costs.calculator import CostEstimate, Direction, ExitLeg, TradeCostRequest


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def request_for_replay_trade(
    trade: Mapping[str, Any],
    *,
    broker_symbol: str,
    account_currency: str,
    volume: Decimal | str | int,
    account_type: str | None = None,
) -> TradeCostRequest:
    """A cost request for one **completed** replay trade (entry at the entry candle's open,
    exit at the exit candle's close, stop distance = the trade's risk distance)."""
    if trade.get("outcome") != "completed":
        raise ValueError("only completed trades have an exit to cost")
    return TradeCostRequest(
        broker_symbol=broker_symbol,
        account_currency=account_currency,
        account_type=account_type,
        direction=Direction.LONG if trade["direction"] == "bullish" else Direction.SHORT,
        volume=Decimal(volume),
        entry_at=_utc(trade["entry_t"]),
        entry_price=Decimal(repr(trade["fill"])),
        exits=(
            ExitLeg(
                at=_utc(trade["exit_close_utc"]),
                volume=Decimal(volume),
                price=Decimal(repr(trade["exit_price"])),
            ),
        ),
        stop_distance=Decimal(repr(trade["risk_distance"])),
        trade_ref=trade.get("decision_candle_t"),
    )


def cost_aware_view(
    replay_result: Mapping[str, Any], estimates: Mapping[str, CostEstimate] | None = None
) -> dict[str, Any]:
    """Gross metrics plus an explicit cost-completeness view (see module docstring)."""
    metrics = replay_result.get("metrics") or {}
    completed = [t for t in replay_result.get("trades") or [] if t.get("outcome") == "completed"]
    gross = copy.deepcopy(metrics.get("gross"))
    view: dict[str, Any] = {
        "gross": gross,
        "gross_labels": list(metrics.get("labels") or []),
        "completed_trades": len(completed),
        "cost_status": None,
        "per_trade": [],
        "known_components": [],
        "estimated_components": [],
        "unknown_components": [],
        "net": None,
        "net_unavailable_reasons": [],
        "note": "research view; costs from supplied evidence only; not validated performance",
    }
    if not estimates:
        view["cost_status"] = "COSTS_NOT_SUPPLIED"
        view["net_unavailable_reasons"].append("no cost estimates supplied: gross-only")
        return view
    known, est, unknown = set(), set(), set()
    net_rs: list[Decimal] = []
    for t in completed:
        key = t.get("decision_candle_t")
        e = estimates.get(key)
        row: dict[str, Any] = {"decision_candle_t": key, "gross_r": t.get("gross_r")}
        if e is None:
            row.update(status="NO_ESTIMATE", net_r=None)
            view["net_unavailable_reasons"].append(f"{key}: no cost estimate")
        else:
            known.update(n for n, c in e.components.items() if c.available)
            est.update(e.estimated)
            unknown.update(e.missing)
            row.update(
                status=e.completeness.value,
                cost_r=str(e.total_r) if e.total_r is not None else None,
                missing=list(e.missing),
                estimated=list(e.estimated),
            )
            if e.net_evaluable and e.total_r is not None:
                net_r = Decimal(repr(t["gross_r"])) - e.total_r
                row["net_r"] = str(net_r)
                net_rs.append(net_r)
            else:
                row["net_r"] = None
                reason = f"missing {', '.join(e.missing)}" if e.missing else "cost in R unavailable"
                view["net_unavailable_reasons"].append(f"{key}: {reason}")
        view["per_trade"].append(row)
    view["known_components"] = sorted(known)
    view["estimated_components"] = sorted(est)
    view["unknown_components"] = sorted(unknown)
    if completed and len(net_rs) == len(completed):
        total = sum(net_rs, Decimal(0))
        view["net"] = {
            "trades": len(net_rs),
            "expectancy_r": str(total / len(net_rs)),
            "cumulative_r": str(total),
            "includes_estimates": bool(est),
        }
        view["cost_status"] = "NET_WITH_ESTIMATES" if est else "NET_AVAILABLE"
    else:
        view["cost_status"] = "NET_UNAVAILABLE_COSTS_INCOMPLETE"
    return view
