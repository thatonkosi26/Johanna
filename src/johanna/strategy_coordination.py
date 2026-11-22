"""Coordinated assessment of the four independent strategy results (pure; read-only).

It never changes, suppresses or erases a strategy result: it *reads* the four results and adds
a separate assessment that explains how they relate:

- **agreement / conflict**: qualified results in one direction agree; qualified results in
  both directions conflict. Interim rule RQ-X-2 (spec §E): a conflict is surfaced and **no**
  candidate is preferred.
- **duplicates** (RQ-X-3): same symbol | timeframe | direction | candle | selected-level edges
  -> one underlying opportunity; every strategy record is kept.
- **overlap**: same-direction candidates on one candle are correlated exposure, never
  diversification; one shared risk budget means at most one candidate goes forward to Phase 4.
- **structural estimate** (Phase 4 conventions, *estimate only*): structure reference +/-
  ``RISK_POLICY.stop_buffer_atr`` x ATR against the selected level's near edge, from the last
  close, before spread, costs and tick rounding. It decides nothing: Phase 4 alone does.
- **ranking** (explicit, deterministic): (1) estimate meets the policy minimum, (2) higher
  estimated ratio, (3) fewer cautions. A remaining tie means **no preference** -- strategy
  identity is never a tie-breaker, and there is no voting.
- **common restrictions**: data quality (the T6 gate), and the production cost gate: while
  ``COST_TERMS`` is empty every Phase 4 proposal is ``UNVERIFIED`` and nothing can be approved.

Final states: ``NOT_EVALUABLE``, ``NO_CANDIDATE`` (common), ``CONFLICT_NO_PREFERENCE``,
``CANDIDATES_TIED``, ``BELOW_ESTIMATED_MINIMUM``, ``CANDIDATE_FOR_PHASE4_REVIEW``. Every state is
non-actionable; a candidate is not a trade, and Phase 4 is the sole risk authority.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from johanna.risk_engine import COST_TERMS, RISK_POLICY

COORDINATION_VERSION = 1
RANKING_CRITERIA = [
    "estimated structural ratio meets the Phase 4 minimum (estimate, before spread/costs)",
    "higher estimated structural ratio",
    "fewer strategy cautions",
    "a remaining tie gives no preference (strategy identity is never a tie-breaker)",
]


def _estimate(r: Mapping[str, Any]) -> dict[str, Any]:
    """Phase 4's structural conventions applied to a qualified result (estimate only)."""
    ctx = r.get("market_context") or {}
    price, atr = ctx.get("price_reference"), ctx.get("atr")
    ref, level = r.get("structure_reference") or {}, r.get("selected_level") or {}
    bull = r.get("direction") == "bullish"
    if not all(
        isinstance(x, int | float)
        for x in (price, atr, ref.get("price"), level.get("low"), level.get("high"))
    ):
        return {"available": False, "reason": "structure reference, level, price or ATR missing"}
    buffer = RISK_POLICY.stop_buffer_atr * atr
    protective = ref["price"] - buffer if bull else ref["price"] + buffer
    edge = level["low"] if bull else level["high"]
    risk = price - protective if bull else protective - price
    reward = edge - price if bull else price - edge
    if risk <= 0 or reward <= 0:
        return {
            "available": True,
            "ratio": None,
            "meets_minimum": False,
            "reason": "the reference no longer lies on the protective side of the close",
        }
    ratio = reward / risk
    return {
        "available": True,
        "ratio": ratio,
        "minimum": RISK_POLICY.min_reward_risk,
        "meets_minimum": ratio >= RISK_POLICY.min_reward_risk - 1e-12,
        "reference_price": price,
        "protective_level": protective,
        "level_edge": edge,
        "note": "estimate with Phase 4 conventions before spread, costs and tick rounding; "
        "decides nothing",
    }


def _duplicate_key(r: Mapping[str, Any]) -> str:
    level = r.get("selected_level") or {}
    return "|".join(
        str(x)
        for x in (
            r.get("symbol"),
            r.get("timeframe"),
            r.get("direction"),
            r.get("as_of_utc"),
            level.get("low"),
            level.get("high"),
        )
    )


