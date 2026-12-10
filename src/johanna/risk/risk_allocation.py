"""Phase 7: simultaneous allocation -- the combined risk of several approved proposals.

Each Risk Engine assessment checks one proposal against the account *as it is*. Two proposals
approved in the same decision cycle could each fit alone and together breach a limit. This
module checks the approved, decision-eligible (M15) proposals of one cycle **together** and
applies the verdicts through ``risk_engine.apply_allocation`` (lower-only: an allocation can
reject or leave unverified, never approve).

Rule (deterministic and idempotent; ``docs/PHASE_7_COST_AND_RISK_INTELLIGENCE.md``):

1. Candidates: complete M15 members whose RE result is ``APPROVED_FOR_MANUAL_REVIEW`` and
   internally consistent (``opportunities.re_consistency``). Research timeframes are never
   allocated (they never authorise review).
2. Inputs must be one account state: every candidate's RE result must name the verified account
   server and have read the same number of open positions and pending orders as the cycle's
   single exposure sample; otherwise every candidate is UNVERIFIED (``INPUT_UNAVAILABLE``). An
   untrusted exposure sample means allocation is *not evaluated* and nothing is changed -- the
   resolver already turns untrusted exposure into a temporary WAIT, and that is preserved.
3. Order: the ranking key (structural exposure tier, verified net reward:risk desc, gross
   desc, fewer cautions). Equal keys form one group, processed **all-or-none** -- never a
   symbol, identity or input-order tie-break.
4. Each group is added to the already-accepted proposals only if the combined set satisfies
   every limit: open positions, daily risk, directional currency risk, correlated-group risk
   (pairwise correlation between proposals; unknown correlation is never zero) and free margin
   and margin level for the summed margin. A certain breach rejects the whole group
   (``ALLOCATION``); a breach that depends only on unknown correlation leaves the group
   UNVERIFIED (``CORRELATION``).

Pure apart from the optional ``correlate`` callable (a read-only estimate source).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from johanna.intelligence.opportunities import (
    DECISION_TIMEFRAME,
    assess_exposure,
    re_consistency,
)
from johanna.intelligence.opportunities import (
    correlation as structural_correlation,
)
from johanna.risk.risk_engine import (
    APPROVED,
    RISK_POLICY,
    RiskPolicy,
    apply_allocation,
    pair_legs,
)

ALLOCATION_VERSION = 1
RULE = [
    "candidates: complete M15 members with a consistent RE APPROVED_FOR_MANUAL_REVIEW result",
    "one account state: same server and the same open positions/orders count as the cycle's "
    "exposure sample, else every candidate UNVERIFIED",
    "order: exposure tier, net reward:risk desc, gross desc, fewer cautions; equal keys are one "
    "group decided all-or-none (no arbitrary tie-break)",
    "a group is accepted only if the combined set meets the open-position, daily, currency, "
    "correlated-group, free-margin and margin-level limits",
    "certain breach -> the group is REJECTED (ALLOCATION); breach only under unknown "
    "correlation -> UNVERIFIED (CORRELATION); lower-only, never an approval",
]
Correlate = Callable[[str, str], Mapping[str, Any] | None]
# The RE publishes money amounts rounded to the account currency's digits (2 for USC); a
# combined check allows half a unit so a proposal sized exactly to a limit is not rejected on
# rounding alone (review L7).
_SLACK = 0.005


def _finite(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _legs(symbol: Any, side: Any) -> dict[str, str] | None:
    legs = pair_legs(symbol)
    if legs is None or side not in ("buy", "sell"):
        return None
    base, quote = legs
    return {base: "long", quote: "short"} if side == "buy" else {base: "short", quote: "long"}


def _side(re: Mapping[str, Any]) -> str | None:
    """The RE result's trade side (``direction`` is ``BUY``/``SELL``)."""
    return {"BUY": "buy", "SELL": "sell"}.get(re.get("direction"))


def _risk(re: Mapping[str, Any]) -> float | None:
    sizing = re.get("sizing") if isinstance(re.get("sizing"), Mapping) else {}
    for key in ("final_loss", "estimated_loss"):
        if _finite(sizing.get(key)) and sizing[key] >= 0:
            return float(sizing[key])
    return None


