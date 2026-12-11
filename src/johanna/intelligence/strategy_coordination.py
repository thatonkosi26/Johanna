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

Final states: ``NOT_EVALUABLE``, ``EVALUATION_INCOMPLETE``, ``NO_CANDIDATE`` (common),
``CONFLICT_NO_PREFERENCE``, ``CANDIDATES_TIED``, ``BELOW_ESTIMATED_MINIMUM``,
``CANDIDATE_FOR_PHASE4_REVIEW``. Every state is non-actionable; a candidate is not a trade, and
Phase 4 is the sole risk authority.

Version 2 (Phase 3 closure, decisions K1/K2 of 2026-12-04, D-ORCH-1): evaluation integrity.
Every strategy result is classified (``classify_result``):

- **evaluated** (``qualified`` / ``not_qualified`` / ``not_applicable``);
- **input unavailable**: ``not_evaluable`` whose every reason code is on the explicit
  allowlist ``INPUT_UNAVAILABLE_CODES`` for that strategy (non-blocking: a strategy without a
  legitimate input does not stop another, independently qualified strategy from being
  considered);
- **defect**: ``contract_violation``, ``<prefix>evaluation_error`` or a reason code not in the
  strategy's exact reason vocabulary (``REASON_VOCABULARY``; a matching prefix is not enough)
  on a result of **any** status -- these are inspected before the status, so an evaluated
  status cannot hide them; a ``qualified`` result carrying any reason code (the shared
  contract); on ``not_evaluable``, any reason code not on the allowlist; a ``not_qualified`` or
  ``not_applicable`` result without any reason code from a strategy whose shared contract
  requires one (``REASON_CODES_REQUIRED``; Gate7, finding E1); a missing or malformed
  explanation, an unknown status or strategy, a malformed or missing result. A defect means that
  strategy
  was not reliably evaluated, so it might have produced an opposing candidate: the final state
  is ``EVALUATION_INCOMPLETE``, which takes priority over a conflict, ``NO_CANDIDATE`` and any
  preference. The other results are still read and kept (candidates, directions and estimates
  stay visible); nothing is preferred.

Gate8 (K1 as clarified by the user, 2026-12-04): ``classify_result``, ``evaluation_integrity``
and ``coordinate`` accept an optional ``contract_check(strategy_id, result) -> errors`` -- the
shared strategy-result contract (``strategy_interface.result_integrity_errors``: identity
against the suite key, registry versions, invalidation and applicability against the status,
the candidate and its consistency). A result that otherwise classifies as evaluated or input
unavailable but breaks that contract is a defect. This module cannot import the interface (it
imports only the risk engine), so the check is passed in: Phase 4's independent scan always
passes it; without it the classification is the reason-code classification above.

Version 1 records keep ``coordination_version`` 1; nothing historical is rewritten.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from johanna.risk.risk_engine import RISK_POLICY, RiskPolicy, current_policy

