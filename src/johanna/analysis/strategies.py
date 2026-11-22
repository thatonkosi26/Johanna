"""The four-strategy suite: every strategy evaluated on the same validated market. Pure.

``evaluate_strategies(result, t6, analysis)`` builds one shared ``StrategyContext`` from the
objects T6 itself used, then evaluates **all four** strategies -- even when one already
qualified -- and returns their independent results in a fixed order. No strategy reads
another's result; nothing here changes the T6 result.

Strategy 1 (trend continuation) is the existing T6 setup: its result is *mapped* from the T6
opportunity (checklist, vetoes, TC6 level), never recomputed, so its behaviour is unchanged.
Strategies 2-4 are ``strategy_breakout``, ``strategy_range`` and ``strategy_sweep`` with the
provisional parameters of ``strategy_params``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from johanna.analysis import strategy_breakout, strategy_range, strategy_sweep
from johanna.analysis.decision import DECISION_VERSION
from johanna.analysis.strategy_context import StrategyContext, build_context
from johanna.analysis.strategy_contract import (
    FAIL,
    NOT_EVALUABLE,
    PASS,
    STRATEGY_IDS,
    annotation,
    not_evaluable,
    result,
)
from johanna.analysis.strategy_params import (
    DEFAULT_STRATEGY_PARAMETERS,
    PARAMETER_SET,
    PARAMETER_STATUS,
    StrategyParameters,
)

SUITE_VERSION = 1
TREND = "trend_continuation"


def trend_continuation(t6_result: Mapping[str, Any], ctx: StrategyContext) -> dict[str, Any]:
    """Strategy 1 mapped from the unchanged T6 opportunity (no recomputation)."""
    version = DECISION_VERSION
    decision = t6_result.get("decision") or {}
    if not ctx.available:
        return not_evaluable(TREND, version, ctx, ctx.reason, "tc_input_unavailable")
    opportunity = t6_result.get("opportunity") or {}
    status = opportunity.get("status")
    mapped = {"qualified": "qualified", "not_qualified": "not_qualified"}.get(status, NOT_EVALUABLE)
    checklist = [c for c in opportunity.get("checklist") or [] if isinstance(c, Mapping)]
    evidence = [
        {
            k: c.get(k)
            for k in ("id", "result", "observed", "threshold", "comparison", "detail", "t")
        }
        for c in checklist
    ]
    for veto in opportunity.get("vetoes") or []:
        evidence.append(
            {
                "id": veto.get("id"),
                "result": FAIL
                if veto.get("triggered") is True
                else (PASS if veto.get("triggered") is False else "not_applicable"),
                "observed": veto.get("triggered"),
                "detail": veto.get("detail"),
                "kind": "veto",
            }
        )
    direction = opportunity.get("direction")
    tc6 = next((c for c in checklist if c.get("id") == "TC6_clearance"), {})
    level = tc6.get("selected_level") if tc6.get("result") == PASS else None
    role = "L_last" if direction == "bullish" else "H_last"
    pivot = ctx.last_pivots.get(role) if direction else None
    reference = (
        {
            "kind": "last_confirmed_swing",
            "price": pivot["price"],
            "t": pivot["pivot_t"],
            "detail": f"{role}: the swing Phase 4 builds from",
        }
        if pivot
        else None
    )
    annotations = []
    if level:
        annotations.append(
            annotation(
                TREND,
                "zone",
                "selected opposing level (TC6)",
                low=level["low"],
                high=level["high"],
                role="selected_level",
            )
        )
    if reference:
        annotations.append(
            annotation(
                TREND,
                "line",
                f"structure reference ({role})",
                price=reference["price"],
                from_t=reference["t"],
                role="structure_reference",
            )
        )
    rows = ((t6_result.get("features") or {}).get("pullback") or {}).get("candles") or []
    if rows:
        annotations.append(
            annotation(
                TREND,
                "region",
                "pullback window",
                from_t=rows[0]["t"],
                to_t=rows[-1]["t"],
                role="pullback",
            )
        )
    codes = [*opportunity.get("failed_conditions", []), *opportunity.get("triggered_vetoes", [])]
    applicable = ctx.regime == "trending"
    if mapped == "qualified" and not level:  # defensive: never a qualified result without level
        mapped, codes = "not_qualified", [*codes, "tc_no_selected_level"]
    return result(
        TREND,
        version,
        ctx,
        status=mapped,
        direction=direction,
        applicability={
            "applicable": applicable,
            "reason": f"regime {ctx.regime}" + ("" if applicable else ", not trending"),
        },
        evidence=evidence,
        structure_reference=reference,
        selected_level=level,
        level_check=tc6.get("opposing_level_check"),
        reason_codes=codes,
        cautions=[c.get("id") for c in opportunity.get("cautions") or []],
        limitations=[
            "single timeframe: no higher-timeframe confirmation",
            "experimental, unvalidated DecisionParameters",
        ],
        annotations=annotations,
        summary=f"T6 rule {decision.get('rule')}: {'; '.join(decision.get('reasons') or [])}",
        parameters={"source": "DecisionParameters (T6)", "decision_version": version},
    )


def evaluate_strategies(
    t6_result: Mapping[str, Any],
    t6: Mapping[str, Any] | None,
    analysis: Mapping[str, Any] | None,
    *,
    parameters: StrategyParameters = DEFAULT_STRATEGY_PARAMETERS,
) -> dict[str, Any]:
    """All four strategies on one shared context, in ``STRATEGY_IDS`` order."""
    ctx = build_context(t6_result, t6, analysis)
    results = {
        "trend_continuation": trend_continuation(t6_result, ctx),
        "breakout_retest": strategy_breakout.evaluate(ctx, parameters),
        "range_reversal": strategy_range.evaluate(ctx, parameters),
        "liquidity_sweep_reversal": strategy_sweep.evaluate(ctx, parameters),
    }
    assert tuple(results) == STRATEGY_IDS
    return {
        "suite_version": SUITE_VERSION,
        "symbol": t6_result.get("symbol"),
        "timeframe": t6_result.get("timeframe"),
        "as_of_utc": t6_result.get("as_of_utc"),
        "snapshot_id": (t6_result.get("inputs") or {}).get("snapshot_id"),
        "context_available": ctx.available,
        "context_reason": ctx.reason,
        "parameter_set": PARAMETER_SET,
        "parameter_status": PARAMETER_STATUS,
        "order": list(STRATEGY_IDS),
        "results": results,
    }