def _candidate(member: Mapping[str, Any]) -> dict[str, Any] | None:
    re = member.get("re")
    if (
        member.get("status") != "complete"
        or member.get("timeframe") != DECISION_TIMEFRAME
        or not isinstance(re, Mapping)
        or re.get("status") != APPROVED
        or re_consistency(re)
    ):
        return None
    net = (re.get("net_reward_risk") or {}).get("value")
    margin = re.get("margin") if isinstance(re.get("margin"), Mapping) else {}
    daily = re.get("daily_risk") if isinstance(re.get("daily_risk"), Mapping) else {}
    exposure = re.get("exposure") if isinstance(re.get("exposure"), Mapping) else {}
    return {
        "symbol": member.get("symbol"),
        "broker_symbol": re.get("broker_symbol"),
        "side": _side(re),
        "risk": _risk(re),
        "net": net if _finite(net) else None,
        "gross": re.get("gross_reward_risk") if _finite(re.get("gross_reward_risk")) else None,
        "cautions": len(member.get("cautions") or []),
        "margin": margin.get("estimated") if _finite(margin.get("estimated")) else None,
        "margin_view": margin,
        "daily": daily,
        "exposure": exposure,
        "server": ((re.get("provenance") or {}).get("account") or {}).get("server"),
        "member": member,
    }


def _key(c: Mapping[str, Any], tier: int) -> tuple:
    return (
        tier,
        -c["net"] if c["net"] is not None else math.inf,
        -c["gross"] if c["gross"] is not None else math.inf,
        c["cautions"],
    )


def _pair_correlated(
    a: Mapping[str, Any], b: Mapping[str, Any], correlate: Correlate | None, threshold: float
) -> bool | None:
    """True / False / None (unknown) for two proposals, using the conservative upper bound."""
    same_side = a["side"] == b["side"]
    legs_a, legs_b = pair_legs(a["symbol"]), pair_legs(b["symbol"])
    if legs_a is not None and legs_a == legs_b:
        return same_side
    estimate = correlate(a["symbol"], b["symbol"]) if correlate is not None else None
    if not isinstance(estimate, Mapping) or estimate.get("status") != "estimated":
        return None
    lo, hi = estimate.get("ci_low"), estimate.get("ci_high")
    if not (_finite(lo) and _finite(hi)):
        return None
    sign = 1.0 if same_side else -1.0
    return max(lo * sign, hi * sign) >= threshold


def _combined(
    chosen: Sequence[Mapping[str, Any]],
    base: Mapping[str, Any],
    policy: RiskPolicy,
    correlate: Correlate | None,
) -> tuple[str, str, str | None]:
    """``("ok"|"breach"|"unknown", reason, category)`` for a combined set of proposals.

    The set is processed in a canonical (symbol, side) order so the reason text, not only the
    outcome, is independent of the input order. Limits allow ``_SLACK`` (half a cent) because
    the RE publishes amounts rounded to the account currency's digits."""
    chosen = sorted(chosen, key=lambda c: (str(c["symbol"]), str(c["side"])))
    count = base["count"] + len(chosen)
    if count > policy.max_open_positions:
        return (
            "breach",
            f"{base['count']} open/pending + {len(chosen)} simultaneous proposal(s) = {count} "
            f"exceeds the limit of {policy.max_open_positions}",
            "ALLOCATION",
        )
    total = math.fsum(sorted(c["risk"] for c in chosen))
    if base["used"] + total > base["daily_limit"] + _SLACK:
        return (
            "breach",
            f"daily risk {base['used']:.2f} used + {total:.2f} combined proposals exceeds the "
            f"limit {base['daily_limit']:.2f}",
            "ALLOCATION",
        )
    # Only the proposals' own legs are checked (as the RE does): an existing over-exposure in
    # an unrelated currency is not a reason to reject these proposals.
    sums: dict[tuple[str, str], list[float]] = {}
    for c in chosen:
        for currency, direction in (_legs(c["symbol"], c["side"]) or {}).items():
            sums.setdefault((currency, direction), []).append(c["risk"])
    for key in sums:
        if key in base["currency"]:
            sums[key].append(base["currency"][key])
    limit = base["reference"] * policy.max_currency_risk
    for (currency, direction), values in sorted(sums.items()):
        value = math.fsum(sorted(values))
        if value > limit + _SLACK:
            return (
                "breach",
                f"combined {direction} {currency} risk {value:.2f} exceeds the currency limit "
                f"{limit:.2f}",
                "ALLOCATION",
            )
    group_limit = base["reference"] * policy.max_correlated_risk
    unknown_breach = None
    for c in chosen:
        known = [c["base_known"], c["risk"]]
        unknown = []
        for other in chosen:
            if other is c:
                continue
            related = _pair_correlated(c, other, correlate, policy.correlation_threshold)
            if related is True:
                known.append(other["risk"])
            elif related is None:
                unknown.append(other["risk"])
        known_total = math.fsum(sorted(known))
        if known_total > group_limit + _SLACK:
            return (
                "breach",
                f"combined correlated risk {known_total:.2f} for {c['symbol']} exceeds the "
                f"correlated-group limit {group_limit:.2f}",
                "ALLOCATION",
            )
        worst = known_total + math.fsum(sorted(unknown)) + c["base_unknown"]
        if worst > group_limit + _SLACK and unknown_breach is None:
            unknown_breach = (
                f"correlated risk for {c['symbol']} could reach {worst:.2f} (limit "
                f"{group_limit:.2f}) if the proposals whose correlation is not established are "
                "correlated"
            )
    margin = math.fsum(sorted(c["margin"] for c in chosen))
    free_after = base["free_margin"] - margin
    if free_after <= 0:
        return (
            "breach",
            f"combined margin {margin:.2f} exceeds the free margin {base['free_margin']:.2f}",
            "ALLOCATION",
        )
    used_after = base["margin_used"] + margin
    if base["margin_call"] is not None and used_after > 0:
        level = base["equity"] / used_after * 100
        if level <= base["margin_call"]:
            return (
                "breach",
                f"margin level after the combined proposals {level:.0f}% would be at or below "
                f"the margin call {base['margin_call']:g}%",
                "ALLOCATION",
            )
    if unknown_breach is not None:
        return "unknown", unknown_breach, "CORRELATION"
    return "ok", "the combined proposals meet every limit", None


