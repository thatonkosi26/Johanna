"""Strategy 1 -- trend continuation (spec §B.1), as an independent strategy module. Pure.

Trend continuation is the existing T6 setup (``analysis/setups.py``, TC1-TC6 and vetoes). Its
result is *mapped* from the unchanged T6 opportunity -- checklist, vetoes, TC6 level -- and never
recomputed, so its behaviour is exactly T6's (moved here unchanged from ``strategies.py`` so that
all four strategies sit behind the same interface, ``strategy_interface``).

Identity and versioning:
- ``STRATEGY_VERSION`` is the T6 decision-table version (``DECISION_VERSION``): trend
  continuation's rule set *is* that decision table, so a change to its rules is a decision
  version change;
- ``PARAMETER_SET`` names the T6 ``DecisionParameters`` (revision 2.5 §11 defaults, experimental
  and unvalidated); the parameter values actually used are fingerprinted from the T6 result.

Integration (roadmap Day 5, 2026-11-26): this mapping runs only through the shared interface
(``strategy_interface.REGISTRY`` -> ``evaluate_strategy``), which completes and validates the
contract and fails closed. The version is recorded as ``strategy_version`` / ``strategy_ref``
(``trend_continuation@v<DECISION_VERSION>``) on the result, the candidate, the decision record
(``strategy_records``) and the journalled record. Behaviour is pinned to the pre-integration
baseline by ``tests/test_trend_integration.py``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from johanna.intelligence.analysis.decision import DECISION_VERSION
from johanna.intelligence.analysis.strategy_context import StrategyContext
from johanna.intelligence.analysis.strategy_contract import (
    FAIL,
    NOT_EVALUABLE,
    PASS,
    TREND_PARAMETER_SET,
    TREND_PARAMETER_STATUS,
    annotation,
    not_evaluable,
    result,
)

STRATEGY_ID = "trend_continuation"
STRATEGY_VERSION = DECISION_VERSION
PARAMETER_SET = TREND_PARAMETER_SET
PARAMETER_STATUS = TREND_PARAMETER_STATUS
REASON_PREFIXES = ("tc_", "TC", "V")
# Known limitation, preserved deliberately: T6 can leave a not-qualified or not-evaluable
# opportunity without failed conditions (a check that is unavailable or not applicable, or
# unavailable required inputs); the mapping reports T6 unchanged and invents no code, so reason
# codes are not mandatory for trend continuation. Such a result is never qualified and never
# carries a candidate. Changing it is a T6 decision-semantics change, not part of the Day 5
# integration (which preserves behaviour); it needs its own documented decision.
REASON_CODES_REQUIRED = False
# Reason codes that mean a formed setup was invalidated (the T6 vetoes), as opposed to
# conditions that were simply not met (TC1-TC6 failures).
INVALIDATION_CODES = frozenset({"V1_ema50_structure_break", "V2_swing_context_conflict"})
INVALIDATION_CONDITIONS = (
    "V1_ema50_structure_break: an EMA50 structure break against the setup direction (T6 veto)",
    "V2_swing_context_conflict: swing structure conflicting with the setup direction (T6 veto)",
)
# Higher-timeframe requirements (Phase 2 Day 3, analysis.timeframes): none declared. The
# pairing and role are unresolved (design §13 #1), so this strategy reads no HTF data.
TIMEFRAME_REQUIREMENTS: tuple = ()

DEPENDENCIES = (
    "T4 accepted window",
    "T5 indicators and structure",
    "T6 market condition (trend regime, directional bias, swing structure)",
    "T6 trend-continuation opportunity (TC1-TC6, vetoes)",
    "shared structural-level contract (TC6 selected level)",
)


def evaluate(t6_result: Mapping[str, Any], ctx: StrategyContext) -> dict[str, Any]:
    """Strategy 1 mapped from the unchanged T6 opportunity (no recomputation)."""
    version = STRATEGY_VERSION
    decision = t6_result.get("decision") or {}
    if not ctx.available:
        return not_evaluable(STRATEGY_ID, version, ctx, ctx.reason, "tc_input_unavailable")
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
                STRATEGY_ID,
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
                STRATEGY_ID,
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
                STRATEGY_ID,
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
        STRATEGY_ID,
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
