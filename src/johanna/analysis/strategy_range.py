"""Strategy 3 -- range reversal (spec §B.3). Pure; provisional parameters (RR-P1..P7).

1. **Range** (RR-P1): the existing T6 regime must be ``ranging`` (otherwise not applicable --
   a trending or transitional market is not a range), and a qualifying support below and
   resistance above the close must bound it (RR-P2/P3: each a cluster of >=
   ``rr_boundary_strength`` pivots, i.e. reactions).
2. **Width** (RR-P4): inner width (resistance low - support high) >= ``rr_min_width_atr`` x ATR.
   Cost viability cannot be assessed (production cost terms are empty); Phase 4's net check
   remains the final word and this strategy never relaxes it.
3. **Not broken** (RR-P7): no close beyond either boundary edge by ``rr_break_close_atr`` x ATR
   in the last ``rr_break_lookback`` candles (a broken range is breakout territory).
4. **Reaction** (RR-P5): the previous closed candle reached within ``rr_touch_tolerance_atr`` x
   ATR of a boundary zone and closed back inside it in the reversal direction (close vs open).
5. **Confirmation** (RR-P6): the last closed candle closes beyond the reaction candle's
   opposite extreme.
6. **Selected level**: the opposite boundary, validated with the shared contract.

Structure reference: the reaction extreme (beyond the boundary the reaction tested).
"""

from __future__ import annotations

from johanna.analysis.setups import LEVEL_CHECK_CODES
from johanna.analysis.strategy_context import StrategyContext
from johanna.analysis.strategy_contract import (
    FAIL,
    NOT_APPLICABLE_STATUS,
    NOT_QUALIFIED,
    PASS,
    QUALIFIED,
    annotation,
    check,
    not_evaluable,
    result,
)
from johanna.analysis.strategy_params import DEFAULT_STRATEGY_PARAMETERS, StrategyParameters
from johanna.analysis.targets import validate_structural_target

STRATEGY_ID = "range_reversal"
STRATEGY_VERSION = 1


