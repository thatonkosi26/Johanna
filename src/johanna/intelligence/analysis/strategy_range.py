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

**Event-time boundaries (v2, L-P3 correction).** The boundaries are the T5 levels **as they
stood at the reaction candle's close** (``levels_at``, D-2): only pivots confirmed by then,
clustered with the ATR known then. A pivot confirmed after the reaction candle can no longer
create or strengthen the boundary that judges it (v1 read the decision-time ``ctx.levels``).
If the levels cannot be reconstructed at that moment the result is ``not_evaluable``
(``rr_input_unavailable``); a later level set is never substituted.

**Event-time reaction tolerance (v3, 2026-12-02).** RR5 judges the reaction candle with
tolerance ``rr_touch_tolerance_atr`` x the ATR known at the reaction candle's close
(``atr_at``), the same moment the boundaries are reconstructed at; v2 used the decision
candle's ATR (``ctx.atr``). v3 also requires that reaction-time ATR to be present, finite and
positive, and is otherwise ``not_evaluable`` (``rr_input_unavailable``) -- it never falls back to
the decision-time ATR. Width (RR3) and break (RR4) keep the decision-time ATR (setup properties
at the decision; design doc §18.13). v2 remains reproducible with ``evaluate(..., version=2)``
for interpreting historical v2 records; the registry evaluates v3.
"""

from __future__ import annotations

import math
from datetime import timedelta

from johanna.intelligence.analysis.features import iso_utc
from johanna.intelligence.analysis.setups import LEVEL_CHECK_CODES
from johanna.intelligence.analysis.strategy_context import StrategyContext, atr_at, levels_at
from johanna.intelligence.analysis.strategy_contract import (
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
from johanna.intelligence.analysis.strategy_params import (
    DEFAULT_STRATEGY_PARAMETERS,
    StrategyParameters,
)
from johanna.intelligence.analysis.strategy_params import PARAMETER_SET as PROVISIONAL_PARAMETER_SET
from johanna.intelligence.analysis.strategy_params import (
    PARAMETER_STATUS as PROVISIONAL_PARAMETER_STATUS,
)
from johanna.intelligence.analysis.targets import validate_structural_target

STRATEGY_ID = "range_reversal"
# v2 (L-P3): boundaries reconstructed at the reaction candle's close (event time), not the
# decision-time T5 levels of v1. Decision behaviour changes, so the version changes.
# v3 (2026-12-02): RR5's touch tolerance uses the ATR known at the reaction candle's close (event
# time) and fails closed without it; v2 used the decision candle's ATR. v2 was loaded by a running
# backend on 2026-12-02 17:41:36 UTC, so v2 records may exist: this is a new version, and v2 stays
# reproducible (``evaluate(..., version=2)``) for interpreting them.
STRATEGY_VERSION = 3
SUPPORTED_VERSIONS = (2, 3)
PARAMETER_SET = PROVISIONAL_PARAMETER_SET
PARAMETER_STATUS = PROVISIONAL_PARAMETER_STATUS
REASON_PREFIXES = ("rr_",)
REASON_CODES_REQUIRED = True
# Reason codes meaning a formed range was invalidated (not merely "conditions not met").
INVALIDATION_CODES = frozenset({"rr_range_broken"})
INVALIDATION_CONDITIONS = (
    "rr_range_broken: a close beyond a range boundary edge by rr_break_close_atr x ATR within "
    "the last rr_break_lookback candles (breakout territory)",
)
# Higher-timeframe requirements (Phase 2 Day 3, analysis.timeframes): none declared. The
# pairing and role are unresolved (design §13 #1), so this strategy reads no HTF data.
TIMEFRAME_REQUIREMENTS: tuple = ()

_V2_DEPENDENCIES = (
    "T4 accepted window",
    "T6 market condition (trend regime = ranging)",
    "T5 support/resistance boundaries, reconstructed at the reaction candle's close (levels_at)",
    "ATR valid under T6's rule (H-3)",
    "tick-observed closed candles",
    "shared structural-level contract (opposite boundary)",
)
DEPENDENCIES_BY_VERSION = {
    2: _V2_DEPENDENCIES,
    3: (
        *_V2_DEPENDENCIES,
        "ATR at the reaction candle's close (atr_at) for the RR5 touch tolerance",
    ),
}
DEPENDENCIES = DEPENDENCIES_BY_VERSION[STRATEGY_VERSION]


def _usable_atr(value) -> bool:
    """A present, finite, positive number (never a bool). Anything that cannot be checked as a
    float -- e.g. an integer too large to convert (``OverflowError``) -- is not usable."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        return math.isfinite(value) and value > 0
    except (OverflowError, TypeError, ValueError):
        return False


