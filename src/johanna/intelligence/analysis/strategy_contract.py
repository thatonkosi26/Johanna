"""Common strategy result contract (spec §C) and shared helpers. Pure.

Every strategy returns one result of the same shape, whether or not it found a candidate:

- ``setup_status``: ``qualified`` | ``not_qualified`` | ``not_applicable`` (the market is not the
  kind this strategy addresses, with the reason) | ``not_evaluable`` (inputs missing or untrusted:
  never a rejection of the market and never a candidate);
- ``evidence``: every check with its own result (``pass`` / ``fail`` / ``unavailable`` /
  ``not_applicable``), observed value, threshold and candle time;
- ``events``: the detected market events (break, retest, reaction, sweep, reclaim ...);
- ``structure_reference`` (the structural reference Phase 4 builds from) and
  ``selected_level`` (the opposing structural level, validated with the shared
  ``validate_structural_target`` contract) -- both only from observed structure;
- ``reason_codes``: why it is not qualified (strategy-specific codes);
- ``annotations``: chart evidence, each tagged with the strategy it belongs to.

Vocabulary is signal-free (spec §A.2.8): no trading words appear in these results.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from johanna.intelligence.analysis.features import iso_utc
from johanna.intelligence.analysis.setups import LEVEL_CHECK_CODES
from johanna.intelligence.analysis.strategy_context import StrategyContext, levels_at
from johanna.intelligence.analysis.strategy_params import PARAMETER_SET, PARAMETER_STATUS
from johanna.intelligence.analysis.targets import validate_structural_target

PASS, FAIL, UNAVAILABLE, NOT_APPLICABLE = "pass", "fail", "unavailable", "not_applicable"
QUALIFIED, NOT_QUALIFIED = "qualified", "not_qualified"
NOT_APPLICABLE_STATUS, NOT_EVALUABLE = "not_applicable", "not_evaluable"
STATUSES = (QUALIFIED, NOT_QUALIFIED, NOT_APPLICABLE_STATUS, NOT_EVALUABLE)
STRATEGY_IDS = (
    "trend_continuation",
    "breakout_retest",
    "range_reversal",
    "liquidity_sweep_reversal",
)
STRATEGY_NAMES = {
    "trend_continuation": "Trend continuation",
    "breakout_retest": "Breakout and retest",
    "range_reversal": "Range reversal",
    "liquidity_sweep_reversal": "Liquidity sweep and reversal",
}
# Trend continuation's parameters are T6's DecisionParameters (revision 2.5 §11 defaults);
# strategies 2-4 share the provisional ``strategy_params`` set.
TREND_PARAMETER_SET = "t6-decision-parameters-r2.5"
TREND_PARAMETER_STATUS = "EXPERIMENTAL_UNVALIDATED (DecisionParameters)"


class ContractError(ValueError):
    """A strategy result or candidate violates the shared contract."""


class UnknownStrategyError(ContractError):
    """A strategy id that is not one of the four registered strategies."""


def check(id_: str, result: str, observed: Any = None, **kwargs: Any) -> dict[str, Any]:
    return {"id": id_, "result": result, "observed": observed, **kwargs}


def context_view(ctx: StrategyContext) -> dict[str, Any]:
    return {
        "trend_regime": ctx.regime,
        "directional_bias": ctx.bias,
        "swing_structure": ctx.swing_state,
        "volatility": ctx.volatility,
        "momentum": ctx.momentum,
        "trend_strength": ctx.trend_strength,
        "price_reference": ctx.price,
        "atr": ctx.atr,
    }


def result(
    strategy_id: str,
    version: int,
    ctx: StrategyContext,
    *,
    status: str,
    direction: str | None = None,
    applicability: Mapping[str, Any] | None = None,
    evidence: Sequence[Mapping[str, Any]] = (),
    events: Sequence[Mapping[str, Any]] = (),
    structure_reference: Mapping[str, Any] | None = None,
    selected_level: Mapping[str, Any] | None = None,
    level_check: Mapping[str, Any] | None = None,
    reason_codes: Sequence[str] = (),
    cautions: Sequence[str] = (),
    limitations: Sequence[str] = (),
    annotations: Sequence[Mapping[str, Any]] = (),
    summary: str = "",
    parameters: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if strategy_id not in STRATEGY_NAMES:
        raise UnknownStrategyError(f"unknown strategy id {strategy_id!r}")
    if status not in STATUSES:
        raise ValueError(f"unknown setup status {status!r}")
    if status == QUALIFIED and (direction not in ("bullish", "bearish") or not selected_level):
        raise ValueError("a qualified result needs a direction and a validated selected level")
    return {
        "strategy_id": strategy_id,
        "strategy_name": STRATEGY_NAMES[strategy_id],
        "strategy_version": version,
        "parameter_set": PARAMETER_SET
        if strategy_id != "trend_continuation"
        else TREND_PARAMETER_SET,
        "parameter_status": PARAMETER_STATUS
        if strategy_id != "trend_continuation"
        else TREND_PARAMETER_STATUS,
        "symbol": ctx.symbol,
        "timeframe": ctx.timeframe,
        "as_of_utc": ctx.as_of_utc,
        "setup_status": status,
        "applicability": dict(applicability or {"applicable": None, "reason": None}),
        "direction": direction,
        "market_context": context_view(ctx) if ctx.available else None,
        "evidence": [dict(e) for e in evidence],
        "events": [dict(e) for e in events],
        "structure_reference": dict(structure_reference) if structure_reference else None,
        "selected_level": dict(selected_level) if selected_level else None,
        "level_check": dict(level_check) if level_check else None,
        "reason_codes": list(reason_codes),
        "cautions": list(cautions),
        "limitations": list(limitations),
        "annotations": [dict(a) for a in annotations],
        "summary": summary,
        "parameters": dict(parameters) if parameters else None,
    }


def not_evaluable(strategy_id: str, version: int, ctx: StrategyContext, reason: str, code: str):
    return result(
        strategy_id,
        version,
        ctx,
        status=NOT_EVALUABLE,
        applicability={"applicable": None, "reason": reason},
        reason_codes=[code],
        summary=f"not evaluable: {reason}",
    )


def annotation(strategy_id: str, kind: str, label: str, **fields: Any) -> dict[str, Any]:
    """A chart annotation owned by one strategy (``scope`` = strategy evidence)."""
    return {
        "strategies": [strategy_id],
        "scope": "strategy",
        "kind": kind,
        "label": label,
        **fields,
    }


def opposing_level(
    ctx: StrategyContext,
    direction: str,
    *,
    min_strength: int,
    clearance_atr: float | None,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """The nearest qualifying opposing T5 level beyond the close, validated with the shared
    structural-level contract (strength, side, optional ATR clearance)."""
    bull = direction == "bullish"
    side = "resistance" if bull else "support"
    price = ctx.price
    pool = [
        lvl
        for lvl in ctx.levels.get(side) or ()
        if lvl.get("strength", 0) >= min_strength
        and ((lvl["low"] > price) if bull else (lvl["high"] < price))
    ]
    pool.sort(key=lambda lvl: lvl["low"] if bull else -lvl["high"])
    level = pool[0] if pool else None
    check_ = validate_structural_target(
        {k: level[k] for k in ("low", "high", "strength")} if level else None,
        direction=direction,
        reference_price=price,
        min_strength=min_strength,
        atr=ctx.atr if clearance_atr is not None else None,
        clearance_atr=clearance_atr,
    )
    # signal-free view: T6's one-to-one code vocabulary, no free text from the contract
    view = {
        "contract": "shared structural-level contract",
        "valid": check_["valid"],
        "code": LEVEL_CHECK_CODES.get(check_["reason"], "invalid_level_evidence"),
        "distance_atr": check_.get("distance_atr"),
        "clearance_atr": clearance_atr,
    }
    if not check_["valid"]:
        return None, view
    return {
        "low": level["low"],
        "high": level["high"],
        "strength": level["strength"],
        "side": side,
        "latest_confirmed_at_utc": level.get("latest_confirmed_at_utc"),
    }, view


def known_levels(ctx: StrategyContext, side: str, moment, min_strength: int) -> list[dict] | None:
    """``side`` levels reconstructed as they stood at ``moment`` (``levels_at``, D-2), strong
    enough. ``None`` (fail closed) when they cannot be reconstructed."""
    levels = levels_at(ctx, side, moment)
    if levels is None:
        return None
    return [lvl for lvl in levels if lvl["strength"] >= min_strength]


def iso(moment) -> str:
    return iso_utc(moment)