def evaluate(ctx: StrategyContext, p: StrategyParameters = DEFAULT_STRATEGY_PARAMETERS) -> dict:
    v = STRATEGY_VERSION
    if not ctx.available:
        return not_evaluable(STRATEGY_ID, v, ctx, ctx.reason, "rr_input_unavailable")
    if ctx.regime in (None, "undetermined"):
        return not_evaluable(
            STRATEGY_ID, v, ctx, "trend regime undetermined", "rr_input_unavailable"
        )
    common = {
        "parameters": p.describe(),
        "limitations": [
            "single timeframe: no higher-timeframe confirmation",
            "provisional, unvalidated parameters (RR-P1..P7)",
            "cost viability not assessed: production cost terms are empty; Phase 4 decides",
        ],
    }
    if ctx.regime != "ranging":
        return result(
            STRATEGY_ID,
            v,
            ctx,
            status=NOT_APPLICABLE_STATUS,
            applicability={"applicable": False, "reason": f"regime {ctx.regime}, not ranging"},
            evidence=[check("RR1_range_regime", FAIL, ctx.regime, threshold="ranging")],
            reason_codes=["rr_no_range"],
            summary=f"not applicable: the market is {ctx.regime}, not ranging",
            **common,
        )
    if not ctx.levels_usable or ctx.atr is None:
        return not_evaluable(
            STRATEGY_ID, v, ctx, "levels or ATR unavailable", "rr_input_unavailable"
        )
    applicable = {"applicable": True, "reason": "regime ranging"}
    evidence = [check("RR1_range_regime", PASS, ctx.regime, threshold="ranging")]
    price, atr = ctx.price, ctx.atr
    supports = sorted(
        (
            lvl
            for lvl in ctx.levels["support"]
            if lvl["strength"] >= p.rr_boundary_strength and lvl["low"] <= price
        ),
        key=lambda lvl: -lvl["high"],
    )
    resistances = sorted(
        (
            lvl
            for lvl in ctx.levels["resistance"]
            if lvl["strength"] >= p.rr_boundary_strength and lvl["high"] >= price
        ),
        key=lambda lvl: lvl["low"],
    )

    def finish(status, codes, summary, **kw):
        return result(
            STRATEGY_ID,
            v,
            ctx,
            status=status,
            applicability=applicable,
            evidence=evidence,
            reason_codes=codes,
            summary=summary,
            **common,
            **kw,
        )

    if not supports or not resistances:
        evidence.append(
            check(
                "RR2_boundaries",
                FAIL,
                None,
                threshold=p.rr_boundary_strength,
                detail="no qualifying support below and resistance above",
            )
        )
        return finish(
            NOT_QUALIFIED, ["rr_boundary_not_validated"], "range boundaries not validated"
        )
    sup, res = supports[0], resistances[0]
    evidence.append(
        check(
            "RR2_boundaries",
            PASS,
            [sup["strength"], res["strength"]],
            threshold=p.rr_boundary_strength,
        )
    )
    annotations = [
        annotation(
            STRATEGY_ID,
            "zone",
            "range support",
            low=sup["low"],
            high=sup["high"],
            from_t=ctx.candles[0].t,
            to_t=ctx.candles[-1].t,
            role="range_boundary",
        ),
        annotation(
            STRATEGY_ID,
            "zone",
            "range resistance",
            low=res["low"],
            high=res["high"],
            from_t=ctx.candles[0].t,
            to_t=ctx.candles[-1].t,
            role="range_boundary",
        ),
    ]
    width = (res["low"] - sup["high"]) / atr
    if width < p.rr_min_width_atr:
        evidence.append(
            check("RR3_width", FAIL, width, threshold=p.rr_min_width_atr, comparison=">=")
        )
        return finish(
            NOT_QUALIFIED,
            ["rr_range_too_narrow"],
            f"range {width:.2f} ATR wide",
            annotations=annotations,
        )
    evidence.append(check("RR3_width", PASS, width, threshold=p.rr_min_width_atr, comparison=">="))
    recent = ctx.candles[-p.rr_break_lookback :]
    up = res["high"] + p.rr_break_close_atr * atr
    down = sup["low"] - p.rr_break_close_atr * atr
    annotations += [
        annotation(STRATEGY_ID, "line", "range break (upper)", price=up, role="invalidation"),
        annotation(STRATEGY_ID, "line", "range break (lower)", price=down, role="invalidation"),
    ]
    broken = next((c for c in recent if c.c > up or c.c < down), None)
    if broken is not None:
        evidence.append(check("RR4_not_broken", FAIL, broken.c, threshold=[down, up], t=broken.t))
        return finish(
            NOT_QUALIFIED,
            ["rr_range_broken"],
            "range broken: breakout territory",
            annotations=annotations,
        )
    evidence.append(check("RR4_not_broken", PASS, None, threshold=[down, up]))
    if len(ctx.candles) < 2:
        return not_evaluable(STRATEGY_ID, v, ctx, "too few candles", "rr_input_unavailable")
    reaction, last = ctx.candles[-2], ctx.candles[-1]
    if not (reaction.observed and last.observed):
        return not_evaluable(
            STRATEGY_ID, v, ctx, "reaction candles not tick_observed", "rr_input_unavailable"
        )
    tol = p.rr_touch_tolerance_atr * atr
    at_support = (
        reaction.low <= sup["high"] + tol and reaction.c > reaction.o and reaction.c > sup["high"]
    )
    at_resistance = (
        reaction.h >= res["low"] - tol and reaction.c < reaction.o and reaction.c < res["low"]
    )
    if at_support == at_resistance:
        evidence.append(
            check(
                "RR5_reaction",
                FAIL,
                None,
                detail="no single boundary reaction on the previous candle",
            )
        )
        return finish(
            NOT_QUALIFIED,
            ["rr_no_reversal_evidence" if not at_support else "rr_conflicting_events"],
            "no boundary reaction",
            annotations=annotations,
        )
    bull = at_support
    direction = "bullish" if bull else "bearish"
    evidence.append(
        check(
            "RR5_reaction",
            PASS,
            reaction.low if bull else reaction.h,
            threshold=sup["high"] + tol if bull else res["low"] - tol,
            t=reaction.t,
        )
    )
    annotations.append(
        annotation(
            STRATEGY_ID,
            "marker",
            "boundary reaction",
            t=reaction.t,
            price=reaction.low if bull else reaction.h,
            role="reaction",
        )
    )
    trigger = reaction.h if bull else reaction.low
    if not ((last.c > trigger) if bull else (last.c < trigger)):
        evidence.append(check("RR6_confirmation", FAIL, last.c, threshold=trigger, t=last.t))
        return finish(
            NOT_QUALIFIED,
            ["rr_confirmation_missing"],
            "reaction not confirmed",
            direction=direction,
            annotations=annotations,
        )
    evidence.append(check("RR6_confirmation", PASS, last.c, threshold=trigger, t=last.t))
    annotations.append(
        annotation(
            STRATEGY_ID, "marker", "confirmation", t=last.t, price=last.c, role="confirmation"
        )
    )
    extreme = min(reaction.low, last.low) if bull else max(reaction.h, last.h)
    reference = {
        "kind": "reaction_extreme",
        "price": extreme,
        "t": reaction.t,
        "detail": "furthest excursion of the reaction and confirmation candles",
    }
    annotations.append(
        annotation(
            STRATEGY_ID,
            "line",
            "structure reference",
            price=extreme,
            from_t=reaction.t,
            role="structure_reference",
        )
    )
    opposite = res if bull else sup
    contract = validate_structural_target(
        {k: opposite[k] for k in ("low", "high", "strength")},
        direction=direction,
        reference_price=price,
        min_strength=p.min_level_strength,
    )
    view = {
        "contract": "shared structural-level contract",
        "valid": contract["valid"],
        "code": LEVEL_CHECK_CODES.get(contract["reason"], "invalid_level_evidence"),
    }
    if not contract["valid"]:
        evidence.append(check("RR7_opposing_boundary", FAIL, view["code"]))
        return finish(
            NOT_QUALIFIED,
            ["rr_no_selected_level"],
            "opposite boundary not valid",
            direction=direction,
            level_check=view,
            structure_reference=reference,
            annotations=annotations,
        )
    evidence.append(check("RR7_opposing_boundary", PASS, view["code"]))
    level = {
        "low": opposite["low"],
        "high": opposite["high"],
        "strength": opposite["strength"],
        "side": "resistance" if bull else "support",
    }
    cautions = []
    if (bull and ctx.momentum == "oversold") or (not bull and ctx.momentum == "overbought"):
        cautions.append(f"momentum {ctx.momentum} at the boundary (context)")
    if ctx.volatility == "high":
        cautions.append("volatility high: ranges break more often (context)")
    return finish(
        QUALIFIED,
        [],
        f"{direction} reaction at the range boundary, confirmed; opposite boundary validated",
        direction=direction,
        structure_reference=reference,
        selected_level=level,
        level_check=view,
        annotations=annotations,
        cautions=cautions,
    )
