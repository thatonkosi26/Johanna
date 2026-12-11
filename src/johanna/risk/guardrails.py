"""Daily guardrails over broker-verified outcomes (2026-12-10; pure: no I/O, no clock).

The owner's saved limits (``persistence.trading_config``) become enforced rules. Every limit is
optional: an empty limit is "not set" and is not applied; no value is ever invented. A set
limit that cannot be verified (no broker history, no balance) is ``unverified`` and blocks,
exactly like a breached limit (fail closed). A guardrail can only restrict:

- **daily loss**: realised net since 00:00 SAST at or below ``-limit %`` of the day's starting
  balance (current balance minus today's realised net) blocks new entries until 00:00 SAST;
- **weekly loss**: the same since Monday 00:00 SAST, until next Monday 00:00 SAST;
- **daily profit**: realised net at or above ``+limit %`` stops new entries for the day;
- **trades per day**: positions opened since 00:00 SAST (open or closed) at the limit block
  further entries for the day;
- **trading window**: when enforced, new entries only while an enabled session is open;
- **consecutive losses**: the approved rule (``trading_config.consecutive_loss_state``).

Outcomes are broker-verified closed positions only (``execution.broker_history``); manual
journal records are never used. Realised results only: floating P&L of open positions is not
counted (it is not an outcome). Applied to manual orders (Risk Engine manual area) and to
opportunities (a temporary restriction in ``intelligence.final_decision``: WAIT).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, time, timedelta
from typing import Any

from johanna.persistence.trading_config import (
    SAST,
    SESSIONS,
    consecutive_loss_state,
    next_trading_day_reset,
    session_occurrences,
    session_state,
)

GUARDRAILS_VERSION = 1
NOT_SET, CLEAR, BLOCKED, UNVERIFIED = "not_set", "clear", "blocked", "unverified"
NOT_CONFIGURED = "not_configured"
# Restriction codes used by the final-decision resolver (all temporary: WAIT).
CODES = {
    "daily_loss": "GUARDRAIL_DAILY_LOSS",
    "weekly_loss": "GUARDRAIL_WEEKLY_LOSS",
    "daily_profit": "GUARDRAIL_DAILY_PROFIT",
    "max_trades": "GUARDRAIL_MAX_TRADES",
    "trading_window": "GUARDRAIL_TRADING_WINDOW",
    "consecutive_losses": "GUARDRAIL_CONSECUTIVE_LOSSES",
}
UNVERIFIED_CODE = "GUARDRAIL_UNVERIFIED"
LABELS = {
    "daily_loss": "Daily loss limit",
    "weekly_loss": "Weekly loss limit",
    "daily_profit": "Daily profit target",
    "max_trades": "Trades per day",
    "trading_window": "Trading window",
    "consecutive_losses": "Consecutive losses",
}


def day_start(now: datetime) -> datetime:
    """00:00 Africa/Johannesburg of ``now``'s trading day, in UTC."""
    local = now.astimezone(SAST)
    return datetime.combine(local.date(), time(0), tzinfo=SAST).astimezone(UTC)


def week_start(now: datetime) -> datetime:
    """Monday 00:00 Africa/Johannesburg of ``now``'s trading week, in UTC."""
    local = now.astimezone(SAST).date()
    monday = local - timedelta(days=local.weekday())
    return datetime.combine(monday, time(0), tzinfo=SAST).astimezone(UTC)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _finite(value: Any) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and value == value
        and abs(value) != float("inf")
    )


def settings(saved: Mapping[str, Any] | None) -> dict[str, Any]:
    """The guardrail limits from a *validated* saved configuration (``None`` = nothing set)."""
    cfg = saved or {}
    rs = cfg.get("restrictions") or {}
    return {
        "daily_loss_pct": rs.get("daily_loss_limit_pct"),
        "weekly_loss_pct": rs.get("weekly_loss_limit_pct"),
        "daily_profit_pct": rs.get("daily_profit_limit_pct"),
        "max_trades": rs.get("max_trades_per_day"),
        "window_enforced": rs.get("trading_window_enforced") is True,
        "sessions": {
            k: ((cfg.get("sessions") or {}).get(k) or {}).get("enabled") is True for k in SESSIONS
        },
        "consecutive_losses": (cfg.get("consecutive_loss") or {}).get("enabled") is True,
    }


def _check(key: str, status: str, detail: str, **extra: Any) -> dict[str, Any]:
    return {"id": key, "label": LABELS[key], "status": status, "detail": detail, **extra}


