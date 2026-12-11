"""R-Phase 5: the single final-decision resolver and its explanations (pure).

``resolve`` is the only owner of the *downstream* review state (DD-17); the RE remains the final
authority for trade construction and risk approval and is never superseded. Its inputs are the
R-Phase 4 opportunity set (which already carries the RE outcome and the exposure assessment) and the
calendar assessment (an input, not a competing owner). It can only keep or lower permission:

- ``NO_TRADE``: no actionable opportunity (the safe default);
- ``WAIT``: an actionable opportunity exists but a temporary restriction prevents manual review;
- ``REJECT``: an actionable opportunity is blocked by a non-temporary downstream restriction;
- ``REVIEW_MANUAL``: an RE-approved M15 opportunity passed every downstream restriction and may be
  *reviewed by a human*. It is not an order and authorises no execution.

Every decision is computed from scratch for its cycle (no prior state is an input), so ``WAIT``
can never turn into ``REVIEW_MANUAL`` by itself. A final guard re-derives every ``REVIEW_MANUAL``
condition independently and downgrades on any contradiction.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from johanna.intelligence.opportunities import (
    ACTIONABLE,
    APPROVED_RESEARCH_ONLY,
    CANDIDATE_ONLY,
    DECISION_TIMEFRAME,
    REJECTED_RESEARCH,
    UNVERIFIED_RESEARCH,
    decision_completeness,
    parse_utc,
)
from johanna.risk.risk_engine import APPROVED

FINAL_DECISION_VERSION = 1
NO_TRADE, WAIT, REJECT, REVIEW_MANUAL = "NO_TRADE", "WAIT", "REJECT", "REVIEW_MANUAL"
STATES = (NO_TRADE, WAIT, REJECT, REVIEW_MANUAL)
SAFE_DEFAULT = NO_TRADE
REVIEW_NOTE = (
    "REVIEW_MANUAL means a human may review this RE-approved proposal. Johanna has not placed and "
    "will not place any order; execution is DISABLED."
)
TEMPORARY = {
    "CYCLE_INCOMPLETE",
    "EXPOSURE_UNAVAILABLE",
    "EXPOSURE_UNTRUSTED",
    "EXPOSURE_UNCLASSIFIED",
    "CALENDAR_UNAVAILABLE",
    "CALENDAR_STALE",
    "CALENDAR_MALFORMED",
    "CALENDAR_COVERAGE_INCOMPLETE",
    "CALENDAR_EVENT_WINDOW",
    "CALENDAR_UNCLASSIFIED_EVENT",
    "CALENDAR_NOT_ASSESSED",
    "RANKING_UNAVAILABLE",
    # owner guardrails (2026-12-10): a reached daily limit or an unverifiable guardrail input
    # holds the opportunity until the condition clears (WAIT, never REVIEW_MANUAL)
    "GUARDRAIL_DAILY_LOSS",
    "GUARDRAIL_WEEKLY_LOSS",
    "GUARDRAIL_DAILY_PROFIT",
    "GUARDRAIL_MAX_TRADES",
    "GUARDRAIL_TRADING_WINDOW",
    "GUARDRAIL_CONSECUTIVE_LOSSES",
    "GUARDRAIL_DRAWDOWN",
    "GUARDRAIL_UNVERIFIED",
}
NON_TEMPORARY = {"UNRESOLVED_CONFLICT", "PROPOSAL_EXPIRED"}
TRANSITION_RULES = [
    "every cycle is resolved from scratch; no previous state is an input",
    "WAIT never becomes REVIEW_MANUAL by itself: a complete new cycle with fresh checks is needed",
    "an RE proposal is valid only until its valid_until_utc (the next candle close)",
    "a transition record (from -> to, reasons) is written per cycle scope for audit only",
    "a resubmitted identical cycle returns the recorded decision and writes no new transition",
]
_NO_TRADE_TEXT = {
    CANDIDATE_ONLY: "candidate only (refused before an RE proposal)",
    REJECTED_RESEARCH: "rejected by RE (kept for research)",
    UNVERIFIED_RESEARCH: "unverified by RE (kept for research)",
    APPROVED_RESEARCH_ONLY: "RE-approved on a research-only timeframe (not decision-eligible)",
}


def _restrictions(
    opp: Mapping[str, Any],
    opportunity_set: Mapping[str, Any],
    calendar: Mapping[str, Any] | None,
    instant: datetime,
    guardrails: Sequence[Mapping[str, Any]] = (),
) -> list[dict[str, str]]:
    """Every downstream restriction on one actionable opportunity, with its source."""
    out: list[dict[str, str]] = []
    # M15-only completeness (DD-06): re-derived here from the member rows, never trusted from a
    # caller-supplied flag. Research-only members cannot block, downgrade or veto.
    completeness = decision_completeness(opportunity_set.get("members") or [])
    if not completeness["decision_complete"]:
        failed = [
            f"{m['symbol']} {m['timeframe']}: {m['reason']}"
            for m in completeness["incomplete_decision"]
        ] or ["no M15 decision member is present"]
        out.append(
            {
                "code": "CYCLE_INCOMPLETE",
                "reason": "the M15 decision members are incomplete (" + "; ".join(failed) + "): "
                "a missing M15 member could have produced a conflicting or better opportunity",
            }
        )
    exposure = opportunity_set.get("exposure") or {}
    if exposure.get("status") == "unavailable":
        out.append({"code": "EXPOSURE_UNAVAILABLE", "reason": str(exposure.get("reason"))})
    elif exposure.get("status") != "trusted":
        out.append({"code": "EXPOSURE_UNTRUSTED", "reason": str(exposure.get("reason"))})
    else:
        unclassified = (opp.get("exposure") or {}).get("unclassified") or []
        if unclassified:
            out.append(
                {
                    "code": "EXPOSURE_UNCLASSIFIED",
                    "reason": "existing exposure in "
                    + ", ".join(unclassified)
                    + " cannot be classified by currency leg: correlation cannot be ruled out",
                }
            )
    oid = opp.get("opportunity_id")
    for group in (opportunity_set.get("links") or {}).get("conflicts") or []:
        if group.get("actionable_conflict") and (
            oid in group.get("bullish", []) or oid in group.get("bearish", [])
        ):
            out.append(
                {
                    "code": "UNRESOLVED_CONFLICT",
                    "reason": f"opposite-direction actionable opportunities on {group['symbol']} "
                    f"({', '.join(group['timeframes'])}): neither may be presented for review",
                }
            )
    valid_until = parse_utc((opp.get("re") or {}).get("valid_until_utc"))
    if valid_until is None or valid_until <= instant:
        out.append(
            {
                "code": "PROPOSAL_EXPIRED",
                "reason": "the RE proposal expired at the candle close "
                f"{(opp.get('re') or {}).get('valid_until_utc')}: a new cycle is required",
            }
        )
    per = ((calendar or {}).get("opportunities") or {}).get(oid)
    if per is None:
        out.append(
            {"code": "CALENDAR_NOT_ASSESSED", "reason": "no calendar assessment for this cycle"}
        )
    else:
        for r in per.get("restrictions") or []:
            out.append({"code": str(r.get("code")), "reason": str(r.get("reason"))})
    for r in guardrails:  # owner guardrails apply to every actionable opportunity
        out.append({"code": str(r.get("code")), "reason": str(r.get("reason"))})
    return out


def _review_guard(
    opp: Mapping[str, Any], opportunity_set: Mapping[str, Any], instant: datetime
) -> list[str]:
    """Independent re-derivation of every REVIEW_MANUAL condition (defence in depth)."""
    problems = []
    re = opp.get("re") or {}
    if opp.get("classification") != ACTIONABLE or opp.get("actionable") is not True:
        problems.append("not classified actionable")
    if re.get("status") != APPROVED:
        problems.append("RE status is not APPROVED_FOR_MANUAL_REVIEW")
    if opp.get("timeframe") != DECISION_TIMEFRAME:
        problems.append("not on the decision timeframe")
    if not decision_completeness(opportunity_set.get("members") or [])["decision_complete"]:
        problems.append("M15 decision members incomplete")
    if (opportunity_set.get("exposure") or {}).get("status") != "trusted":
        problems.append("exposure not trusted")
    valid_until = parse_utc(re.get("valid_until_utc"))
    if valid_until is None or valid_until <= instant:
        problems.append("proposal expired")
    if re.get("rejection_reasons") or re.get("unverified_reasons"):
        problems.append("RE recorded rejections or unverified items")
    return problems


def _directions(opportunity_set: Mapping[str, Any]) -> dict[str, dict[str, list[str]]]:
    """Per symbol, which strategies (with timeframe) qualified in which direction."""
    out: dict[str, dict[str, list[str]]] = {}
    for m in opportunity_set.get("members") or []:
        for s in m.get("strategies") or []:
            if s.get("setup_status") == "qualified" and s.get("direction") in (
                "bullish",
                "bearish",
            ):
                side = out.setdefault(m["symbol"], {"bullish": [], "bearish": []})
                side[s["direction"]].append(f"{s['strategy_id']}@{m['timeframe']}")
    for sides in out.values():
        sides["bullish"].sort()
        sides["bearish"].sort()
    return out


def resolve(
    opportunity_set: Mapping[str, Any],
    calendar: Mapping[str, Any] | None,
    *,
    instant: datetime,
    guardrails: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """The final decision for one cycle. Never raises on malformed input: it falls back to the
    safe default with the reason. ``guardrails`` (optional) are owner-guardrail restrictions; they
    can only lower a decision (to WAIT). ``None`` leaves the decision exactly as before."""
    try:
        return _resolve(opportunity_set, calendar, instant, tuple(guardrails or ()))
    except Exception as exc:  # noqa: BLE001 - the safe default, never an error into REVIEW
        return {
            "final_decision_version": FINAL_DECISION_VERSION,
            "state": SAFE_DEFAULT,
            "reasons": [
                {
                    "code": "RESOLVER_INPUT_INVALID",
                    "reason": f"the decision inputs could not be read ({type(exc).__name__}): "
                    "the safe default NO_TRADE applies",
                }
            ],
            "explanation": "No trade: the decision inputs could not be read.",
            "opportunities": [],
            "presented": [],
            "agreeing_strategies": [],
            "conflicting_strategies": [],
            "research_agreeing_strategies": [],
            "research_conflicting_strategies": [],
            "research_notes": [],
            "directions": {},
            "note": REVIEW_NOTE,
            "execution": "DISABLED",
        }


def _resolve(
    opportunity_set: Mapping[str, Any],
    calendar: Mapping[str, Any] | None,
    instant: datetime,
    guardrails: tuple[Mapping[str, Any], ...] = (),
) -> dict[str, Any]:
    opps = list(opportunity_set.get("opportunities") or [])
    directions = _directions(opportunity_set)
    outcomes = []
    for o in opps:
        row: dict[str, Any] = {
            "opportunity_id": o["opportunity_id"],
            "strategy_id": o.get("strategy_id"),
            "symbol": o.get("symbol"),
            "timeframe": o.get("timeframe"),
            "direction": o.get("direction"),
            "classification": o.get("classification"),
            "re_status": (o.get("re") or {}).get("status"),
            "state": None,
            "restrictions": [],
        }
        if o.get("actionable") is not True or o.get("classification") != ACTIONABLE:
            row["state"] = NO_TRADE
            row["restrictions"] = [
                {"code": o.get("classification") or "UNKNOWN", "reason": r}
                for r in o.get("classification_reasons") or []
            ]
        else:
            restrictions = _restrictions(o, opportunity_set, calendar, instant, guardrails)
            codes = {r["code"] for r in restrictions}
            unknown = codes - TEMPORARY - NON_TEMPORARY
            if codes & NON_TEMPORARY:
                row["state"] = REJECT
            elif codes:
                # temporary restrictions; an unrecognised code is treated as temporary (WAIT),
                # never as clear
                row["state"] = WAIT
            else:
                row["state"] = REVIEW_MANUAL
            if unknown:
                restrictions.append(
                    {"code": "UNRECOGNISED_RESTRICTION", "reason": ", ".join(sorted(unknown))}
                )
            if row["state"] == REVIEW_MANUAL:
                guard = _review_guard(o, opportunity_set, instant)
                if guard:  # lower-only: an inconsistent REVIEW_MANUAL is withheld
                    row["state"] = WAIT
                    restrictions.append(
                        {"code": "REVIEW_GUARD", "reason": "withheld: " + "; ".join(guard)}
                    )
                elif re_consistency_from_view(o):
                    row["state"] = WAIT
                    restrictions.append(
                        {"code": "REVIEW_GUARD", "reason": "withheld: RE view is inconsistent"}
                    )
            row["restrictions"] = restrictions
        outcomes.append(row)

    by_id = {r["opportunity_id"]: r for r in outcomes}
    review_ids = [r["opportunity_id"] for r in outcomes if r["state"] == REVIEW_MANUAL]
    presented: list[str] = []
    if review_ids:
        state = REVIEW_MANUAL
        for group in opportunity_set.get("ranking") or []:
            ids = [i for i in group.get("opportunity_ids") or [] if i in review_ids]
            if ids:
                presented = ids  # the best rank group still reviewable (ties together)
                break
        if not presented:  # cannot rank (should not happen): withhold, never pick arbitrarily
            state = WAIT
            presented = list(review_ids)
            for i in presented:
                by_id[i]["state"] = WAIT
                by_id[i]["restrictions"].append(
                    {
                        "code": "RANKING_UNAVAILABLE",
                        "reason": "the opportunity is missing from the ranking: it cannot be "
                        "presented for review (withheld, never picked arbitrarily)",
                    }
                )
    elif any(r["state"] == WAIT for r in outcomes):
        state = WAIT
        presented = [r["opportunity_id"] for r in outcomes if r["state"] == WAIT]
    elif any(r["state"] == REJECT for r in outcomes):
        state = REJECT
        presented = [r["opportunity_id"] for r in outcomes if r["state"] == REJECT]
    else:
        state = SAFE_DEFAULT

    reasons = _reasons(state, outcomes, presented, opportunity_set)
    subject_dirs = {(by_id[i]["symbol"], by_id[i]["direction"]) for i in presented}
    agreeing, conflicting, research_agreeing, research_conflicting = [], [], [], []
    for symbol, direction in sorted(subject_dirs):
        sides = directions.get(symbol, {"bullish": [], "bearish": []})
        other = "bearish" if direction == "bullish" else "bullish"
        for label, target, research in (
            (direction, agreeing, research_agreeing),
            (other, conflicting, research_conflicting),
        ):
            for s in sides.get(label, []):
                # research-only strategies are context, never agreement or a veto (DD-06)
                (target if s.endswith(f"@{DECISION_TIMEFRAME}") else research).append(
                    f"{symbol} {s}"
                )
    research_notes = _research_notes(opportunity_set)
    return {
        "final_decision_version": FINAL_DECISION_VERSION,
        "state": state,
        "reasons": reasons,
        "explanation": explain(
            state,
            reasons,
            presented,
            by_id,
            agreeing,
            conflicting,
            directions,
            research_notes=research_notes,
            research_conflicting=research_conflicting,
        ),
        "opportunities": outcomes,
        "presented": presented,
        "agreeing_strategies": sorted(set(agreeing)),
        "conflicting_strategies": sorted(set(conflicting)),
        "research_agreeing_strategies": sorted(set(research_agreeing)),
        "research_conflicting_strategies": sorted(set(research_conflicting)),
        "research_notes": research_notes,
        "directions": directions,
        "note": REVIEW_NOTE,
        "execution": "DISABLED",
    }


def _research_notes(opportunity_set: Mapping[str, Any]) -> list[dict[str, str]]:
    """Informational notes on incomplete research-only members (never a restriction)."""
    completeness = decision_completeness(opportunity_set.get("members") or [])
    return [
        {
            "code": "RESEARCH_MEMBER_INCOMPLETE",
            "reason": f"{m['symbol']} {m['timeframe']} (research only) is incomplete "
            f"({m['reason']}); recorded for research, it does not affect the decision",
        }
        for m in completeness["incomplete_research"]
    ]


def re_consistency_from_view(opp: Mapping[str, Any]) -> list[str]:
    """The stored RE view of an actionable opportunity must still show a verified net ratio."""
    re = opp.get("re") or {}
    problems = []
    if re.get("net_reward_risk_status") != "estimated":
        problems.append("net reward:risk not verified")
    return problems


def _reasons(
    state: str,
    outcomes: Sequence[Mapping[str, Any]],
    presented: Sequence[str],
    opportunity_set: Mapping[str, Any],
) -> list[dict[str, str]]:
    """Structured reason codes from the actual assessments (never invented)."""
    if state == NO_TRADE:
        # M15 uncertainty is stated explicitly (review M2): a failed or missing M15 member is
        # never reported as "no candidate qualified" -- whether one would have is unknown.
        completeness = decision_completeness(opportunity_set.get("members") or [])
        uncertain: list[dict[str, str]] = []
        if not completeness["decision_members"]:
            uncertain.append(
                {
                    "code": "NO_DECISION_MEMBER",
                    "reason": f"the cycle has no {DECISION_TIMEFRAME} (decision-eligible) member: "
                    "research-only members cannot produce an actionable decision",
                }
            )
        for m in completeness["incomplete_decision"]:
            uncertain.append(
                {
                    "code": "DECISION_MEMBER_INCOMPLETE",
                    "reason": f"{m['symbol']} {m['timeframe']} (decision member) is incomplete "
                    f"({m['reason']}): whether it would have produced an opportunity is unknown",
                }
            )
        if not outcomes and uncertain:
            return uncertain
        if not outcomes:
            member_notes = [
                f"{m.get('symbol')} {m.get('timeframe')}: "
                + (
                    f"coordinator {m.get('coordinator_state')}"
                    if m.get("status") == "complete"
                    else f"incomplete ({m.get('reason')})"
                )
                for m in opportunity_set.get("members") or []
            ]
            return [
                {
                    "code": "NO_QUALIFIED_CANDIDATE",
                    "reason": "no strategy candidate qualified in this cycle ("
                    + "; ".join(member_notes)
                    + ")",
                }
            ]
        out = []
        for r in outcomes:
            label = _NO_TRADE_TEXT.get(r["classification"], str(r["classification"]))
            detail = "; ".join(x["reason"] for x in r["restrictions"][:3]) or label
            out.append(
                {
                    "code": f"NOT_ACTIONABLE_{r['classification']}",
                    "reason": f"{r['strategy_id']} {r['symbol']} {r['timeframe']}: {label} -- "
                    f"{detail}",
                }
            )
        return uncertain + out
    out = []
    for r in outcomes:
        if r["opportunity_id"] not in presented:
            continue
        if state == REVIEW_MANUAL:
            out.append(
                {
                    "code": "RE_APPROVED_AND_UNRESTRICTED",
                    "reason": f"{r['strategy_id']} {r['symbol']} {r['timeframe']} "
                    f"{r['direction']}: RE APPROVED_FOR_MANUAL_REVIEW and no downstream "
                    "restriction (M15 decision members complete, exposure trusted, calendar "
                    "clear)",
                }
            )
        for x in r["restrictions"]:
            out.append(
                {
                    "code": x["code"],
                    "reason": f"{r['strategy_id']} {r['symbol']} {r['timeframe']}: {x['reason']}",
                }
            )
    return out


_STATE_TEXT = {
    NO_TRADE: "No trade",
    WAIT: "Wait",
    REJECT: "Rejected",
    REVIEW_MANUAL: "Available for manual review (not an order)",
}


def explain(
    state: str,
    reasons: Sequence[Mapping[str, str]],
    presented: Sequence[str],
    by_id: Mapping[str, Mapping[str, Any]],
    agreeing: Sequence[str],
    conflicting: Sequence[str],
    directions: Mapping[str, Any],
    *,
    research_notes: Sequence[Mapping[str, str]] = (),
    research_conflicting: Sequence[str] = (),
) -> str:
    """A concise English explanation built only from the structured reasons and outcomes."""
    head = _STATE_TEXT[state]
    subjects = [
        f"{by_id[i]['strategy_id']} on {by_id[i]['symbol']} {by_id[i]['timeframe']} "
        f"({by_id[i]['direction']})"
        for i in presented
    ]
    parts = [f"{head}."]
    if subjects:
        # "Tied" only for the presented best rank group; several WAIT/REJECT subjects are a list
        if len(subjects) == 1:
            label = "Subject: "
        else:
            label = "Tied: " if state == REVIEW_MANUAL else "Subjects: "
        parts.append(label + "; ".join(subjects) + ".")
    codes = sorted({r["code"] for r in reasons})
    if codes:
        parts.append("Reason codes: " + ", ".join(codes) + ".")
    if agreeing:
        parts.append("Agreeing strategies: " + ", ".join(agreeing) + ".")
    if conflicting:
        parts.append("Conflicting strategies: " + ", ".join(conflicting) + ".")
    if not agreeing and not conflicting:
        qualified = [
            f"{sym} {d}: {', '.join(ids)}"
            for sym, sides in sorted(directions.items())
            for d, ids in sorted(sides.items())
            if ids
        ]
        parts.append(
            ("Qualified strategies: " + "; ".join(qualified) + ".")
            if qualified
            else "No recorded strategy decision shows a qualified direction; no agreement or "
            "conflict to report."
            if not subjects
            else "Agreement could not be established: no strategy decisions were recorded for "
            "the subject."
        )
    if research_conflicting:
        parts.append(
            "Opposing research-only strategies (context, not a veto): "
            + ", ".join(research_conflicting)
            + "."
        )
    if research_notes:
        parts.append(
            "Research-only members incomplete (informational, not part of the decision): "
            + "; ".join(n["reason"].split(" (research only)")[0] for n in research_notes)
            + "."
        )
    if state == REVIEW_MANUAL:
        parts.append("A human may review it; no order has been or will be placed.")
    return " ".join(parts)


def transition(previous_state: str | None, decision: Mapping[str, Any]) -> dict[str, Any]:
    """The audit record of a state change for a scope (informational only; never an input)."""
    return {
        "from_state": previous_state or "NONE",
        "to_state": decision["state"],
        "changed": (previous_state or "NONE") != decision["state"],
        "reasons": [r["code"] for r in decision.get("reasons") or []],
        "rules": TRANSITION_RULES,
    }
