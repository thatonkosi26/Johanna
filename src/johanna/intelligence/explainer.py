"""Johanna Intelligence: plain-language explanations built only from recorded system evidence.

Deterministic rules over an evidence bundle gathered by the backend (operating mode, readiness,
the latest agent scan and plans, recent journal decisions, the account configuration, cost
readiness, guardrails, the economic calendar and the trader's edge report). No language model or
external service is used, nothing is predicted and nothing is invented: every statement cites
the evidence it came from, and when the evidence is missing or stale the answer says so.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

METHOD = "Deterministic rules over Johanna's recorded evidence. No language model is used."

TOPICS: dict[str, tuple[str, tuple[str, ...]]] = {
    "decision": (
        "Latest decision",
        (
            "why",
            "decision",
            "no trade",
            "no_trade",
            "wait",
            "reject",
            "opportunit",
            "setup",
            "signal",
            "scan",
        ),
    ),
    "mode": (
        "Operating mode and agent permissions",
        ("mode", "autonom", "assist", "manual", "agent", "allowed", "permission", "stop"),
    ),
    "readiness": (
        "Readiness for autonomous operation",
        ("ready", "readiness", "enable", "turn on", "activate"),
    ),
    "account": (
        "Account configuration",
        ("account", "currency", "usc", "zar", "leverage", "balance", "broker", "margin"),
    ),
    "risk": (
        "Risk, costs and guardrails",
        ("risk", "guardrail", "limit", "cost", "spread", "commission", "size", "volume", "lot"),
    ),
    "plans": ("Agent trade plans", ("plan", "approve", "approval", "pending")),
    "news": ("News and event risk", ("news", "event", "calendar", "release", "nfp", "cpi")),
    "edge": (
        "Your edge and performance",
        ("edge", "perform", "win rate", "expectancy", "result", "best", "worst", "session"),
    ),
}


def classify(question: str) -> str | None:
    text = question.lower()
    scores = {
        topic: sum(1 for word in words if word in text) for topic, (_, words) in TOPICS.items()
    }
    best = max(scores.items(), key=lambda kv: kv[1])
    return best[0] if best[1] > 0 else None


def _point(text: str, source: str) -> dict[str, str]:
    return {"text": text, "source": source}


def _answer(topic: str, summary: str, points: list[dict[str, str]], now: datetime) -> dict:
    return {
        "topic": topic,
        "title": TOPICS[topic][0] if topic in TOPICS else "Johanna Intelligence",
        "summary": summary,
        "points": points,
        "sources": sorted({p["source"] for p in points}),
        "generated_at": now.astimezone(UTC).isoformat(timespec="seconds"),
        "method": METHOD,
    }


# ------------------------------------------------------------------ topics
def _decision(ev: Mapping[str, Any], now: datetime) -> dict:
    scan = ev.get("scan")
    points: list[dict[str, str]] = []
    if scan:
        final = scan.get("final_decision") or {}
        state = final.get("state") or "UNKNOWN"
        for reason in (final.get("reasons") or [])[:6]:
            points.append(_point(str(reason), "agent scan"))
        ranked = scan.get("ranked") or []
        for row in ranked[:3]:
            rr = row.get("net_reward_risk")
            points.append(
                _point(
                    f"#{row.get('rank')} {row.get('symbol')} {row.get('strategy_id') or ''} "
                    f"{row.get('direction') or ''}: {row.get('state') or row.get('classification')}"
                    + (f", net reward-to-risk {rr}" if rr is not None else "")
                    + (
                        f" ({'; '.join(map(str, row.get('reasons')[:2]))})"
                        if row.get("reasons")
                        else ""
                    ),
                    "agent scan ranking",
                )
            )
        if not ranked:
            points.append(
                _point(
                    "No opportunity was detected on the configured instruments.",
                    "agent scan ranking",
                )
            )
        summary = (
            f"The latest scan ({scan.get('scanned_at') or 'time not recorded'}) ended in "
            f"{state}."
            + (
                " A setup passed every check and is presented for review."
                if state == "REVIEW_MANUAL"
                else " No setup passed every check, so nothing is proposed."
            )
        )
        return _answer("decision", summary, points, now)
    decisions = ev.get("decisions") or []
    if decisions:
        latest = decisions[0]
        for item in decisions[:5]:
            points.append(
                _point(
                    f"{item.get('symbol')} {item.get('timeframe')} at {item.get('as_of_utc')}: "
                    f"{item.get('analysis_outcome')}, risk {item.get('risk_status')}, "
                    f"eligibility {item.get('trade_eligibility')}",
                    "decision journal",
                )
            )
        outcome = {"NO_TRADE": "no trade", "TRADE_CANDIDATE": "a possible setup"}.get(
            str(latest.get("analysis_outcome")), "no result"
        )
        approved = latest.get("trade_eligibility") == "APPROVED"
        summary = (
            "Johanna has not analysed the markets since it started. Its most recent recorded "
            f"decision is {latest.get('symbol')} on the {latest.get('timeframe')} chart: {outcome}"
            f"{' (passed the risk checks)' if approved else ''}."
        )
        return _answer("decision", summary, points, now)
    return _answer(
        "decision",
        "There is no decision evidence yet. Run a scan on the Trading page (any mode) to "
        "evaluate the configured instruments.",
        [
            _point(
                "No scan in this session and no journal decisions are recorded.", "decision journal"
            )
        ],
        now,
    )


def _mode(ev: Mapping[str, Any], now: datetime) -> dict:
    control = ev.get("control") or {}
    mode = control.get("mode", "UNKNOWN")
    perms = control.get("agent_permissions") or {}
    allowed = [k.replace("_", " ") for k, v in perms.items() if v]
    denied = [k.replace("_", " ") for k, v in perms.items() if not v]
    stop = control.get("emergency_stop") or {}
    points = [
        _point(f"Agent may: {', '.join(allowed) or 'nothing'}.", "operating mode"),
        _point(f"Agent may not: {', '.join(denied) or 'nothing restricted'}.", "operating mode"),
        _point("Your own access to every feature is the same in every mode.", "operating mode"),
        _point(
            (control.get("execution") or {}).get("note")
            or "Execution is disabled in this version.",
            "execution policy",
        ),
    ]
    if stop.get("engaged"):
        points.insert(
            0,
            _point(
                f"The emergency stop is engaged ({stop.get('reason')}, by {stop.get('by')} at "
                f"{stop.get('at')}). The agent may do nothing until an administrator releases it.",
                "emergency stop",
            ),
        )
    summary = f"Johanna is in {mode} mode" + (
        " with the emergency stop engaged." if stop.get("engaged") else "."
    )
    return _answer("mode", summary, points, now)


def _readiness(ev: Mapping[str, Any], now: datetime) -> dict:
    readiness = (ev.get("control") or {}).get("readiness") or {}
    latest = readiness.get("latest")
    points = []
    if latest:
        for check in latest.get("checks") or []:
            if check.get("status") == "fail":
                points.append(
                    _point(
                        f"{check['check'].replace('_', ' ')}: {check.get('detail')}"
                        + ("" if check.get("blocking") else " (informational)"),
                        "readiness check",
                    )
                )
    for problem in readiness.get("problems") or []:
        points.append(_point(problem, "readiness validity"))
    if readiness.get("valid_for_autonomous"):
        summary = "The latest readiness check passed and is still valid for AUTONOMOUS mode."
    elif latest is None:
        summary = "No readiness check has been run. AUTONOMOUS mode needs a fresh, passing check."
    else:
        summary = "AUTONOMOUS mode cannot be enabled now; the reasons are listed below."
    return _answer("readiness", summary, points, now)


def _account(ev: Mapping[str, Any], now: datetime) -> dict:
    account = ev.get("account") or {}
    if account.get("setup_required"):
        return _answer(
            "account",
            "No account profile is set up yet. Complete Account setup in "
            "Settings so Johanna knows which account it should be connected to.",
            [_point("No active account profile.", "account configuration")],
            now,
        )
    points = []
    currency = account.get("account_currency")
    kind = account.get("currency_kind")
    if currency:
        points.append(
            _point(
                f"Account currency {currency}"
                + (f" ({kind})" if kind else "")
                + "; every monetary figure is in this currency.",
                "broker (MT5)",
            )
        )
    balances = account.get("balances") or {}
    for name in ("balance", "equity", "margin_free", "margin_level"):
        item = balances.get(name) or {}
        if item.get("value") is not None:
            points.append(
                _point(
                    f"{name.replace('_', ' ')}: {item['value']} ({item.get('status')})",
                    "broker (MT5)",
                )
            )
    for discrepancy in account.get("discrepancies") or []:
        points.append(
            _point(
                f"Discrepancy - {discrepancy.get('label')}: {discrepancy.get('impact')}",
                "account reconciliation",
            )
        )
    for reason in account.get("blocking") or []:
        points.append(_point(f"Blocking: {reason}", "account reconciliation"))
    status = account.get("status")
    summary = (
        "The account configuration is verified against the broker."
        if status == "verified"
        else "The account configuration is not verified; calculations that need it fail closed."
    )
    return _answer("account", summary, points, now)


def _risk(ev: Mapping[str, Any], now: datetime) -> dict:
    points = []
    cost = ev.get("cost") or {}
    if cost.get("restricted"):
        points.append(
            _point(
                "Transaction-cost readiness details are available to administrators. Without "
                "configured cost terms no position size is calculated.",
                "cost readiness",
            )
        )
    else:
        configured = cost.get("production_terms_configured")
        points.append(
            _point(
                "Production transaction-cost terms are configured."
                if configured
                else "Production transaction-cost terms are not configured, so no position "
                "size is calculated (an unknown cost is never treated as zero).",
                "cost readiness",
            )
        )
    for item in (ev.get("guardrails") or [])[:8]:
        points.append(
            _point(f"{item.get('label')}: {item.get('value')} ({item.get('state')})", "guardrails")
        )
    points.append(
        _point(
            "The Risk Engine re-evaluates every plan immediately before submission; "
            "an approval is never reused.",
            "execution gateway",
        )
    )
    summary = (
        "Every proposal must pass the Risk Engine: verified account data, verified "
        "instrument specifications, configured costs and the active guardrails."
    )
    return _answer("risk", summary, points, now)


def _plans(ev: Mapping[str, Any], now: datetime) -> dict:
    plans = ev.get("plans") or []
    points = []
    for plan in plans[:6]:
        sub = plan.get("submission") or {}
        points.append(
            _point(
                f"{plan.get('symbol')} {plan.get('direction')} ({plan.get('origin_mode')}): "
                f"{plan.get('status')}"
                + (f" - {'; '.join(map(str, sub.get('reasons') or []))}" if sub else ""),
                "agent plans",
            )
        )
    pending = sum(1 for p in plans if p.get("status") == "PENDING_APPROVAL")
    summary = (
        f"{pending} plan(s) await approval." if pending else "No plan is awaiting approval."
    ) + (" Plans are prepared only in ASSISTED or AUTONOMOUS mode." if not plans else "")
    return _answer("plans", summary, points, now)


def _news(ev: Mapping[str, Any], now: datetime) -> dict:
    news = ev.get("news") or {}
    points = []
    for event in (news.get("upcoming") or [])[:6]:
        points.append(
            _point(
                f"{event.get('scheduled_at_utc')} {event.get('currency')} "
                f"{event.get('event_name')} ({event.get('impact')})",
                "economic calendar",
            )
        )
    freshness = news.get("calendar", {}).get("freshness")
    if freshness and freshness != "fresh":
        points.append(
            _point(
                f"The calendar snapshot is {freshness}: event risk is unknown.", "economic calendar"
            )
        )
    summary = (
        f"{len(news.get('upcoming') or [])} upcoming event(s) affect your instruments' currencies."
        if news.get("upcoming")
        else "No upcoming events are recorded for your instruments' currencies."
    )
    return _answer("news", summary, points, now)


def _edge(ev: Mapping[str, Any], now: datetime) -> dict:
    edge = ev.get("edge") or {}
    overall = edge.get("overall")
    if not overall:
        return _answer(
            "edge",
            "No closed trades with a calculated result are recorded yet, so "
            "there is no edge to describe.",
            [_point("Record trades in the Journal to build evidence.", "trade journal")],
            now,
        )
    points = [
        _point(
            f"{overall['trades']} closed trades, win rate {round(100 * overall['win_rate'])}%"
            + (
                f", expectancy {overall['expectancy_r']}R over {overall['r_trades']} trades with a "
                "recorded initial stop"
                if overall.get("expectancy_r") is not None
                else ""
            ),
            "trade journal",
        )
    ]
    for key in ("session", "strategy", "symbol"):
        groups = [
            (name, g)
            for name, g in (edge.get("breakdowns") or {}).get(key, {}).items()
            if not g.get("insufficient") and g.get("average_r") is not None
        ]
        if groups:
            best = max(groups, key=lambda kv: kv[1]["average_r"])
            worst = min(groups, key=lambda kv: kv[1]["average_r"])
            points.append(
                _point(
                    f"Best {key}: {best[0]} ({best[1]['average_r']}R avg, "
                    f"{best[1]['trades']} trades); weakest: {worst[0]} "
                    f"({worst[1]['average_r']}R avg).",
                    "edge report",
                )
            )
    if overall.get("insufficient"):
        points.append(
            _point(
                f"Fewer than {edge.get('min_sample')} trades: treat this as an "
                "early indication, not a conclusion.",
                "edge report",
            )
        )
    summary = "This is what your recorded results show (manual records are not broker-verified)."
    return _answer("edge", summary, points, now)


_HANDLERS = {
    "decision": _decision,
    "mode": _mode,
    "readiness": _readiness,
    "account": _account,
    "risk": _risk,
    "plans": _plans,
    "news": _news,
    "edge": _edge,
}


def explain(
    question: str | None, evidence: Mapping[str, Any], *, now: datetime, topic: str | None = None
) -> dict[str, Any]:
    text = re.sub(r"\s+", " ", str(question or "")).strip()[:500]
    chosen = topic if topic in _HANDLERS else (classify(text) if text else None)
    if chosen is None:
        return {
            "topic": None,
            "title": "Johanna Intelligence",
            "summary": "I can explain Johanna's own evidence. Ask about one of these topics.",
            "points": [_point(f"{title}", "topics") for title, _ in TOPICS.values()],
            "sources": [],
            "suggestions": suggestions(),
            "generated_at": now.astimezone(UTC).isoformat(timespec="seconds"),
            "method": METHOD,
            "question": text,
        }
    answer = _HANDLERS[chosen](evidence, now)
    answer["question"] = text
    return answer


def suggestions() -> list[dict[str, str]]:
    return [
        {"topic": "decision", "question": "Why is there no trade right now?"},
        {"topic": "mode", "question": "What is the agent allowed to do?"},
        {"topic": "readiness", "question": "Can I turn on Autonomous mode?"},
        {"topic": "account", "question": "Is my account configuration verified?"},
        {"topic": "risk", "question": "How is position size and risk decided?"},
        {"topic": "plans", "question": "Which plans are waiting for approval?"},
        {"topic": "news", "question": "Which events affect my instruments?"},
        {"topic": "edge", "question": "Where does my edge come from?"},
    ]


def briefing(evidence: Mapping[str, Any], *, now: datetime) -> list[dict[str, Any]]:
    """A short daily briefing: one answer per core topic."""
    return [_HANDLERS[t](evidence, now) for t in ("mode", "decision", "account", "news", "edge")]