COORDINATION_VERSION = 2
EVALUATION_INCOMPLETE = "EVALUATION_INCOMPLETE"
CLASSIFICATION_VERSION = 1
EVALUATED, INPUT_UNAVAILABLE, DEFECT = "evaluated", "input_unavailable", "defect"
STRATEGY_PREFIXES = {
    "trend_continuation": "tc_",
    "breakout_retest": "br_",
    "range_reversal": "rr_",
    "liquidity_sweep_reversal": "ls_",
}
# T6's trend-continuation check and veto identifiers. When T6's opportunity is not evaluable
# (rule R5: a required setup input unavailable), the trend-continuation result is mapped to
# ``not_evaluable`` and carries T6's own failed-check and triggered-veto ids as its reason codes
# (``strategy_trend.evaluate``; e.g. the regression scenario ``t6_not_evaluable_R5`` carries
# ``TC4_pullback``). They are recognised here (K2) without changing that output.
_T6_TC_IDS = (
    "TC1_regime",
    "TC2_bias",
    "TC3_long_term",
    "TC4_pullback",
    "TC5_resumption",
    "TC6_clearance",
    "V1_ema50_structure_break",
    "V2_swing_context_conflict",
)
# Explicit allowlist of recognised input-unavailability reason codes per strategy (K1/K2).
# Anything else on a ``not_evaluable`` result is a defect.
INPUT_UNAVAILABLE_CODES: dict[str, frozenset[str]] = {
    "trend_continuation": frozenset({"tc_input_unavailable", "tc_htf_unavailable", *_T6_TC_IDS}),
    "breakout_retest": frozenset({"br_input_unavailable", "br_htf_unavailable"}),
    "range_reversal": frozenset({"rr_input_unavailable", "rr_htf_unavailable"}),
    "liquidity_sweep_reversal": frozenset({"ls_input_unavailable", "ls_htf_unavailable"}),
}
# Trend continuation only: an R5 result whose T6 checklist marks a check ``unavailable`` but
# fails none (so T6 lists no failed-check id) carries that structured explanation in its
# evidence instead of its reason codes. Only these check ids count, only with result
# ``unavailable``; an empty explanation in both places is a defect.
_TC_UNAVAILABLE_EVIDENCE = frozenset(_T6_TC_IDS[:6])
# Exact reason-code vocabulary per strategy (exact-vocabulary correction, 2026-12-04): every
# identifier the existing implementation can emit for that strategy, and nothing else. Prefixes
# alone never make a code legitimate. Sources (alignment is test-enforced, statically and at
# runtime, in tests/test_phase3_closure.py):
# - the strategy module's own literal codes (strategy_trend / _breakout / _range / _sweep);
# - the shared interface's runtime codes ``<first prefix>evaluation_error`` (its per-strategy
#   failure boundary; always a defect, listed only for completeness) and
#   ``<first prefix>htf_unavailable`` (an unavailable higher-timeframe gate);
# - trend continuation only: T6's six check ids and two veto ids (``analysis/setups.py``), which
#   TC carries unchanged as its reason codes.
# ``contract_violation`` is never a strategy reason: it is always a defect.
_INTERFACE_SUFFIXES = ("evaluation_error", "htf_unavailable")
REASON_VOCABULARY: dict[str, frozenset[str]] = {
    "trend_continuation": frozenset(
        {"tc_input_unavailable", "tc_no_selected_level", *_T6_TC_IDS}
        | {f"tc_{s}" for s in _INTERFACE_SUFFIXES}
    ),
    "breakout_retest": frozenset(
        {
            "br_break_not_confirmed",
            "br_confirmation_missing",
            "br_conflicting_events",
            "br_false_breakout",
            "br_input_unavailable",
            "br_no_established_level",
            "br_no_retest_in_window",
            "br_no_selected_level",
            "br_retest_failed",
            "br_retest_pending",
        }
        | {f"br_{s}" for s in _INTERFACE_SUFFIXES}
    ),
    "range_reversal": frozenset(
        {
            "rr_boundary_not_validated",
            "rr_confirmation_missing",
            "rr_conflicting_events",
            "rr_input_unavailable",
            "rr_no_range",
            "rr_no_reversal_evidence",
            "rr_no_selected_level",
            "rr_range_broken",
            "rr_range_too_narrow",
        }
        | {f"rr_{s}" for s in _INTERFACE_SUFFIXES}
    ),
    "liquidity_sweep_reversal": frozenset(
        {
            "ls_accepted_beyond_level",
            "ls_confirmation_missing",
            "ls_conflicting_events",
            "ls_input_unavailable",
            "ls_no_reference_extreme",
            "ls_no_selected_level",
            "ls_no_sweep",
            "ls_penetration_excessive",
            "ls_penetration_insufficient",
            "ls_reclaim_lost",
        }
        | {f"ls_{s}" for s in _INTERFACE_SUFFIXES}
    ),
}
_EVALUATED_STATUSES = ("qualified", "not_qualified", "not_applicable")
# Whether the shared contract requires at least one reason code on a non-qualified result
# (each strategy module's ``REASON_CODES_REQUIRED``, enforced upstream by
# ``strategy_interface.validate_result``). Mirrored here, not imported, because this module stays
# pure (it may import only ``johanna.risk_engine``); alignment with the interface registry is
# test-enforced (tests/test_phase3_closure.py). Trend continuation does not require codes: T6
# can leave a not-qualified opportunity without failed conditions (``strategy_trend``'s documented
# limitation), and that result is legitimate.
REASON_CODES_REQUIRED: dict[str, bool] = {
    "trend_continuation": False,
    "breakout_retest": True,
    "range_reversal": True,
    "liquidity_sweep_reversal": True,
}


ContractCheck = Callable[[str, Any], list[str]]


