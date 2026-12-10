"""R-Phase 4: opportunity detection and ranking across one explicitly requested cycle (pure).

Downstream of the frozen Phase 3 contracts and of the risk engine (RE, ``risk_engine``; it calls
itself "Phase 4" but is not roadmap R-Phase 4). This module only *reads* their outputs:

- **opportunity records** (DD-01): one per qualified, non-defective strategy candidate of each
  cycle member, keeping the original candidate and RE outcome unchanged;
- **classification** (DD-02/03): only an RE ``APPROVED_FOR_MANUAL_REVIEW`` result that is
  consistent with its own validations, bound to the candidate and on the decision timeframe
  (M15, DD-06) is ``ACTIONABLE``; rejected, unverified, candidate-only and research-only records
  stay visible and are never promoted;
- **cycle identity** (DD-04/26): a deterministic, permutation-invariant ``cycle_id``;
- **links** (DD-08/09): exact-key duplicates (the coordinator's own key), same-direction
  overlaps and opposite-direction conflicts -- links only, nothing is deleted;
- **exposure** (DD-11..14): structural correlation (same symbol or a shared currency leg) from
  one read-only exposure sample; uncertainty never counts as zero exposure;
- **ranking** (DD-07): actionable opportunities only, by exposure tier, verified net R:R, gross
  R:R and fewer cautions; equal keys stay tied (no symbol, strategy, id or order tie-break).

Nothing here can change an RE status, construct a trade or authorise execution.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from johanna.intelligence.strategy_coordination import _duplicate_key as coordinator_duplicate_key
from johanna.intelligence.strategy_coordination import classify_result
from johanna.risk.risk_engine import (
    APPROVED,
    ISO_CURRENCIES,  # noqa: F401 - re-exported (Phase 7: single source in risk_engine)
    MANDATORY_AREAS,
    REJECTED,
    RISK_POLICY,
    STRATEGY_IDS,
    UNVERIFIED,
    current_policy,
    pair_legs,
)

OPPORTUNITY_SET_VERSION = 1
MAX_CYCLE_MEMBERS = 4
DECISION_TIMEFRAME = "M15"  # the only decision-eligible timeframe (DD-06)
AUTHORISING_STATE = "CANDIDATE_FOR_PHASE4_REVIEW"

# Classifications (exactly one per opportunity record).
ACTIONABLE = "ACTIONABLE"
APPROVED_RESEARCH_ONLY = "APPROVED_RESEARCH_ONLY"
REJECTED_RESEARCH = "REJECTED_RESEARCH"
UNVERIFIED_RESEARCH = "UNVERIFIED_RESEARCH"
CANDIDATE_ONLY = "CANDIDATE_ONLY"
CLASSIFICATIONS = (
    ACTIONABLE,
    APPROVED_RESEARCH_ONLY,
    REJECTED_RESEARCH,
    UNVERIFIED_RESEARCH,
    CANDIDATE_ONLY,
)
RE_STATUS_CLASSIFICATION = {
    APPROVED: ACTIONABLE,  # subject to consistency, binding and the decision timeframe
    REJECTED: REJECTED_RESEARCH,
    UNVERIFIED: UNVERIFIED_RESEARCH,
}

# ISO 4217 codes and ``pair_legs`` now live in ``risk_engine`` (Phase 7: one source of truth for
# structural exposure); re-exported here for existing importers.
# Phase 7: the exposure limits are ENFORCED by the Risk Engine's fixed policy (``exposure``
# area) and by simultaneous allocation. The saved trading-configuration preferences of the same
# names are compared with them, never applied.
ENFORCED_LIMITS = {
    "max_open_positions": RISK_POLICY.max_open_positions,
    "max_currency_risk_pct": RISK_POLICY.max_currency_risk * 100,
    "max_correlated_risk_pct": RISK_POLICY.max_correlated_risk * 100,
    "correlation_threshold": RISK_POLICY.correlation_threshold,
}


def enforced_limits() -> dict[str, Any]:
    """The exposure limits in force now (the owner's saved values when set; 2026-12-10)."""
    p = current_policy()
    return {
        "max_open_positions": p.max_open_positions,
        "max_currency_risk_pct": p.max_currency_risk * 100,
        "max_correlated_risk_pct": p.max_correlated_risk * 100,
        "correlation_threshold": p.correlation_threshold,
    }


def _re_minimum(re: Mapping[str, Any]) -> float:
    """The minimum reward:risk the Risk Engine evaluated with (its recorded policy)."""
    value = (re.get("policy") or {}).get("min_reward_risk") if isinstance(re, Mapping) else None
    return float(value) if _finite(value) else RISK_POLICY.min_reward_risk


# Exposure freshness: the existing RE analysis-age policy value (an exposure sample older than a
# usable analysis is not current for this cycle).
EXPOSURE_MAX_AGE_SECONDS = RISK_POLICY.max_analysis_age_seconds

RANKING_RULE = [
    "actionable opportunities only (RE APPROVED_FOR_MANUAL_REVIEW, consistent, bound, M15)",
    "exposure tier: not structurally correlated with existing exposure before correlated",
    "verified net reward:risk, descending",
    "gross reward:risk, descending",
    "fewer recorded strategy cautions",
    "a remaining tie stays a tie: no symbol, strategy, identity or ordering tie-break",
]


class CycleRequestError(ValueError):
    """An invalid cycle request (refused explicitly; never truncated or repaired)."""


# ------------------------------------------------------------------ helpers
def _finite(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def fingerprint(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def parse_utc(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None and parsed.utcoffset() is not None else None


# ------------------------------------------------------------------ cycle request
def validate_members(
    members: Any, normalise: Any, supported_timeframes: Sequence[str]
) -> list[dict[str, str]]:
    """Validate an explicit cycle request: 1..4 members, each ``{"symbol", "timeframe"}``,
    unique after ``normalise(symbol) -> pair | None``. Raises ``CycleRequestError``; never
    truncates, drops or repairs a request."""
    if not isinstance(members, list | tuple) or not members:
        raise CycleRequestError("a cycle needs between 1 and 4 members")
    if len(members) > MAX_CYCLE_MEMBERS:
        raise CycleRequestError(
            f"a cycle has at most {MAX_CYCLE_MEMBERS} members; {len(members)} were requested "
            "(nothing was truncated)"
        )
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in members:
        if not isinstance(item, Mapping):
            raise CycleRequestError("each member must be an object with symbol and timeframe")
        symbol, timeframe = item.get("symbol"), item.get("timeframe")
        if not isinstance(symbol, str) or not symbol.strip():
            raise CycleRequestError("each member needs a symbol")
        if not isinstance(timeframe, str) or timeframe.strip().upper() not in supported_timeframes:
            raise CycleRequestError(
                f"unsupported timeframe {timeframe!r}: use {', '.join(supported_timeframes)}"
            )
        pair = normalise(symbol.strip())
        if pair is None:
            raise CycleRequestError(f"unsupported symbol {symbol!r}")
        key = (pair, timeframe.strip().upper())
        if key in seen:
            raise CycleRequestError(f"duplicate member {key[0]} {key[1]}")
        seen.add(key)
        out.append({"symbol": key[0], "timeframe": key[1], "requested_symbol": symbol.strip()})
    return out


def cycle_id(members: Sequence[Mapping[str, Any]]) -> str:
    """Deterministic, permutation-invariant id from the sorted member keys with each member's
    candle (``as_of_utc``) and ``snapshot_id`` -- or its failure marker."""
    keys = sorted(
        (
            str(m.get("symbol")),
            str(m.get("timeframe")),
            str(m.get("as_of_utc")),
            str(m.get("snapshot_id")),
            "complete" if m.get("status") == "complete" else f"incomplete:{m.get('reason')}",
        )
        for m in members
    )
    return (
        "cyc-" + fingerprint({"opportunity_set_version": OPPORTUNITY_SET_VERSION, "m": keys})[:32]
    )


def outcome_cycle_id(
    input_id: str, opportunity_set: Mapping[str, Any], decision: Mapping[str, Any]
) -> str:
    """The cycle identity used for idempotency: the input id (``cycle_id``) plus a fingerprint
    of the decision-relevant outcome -- the final state, reason codes, presented opportunities,
    each opportunity's classification, RE status and validity and per-opportunity restriction
    codes, the exposure status and the M15 completeness. Identical evaluations share an id (a
    replay); any changed outcome is a different cycle, recorded on its own. Volatile texts
    (sample ages, times) are excluded so a genuinely identical evaluation stays a replay."""
    outcome = {
        "state": decision.get("state"),
        "reasons": sorted({str(r.get("code")) for r in decision.get("reasons") or []}),
        "presented": sorted(decision.get("presented") or []),
        "opportunities": sorted(
            (
                str(o.get("opportunity_id")),
                str(o.get("classification")),
                str(o.get("re_status")),
                str(o.get("state")),
                ",".join(sorted(str(r.get("code")) for r in o.get("restrictions") or [])),
            )
            for o in decision.get("opportunities") or []
        ),
        "valid_until": sorted(
            str((o.get("re") or {}).get("valid_until_utc"))
            for o in opportunity_set.get("opportunities") or []
        ),
        "exposure": (opportunity_set.get("exposure") or {}).get("status"),
        "decision_complete": (opportunity_set.get("completeness") or {}).get("decision_complete"),
    }
    return "cyc-" + fingerprint({"input": input_id, "outcome": outcome})[:32]


def cycle_scope(members: Sequence[Mapping[str, Any]]) -> str:
    """The cycle's member set without times (transition history is kept per scope)."""
    return ",".join(sorted(f"{m.get('symbol')}:{m.get('timeframe')}" for m in members))


# ------------------------------------------------------------------ RE consistency
def re_consistency(re: Any) -> list[str]:
    """Contradictions between an RE result's status and its own recorded validations. A status
    of ``APPROVED_FOR_MANUAL_REVIEW`` that its validations do not support is never trusted
    (an altered or forged status cannot upgrade an opportunity)."""
    if not isinstance(re, Mapping):
        return ["the RE result is missing or malformed"]
    problems = []
    if re.get("rejection_reasons"):
        problems.append("RE recorded rejection reasons")
    if re.get("unverified"):
        problems.append("RE recorded unverified items")
    validations = re.get("validations")
    if not isinstance(validations, Mapping):
        problems.append("RE validations are missing")
    else:
        for area in MANDATORY_AREAS:
            v = validations.get(area)
            if not isinstance(v, Mapping) or v.get("status") != "passed":
                problems.append(f"RE area {area} is not passed")
    proposal = re.get("proposal")
    if not isinstance(proposal, Mapping) or parse_utc(proposal.get("valid_until_utc")) is None:
        problems.append("RE proposal or its validity is missing")
    if not _finite(re.get("gross_reward_risk")):
        problems.append("RE gross reward:risk is missing")
    net = re.get("net_reward_risk")
    if not (
        isinstance(net, Mapping)
        and net.get("status") == "estimated"
        and _finite(net.get("value"))
        and net["value"] >= _re_minimum(re) - 1e-12
    ):
        problems.append("RE verified net reward:risk is missing or below the minimum")
    return problems


def re_binding(re: Any, member: Mapping[str, Any], strategy_id: str) -> list[str]:
    """The RE result must be about this candidate: symbol, timeframe, snapshot, candle and the
    coordinator-authorised strategy."""
    if not isinstance(re, Mapping):
        return ["the RE result is missing or malformed"]
    problems = []
    if re.get("symbol") != member.get("symbol"):
        problems.append("RE symbol differs from the member")
    if re.get("timeframe") != member.get("timeframe"):
        problems.append("RE timeframe differs from the member")
    setup = re.get("setup") if isinstance(re.get("setup"), Mapping) else {}
    if setup.get("snapshot_id") != member.get("snapshot_id"):
        problems.append("RE snapshot differs from the analysis")
    if setup.get("as_of_utc") != member.get("as_of_utc"):
        problems.append("RE candle differs from the analysis")
    auth = re.get("strategy_authorisation")
    if not isinstance(auth, Mapping) or auth.get("strategy_id") != strategy_id:
        problems.append("RE assessed another strategy")
    elif re.get("status") == APPROVED and auth.get("authorised") is not True:
        problems.append("RE approval without coordinator authorisation")
    return problems


# ------------------------------------------------------------------ opportunity records
def _re_view(re: Any) -> dict[str, Any] | None:
    if not isinstance(re, Mapping):
        return None
    net = re.get("net_reward_risk") if isinstance(re.get("net_reward_risk"), Mapping) else {}
    proposal = re.get("proposal") if isinstance(re.get("proposal"), Mapping) else {}
    sizing = re.get("sizing") if isinstance(re.get("sizing"), Mapping) else {}
    margin = re.get("margin") if isinstance(re.get("margin"), Mapping) else {}
    costs = re.get("costs") if isinstance(re.get("costs"), Mapping) else {}
    return {
        "status": re.get("status"),
        "risk_engine_version": re.get("risk_engine_version"),
        "proposal_ref": (re.get("setup") or {}).get("setup_id")
        if isinstance(re.get("setup"), Mapping)
        else None,
        "evaluated_at_utc": re.get("evaluated_at_utc"),
        "valid_until_utc": proposal.get("valid_until_utc"),
        "gross_reward_risk": re.get("gross_reward_risk"),
        "net_reward_risk": net.get("value"),
        "net_reward_risk_status": net.get("status"),
        "rejection_reasons": [
            dict(x) for x in re.get("rejection_reasons") or [] if isinstance(x, Mapping)
        ],
        "unverified_reasons": [
            dict(x) for x in re.get("unverified") or [] if isinstance(x, Mapping)
        ],
        # Phase 7: categories, dependent (blocked) checks, verified risk/margin and allocation
        "categories": dict(re["categories"]) if isinstance(re.get("categories"), Mapping) else None,
        "blocked_checks": [
            dict(x) for x in re.get("blocked_checks") or [] if isinstance(x, Mapping)
        ],
        "risk_amount": sizing.get("final_loss")
        if _finite(sizing.get("final_loss"))
        else sizing.get("estimated_loss")
        if _finite(sizing.get("estimated_loss"))
        else None,
        "margin_required": margin.get("estimated") if _finite(margin.get("estimated")) else None,
        "cost_reason_codes": list(costs.get("reason_codes") or []),
        "allocation": dict(re["allocation"]) if isinstance(re.get("allocation"), Mapping) else None,
    }


def member_opportunities(member: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Opportunity records for one complete member: every qualified, non-defective strategy
    candidate in its suite. Only the coordinator-preferred candidate carries an RE assessment
    (Phase 3 K1); the others are candidate-only with the coordinator's reason."""
    suite = member.get("suite") if isinstance(member.get("suite"), Mapping) else {}
    coordination = (
        member.get("coordination") if isinstance(member.get("coordination"), Mapping) else {}
    )
    results = suite.get("results") if isinstance(suite.get("results"), Mapping) else {}
    final_state = (coordination.get("final") or {}).get("state")
    preferred = coordination.get("preferred") if final_state == AUTHORISING_STATE else None
    deferred = {
        d.get("strategy_id"): d.get("reason")
        for d in coordination.get("deferred") or []
        if isinstance(d, Mapping)
    }
    re = member.get("re")
    out = []
    for sid in sorted(results):
        record = results[sid]
        if not isinstance(record, Mapping) or record.get("setup_status") != "qualified":
            continue
        if record.get("direction") not in ("bullish", "bearish"):
            continue
        if classify_result(sid, record)["class"] == "defect":
            continue  # defective records are surfaced by the coordinator, never as candidates
        candidate = record.get("candidate") if isinstance(record.get("candidate"), Mapping) else {}
        ref = record.get("market_context_ref")
        opp: dict[str, Any] = {
            "opportunity_id": candidate.get("candidate_id"),
            "candidate_id": candidate.get("candidate_id"),
            "strategy_id": sid,
            "strategy_version": record.get("strategy_version"),
            "parameter_set": record.get("parameter_set"),
            "symbol": member.get("symbol"),
            "timeframe": member.get("timeframe"),
            "as_of_utc": record.get("as_of_utc"),
            "context_id": ref.get("context_id") if isinstance(ref, Mapping) else None,
            "snapshot_id": member.get("snapshot_id"),
            "direction": record.get("direction"),
            "structure_reference": record.get("structure_reference"),
            "selected_level": record.get("selected_level"),
            "reason_codes": list(record.get("reason_codes") or []),
            "cautions": list(record.get("cautions") or []),
            "duplicate_key": coordinator_duplicate_key(record),
            "decision_eligible_timeframe": member.get("timeframe") == DECISION_TIMEFRAME,
            "re": None,
            "classification": CANDIDATE_ONLY,
            "classification_reasons": [],
            "actionable": False,
        }
        if not opp["opportunity_id"]:
            opp["opportunity_id"] = "opp-" + fingerprint([sid, opp["duplicate_key"]])[:24]
        if sid != preferred:
            why = (
                deferred.get(sid)
                or f"coordination state {final_state}: no candidate is authorised for RE review"
            )
            opp["classification_reasons"] = [f"refused before RE proposal: {why}"]
            out.append(opp)
            continue
        if re is None:
            opp["classification_reasons"] = [
                "refused before RE proposal: " + (member.get("re_error") or "no RE assessment")
            ]
            out.append(opp)
            continue
        opp["re"] = _re_view(re)
        opp["classification"], opp["classification_reasons"] = classify_opportunity(re, member, sid)
        opp["actionable"] = opp["classification"] == ACTIONABLE
        out.append(opp)
    return out


def classify_opportunity(
    re: Any, member: Mapping[str, Any], strategy_id: str
) -> tuple[str, list[str]]:
    """Map one RE result to an opportunity classification. Lower-only: nothing but a consistent,
    bound ``APPROVED_FOR_MANUAL_REVIEW`` on M15 is actionable."""
    if not isinstance(re, Mapping):
        return UNVERIFIED_RESEARCH, ["the RE result is missing or malformed"]
    status = re.get("status")
    binding = re_binding(re, member, strategy_id)
    if status == REJECTED:
        reasons = [f"RE rejected: {r.get('reason')}" for r in re.get("rejection_reasons") or []]
        return REJECTED_RESEARCH, (reasons or ["RE rejected"]) + binding
    if status != APPROVED:
        reasons = [f"RE unverified: {r.get('reason')}" for r in re.get("unverified") or []]
        label = "RE unverified" if status == UNVERIFIED else f"unknown RE status {status!r}"
        return UNVERIFIED_RESEARCH, (reasons or [label]) + binding
    if binding:
        return UNVERIFIED_RESEARCH, [
            "RE approval not bound to this candidate: " + "; ".join(binding)
        ]
    contradictions = re_consistency(re)
    if contradictions:
        return UNVERIFIED_RESEARCH, [
            "RE status inconsistent with its own validations: " + "; ".join(contradictions)
        ]
    if member.get("timeframe") != DECISION_TIMEFRAME:
        return APPROVED_RESEARCH_ONLY, [
            f"RE approved, but {member.get('timeframe')} is research-only: only "
            f"{DECISION_TIMEFRAME} is decision-eligible"
        ]
    return ACTIONABLE, ["RE APPROVED_FOR_MANUAL_REVIEW on the decision timeframe"]


# ------------------------------------------------------------------ links
def link_opportunities(opps: Sequence[Mapping[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Duplicate, overlap and conflict links over the whole cycle. Links only: no record is
    removed or altered. Groups list opportunity ids sorted (presentation, not preference)."""
    by_key: dict[str, list[str]] = {}
    for o in opps:
        by_key.setdefault(o["duplicate_key"], []).append(o["opportunity_id"])
    duplicates = [
        {
            "kind": "duplicate",
            "key": key,
            "opportunity_ids": sorted(ids),
            "note": "same symbol, timeframe, direction, candle and level edges (the coordinator's "
            "exact key): one underlying opportunity; every record is kept",
        }
        for key, ids in sorted(by_key.items())
        if len(ids) > 1
    ]
    dup_of = {i: d["key"] for d in duplicates for i in d["opportunity_ids"]}
    by_side: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for o in opps:
        by_side.setdefault((o["symbol"], o["direction"]), []).append(o)
    overlaps = []
    for (symbol, direction), group in sorted(by_side.items()):
        if len(group) < 2:
            continue
        keys = {dup_of.get(o["opportunity_id"], o["opportunity_id"]) for o in group}
        if len(keys) < 2:
            continue  # all records are one duplicate group: already linked as a duplicate
        timeframes = sorted({o["timeframe"] for o in group})
        overlaps.append(
            {
                "kind": "overlap",
                "symbol": symbol,
                "direction": direction,
                "timeframes": timeframes,
                "opportunity_ids": sorted(o["opportunity_id"] for o in group),
                "note": (
                    "same symbol and direction across timeframes: an overlap, not a duplicate"
                    if len(timeframes) > 1
                    else "same symbol and direction on one candle: correlated, not diversified"
                ),
            }
        )
    by_symbol: dict[str, list[Mapping[str, Any]]] = {}
    for o in opps:
        by_symbol.setdefault(o["symbol"], []).append(o)
    conflicts = []
    for symbol, group in sorted(by_symbol.items()):
        bull = [o for o in group if o["direction"] == "bullish"]
        bear = [o for o in group if o["direction"] == "bearish"]
        if not bull or not bear:
            continue
        actionable = any(o["actionable"] for o in bull) and any(o["actionable"] for o in bear)
        conflicts.append(
            {
                "kind": "conflict",
                "symbol": symbol,
                "bullish": sorted(o["opportunity_id"] for o in bull),
                "bearish": sorted(o["opportunity_id"] for o in bear),
                "timeframes": sorted({o["timeframe"] for o in group}),
                "actionable_conflict": actionable,
                "note": (
                    "opposite-direction actionable opportunities: neither may reach manual "
                    "review while the conflict is unresolved"
                    if actionable
                    else "opposite directions recorded for research; research-only or "
                    "non-actionable records do not veto an actionable M15 opportunity"
                ),
            }
        )
    return {"duplicates": duplicates, "overlaps": overlaps, "conflicts": conflicts}


# ------------------------------------------------------------------ exposure
def assess_exposure(sample: Any, account_server: Any, resolved_at: datetime) -> dict[str, Any]:
    """Trust and content of the single per-cycle exposure sample (DD-13). ``sample`` is
    ``{"status": "available", "identity", "value", "sampled_at_utc"}`` or ``{"status":
    "unavailable", "reason"}``. Missing, stale, malformed or untrusted exposure is never zero:
    the result is ``unavailable``/``untrusted`` and blocks manual review."""
    base: dict[str, Any] = {
        "status": "unavailable",
        "reason": None,
        "sampled_at_utc": None,
        "server_matches_account": False,
        "exposed_symbols": [],
        "exposed_currencies": [],
        "unclassified_symbols": [],
        "position_count": None,
        "pending_order_count": None,
        "method": "structural: same symbol or a shared currency leg (ranking tier; the "
        "statistical correlation limit is enforced by the Risk Engine and allocation)",
        "enforced_limits": enforced_limits(),
    }
    if not isinstance(sample, Mapping) or sample.get("status") != "available":
        reason = sample.get("reason") if isinstance(sample, Mapping) else None
        base["reason"] = f"exposure could not be read ({reason or 'unknown'})"
        return base
    base["sampled_at_utc"] = sample.get("sampled_at_utc")
    sampled = parse_utc(sample.get("sampled_at_utc"))
    identity = sample.get("identity") if isinstance(sample.get("identity"), Mapping) else {}
    server = identity.get("server")
    base["server_matches_account"] = bool(server) and server == account_server
    value = sample.get("value") if isinstance(sample.get("value"), Mapping) else None

    def untrusted(reason: str) -> dict[str, Any]:
        base["status"], base["reason"] = "untrusted", reason
        return base

    if sampled is None:
        return untrusted("the exposure sample has no valid time")
    age = (resolved_at - sampled).total_seconds()
    if age < -5 or age > EXPOSURE_MAX_AGE_SECONDS:
        return untrusted(
            f"the exposure sample is not current (age {age:.1f} s; limit "
            f"{EXPOSURE_MAX_AGE_SECONDS:g} s)"
        )
    if not base["server_matches_account"]:
        return untrusted("the exposure read is not tied to the verified account server")
    if value is None:
        return untrusted("the exposure payload is malformed")
    positions, orders = value.get("positions"), value.get("orders")
    if not isinstance(positions, list) or not isinstance(orders, list):
        return untrusted("positions or pending orders are missing or malformed")
    symbols: set[str] = set()
    for item in (*positions, *orders):
        if not isinstance(item, Mapping):
            return untrusted("an exposure item is malformed")
        sym = item.get("symbol")
        if not isinstance(sym, str) or not sym.strip():
            return untrusted("an exposure item has no symbol")
        symbols.add(sym.strip())
    legs = {s: pair_legs(s) for s in symbols}
    base["position_count"] = len(positions)
    base["pending_order_count"] = len(orders)
    base["exposed_symbols"] = sorted(s for s, lg in legs.items() if lg)
    base["exposed_currencies"] = sorted({c for lg in legs.values() if lg for c in lg})
    base["unclassified_symbols"] = sorted(s for s, lg in legs.items() if lg is None)
    base["status"] = "trusted"
    base["reason"] = (
        "no open positions or pending orders"
        if not symbols
        else f"{len(positions)} position(s) and {len(orders)} pending order(s) read"
    )
    return base


def correlation(opportunity: Mapping[str, Any], exposure: Mapping[str, Any]) -> dict[str, Any]:
    """Structural correlation of one opportunity with the trusted exposure: same symbol or a
    shared currency leg -> lower ranking tier (never a rejection). Unclassifiable exposure
    symbols cannot be ruled out, so they are reported (the resolver treats them as WAIT)."""
    legs = pair_legs(opportunity.get("symbol"))
    out: dict[str, Any] = {"tier": 0, "correlated": False, "reasons": [], "unclassified": []}
    if exposure.get("status") != "trusted":
        out["reasons"].append("exposure not trusted: correlation cannot be assessed")
        return out
    if legs is None:
        out["unclassified"].append(str(opportunity.get("symbol")))
        out["reasons"].append("the opportunity's currency legs cannot be established")
        return out
    for sym in exposure.get("exposed_symbols") or []:
        other = pair_legs(sym)
        if other is None:
            continue
        if other == legs:
            out["reasons"].append(f"same symbol as existing exposure ({sym})")
        else:
            shared = sorted(set(other) & set(legs))
            if shared:
                out["reasons"].append(
                    f"shares currency leg {', '.join(shared)} with existing exposure ({sym})"
                )
    out["unclassified"] = list(exposure.get("unclassified_symbols") or [])
    if out["reasons"]:
        out["correlated"], out["tier"] = True, 1
        out["reasons"].append(
            "deprioritised to the lower ranking tier (structural correlation, not rejected "
            "here; the RE currency, correlated-risk and daily limits and simultaneous "
            "allocation apply)"
        )
    return out


# ------------------------------------------------------------------ ranking
def rank_key(opportunity: Mapping[str, Any]) -> tuple:
    """(tier, -net, -gross, cautions): smaller is better. Only actionable records are ranked."""
    re = opportunity.get("re") or {}
    net, gross = re.get("net_reward_risk"), re.get("gross_reward_risk")
    tier = (opportunity.get("exposure") or {}).get("tier", 0)
    return (
        tier,
        -float(net) if _finite(net) else math.inf,
        -float(gross) if _finite(gross) else math.inf,
        len(opportunity.get("cautions") or []),
    )


def rank(opps: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Rank groups of actionable opportunities. Equal keys share one rank (a tie); ids inside a
    group are listed sorted for stable presentation only -- that order is not a preference."""
    actionable = [o for o in opps if o.get("actionable") is True]
    groups: dict[tuple, list[str]] = {}
    for o in actionable:
        groups.setdefault(rank_key(o), []).append(o["opportunity_id"])
    out = []
    position = 1
    for key in sorted(groups):
        ids = sorted(groups[key])
        out.append(
            {
                "rank": position,
                "tied": len(ids) > 1,
                "opportunity_ids": ids,
                "key": {
                    "exposure_tier": key[0],
                    "net_reward_risk": -key[1] if math.isfinite(key[1]) else None,
                    "gross_reward_risk": -key[2] if math.isfinite(key[2]) else None,
                    "cautions": key[3],
                },
            }
        )
        position += len(ids)
    return out


# ------------------------------------------------------------------ the opportunity set
def build_opportunity_set(
    members: Sequence[Mapping[str, Any]],
    exposure_sample: Any,
    account_server: Any,
    *,
    cycle_instant: datetime,
    resolved_at: datetime,
) -> dict[str, Any]:
    """Everything R-Phase 4 decides for one cycle (pure, deterministic for the same inputs)."""
    member_rows = []
    opps: list[dict[str, Any]] = []
    for m in members:
        row = {
            "symbol": m.get("symbol"),
            "requested_symbol": m.get("requested_symbol"),
            "timeframe": m.get("timeframe"),
            "status": m.get("status"),
            "reason": m.get("reason"),
            "as_of_utc": m.get("as_of_utc"),
            "snapshot_id": m.get("snapshot_id"),
            "decision_eligible": m.get("timeframe") == DECISION_TIMEFRAME,
            "role": "decision" if m.get("timeframe") == DECISION_TIMEFRAME else "research_only",
            "coordinator_state": ((m.get("coordination") or {}).get("final") or {}).get("state")
            if isinstance(m.get("coordination"), Mapping)
            else None,
            "coordinator_preferred": (m.get("coordination") or {}).get("preferred")
            if isinstance(m.get("coordination"), Mapping)
            else None,
            "strategies": strategy_decisions(m),
        }
        member_rows.append(row)
        if m.get("status") == "complete":
            opps.extend(member_opportunities(m))
    exposure = assess_exposure(exposure_sample, account_server, resolved_at)
    for o in opps:
        o["exposure"] = correlation(o, exposure)
    links = link_opportunities(opps)
    for o in opps:
        oid = o["opportunity_id"]
        o["links"] = [
            {"kind": g["kind"], **({"key": g["key"]} if "key" in g else {})}
            for g in (*links["duplicates"], *links["overlaps"])
            if oid in g["opportunity_ids"]
        ] + [
            {"kind": "conflict", "actionable_conflict": g["actionable_conflict"]}
            for g in links["conflicts"]
            if oid in g["bullish"] or oid in g["bearish"]
        ]
    ranking = rank(opps)
    complete = all(m.get("status") == "complete" for m in members)
    completeness = decision_completeness(member_rows)
    return {
        "opportunity_set_version": OPPORTUNITY_SET_VERSION,
        "cycle_id": cycle_id(members),
        "scope": cycle_scope(members),
        "cycle_instant_utc": _iso(cycle_instant),
        "resolved_at_utc": _iso(resolved_at),
        "complete": complete,
        "completeness": completeness,
        "members": member_rows,
        "opportunities": opps,
        "links": links,
        "exposure": exposure,
        "ranking": ranking,
        "ranking_rule": RANKING_RULE,
        "counts": {c: sum(1 for o in opps if o["classification"] == c) for c in CLASSIFICATIONS},
    }


COMPLETENESS_RULE = (
    "actionable resolution requires every M15 (decision-eligible) member to be complete; a "
    "failed or incomplete research-only member (H1, H4, D1) is recorded and shown but cannot "
    "block, downgrade or veto an M15 decision"
)


def decision_completeness(member_rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Cycle completeness for actionable resolution, over M15 members only (DD-06).

    ``decision_complete`` is true only when at least one M15 member exists and every M15 member
    is complete. Research-only incompleteness is reported separately and never affects it.
    The role is taken from the timeframe itself, never from a caller-supplied flag.
    """
    decision, research = [], []
    for m in member_rows:
        (decision if m.get("timeframe") == DECISION_TIMEFRAME else research).append(m)

    def failed(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        return [
            {"symbol": m.get("symbol"), "timeframe": m.get("timeframe"), "reason": m.get("reason")}
            for m in rows
            if m.get("status") != "complete"
        ]

    incomplete_decision, incomplete_research = failed(decision), failed(research)
    return {
        "decision_complete": bool(decision) and not incomplete_decision,
        "decision_members": len(decision),
        "research_members": len(research),
        "incomplete_decision": incomplete_decision,
        "incomplete_research": incomplete_research,
        "rule": COMPLETENESS_RULE,
    }


def strategy_decisions(member: Mapping[str, Any]) -> list[dict[str, Any]]:
    """All four independent strategy decisions of a member, verbatim status, direction and
    reasons (DD-27; never dropped by the combination)."""
    suite = member.get("suite") if isinstance(member.get("suite"), Mapping) else {}
    results = suite.get("results") if isinstance(suite.get("results"), Mapping) else {}
    coordination = (
        member.get("coordination") if isinstance(member.get("coordination"), Mapping) else {}
    )
    deferred = {
        d.get("strategy_id"): d.get("reason")
        for d in coordination.get("deferred") or []
        if isinstance(d, Mapping)
    }
    integrity = {
        r.get("strategy_id"): r
        for r in (coordination.get("evaluation_integrity") or {}).get("results") or []
        if isinstance(r, Mapping)
    }
    rows = []
    for sid in (*STRATEGY_IDS, *sorted(s for s in results if s not in STRATEGY_IDS)):
        record = results.get(sid)
        if not isinstance(record, Mapping):
            rows.append(
                {
                    "strategy_id": sid,
                    "setup_status": None,
                    "direction": None,
                    "reason_codes": [],
                    "summary": "no result for this strategy"
                    + (f" ({member.get('reason')})" if member.get("status") != "complete" else ""),
                    "integrity": (integrity.get(sid) or {}).get("class"),
                    "preferred": False,
                    "deferred_reason": None,
                }
            )
            continue
        rows.append(
            {
                "strategy_id": sid,
                "strategy_version": record.get("strategy_version"),
                "setup_status": record.get("setup_status"),
                "direction": record.get("direction"),
                "reason_codes": list(record.get("reason_codes") or []),
                "summary": record.get("summary"),
                "integrity": (integrity.get(sid) or {}).get("class"),
                "preferred": coordination.get("preferred") == sid,
                "deferred_reason": deferred.get(sid),
            }
        )
    return rows