def allocate(
    members: Sequence[Mapping[str, Any]],
    exposure_sample: Any,
    account_server: Any,
    resolved_at: Any,
    *,
    policy: RiskPolicy = RISK_POLICY,
    correlate: Correlate | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return ``(members, summary)``: members with allocation verdicts applied to their RE
    results (new dicts; inputs unchanged) and the allocation summary for the opportunity set."""
    out = [dict(m) for m in members]
    candidates = [c for c in (_candidate(m) for m in out) if c is not None]
    summary: dict[str, Any] = {
        "allocation_version": ALLOCATION_VERSION,
        "status": "no_candidates",
        "reason": None,
        "rule": RULE,
        "candidates": len(candidates),
        "groups": [],
        "limits": {
            "max_open_positions": policy.max_open_positions,
            "max_daily_risk_pct": policy.max_daily_risk * 100,
            "max_currency_risk_pct": policy.max_currency_risk * 100,
            "max_correlated_risk_pct": policy.max_correlated_risk * 100,
            "correlation_threshold": policy.correlation_threshold,
        },
        "totals": None,
    }
    if not candidates:
        summary["reason"] = "no approved decision-eligible (M15) proposal in this cycle"
        return out, summary
    exposure = assess_exposure(exposure_sample, account_server, resolved_at)
    if exposure.get("status") != "trusted":
        summary["status"] = "not_evaluated"
        summary["reason"] = (
            f"exposure {exposure.get('status')}: {exposure.get('reason')} (the resolver's "
            "temporary WAIT applies; nothing is allocated)"
        )
        return out, summary

    def mark(c: Mapping[str, Any], verdict: dict[str, Any]) -> None:
        index = next(i for i, m in enumerate(out) if m is c["member"])
        updated = dict(out[index])
        updated["re"] = apply_allocation(c["member"]["re"], verdict)
        out[index] = updated

    count = exposure["position_count"] + exposure["pending_order_count"]
    problems = []
    for c in candidates:
        daily = c["daily"]
        if c["server"] != account_server:
            problems.append(f"{c['symbol']}: RE account server differs from the verified account")
        elif daily.get("positions", -1) + daily.get("pending_orders", -1) != count:
            problems.append(f"{c['symbol']}: open exposure changed between the reads")
        elif not all(_finite(v) for v in (c["risk"], c["margin"])) or c["side"] is None:
            problems.append(f"{c['symbol']}: verified risk, margin or side missing")
        elif not all(_finite(daily.get(k)) for k in ("used", "limit")):
            problems.append(f"{c['symbol']}: daily risk not verified")
    sample_value = exposure_sample.get("value") or {}
    sample_items = [*(sample_value.get("positions") or []), *(sample_value.get("orders") or [])]
    unbounded = sorted(
        str(i.get("symbol"))
        for i in sample_items
        if (i.get("risk_to_stop") or {}).get("status") == "unbounded"
    )
    if unbounded:
        reason = (
            f"open exposure without a stop-loss ({', '.join(unbounded)}): risk is unbounded, so "
            "no simultaneous proposal can be allocated"
        )
        for c in candidates:
            mark(c, {"outcome": "rejected", "reason": reason, "category": "RISK_LIMIT"})
        summary.update(status="evaluated", reason=reason)
        return out, summary
    open_risk = 0.0
    for item in sample_items:
        risk = item.get("risk_to_stop") or {}
        if risk.get("status") != "verified" or not _finite(risk.get("amount")):
            problems.append(f"risk of the open {item.get('symbol')} item is not verified")
        else:
            open_risk += float(risk["amount"])
    for c in candidates:
        daily = c["daily"]
        read = [daily.get("open_position_risk"), daily.get("pending_order_risk")]
        if not all(_finite(x) for x in read) or abs(sum(read) - open_risk) > 0.01 + 1e-9:
            problems.append(f"{c['symbol']}: open risk differs from the cycle's exposure sample")
    margin_views = [c["margin_view"] for c in candidates]
    if not problems and not all(
        _finite(v.get(k))
        for v in margin_views
        for k in ("free_margin_before", "margin_used_before", "equity")
    ):
        problems.append("account margin baseline not verified")
    if problems:
        reason = "simultaneous allocation not verified: " + "; ".join(sorted(problems))
        for c in candidates:
            mark(c, {"outcome": "unverified", "reason": reason, "category": "INPUT_UNAVAILABLE"})
        summary.update(status="unverified", reason=reason)
        return out, summary

    # One conservative baseline across the candidates' own (consistent) reads.
    calls = [v.get("margin_call_percent") for v in margin_views]
    reference = min(
        (c["exposure"].get("reference_capital") for c in candidates), key=lambda x: x or math.inf
    )
    base = {
        "count": count,
        "used": max(c["daily"]["used"] for c in candidates),
        "daily_limit": min(c["daily"]["limit"] for c in candidates),
        "reference": reference if _finite(reference) else 0.0,
        "free_margin": min(v["free_margin_before"] for v in margin_views),
        "margin_used": max(v["margin_used_before"] for v in margin_views),
        "equity": min(v["equity"] for v in margin_views),
        "margin_call": max((x for x in calls if _finite(x)), default=None),
        "currency": {},
    }
    for item in sample_items:
        risk = float((item.get("risk_to_stop") or {})["amount"])  # verified above
        legs = _legs(item.get("symbol"), item.get("side"))
        if legs is None:  # unclassifiable: counts against every direction (conservative)
            for c in candidates:
                for key in (_legs(c["symbol"], c["side"]) or {}).items():
                    base["currency"][key] = base["currency"].get(key, 0.0) + risk
            continue
        for key in legs.items():
            base["currency"][key] = base["currency"].get(key, 0.0) + risk
    for c in candidates:
        group = c["exposure"].get("correlated_group") or {}
        c["base_known"] = group.get("known_risk") if _finite(group.get("known_risk")) else 0.0
        c["base_unknown"] = group.get("unknown_risk") if _finite(group.get("unknown_risk")) else 0.0
        c["tier"] = structural_correlation({"symbol": c["symbol"]}, exposure).get("tier", 0)

    groups: dict[tuple, list[dict[str, Any]]] = {}
    for c in candidates:
        groups.setdefault(_key(c, c["tier"]), []).append(c)
    accepted: list[dict[str, Any]] = []
    for position, key in enumerate(sorted(groups), start=1):
        group = groups[key]
        outcome, reason, category = _combined([*accepted, *group], base, policy, correlate)
        symbols = sorted(str(c["symbol"]) for c in group)
        verdict_outcome = {"ok": "allocated", "breach": "rejected", "unknown": "unverified"}[
            outcome
        ]
        if len(group) > 1 and outcome != "ok":
            reason += f" (tied group of {len(group)}: decided together, no arbitrary tie-break)"
        for c in group:
            mark(
                c,
                {
                    "outcome": verdict_outcome,
                    "reason": reason,
                    "category": category or "ALLOCATION",
                    "group": position,
                    "tied": len(group) > 1,
                },
            )
        if outcome == "ok":
            accepted.extend(group)
        summary["groups"].append(
            {
                "group": position,
                "symbols": symbols,
                "tied": len(group) > 1,
                "outcome": verdict_outcome,
                "reason": reason,
                "key": {
                    "exposure_tier": key[0],
                    "net_reward_risk": -key[1] if math.isfinite(key[1]) else None,
                    "gross_reward_risk": -key[2] if math.isfinite(key[2]) else None,
                    "cautions": key[3],
                },
            }
        )
    summary.update(
        status="evaluated",
        reason=f"{len(accepted)} of {len(candidates)} approved proposal(s) fit together",
        totals={
            "accepted_risk": round(math.fsum(sorted(c["risk"] for c in accepted)), 4),
            "accepted_margin": round(math.fsum(sorted(c["margin"] for c in accepted)), 4),
            "daily_used_before": round(base["used"], 4),
            "daily_limit": round(base["daily_limit"], 4),
            "free_margin_before": round(base["free_margin"], 4),
            "open_before": count,
        },
    )
    return out, summary