def classify_result(
    strategy_id: Any, result: Any, contract_check: ContractCheck | None = None
) -> dict[str, str]:
    """Evaluation-integrity class of one strategy result: ``evaluated``, ``input_unavailable``
    or ``defect`` (with the reason). Pure and deterministic; never raises. With
    ``contract_check`` (Gate8), a result not already a defect is also checked against the
    strategy-result contract; any contradiction (or a failing check) is a defect."""
    got = _classify(strategy_id, result)
    if got["class"] == DEFECT or contract_check is None:
        return got
    try:
        errors = list(contract_check(strategy_id, result))
    except Exception as exc:  # noqa: BLE001 - never raises; a failing check fails closed
        errors = [f"the contract check failed ({type(exc).__name__})"]
    if errors:
        return {
            "class": DEFECT,
            "reason": "the result breaks the strategy-result contract: " + "; ".join(errors[:3]),
        }
    return got


def _classify(strategy_id: Any, result: Any) -> dict[str, str]:
    """The reason-code classification (coordinator v2, K1/K2, E1)."""

    def defect(reason: str) -> dict[str, str]:
        return {"class": DEFECT, "reason": reason}

    if strategy_id not in INPUT_UNAVAILABLE_CODES:
        return defect(f"unknown strategy {strategy_id!r}")
    if not isinstance(result, Mapping):
        return defect("the result is missing or malformed")
    status = result.get("setup_status")
    codes = result.get("reason_codes")
    if not isinstance(codes, list) or not all(isinstance(c, str) and c for c in codes):
        return defect("the reason codes are missing or malformed")
    # Defect codes are inspected before the status, whatever the status (final integrity
    # correction, 2026-12-04): an otherwise evaluated status cannot hide a defect.
    if "contract_violation" in codes:
        return defect("contract_violation: the result broke the shared contract")
    failed = [c for c in codes if c.endswith("evaluation_error")]
    if failed:
        return defect(f"{failed[0]}: the strategy evaluation raised an error")
    unregistered = [c for c in codes if c not in REASON_VOCABULARY[strategy_id]]
    if unregistered:
        return defect(
            f"unrecognised reason {unregistered[0]!r}: not in {strategy_id}'s exact reason "
            "vocabulary"
        )
    if status == "qualified" and codes:
        # the shared contract: a qualified result carries no reason codes
        return defect("a qualified result carrying reason codes")
    if status == "qualified" and result.get("direction") not in ("bullish", "bearish"):
        return defect("a qualified result without a valid direction")
    # Gate7 (finding E1): the coordinator and Phase 4's scan are trust boundaries of their own. A
    # result that bypassed the interface must not pass as evaluated without the explanation its
    # contract requires (an empty ``not_evaluable`` list is handled below, as before).
    if (
        status in ("not_qualified", "not_applicable")
        and not codes
        and REASON_CODES_REQUIRED[strategy_id]
    ):
        return defect(
            f"a {status} result without any explanation: {strategy_id} requires at least one "
            "reason code"
        )
    if status in _EVALUATED_STATUSES:
        return {"class": EVALUATED, "reason": status}
    if status != "not_evaluable":
        return defect(f"unknown setup status {status!r}")
    allowed = INPUT_UNAVAILABLE_CODES[strategy_id]
    unknown = [c for c in codes if c not in allowed]
    if unknown:
        return defect(f"unrecognised not-evaluable reason {unknown[0]!r}")
    if codes:
        return {"class": INPUT_UNAVAILABLE, "reason": ", ".join(codes)}
    if strategy_id == "trend_continuation":
        evidence = result.get("evidence")
        unavailable = (
            [
                e.get("id")
                for e in evidence or []
                if isinstance(e, Mapping)
                and e.get("id") in _TC_UNAVAILABLE_EVIDENCE
                and e.get("result") == "unavailable"
            ]
            if isinstance(evidence, list)
            else []
        )
        if unavailable:
            return {
                "class": INPUT_UNAVAILABLE,
                "reason": "T6 checks unavailable: " + ", ".join(unavailable),
            }
    return defect("not evaluable without any explanation")


def evaluation_integrity(
    results: Any, contract_check: ContractCheck | None = None
) -> dict[str, Any]:
    """Classify all four results (a missing strategy result is a defect); ``contract_check``
    as in ``classify_result``."""
    results = results if isinstance(results, Mapping) else {}
    rows = []
    for sid in (*STRATEGY_PREFIXES, *(s for s in results if s not in STRATEGY_PREFIXES)):
        got = (
            classify_result(sid, results.get(sid), contract_check)
            if sid in results
            else {
                "class": DEFECT,
                "reason": "the strategy result is missing from the suite",
            }
        )
        rows.append({"strategy_id": sid, **got})
    defects = [r for r in rows if r["class"] == DEFECT]
    return {
        "classification_version": CLASSIFICATION_VERSION,
        "complete": not defects,
        "results": rows,
        "defects": [{"strategy_id": r["strategy_id"], "reason": r["reason"]} for r in defects],
    }


