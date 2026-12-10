"""Hypothetical trade simulation on OHLC bars (offline; nothing is ever sent anywhere).

Stages kept distinct: a *feasible assessment* becomes a *hypothetical trade* only if it can be
filled, and a *completed simulated trade* only when an exit is reached inside the data.

Rules (conservative where OHLC cannot tell the order of events):
- Entry: the open of the candle after the decision candle (the first price available after
  the decision). BUY fills at the ask (open + spread), SELL at the bid (open). If that fill is
  already at or beyond the stop or the target, the opportunity is **unfilled** (never filled at a
  price that was not available).
- Exits trigger on the closing side: BUY on bid bars, SELL on ask = bid + spread.
- Gap through the stop at a candle open: exit at that open (worse than -1R). Gap through the
  target: exit at the target (no favourable gap fill is assumed).
- Stop and target both reachable inside one candle: the stop is assumed first (a loss) and the
  trade is flagged ``ambiguous_intrabar``.
- ``max_holding_candles``: a time exit at that candle's close.
- A trade still open at the last candle it may read is ``unresolved`` (censored, with
  ``censor_reason`` ``period_end`` or ``data_end``): never a win or a loss, excluded from
  completed-trade metrics, kept in the record. The caller passes only the candles of the
  evaluation period, so a trade can never be finished with data from the next period.

R: 1R = |fill - stop|. ``gross_r`` uses spread-inclusive fills and exits (Phase 4's gross
convention) without commission, slippage or swap; with an unknown spread it is computed at zero
spread and the result is labelled cost-incomplete. ``net_r`` exists only when every cost
component is known (experiment assumptions).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Any

from johanna.research.replay.config import CostAssumptions
from johanna.research.replay.dataset import iso_utc, parse_utc
from johanna.risk.cost_evidence import rollover_charges

UNFILLED = "unfilled_price_beyond_levels"
NO_ENTRY_CANDLE = "no_entry_candle"
UNRESOLVED = "unresolved"


def simulate(
    assessment: Mapping[str, Any],
    candles: Sequence[Mapping[str, Any]],
    entry_index: int,
    *,
    step_seconds: int,
    costs: CostAssumptions,
    max_holding_candles: int | None,
    censor_reason: str = "data_end",
) -> dict[str, Any]:
    """Simulate one feasible assessment from ``candles[entry_index]`` onwards.

    ``candles`` must end at the last candle the evaluation period allows (see
    ``replay.periods``); nothing beyond it is ever read."""
    if entry_index >= len(candles):
        return {
            "outcome": NO_ENTRY_CANDLE,
            "detail": "the decision candle is the last readable candle",
            "censor_reason": censor_reason,
        }
    buy = assessment["direction"] == "bullish"
    spread = costs.spread if costs.spread is not None else 0.0
    stop, target = assessment["stop"], assessment["target"]
    first = candles[entry_index]
    fill = first["o"] + spread if buy else first["o"]
    beyond = (fill <= stop or fill >= target) if buy else (fill >= stop or fill <= target)
    if beyond:
        return {
            "outcome": UNFILLED,
            "detail": "the first available price was already at or beyond the stop or target",
            "entry_t": first["t"],
            "would_fill_at": fill,
        }
    risk = (fill - stop) if buy else (stop - fill)
    exit_price = exit_reason = exit_index = None
    ambiguous = False
    last = len(candles) - 1
    limit = (
        last if max_holding_candles is None else min(last, entry_index + max_holding_candles - 1)
    )
    for k in range(entry_index, limit + 1):
        bar = candles[k]
        # closing-side prices of this candle
        o, h, low, c = (bar[x] + (0.0 if buy else spread) for x in ("o", "h", "l", "c"))
        if k > entry_index:  # gaps at the open (the entry candle's open is the fill itself)
            if (o <= stop) if buy else (o >= stop):
                exit_price, exit_reason, exit_index = o, "stop_gap", k
                break
            if (o >= target) if buy else (o <= target):
                exit_price, exit_reason, exit_index = target, "target_gap", k
                break
        stop_hit = (low <= stop) if buy else (h >= stop)
        target_hit = (h >= target) if buy else (low <= target)
        if stop_hit:
            exit_price, exit_reason, exit_index = stop, "stop", k
            ambiguous = target_hit
            break
        if target_hit:
            exit_price, exit_reason, exit_index = target, "target", k
            break
        if max_holding_candles is not None and k == entry_index + max_holding_candles - 1:
            exit_price, exit_reason, exit_index = c, "time_exit", k
            break
    entry_time = parse_utc(first["t"])
    trade = {
        "direction": assessment["direction"],
        "entry_t": first["t"],
        "fill": fill,
        "stop": stop,
        "target": target,
        "risk_distance": risk,
        "spread_assumed": costs.spread,
    }
    if exit_reason is None:
        return {
            "outcome": UNRESOLVED,
            **trade,
            "censor_reason": censor_reason,
            "last_observed_t": candles[last]["t"],
            "candles_held": last - entry_index + 1,
            "gross_r": None,
            "net_r": None,
        }
    exit_close = parse_utc(candles[exit_index]["t"]) + timedelta(seconds=step_seconds)
    move = (exit_price - fill) if buy else (fill - exit_price)
    gross_r = move / risk
    net_r = None
    swap_units = None
    if costs.complete():
        swap_units = (
            rollover_charges(entry_time, exit_close, costs.triple_swap_weekday)["units"]
            if costs.swap_per_rollover
            else 0
        )
        cost = (
            costs.commission_round_trip
            + 2 * costs.slippage_per_side
            + costs.swap_per_rollover * swap_units
        )
        net_r = (move - cost) / risk
    return {
        "outcome": "completed",
        **trade,
        "exit_t": candles[exit_index]["t"],
        "exit_close_utc": iso_utc(exit_close),
        "exit_price": exit_price,
        "exit_reason": exit_reason,
        "ambiguous_intrabar": ambiguous,
        "candles_held": exit_index - entry_index + 1,
        "holding_hours": (exit_close - entry_time).total_seconds() / 3600,
        "gross_r": gross_r,
        "net_r": net_r,
        "swap_units": swap_units,
        "exit_index": exit_index,
    }
