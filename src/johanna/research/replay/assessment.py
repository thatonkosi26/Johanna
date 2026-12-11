"""Replay risk assessment: Phase 4's structural construction applied offline.

A T6 R7 candidate is **not** an approved trade. This stage applies, at the decision time, the
parts of Phase 4 that need no live account or broker data, reusing Phase 4's own code:

- the structural target is revalidated with Phase 4's ``_target_check`` (the shared
  ``validate_structural_target`` contract, minimum strength never lowered) against the
  executable entry (ask for BUY, bid for SELL);
- the stop is beyond the last *confirmed* swing (``L_last`` / ``H_last``) by
  ``RISK_POLICY.stop_buffer_atr`` x ATR14 and the target is the TC6 level's near edge, both
  rounded with Phase 4's ``_round_to_tick`` (stop away from, target towards the entry);
- the stop/target direction checks and the gross 1:2 check use Phase 4's rules and tolerance
  (``rr < min_reward_risk - 1e-12`` rejects).

Not simulated (they need a live account): position sizing, margin, the daily risk limit,
account freshness, broker volume limits. R-multiple results do not depend on position size.
Costs: with complete experiment cost assumptions a price-unit net estimate is gated at 1:2;
otherwise the outcome is ``gross_feasible_costs_unknown`` -- never "approved".
``tests/test_replay_framework.py`` checks entry, stop, target and gross ratio against the real
Phase 4 (``RiskService.proposal``) so the two cannot drift apart silently.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from johanna.research.replay.config import (
    LIMIT_AT_MIN_REWARD_RISK,
    NEXT_CANDLE_OPEN,
    CostAssumptions,
    InstrumentAssumptions,
)
from johanna.risk.cost_evidence import rollover_charges
from johanna.risk.risk_engine import (
    RISK_POLICY,
    TARGET_WRONG_SIDE,
    _round_to_tick,
    _target_check,
)

NOT_A_CANDIDATE = "not_a_candidate"
REJECTED = "rejected"
GROSS_FEASIBLE = "gross_feasible_costs_unknown"
NET_FEASIBLE = "net_feasible_under_assumptions"
FEASIBLE = (GROSS_FEASIBLE, NET_FEASIBLE)
RATIO_EPSILON = 1e-12  # Phase 4's tolerance in its 1:2 comparisons


def _m(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _finite(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int | float) and math.isfinite(value)


def _reject(stage: str, check: str, detail: str, **data: Any) -> dict[str, Any]:
    return {
        "status": REJECTED,
        "reasons": [{"stage": stage, "id": check, "detail": detail}],
        **data,
    }


def assess(
    result: Mapping[str, Any],
    *,
    bid: float,
    instrument: InstrumentAssumptions,
    costs: CostAssumptions,
    decision_at: datetime,
    step_seconds: int,
    max_holding_candles: int | None,
    entry_mode: str = NEXT_CANDLE_OPEN,
    min_stop_atr: float | None = None,
) -> dict[str, Any]:
    """Assess one T6 result at its decision time with the decision-time ``bid``.

    ``entry_mode`` ``limit_at_min_reward_risk`` (pre-registered variant): when the market entry
    gives less than the minimum reward:risk, the entry becomes a limit at the price where the
    same stop and target give exactly the minimum (rounded towards the stop, so never less).
    ``min_stop_atr``: the setup is rejected when the entry-to-stop distance is below that
    multiple of ATR14 (costs would be a large share of 1R)."""
    decision = _m(result.get("decision"))
    opportunity = _m(result.get("opportunity"))
    if decision.get("outcome") != "TRADE_CANDIDATE" or decision.get("rule") != "R7":
        return {"status": NOT_A_CANDIDATE, "reasons": []}
    direction = opportunity.get("direction")
    if direction not in ("bullish", "bearish"):
        return _reject("setup", "direction", "candidate without a bullish/bearish direction")
    buy = direction == "bullish"
    spread = costs.spread if costs.spread is not None else 0.0
    ask = bid + spread
    entry = ask if buy else bid
    features = _m(result.get("features"))
    atr = _m(_m(features.get("latest")).get("ATR14"))
    if atr.get("usable") is not True or not _finite(atr.get("value")) or atr["value"] <= 0:
        return _reject("construction", "atr", "ATR14 unavailable: no stop-loss buffer")
    role = "L_last" if buy else "H_last"
    swings = _m(features.get("swings"))
    pivot = next(
        (p for p in swings.get("pivots") or [] if isinstance(p, Mapping) and p.get("role") == role),
        None,
    )
    if swings.get("usable") is not True or pivot is None or not _finite(pivot.get("price")):
        return _reject("construction", "stop_structure", f"no confirmed {role} swing")
    setup = {
        "direction": direction,
        "features": features,
        "opportunity": opportunity,
        "result": result,
    }
    target_check = _target_check(setup, direction, entry)
    if not target_check["valid"]:
        check = (
            "target_direction"
            if target_check["reason"] == TARGET_WRONG_SIDE
            else "target_structure"
        )
        return _reject(
            "construction", check, target_check["detail"], target_validation=target_check["reason"]
        )
    level = target_check["target"]
    tick = instrument.tick_size
    buffer = RISK_POLICY.stop_buffer_atr * atr["value"]
    if buy:
        stop = _round_to_tick(pivot["price"] - buffer, tick, "down")
        target = _round_to_tick(level["low"], tick, "down")
    else:
        stop = _round_to_tick(pivot["price"] + buffer, tick, "up")
        target = _round_to_tick(level["high"], tick, "up")
    entry, stop, target = (round(x, instrument.digits) for x in (entry, stop, target))
    risk = entry - stop if buy else stop - entry
    reward = target - entry if buy else entry - target
    trigger = bid if buy else ask
    levels = {
        "direction": direction,
        "decision_bid": bid,
        "decision_ask": ask,
        "entry_reference": entry,
        "stop": stop,
        "target": target,
        "risk_distance": risk,
        "reward_distance": reward,
        "swing_reference": {"role": role, "price": pivot["price"], "pivot_t": pivot.get("pivot_t")},
        "level": {"low": level["low"], "high": level["high"], "strength": level["strength"]},
        "spread_assumed": costs.spread,
    }
    if not ((stop < trigger) if buy else (stop > trigger)) or risk <= 0:
        return _reject(
            "construction", "stop_direction", "the swing no longer protects the entry", **levels
        )
    if not ((target > entry) if buy else (target < entry)) or reward <= 0:
        return _reject("construction", "target_direction", "target not beyond the entry", **levels)
    gross = reward / risk
    levels["gross_reward_risk"] = gross
    levels["entry_mode"] = "market"
    if entry_mode == LIMIT_AT_MIN_REWARD_RISK and gross < RISK_POLICY.min_reward_risk:
        m = RISK_POLICY.min_reward_risk
        # (target - E) = m (E - stop)  =>  E = (target + m stop) / (1 + m), for both sides
        price = (target + m * stop) / (1 + m)
        limit = round(_round_to_tick(price, tick, "down" if buy else "up"), instrument.digits)
        risk = limit - stop if buy else stop - limit
        reward = target - limit if buy else limit - target
        gross = reward / risk
        levels.update(
            entry_mode="limit",
            market_reward_risk=levels["gross_reward_risk"],
            limit_entry=limit,  # the executable price: ask for BUY, bid for SELL
            entry_reference=limit,
            risk_distance=risk,
            reward_distance=reward,
            gross_reward_risk=gross,
        )
    if min_stop_atr is not None and risk < min_stop_atr * atr["value"] - RATIO_EPSILON:
        return _reject(
            "construction",
            "min_stop_distance",
            f"stop {risk:.5f} from the entry is below {min_stop_atr:g} x ATR14 "
            f"({min_stop_atr * atr['value']:.5f})",
            **levels,
        )
    if gross < RISK_POLICY.min_reward_risk - RATIO_EPSILON:
        return _reject(
            "construction",
            "reward_risk",
            f"gross reward:risk {gross:.2f} below {RISK_POLICY.min_reward_risk:g}",
            **levels,
        )
    if not costs.complete():
        return {
            "status": GROSS_FEASIBLE,
            "reasons": [
                {
                    "stage": "costs",
                    "id": "costs_unknown",
                    "detail": f"unknown cost components {costs.unknown()}: net not evaluated",
                }
            ],
            **levels,
        }
    swap_units = _swap_units(costs, decision_at, step_seconds, max_holding_candles)
    if swap_units is None:
        return {
            "status": GROSS_FEASIBLE,
            "reasons": [
                {
                    "stage": "costs",
                    "id": "holding_unknown",
                    "detail": "swap needs max_holding_candles to bound the holding window",
                }
            ],
            **levels,
        }
    cost = (
        costs.commission_round_trip
        + 2 * costs.slippage_per_side
        + costs.swap_per_rollover * swap_units
    )
    net = (reward - cost) / (risk + cost)
    levels.update(estimated_costs=cost, swap_units=swap_units, net_reward_risk=net)
    if net < RISK_POLICY.min_reward_risk - RATIO_EPSILON:
        return {
            **_reject(
                "costs", "net_reward_risk", f"net reward:risk {net:.2f} below 1:2 under assumptions"
            ),
            **levels,
        }
    return {"status": NET_FEASIBLE, "reasons": [], **levels}


def _swap_units(
    costs: CostAssumptions, decision_at: datetime, step_seconds: int, max_holding: int | None
) -> int | None:
    """Rollover charge units from the decision to entry expiry + the maximum holding, with the
    production schedule (``cost_evidence.rollover_charges``). None if the window is unbounded."""
    if not costs.swap_per_rollover:
        return 0
    if max_holding is None:
        return None
    end = decision_at + timedelta(seconds=step_seconds * (max_holding + 1))
    return rollover_charges(decision_at, end, costs.triple_swap_weekday)["units"]
