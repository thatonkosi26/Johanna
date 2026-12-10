"""ContextBuilder: the verified, sourced and minimal context each AI capability receives.

Every context item carries a reference (the only identifiers a response may cite), its source,
its timestamp and a provenance label: ``live``, ``historical``, ``derived``, ``user_provided`` or
``missing``. Missing information is listed explicitly instead of being filled in.

Trading Intelligence receives only the candidate and what bears on it. A candidate older than
``LIVE_WINDOW`` is *historical*: present-day news and market conditions are not used for it --
only the evidence recorded with the candidate.

The assistant receives the evidence its user's role may read (the backend decides the role; the
browser never does). Free text is redacted (e-mail addresses, long digit runs such as account
numbers, token-like strings) and no credential, session or account identifier is ever included.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any

LIVE_WINDOW = timedelta(minutes=30)
EVENT_WINDOW = timedelta(hours=12)
STRATEGY_CODES = {
    "trend_continuation": "TC2",
    "breakout_retest": "BR1",
    "range_reversal": "RR3",
    "liquidity_sweep": "LS1",
}
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_DIGITS = re.compile(r"\b\d{6,}\b")
_TOKEN = re.compile(r"\b[A-Za-z0-9_\-]{32,}\b")
_PAIR = re.compile(r"[^A-Za-z]")


def redact(text: Any) -> Any:
    if not isinstance(text, str):
        return text
    text = _EMAIL.sub("[email removed]", text)
    text = _TOKEN.sub("[token removed]", text)
    return _DIGITS.sub("[number removed]", text)


def _redact_tree(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _redact_tree(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_tree(v) for v in value]
    return redact(value)


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _item(
    ref: str, kind: str, source: str, provenance: str, observed_at: Any, data: Any
) -> dict[str, Any]:
    return {
        "ref": ref,
        "kind": kind,
        "source": source,
        "provenance": provenance,
        "observed_at": observed_at,
        "data": _redact_tree(data),
    }


def headline_items(
    news: dict[str, Any] | None, currencies: Any = None, limit: int = 6
) -> tuple[list[dict[str, Any]], str | None]:
    """Source-backed headlines as context items (title, publisher, time, link only), or the
    reason none are available. Headlines are context: they never change a decision."""
    block = (news or {}).get("headlines") or {}
    if block.get("status") != "AVAILABLE":
        reason = block.get("reason") or "no verified headline provider is configured"
        return [], f"financial news headlines ({reason})"
    wanted = set(currencies or ())
    rows = [
        h
        for h in block.get("items") or []
        if not wanted or wanted.intersection(h.get("currencies") or ())
    ][:limit]
    if not rows:
        return (
            [],
            "financial news headlines (none for these currencies from the authorised sources)",
        )
    return [
        _item(
            f"headline:{index}",
            "news_headline",
            h.get("publisher") or "news source",
            "live",
            h.get("published_at_utc"),
            {k: h.get(k) for k in ("title", "publisher", "published_at_utc", "currencies", "url")},
        )
        for index, h in enumerate(rows, start=1)
    ], None


def context_hash(context: dict[str, Any]) -> str:
    stable = {k: v for k, v in context.items() if k not in ("built_at",)}
    return hashlib.sha256(json.dumps(stable, sort_keys=True, default=str).encode()).hexdigest()


def _pair_currencies(symbol: str) -> tuple[str, str] | None:
    letters = _PAIR.sub("", symbol or "").upper()
    return (letters[:3], letters[3:6]) if len(letters) >= 6 else None


def candidate_id(scan: dict[str, Any], row: dict[str, Any]) -> str:
    return str(row.get("opportunity_id") or f"{scan.get('cycle_id')}:{row.get('rank')}")


def trading_context(
    scan: dict[str, Any] | None,
    row: dict[str, Any] | None,
    news: dict[str, Any] | None,
    *,
    now: datetime,
) -> dict[str, Any]:
    """Context for one candidate. ``missing`` lists every input that could not be provided."""
    missing: list[str] = []
    items: list[dict[str, Any]] = []
    if not scan or not row:
        return {
            "candidate": None,
            "items": [],
            "missing": ["the candidate was not found"],
            "temporal": "unknown",
            "built_at": now.isoformat(timespec="seconds"),
            "sufficient": False,
        }
    at = _parse(scan.get("scanned_at"))
    temporal = "live" if at is not None and now - at <= LIVE_WINDOW else "historical"
    strategy = row.get("strategy_id")
    candidate = {
        "candidate_id": candidate_id(scan, row),
        "symbol": row.get("symbol"),
        "timeframe": row.get("timeframe"),
        "direction": row.get("direction"),
        "strategy_id": strategy,
        "strategy_code": STRATEGY_CODES.get(strategy or ""),
        "identified_at": scan.get("scanned_at"),
        "cycle_id": scan.get("cycle_id"),
    }
    for key in ("symbol", "direction", "strategy_id", "timeframe"):
        if not candidate.get(key):
            missing.append(f"candidate {key}")
    items.append(
        _item(
            "candidate",
            "candidate",
            "Johanna decision cycle",
            "derived",
            scan.get("scanned_at"),
            {
                **candidate,
                "classification": row.get("classification"),
                "state": row.get("state"),
                "technical_reasons": list(row.get("reasons") or [])[:8],
            },
        )
    )
    items.append(
        _item(
            "risk_context",
            "risk_assessment",
            "Risk Engine (context only)",
            "derived",
            scan.get("scanned_at"),
            {
                "status": row.get("re_status"),
                "net_reward_risk": row.get("net_reward_risk"),
                "note": "Provided for context only. The Risk Engine's decision is "
                "final and cannot be changed by this assessment.",
            },
        )
    )
    recorded = row.get("calendar")
    if recorded:
        items.append(
            _item(
                "calendar_at_identification",
                "calendar",
                "decision cycle record",
                "historical",
                scan.get("scanned_at"),
                recorded,
            )
        )
    if temporal == "live":
        currencies = _pair_currencies(row.get("symbol") or "")
        calendar = (news or {}).get("calendar") or {}
        freshness = calendar.get("freshness")
        if not news:
            missing.append("economic calendar (unavailable)")
        elif freshness != "fresh":
            missing.append(f"economic calendar is {freshness or 'unavailable'}: event risk unknown")
        else:
            index = 0
            for event in news.get("upcoming") or []:
                when = _parse(event.get("scheduled_at_utc"))
                if not currencies or event.get("currency") not in currencies or when is None:
                    continue
                if abs(when - (at or now)) > EVENT_WINDOW:
                    continue
                index += 1
                items.append(
                    _item(
                        f"event:{index}",
                        "economic_event",
                        calendar.get("source") or "economic calendar",
                        "live",
                        calendar.get("retrieved_at_utc"),
                        {
                            k: event.get(k)
                            for k in (
                                "event_name",
                                "currency",
                                "scheduled_at_utc",
                                "impact",
                                "forecast",
                                "previous",
                            )
                        },
                    )
                )
            if index == 0:
                items.append(
                    _item(
                        "calendar_none",
                        "calendar",
                        calendar.get("source") or "economic calendar",
                        "live",
                        calendar.get("retrieved_at_utc"),
                        {"note": "no scheduled event for these currencies within 12 hours"},
                    )
                )
    else:
        missing.append(
            "present-day news and market conditions are excluded: the candidate is "
            "historical (identified more than 30 minutes ago)"
        )
    if temporal == "live":
        found, absent = headline_items(news, _pair_currencies(row.get("symbol") or ""))
        items.extend(found)
        if absent:
            missing.append(absent)
    else:
        missing.append("financial news headlines (excluded: the candidate is historical)")
    missing.append("volatility measurements beyond the candidate's recorded technical reasons")
    sufficient = all(candidate.get(k) for k in ("symbol", "direction", "strategy_id"))
    return {
        "candidate": candidate,
        "temporal": temporal,
        "items": items,
        "missing": missing,
        "built_at": now.astimezone(UTC).isoformat(timespec="seconds"),
        "sufficient": sufficient,
    }


def assistant_context(
    evidence: dict[str, Any],
    *,
    role: str,
    assessments: list[dict],
    catalogue: dict | None,
    now: datetime,
) -> dict[str, Any]:
    """Compact, role-filtered evidence for a conversation (see module docstring)."""
    items: list[dict[str, Any]] = []
    missing: list[str] = []
    control = evidence.get("control") or {}
    if control:
        items.append(
            _item(
                "mode",
                "operating_mode",
                "Johanna control state",
                "live",
                control.get("updated_at"),
                {
                    "mode": control.get("mode"),
                    "agent_permissions": control.get("agent_permissions"),
                    "emergency_stop": (control.get("emergency_stop") or {}).get("engaged"),
                    "readiness_valid": (control.get("readiness") or {}).get("valid_for_autonomous"),
                    "readiness_problems": (control.get("readiness") or {}).get("problems"),
                    "execution": "disabled in this version",
                },
            )
        )
    else:
        missing.append("operating mode")
    account = evidence.get("account") or {}
    if account and not account.get("setup_required"):
        balances = account.get("balances") or {}
        items.append(
            _item(
                "account",
                "account",
                "broker (MT5) and account profile",
                "live",
                balances.get("retrieved_at_utc"),
                {
                    "currency": account.get("account_currency"),
                    "currency_kind": account.get("currency_kind"),
                    "status": account.get("status"),
                    "blocking": account.get("blocking"),
                    "discrepancies": [d.get("label") for d in account.get("discrepancies") or []],
                    "balances": {
                        k: (balances.get(k) or {}).get("value")
                        for k in ("balance", "equity", "margin_free", "margin_level")
                    },
                    "balances_status": balances.get("status"),
                },
            )
        )
    else:
        missing.append("account data (no verified account profile or broker read)")
    scan = evidence.get("scan")
    if scan:
        items.append(
            _item(
                "scan",
                "decision",
                "agent scan",
                "derived",
                scan.get("scanned_at"),
                {
                    "final_decision": scan.get("final_decision"),
                    "ranked": [
                        {
                            k: r.get(k)
                            for k in (
                                "rank",
                                "symbol",
                                "strategy_id",
                                "direction",
                                "state",
                                "re_status",
                                "net_reward_risk",
                                "reasons",
                            )
                        }
                        for r in (scan.get("ranked") or [])[:5]
                    ],
                },
            )
        )
    for decision in (evidence.get("decisions") or [])[:5]:
        items.append(
            _item(
                f"decision:{decision.get('id')}",
                "journal_decision",
                "decision journal",
                "historical",
                decision.get("as_of_utc"),
                {
                    k: decision.get(k)
                    for k in (
                        "symbol",
                        "timeframe",
                        "analysis_outcome",
                        "risk_status",
                        "trade_eligibility",
                        "state",
                    )
                },
            )
        )
    for plan in (evidence.get("plans") or [])[:5]:
        items.append(
            _item(
                f"plan:{plan.get('id')}",
                "agent_plan",
                "agent plans",
                "derived",
                plan.get("created_at"),
                {k: plan.get(k) for k in ("symbol", "direction", "status", "origin_mode")},
            )
        )
    for item in evidence.get("guardrails") or []:
        items.append(
            _item(
                f"guardrail:{item.get('label')}",
                "guardrail",
                "Risk Engine policy",
                "live",
                None,
                item,
            )
        )
    news = evidence.get("news") or {}
    if news:
        items.append(
            _item(
                "news",
                "calendar",
                "economic calendar",
                "live",
                (news.get("calendar") or {}).get("retrieved_at_utc"),
                {
                    "freshness": (news.get("calendar") or {}).get("freshness"),
                    "event_risk": news.get("event_risk"),
                    "upcoming": [
                        {
                            k: e.get(k)
                            for k in ("event_name", "currency", "scheduled_at_utc", "impact")
                        }
                        for e in (news.get("upcoming") or [])[:8]
                    ],
                    "headlines": "see the headline items"
                    if (news.get("headlines") or {}).get("status") == "AVAILABLE"
                    else "unavailable",
                },
            )
        )
        found, absent = headline_items(news, news.get("currencies"))
        items.extend(found)
        if absent:
            missing.append(absent)
    edge = evidence.get("edge") or {}
    if edge.get("overall"):
        items.append(
            _item(
                "edge",
                "performance",
                "trade journal (manual records, not broker-verified)",
                "historical",
                None,
                {"overall": edge["overall"], "min_sample": edge.get("min_sample")},
            )
        )
    else:
        missing.append("performance history (no closed trades with a calculated result)")
    for assessment in assessments[:5]:
        items.append(
            _item(
                f"assessment:{assessment.get('id')}",
                "ai_assessment",
                "Gemini Trading Intelligence (AI, shadow-only)",
                "derived",
                assessment.get("created_at"),
                {
                    "candidate": assessment.get("candidate_id"),
                    "symbol": assessment.get("symbol"),
                    "classification": assessment.get("classification"),
                    "explanation": (assessment.get("assessment") or {}).get("explanation"),
                },
            )
        )
    if catalogue:
        items.append(
            _item(
                "academy",
                "education",
                "Johanna Academy",
                "derived",
                None,
                {"modules": [m.get("title") for m in catalogue.get("modules") or []]},
            )
        )
    if role == "ADMINISTRATOR":
        cost = evidence.get("cost") or {}
        if cost:
            items.append(
                _item(
                    "costs",
                    "cost_readiness",
                    "cost readiness (administrator)",
                    "live",
                    None,
                    {"production_terms_configured": cost.get("production_terms_configured")},
                )
            )
    missing.append("live market prices are not included in the conversation context")
    return {
        "role": role,
        "items": items,
        "missing": missing,
        "built_at": now.astimezone(UTC).isoformat(timespec="seconds"),
    }
