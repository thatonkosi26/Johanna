"""The four-strategy suite: every strategy evaluated on the same validated market. Pure.

``evaluate_strategies(result, t6, analysis)`` builds one shared ``StrategyContext`` from the
objects T6 itself used, then evaluates **all four** strategies -- even when one already
qualified -- through the shared strategy interface (``strategy_interface.evaluate_strategy``) and
returns their independent results in a fixed order. No strategy reads another's result; nothing
here changes the T6 result.

Strategy 1 (trend continuation, ``strategy_trend``) is the existing T6 setup: its result is
*mapped* from the T6 opportunity (checklist, vetoes, TC6 level), never recomputed, so its
behaviour is unchanged. Strategies 2-4 are ``strategy_breakout``, ``strategy_range`` and
``strategy_sweep`` with the provisional parameters of ``strategy_params``.

The shared context is read-only (``StrategyContext``/``MarketContext``) and is verified unchanged
after all four evaluations. Every result satisfies the shared contract (identity, versions,
context reference, evidence, invalidation, data quality, candidate when qualified) or is turned
into ``not_evaluable`` with ``contract_violation`` by the interface (fail closed). Each result
becomes its strategy's own decision record (``strategy_records``) when it is journalled.
"""

from __future__ import annotations

import copy
import dataclasses
from collections.abc import Mapping
from typing import Any

from johanna.intelligence.analysis import strategy_trend
from johanna.intelligence.analysis.strategy_context import (
    CONTEXT_VERSION,
    build_context,
    context_identity,
    context_integrity,
    context_reference,
)
from johanna.intelligence.analysis.strategy_contract import STRATEGY_IDS, ContractError
from johanna.intelligence.analysis.strategy_interface import (
    CONTRACT_VERSION,
    INTERFACE_VERSION,
    EvaluationInputs,
    evaluate_strategy,
)
from johanna.intelligence.analysis.strategy_params import (
    DEFAULT_STRATEGY_PARAMETERS,
    PARAMETER_SET,
    PARAMETER_STATUS,
    StrategyParameters,
)

SUITE_VERSION = 1
TREND = "trend_continuation"

# Kept importable from here: the trend-continuation mapping now lives in ``strategy_trend``.
trend_continuation = strategy_trend.evaluate


def evaluate_strategies(
    t6_result: Mapping[str, Any],
    t6: Mapping[str, Any] | None,
    analysis: Mapping[str, Any] | None,
    *,
    parameters: StrategyParameters = DEFAULT_STRATEGY_PARAMETERS,
    mtf: Any = None,
) -> dict[str, Any]:
    """All four strategies on one shared context, in ``STRATEGY_IDS`` order. ``mtf`` (an
    ``analysis.timeframes.MultiTimeframeContext``) is read only by strategies that declare
    higher-timeframe requirements; none do, so it changes nothing today."""
    ctx = build_context(t6_result, t6, analysis)
    # one serialisation: the market-content id and the complete integrity digest (runtime
    # provenance and every candle's open_t included)
    market_id, integrity = context_identity(ctx)
    reference = context_reference(ctx, t6_result, known_id=market_id)  # one reference for all four
    inputs = EvaluationInputs(
        t6_result=t6_result, parameters=parameters, context_ref=reference, mtf=mtf
    )
    # Phase 3 Day 1 orchestration: every strategy is evaluated exactly once, on the same shared
    # context, inside its own failure boundary (``evaluate_strategy``). Each receives its own
    # deep copy of the T6 result, so no strategy can alter another's inputs; the shared context
    # is read-only and is verified unchanged after each strategy. A modified context means the
    # strategies after it saw altered inputs, so the whole cycle fails closed (naming the
    # strategy) instead of passing silently. The fixed order is never a priority: the
    # coordinator's outcome does not depend on it.
    results = {}
    for sid in STRATEGY_IDS:
        own = dataclasses.replace(inputs, t6_result=copy.deepcopy(t6_result))
        results[sid] = evaluate_strategy(sid, ctx, own)
        if context_integrity(ctx) != integrity:
            raise ContractError(
                f"the shared market context was modified during the evaluation cycle (by {sid})"
            )
    assert tuple(results) == STRATEGY_IDS
    return {
        "suite_version": SUITE_VERSION,
        "interface_version": INTERFACE_VERSION,
        "contract_version": CONTRACT_VERSION,
        "context_version": CONTEXT_VERSION,
        "symbol": t6_result.get("symbol"),
        "timeframe": t6_result.get("timeframe"),
        "as_of_utc": t6_result.get("as_of_utc"),
        "snapshot_id": (t6_result.get("inputs") or {}).get("snapshot_id"),
        "context_available": ctx.available,
        "context_reason": ctx.reason,
        "context_id": reference["context_id"],
        "parameter_set": PARAMETER_SET,
        "parameter_status": PARAMETER_STATUS,
        "order": list(STRATEGY_IDS),
        "results": results,
    }