def evaluate(
    saved: Mapping[str, Any] | None,
    *,
    now: datetime,
    history: Mapping[str, Any] | None,
    history_error: str | None = None,
    balance: float | None = None,
    currency: str | None = None,
    config_error: str | None = None,
) -> dict[str, Any]:
    """The guardrail state at ``now``.

    ``history``: ``BrokerHistoryService.period(week_start(now))`` (closed positions and entries
    since the start of the week), or ``None`` with ``history_error`` when it could not be read.
    ``balance``: the account balance now (``None`` when unavailable). ``config_error``: the saved
    configuration exists but no longer validates (every guardrail is then unverified).
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    s = settings(saved)
    d0, w0 = day_start(now), week_start(now)
    reset_day = next_trading_day_reset(now)
    reset_week = w0 + timedelta(days=7)
    cur = f" {currency}" if currency else ""
    checks: list[dict[str, Any]] = []

    closed = list((history or {}).get("closed") or [])
    entries = list((history or {}).get("entries") or [])
    today_closed = [p for p in closed if (_parse(p.get("closed_at")) or w0) >= d0]
    if "realised" in (history or {}):
        # booked money by deal time (includes positions opened before the period, partial
        # closes and costs charged on entry): the broker's own realised P&L
        realised = list((history or {}).get("realised") or [])
        net_today = round(
            sum(float(r.get("money") or 0.0) for r in realised
                if (_parse(r.get("at")) or w0) >= d0), 2)  # fmt: skip
        net_week = round(sum(float(r.get("money") or 0.0) for r in realised), 2)
    else:
        net_today = round(sum(float(p.get("net") or 0.0) for p in today_closed), 2)
        net_week = round(sum(float(p.get("net") or 0.0) for p in closed), 2)
    opened_today = [e for e in entries if (_parse(e.get("opened_at")) or w0) >= d0]
    have_history = history is not None and history_error is None and config_error is None
    have_balance = _finite(balance) and float(balance or 0) > 0
    why_unverified = config_error or history_error or "the broker trade history is unavailable"

    def money_limit(key: str, pct: Any, net: float, start_label: str, until: datetime) -> None:
        if pct is None:
            checks.append(_check(key, NOT_SET, "not set: not applied"))
            return
        if not have_history:
            checks.append(
                _check(key, UNVERIFIED, f"cannot be checked: {why_unverified}", limit=pct)
            )
            return
        if not have_balance:
            checks.append(
                _check(
                    key,
                    UNVERIFIED,
                    "cannot be checked: the account balance is unavailable",
                    limit=pct,
                )  # fmt: skip
            )
            return
        start = float(balance) - net  # type: ignore[arg-type]
        if start <= 0:
            checks.append(
                _check(
                    key,
                    UNVERIFIED,
                    f"cannot be checked: the {start_label} balance is not positive",
                    limit=pct,
                )  # fmt: skip
            )
            return
        share = net / start * 100.0
        limit_money = round(start * float(pct) / 100.0, 2)
        if key == "daily_profit":
            hit = net >= limit_money > 0
            text = (
                f"realised {net:+.2f}{cur} ({share:+.2f}%) of a {float(pct):g}% target "
                f"({limit_money:.2f}{cur})"
            )
        else:
            hit = net <= -limit_money
            text = (
                f"realised {net:+.2f}{cur} ({share:+.2f}%) against a {float(pct):g}% limit "
                f"({-limit_money:.2f}{cur})"
            )
        checks.append(
            _check(
                key,
                BLOCKED if hit else CLEAR,
                (f"{text}: new entries are blocked until {_iso(until)}" if hit else text),
                limit=pct,
                value=round(share, 4),
                net=net,
                limit_money=limit_money,
                until_utc=_iso(until) if hit else None,
            )
        )

    money_limit("daily_loss", s["daily_loss_pct"], net_today, "day's starting", reset_day)
    money_limit("weekly_loss", s["weekly_loss_pct"], net_week, "week's starting", reset_week)
    money_limit("daily_profit", s["daily_profit_pct"], net_today, "day's starting", reset_day)

    if s["max_trades"] is None:
        checks.append(_check("max_trades", NOT_SET, "not set: not applied"))
    elif not have_history:
        checks.append(
            _check(
                "max_trades",
                UNVERIFIED,
                f"cannot be checked: {why_unverified}",
                limit=s["max_trades"],
            )  # fmt: skip
        )
    else:
        used = len(opened_today)
        hit = used >= int(s["max_trades"])
        checks.append(
            _check(
                "max_trades",
                BLOCKED if hit else CLEAR,
                f"{used} of {s['max_trades']} trades used today"
                + (f": no more entries until {_iso(reset_day)}" if hit else ""),
                limit=s["max_trades"],
                value=used,
                remaining=max(0, int(s["max_trades"]) - used),
                until_utc=_iso(reset_day) if hit else None,
            )
        )

    if not s["window_enforced"]:
        checks.append(_check("trading_window", NOT_SET, "not enforced: not applied"))
    elif config_error:
        checks.append(_check("trading_window", UNVERIFIED, f"cannot be checked: {config_error}"))
    else:
        enabled = [k for k, on in s["sessions"].items() if on]
        state = session_state(now, session_occurrences(now))["sessions"]
        active = [SESSIONS[k]["name"] for k in enabled if state[k]["status"] == "active"]
        if not enabled:
            checks.append(
                _check(
                    "trading_window",
                    BLOCKED,
                    "enforced, but no session is enabled: no trading window is open",
                )  # fmt: skip
            )
        elif active:
            checks.append(
                _check("trading_window", CLEAR, f"inside the {' and '.join(active)} session")
            )
        else:
            upcoming = [
                (state[k]["next"] or {}).get("open_utc") for k in enabled if state[k]["next"]
            ]
            nxt = min(upcoming) if upcoming else None
            checks.append(
                _check(
                    "trading_window",
                    BLOCKED,
                    "outside the enabled sessions"
                    + (f": the next window opens at {nxt}" if nxt else ""),
                    until_utc=nxt,
                )
            )

    if not s["consecutive_losses"]:
        checks.append(_check("consecutive_losses", NOT_SET, "switched off: not applied"))
    elif not have_history:
        checks.append(
            _check("consecutive_losses", UNVERIFIED, f"cannot be checked: {why_unverified}")
        )
    else:
        outcomes = [
            {
                "verified": p.get("verified") is True,
                "completed": p.get("completed") is True,
                "net_realised_pnl": p.get("net"),
                "closed_at": _parse(p.get("closed_at")),
            }
            for p in sorted(closed, key=lambda p: p.get("closed_at") or "")
        ]
        state = consecutive_loss_state(outcomes, now)
        hit = state["new_entries_blocked"]
        checks.append(
            _check(
                "consecutive_losses",
                BLOCKED if hit else CLEAR,
                f"{state['consecutive_losses']} consecutive loss(es) this week"
                + (f": new entries blocked until {state['blocked_until_utc']}" if hit else ""),
                value=state["consecutive_losses"],
                until_utc=state["blocked_until_utc"],
                third_trade_allowance=state["third_trade_allowance_available"],
            )
        )

    statuses = {c["status"] for c in checks}
    if BLOCKED in statuses:
        overall = BLOCKED
    elif UNVERIFIED in statuses:
        overall = UNVERIFIED
    elif CLEAR in statuses:
        overall = CLEAR
    else:
        overall = NOT_CONFIGURED
    blocking = [c for c in checks if c["status"] in (BLOCKED, UNVERIFIED)]
    return {
        "guardrails_version": GUARDRAILS_VERSION,
        "evaluated_at_utc": _iso(now),
        "status": overall,
        "checks": checks,
        "blocking": blocking,
        "restrictions": restrictions_from(blocking),
        "today": {
            "trading_day_start_utc": _iso(d0),
            "next_reset_utc": _iso(reset_day),
            "week_start_utc": _iso(w0),
            "trades_opened": len(opened_today) if have_history else None,
            "trades_closed": len(today_closed) if have_history else None,
            "net_realised": net_today if have_history else None,
            "net_realised_week": net_week if have_history else None,
            "wins": sum(1 for p in today_closed if float(p.get("net") or 0) > 0)
            if have_history
            else None,
            "losses": sum(1 for p in today_closed if float(p.get("net") or 0) < 0)
            if have_history
            else None,
            "currency": currency,
            "source": "broker-verified MT5 history" if have_history else None,
        },
        "note": "Guardrails can only restrict. Realised, broker-verified results only; floating "
        "P&L of open positions is not counted. An empty limit is not applied.",
    }


def restrictions_from(blocking: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Final-decision restrictions (temporary, WAIT) for blocking guardrail checks."""
    out = []
    for c in blocking:
        code = CODES[c["id"]] if c["status"] == BLOCKED else UNVERIFIED_CODE
        out.append({"code": code, "reason": f"{c['label']}: {c['detail']}"})
    return out


def unavailable(reason: str, now: datetime) -> dict[str, Any]:
    """The state when the guardrails themselves could not be evaluated (fail closed)."""
    return {
        "guardrails_version": GUARDRAILS_VERSION,
        "evaluated_at_utc": _iso(now),
        "status": UNVERIFIED,
        "checks": [],
        "blocking": [
            {"id": "evaluation", "label": "Guardrails", "status": UNVERIFIED, "detail": reason}
        ],  # fmt: skip
        "restrictions": [{"code": UNVERIFIED_CODE, "reason": f"Guardrails: {reason}"}],
        "today": None,
        "note": "The guardrails could not be evaluated; nothing is treated as clear.",
    }