def coordinate(suite: Mapping[str, Any]) -> dict[str, Any]:
    results: Mapping[str, Mapping[str, Any]] = suite.get("results") or {}
    rows = [
        {
            "strategy_id": sid,
            "setup_status": r.get("setup_status"),
            "direction": r.get("direction"),
            "applicable": (r.get("applicability") or {}).get("applicable"),
            "reason_codes": list(r.get("reason_codes") or []),
            "summary": r.get("summary"),
        }
        for sid, r in results.items()
    ]
    cost_note = (
        "production cost terms are empty: every Phase 4 proposal is UNVERIFIED and none can be "
        "approved"
        if not COST_TERMS.configured
        else "production cost terms configured: Phase 4 verifies them per proposal"
    )
    base: dict[str, Any] = {
        "coordination_version": COORDINATION_VERSION,
        "strategies": rows,
        "candidates": [],
        "agreement": "none",
        "directions": {"bullish": [], "bearish": []},
        "duplicates": [],
        "overlaps": [],
        "estimates": {},
        "ranking": [],
        "ranking_criteria": RANKING_CRITERIA,
        "preferred": None,
        "deferred": [],
        "restrictions": {
            "data_quality": "passed" if suite.get("context_available") else "refused",
            "costs": cost_note,
            "risk_authority": "Phase 4 (unchanged policy); a candidate is not a trade",
        },
        "final": None,
        "individual_results_preserved": True,
    }
    if not suite.get("context_available"):
        base["final"] = {
            "state": "NOT_EVALUABLE",
            "reasons": [f"no strategy evaluable: {suite.get('context_reason')}"],
        }
        return base
    qualified = {sid: r for sid, r in results.items() if r.get("setup_status") == "qualified"}
    base["candidates"] = list(qualified)
    for sid, r in qualified.items():
        base["directions"][r["direction"]].append(sid)
        base["estimates"][sid] = _estimate(r)
    groups: dict[str, list[str]] = {}
    for sid, r in qualified.items():
        groups.setdefault(_duplicate_key(r), []).append(sid)
    base["duplicates"] = [
        {"key": key, "strategies": ids, "note": "one underlying opportunity; records kept"}
        for key, ids in groups.items()
        if len(ids) > 1
    ]
    for direction, ids in base["directions"].items():
        if len(ids) > 1:
            base["overlaps"].append(
                {
                    "direction": direction,
                    "strategies": ids,
                    "note": "same direction on the same candle: correlated exposure, not "
                    "diversification; one shared risk budget",
                }
            )
    not_qualified_notes = [
        f"{row['strategy_id']}: {row['setup_status']}"
        + (f" ({', '.join(row['reason_codes'][:3])})" if row["reason_codes"] else "")
        for row in rows
        if row["setup_status"] != "qualified"
    ]
    if not qualified:
        base["final"] = {
            "state": "NO_CANDIDATE",
            "reasons": ["no strategy qualified on this candle", *not_qualified_notes],
        }
        return base
    bull, bear = base["directions"]["bullish"], base["directions"]["bearish"]
    if bull and bear:
        base["agreement"] = "conflicting"
        base["deferred"] = [
            {"strategy_id": sid, "reason": "opposing qualified results (RQ-X-2 interim rule)"}
            for sid in qualified
        ]
        base["final"] = {
            "state": "CONFLICT_NO_PREFERENCE",
            "reasons": [
                f"bullish: {', '.join(bull)}; bearish: {', '.join(bear)}",
                "both directions are surfaced; no candidate is preferred (spec §E, RQ-X-2)",
                *not_qualified_notes,
            ],
        }
        return base
    base["agreement"] = "agreeing" if len(qualified) > 1 else "single"
    # ranking over distinct opportunities (duplicates count once; their records remain)

    def score(sid: str) -> tuple:
        est = base["estimates"][sid]
        ratio = est.get("ratio") if est.get("available") else None
        return (
            1 if est.get("meets_minimum") else 0,
            ratio if isinstance(ratio, int | float) else -1.0,
            -len(qualified[sid].get("cautions") or []),
        )

    ordered = sorted(qualified, key=lambda sid: score(sid), reverse=True)
    base["ranking"] = [
        {"strategy_id": sid, "score": list(score(sid)), "estimate": base["estimates"][sid]}
        for sid in ordered
    ]
    top = ordered[0]
    if not base["estimates"][top].get("meets_minimum"):
        base["deferred"] = [
            {"strategy_id": sid, "reason": "estimated structural ratio below the Phase 4 minimum"}
            for sid in ordered
        ]
        base["final"] = {
            "state": "BELOW_ESTIMATED_MINIMUM",
            "reasons": [
                f"best estimate {base['estimates'][top].get('ratio')} is below "
                f"{RISK_POLICY.min_reward_risk:g} (estimate; Phase 4 would decide)",
                *not_qualified_notes,
            ],
        }
        return base
    same_group = next((g for g in groups.values() if top in g), [top])
    # equal on every criterion -> no preference, duplicates included (identity never decides)
    tied = [sid for sid in ordered[1:] if score(sid) == score(top)]
    if tied:
        base["deferred"] = [
            {"strategy_id": sid, "reason": "tied on every ranking criterion: no preference"}
            for sid in [top, *tied]
        ]
        base["final"] = {
            "state": "CANDIDATES_TIED",
            "reasons": [
                f"{', '.join([top, *tied])} tie on every criterion; no preference",
                *not_qualified_notes,
            ],
        }
        return base
    base["preferred"] = top
    base["deferred"] = [
        {
            "strategy_id": sid,
            "reason": "same underlying opportunity as the preferred candidate (duplicate)"
            if sid in same_group
            else "competing for the same risk budget on this candle",
        }
        for sid in ordered[1:]
    ]
    base["final"] = {
        "state": "CANDIDATE_FOR_PHASE4_REVIEW",
        "reasons": [
            f"preferred: {top} ({qualified[top]['direction']}), estimated structural ratio "
            f"{base['estimates'][top]['ratio']:.2f}",
            "Phase 4 must still construct and verify it; " + cost_note,
            *not_qualified_notes,
        ],
    }
    return base