def evaluate(
    ctx: StrategyContext,
    p: StrategyParameters = DEFAULT_STRATEGY_PARAMETERS,
    *,
    version: int = STRATEGY_VERSION,
) -> dict:
    """Evaluate Range Reversal. ``version`` reproduces an earlier version's decision rules for
    interpreting its historical records (``SUPPORTED_VERSIONS``); the registry uses v3."""
    # an actual int only: no bool (an int subclass), no float such as 3.0 (3.0 == 3), no string
    if (
        isinstance(version, bool)
        or not isinstance(version, int)
        or version not in SUPPORTED_VERSIONS
    ):
        raise ValueError(f"unsupported range_reversal version {version!r}")
    v = version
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
    if len(ctx.candles) < 2:
        return not_evaluable(STRATEGY_ID, v, ctx, "too few candles", "rr_input_unavailable")
    # L-P3 (v2): the boundaries that judge the reaction candle are those known at its close
    reaction_close = (
        ctx.candles[-2].open_t + timedelta(seconds=ctx.step_seconds) if ctx.step_seconds else None
    )
    # v3: RR5 needs the ATR known at the reaction candle's close; without a usable one the setup
    # cannot be judged (fail closed, checked before that ATR is used anywhere), and the
    # decision-time ATR is never substituted.
    reaction_atr = atr_at(ctx, reaction_close) if reaction_close else None
    if v >= 3 and reaction_close and not _usable_atr(reaction_atr):
        return not_evaluable(
            STRATEGY_ID,
            v,
            ctx,
            "ATR at the reaction candle's close missing or invalid (RR5 touch tolerance)",
            "rr_input_unavailable",
        )
    known = {
        side: (levels_at(ctx, side, reaction_close) if reaction_close else None)
        for side in ("support", "resistance")
    }
    if any(levels is None for levels in known.values()):
        return not_evaluable(
            STRATEGY_ID,
            v,
            ctx,
            "range boundaries cannot be reconstructed at the reaction candle's close "
            "(ATR or pivot records unavailable)",
            "rr_input_unavailable",
        )
    known_at = iso_utc(reaction_close)
    applicable = {"applicable": True, "reason": "regime ranging"}
    evidence = [check("RR1_range_regime", PASS, ctx.regime, threshold="ranging")]
    price, atr = ctx.price, ctx.atr
    supports = sorted(
        (
            lvl
            for lvl in known["support"]
            if lvl["strength"] >= p.rr_boundary_strength and lvl["low"] <= price
        ),
        key=lambda lvl: -lvl["high"],
    )
    resistances = sorted(
        (
            lvl
            for lvl in known["resistance"]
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
                detail="no qualifying support below and resistance above (levels as known at "
                f"the reaction candle's close, {known_at})",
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
            detail=f"levels as known at the reaction candle's close, {known_at}",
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
    reaction, last = ctx.candles[-2], ctx.candles[-1]
    if not (reaction.observed and last.observed):
        return not_evaluable(
            STRATEGY_ID, v, ctx, "reaction candles not tick_observed", "rr_input_unavailable"
        )
    # RR5 judges the reaction candle: v3 with the ATR known at its close (event time); v2 with the
    # decision candle's ATR (kept only to reproduce v2 decisions).
    tol = p.rr_touch_tolerance_atr * (reaction_atr if v >= 3 else atr)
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