RANKING_CRITERIA = [
    "estimated structural ratio meets the Phase 4 minimum (estimate, before spread/costs)",
    "higher estimated structural ratio",
    "fewer strategy cautions",
    "a remaining tie gives no preference (strategy identity is never a tie-breaker)",
]


def _estimate(r: Mapping[str, Any], minimum: float = RISK_POLICY.min_reward_risk) -> dict[str, Any]:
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
        "minimum": minimum,
        "meets_minimum": ratio >= minimum - 1e-12,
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


def coordinate(
    suite: Mapping[str, Any],
    contract_check: ContractCheck | None = None,
    *,
    policy: RiskPolicy | None = None,
) -> dict[str, Any]:
    # The minimum reward:risk of the live policy (the owner's saved value when set); the Risk
    # Engine recomputes this with the policy it evaluates with, so both always agree.
    minimum = (policy if policy is not None else current_policy()).min_reward_risk
    raw = suite.get("results")
    integrity = evaluation_integrity(raw, contract_check)
    # malformed records stay visible as rows but are never read as results
    results: Mapping[str, Mapping[str, Any]] = {
        sid: r
        for sid, r in (raw.items() if isinstance(raw, Mapping) else ())
        if isinstance(r, Mapping)
    }
    rows = [
        {
            "strategy_id": sid,
            "setup_status": r.get("setup_status"),
            "direction": r.get("direction"),
            "applicable": (r.get("applicability") or {}).get("applicable")
            if isinstance(r.get("applicability"), Mapping)
            else None,
            "reason_codes": list(r.get("reason_codes"))
            if isinstance(r.get("reason_codes"), list)
            else [],
            "summary": r.get("summary"),
        }
        for sid, r in results.items()
    ]
    # D16: the coordinator cannot see the Risk Engine's cost source (the user-approved
    # cost-policy registry); the RE verifies costs per proposal and reports them.
    cost_note = (
        "costs are verified by Phase 4 per proposal from the user-approved cost-policy "
        "registry; without current approved terms a proposal is UNVERIFIED and cannot be "
        "approved"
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
        "evaluation_integrity": integrity,
    }
    defect_notes = [f"{d['strategy_id']}: {d['reason']}" for d in integrity["defects"]]
    if not suite.get("context_available"):
        base["final"] = {
            "state": "NOT_EVALUABLE",
            "reasons": [
                f"no strategy evaluable: {suite.get('context_reason')}",
                *(f"evaluation defect: {n}" for n in defect_notes),
            ],
        }
        return base
    defective = {d["strategy_id"] for d in integrity["defects"]}
    qualified = {
        sid: r
        for sid, r in results.items()
        if r.get("setup_status") == "qualified"
        and sid not in defective
        and r.get("direction") in ("bullish", "bearish")
    }
    base["candidates"] = list(qualified)
    for sid, r in qualified.items():
        base["directions"][r["direction"]].append(sid)
        base["estimates"][sid] = _estimate(r, minimum)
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
    if defective:
        # D-ORCH-1 (K1): an unreliably evaluated strategy might have produced an opposing
        # candidate, so no candidate is preferred; the evaluated results remain visible
        bull, bear = base["directions"]["bullish"], base["directions"]["bearish"]
        base["agreement"] = (
            "conflicting"
            if bull and bear
            else "agreeing"
            if len(qualified) > 1
            else "single"
            if qualified
            else "none"
        )
        base["deferred"] = [
            {
                "strategy_id": sid,
                "reason": "evaluation incomplete: another strategy was not reliably evaluated",
            }
            for sid in qualified
        ]
        base["final"] = {
            "state": EVALUATION_INCOMPLETE,
            "reasons": [
                "evaluation incomplete: at least one strategy was not reliably evaluated, so "
                "it could have produced an opposing candidate; no candidate is preferred",
                *(f"evaluation defect: {n}" for n in defect_notes),
                *([f"qualified but not preferred: {', '.join(qualified)}"] if qualified else []),
                *not_qualified_notes,
            ],
        }
        return base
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
                f"{minimum:g} (estimate; Phase 4 would decide)",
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
