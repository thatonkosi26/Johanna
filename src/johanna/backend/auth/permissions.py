"""Server-side permission matrix: which role may call which route.

Three access levels: ``PUBLIC`` (no session), ``TRADER`` (any active signed-in account) and
``ADMIN``. The table is explicit and **default-deny**: a method and path that match no rule are
``DENY`` -- refused for every caller, administrators included (the gate answers 404), so a new
route is unreachable until it is classified here. Roles always come from the server-side account
record, never from the request.

Trader (standard user) capabilities: dashboard, markets, agent status, positions/monitoring
status, journal (decision records and the manual logbook, read-only), performance, guardrails
(read-only), notifications and their own profile/preferences. Everything else -- research,
shadow evaluation, cost evidence and the workbench, operations, configuration writes, running a
decision cycle, logbook writes, user management and the audit log -- is administrator-only.
"""

from __future__ import annotations

import re

PUBLIC = "PUBLIC"
TRADER = "TRADER"
ADMIN = "ADMIN"
DENY = "DENY"  # unclassified: nobody, not even an administrator
LEVELS = (PUBLIC, TRADER, ADMIN)

_ID = r"[0-9A-HJKMNP-TV-Z]{26}"
_SYMBOL = r"[A-Za-z0-9._-]{3,20}"
_HEX = r"[0-9a-f]{32}"
_WB_SESSION = r"[0-9a-f]{16}"

# (method, exact path or compiled pattern, level). First match wins.
_RULES: tuple[tuple[str, str | re.Pattern[str], str], ...] = (
    # public shell and liveness
    ("GET", "/", PUBLIC),
    ("GET", re.compile(r"/assets/[A-Za-z0-9_./-]+"), PUBLIC),
    ("GET", "/health", PUBLIC),
    # TradingView chart frame: data-free, served under the other loopback host name, where no
    # session cookie exists by design (backend/chart_frame.py)
    ("GET", "/chart-frame", PUBLIC),
    ("GET", "/auth/session", PUBLIC),
    ("POST", "/auth/login", PUBLIC),
    ("POST", "/auth/setup", PUBLIC),
    ("POST", "/auth/logout", PUBLIC),  # revokes the presented session, if any
    # signed-in account (own data only)
    ("GET", "/api/me", TRADER),
    ("POST", "/api/me/profile", TRADER),
    ("POST", "/api/me/password", TRADER),
    ("GET", "/api/me/preferences", TRADER),
    ("POST", "/api/me/preferences", TRADER),
    # trader workspace (read-only)
    ("GET", "/status", TRADER),
    ("GET", "/api/dashboard", TRADER),
    ("GET", "/api/market/quotes", TRADER),
    ("GET", "/api/market/bars", TRADER),
    ("GET", "/api/market/snapshot", TRADER),
    ("GET", "/api/market/analysis", TRADER),
    ("GET", "/api/account/summary", TRADER),
    ("GET", "/api/account/instruments", TRADER),
    ("GET", re.compile(rf"/api/account/instruments/{_SYMBOL}"), TRADER),
    ("GET", "/api/risk/proposal", TRADER),
    ("GET", "/api/decision/cycle", TRADER),
    ("GET", "/api/journal/decisions", TRADER),
    ("GET", re.compile(rf"/api/journal/decisions/{_ID}"), TRADER),
    ("GET", "/api/trades", TRADER),
    ("GET", re.compile(rf"/api/trades/{_ID}"), TRADER),
    ("GET", "/api/notifications", TRADER),
    ("GET", "/api/monitoring/status", TRADER),
    ("GET", "/api/configuration", TRADER),
    # Workstation view preferences: a trader may write only TRADER_PREFERENCE_KEYS (the gate
    # inspects the body and refuses any other key with 403); administrators may write all.
    ("POST", "/api/preferences", TRADER),
    # Operating mode and the emergency stop. Any signed-in user may LOWER the mode and engage
    # the emergency stop (stopping the agent must never wait for an administrator); raising the
    # mode is refused by ControlService for non-administrators. Releasing the stop, readiness
    # checks, scans and plan decisions are administrator-only.
    ("GET", "/api/workspace/control", TRADER),
    ("GET", "/api/workspace/control/events", TRADER),
    ("GET", "/api/workspace/control/attention", TRADER),
    ("GET", "/api/workspace/control/scan", TRADER),
    ("GET", "/api/workspace/control/plans", TRADER),
    ("POST", "/api/workspace/control/mode", TRADER),
    ("POST", "/api/workspace/control/emergency-stop", TRADER),
    ("POST", "/api/workspace/control/emergency-release", ADMIN),
    ("POST", "/api/workspace/control/readiness", ADMIN),
    ("POST", "/api/workspace/control/scan", ADMIN),
    ("POST", re.compile(r"/api/workspace/control/plans/[0-9a-f]{32}/decision"), ADMIN),
    # Account configuration: read for everyone, writes administrator-only (service re-checks).
    # Manual real-account trading (Milestone A). Validation and confirmation never send
    # anything; submission is refused by the broker gateway until Milestone F.
    ("GET", "/api/workspace/manual/status", TRADER),
    ("POST", "/api/workspace/manual/validate", TRADER),
    ("POST", "/api/workspace/manual/confirm", TRADER),
    ("POST", "/api/workspace/manual/submit", TRADER),
    ("GET", re.compile(r"/api/workspace/manual/orders/[0-9a-f]{32}"), TRADER),
    # 2026-12-10: order history (own; administrators all), position changes (permission and
    # gateway checked in the service), reconciliation and owner resolution (administrator).
    ("GET", "/api/workspace/manual/orders", TRADER),
    ("POST", "/api/workspace/manual/positions/validate", TRADER),
    ("POST", "/api/workspace/manual/positions/change", TRADER),
    ("POST", "/api/workspace/manual/reconcile", ADMIN),
    ("POST", re.compile(r"/api/workspace/manual/orders/[0-9a-f]{32}/resolve"), ADMIN),
    # 2026-12-10: guardrails, risk overview and positions (read); the owner risk policy is
    # readable by every signed-in user and changeable only by the owner (administrator).
    ("GET", "/api/workspace/guardrails/today", TRADER),
    ("GET", "/api/workspace/risk/overview", TRADER),
    ("GET", "/api/workspace/risk/positions", TRADER),
    ("GET", "/api/workspace/risk/policy", TRADER),
    ("POST", "/api/workspace/risk/policy", ADMIN),
    ("GET", "/api/workspace/setup/status", ADMIN),
    ("POST", "/api/workspace/setup/suggested", ADMIN),
    ("GET", "/api/workspace/settings/integrations", ADMIN),
    ("POST", "/api/workspace/settings/integrations", ADMIN),
    # M-7 cost evidence (2026-12-10): the owner inspects, records and decides; traders never.
    ("GET", "/api/workspace/costs/evidence", ADMIN),
    ("POST", "/api/workspace/costs/evidence", ADMIN),
    ("POST", re.compile(r"/api/workspace/costs/evidence/[0-9A-HJKMNP-TV-Z]{26}/decision"), ADMIN),
    # Trader journal (own annotations, screenshots and coach entries; imported broker trades),
    # performance, plans, notebook extras, sanctuary sessions and price alerts.
    ("GET", "/api/workspace/journal/trades", TRADER),
    ("POST", "/api/workspace/journal/import", TRADER),  # a read-only MT5 history read
    ("GET", "/api/workspace/journal/calendar", TRADER),
    ("GET", "/api/workspace/journal/performance", TRADER),
    (
        "POST",
        re.compile(r"/api/workspace/journal/trades/b:pos-[0-9a-f]{20}(/screenshots|/reflect)?"),
        TRADER,
    ),
    ("GET", re.compile(r"/api/workspace/journal/trades/b:pos-[0-9a-f]{20}/screenshots"), TRADER),
    ("POST", re.compile(r"/api/workspace/journal/screenshots/[0-9a-f]{32}/delete"), TRADER),
    ("POST", "/api/workspace/journal/weekly-review", TRADER),
    ("GET", "/api/workspace/journal/coach", TRADER),
    ("GET", "/api/workspace/journal/plans", TRADER),
    ("GET", "/api/workspace/journal/active-plan", TRADER),
    ("POST", "/api/workspace/journal/active-plan", TRADER),
    ("GET", "/api/workspace/notebook/templates", TRADER),
    ("GET", "/api/workspace/notebook/search", TRADER),
    ("POST", re.compile(r"/api/workspace/notebook/[0-9a-f]{32}/pin"), TRADER),
    ("GET", "/api/workspace/sanctuary/sessions", TRADER),
    ("POST", "/api/workspace/sanctuary/sessions", TRADER),
    ("POST", re.compile(r"/api/workspace/sanctuary/sessions/[0-9a-f]{32}/complete"), TRADER),
    ("GET", "/api/workspace/me/whatsapp", TRADER),
    ("POST", "/api/workspace/me/whatsapp", TRADER),
    ("POST", "/api/workspace/me/whatsapp/test", TRADER),
    ("GET", "/api/workspace/alerts", TRADER),
    ("POST", "/api/workspace/alerts", TRADER),
    ("POST", re.compile(r"/api/workspace/alerts/[0-9a-f]{32}/cancel"), TRADER),
    ("GET", "/api/workspace/account", TRADER),
    ("GET", "/api/workspace/account/fields", TRADER),
    ("GET", "/api/workspace/account/history", TRADER),
    ("POST", "/api/workspace/account/refresh", TRADER),  # a fresh broker read; changes nothing
    ("POST", "/api/workspace/account/profiles", ADMIN),
    ("POST", re.compile(r"/api/workspace/account/profiles/[0-9a-f]{32}(/activate)?"), ADMIN),
    # Personal workspace features (each user's own records), news, edge and intelligence.
    ("GET", "/api/workspace/notebook", TRADER),
    ("POST", "/api/workspace/notebook", TRADER),
    ("POST", re.compile(r"/api/workspace/notebook/[0-9a-f]{32}(/delete)?"), TRADER),
    ("GET", "/api/workspace/sanctuary", TRADER),
    ("POST", "/api/workspace/sanctuary/routine", TRADER),
    ("POST", "/api/workspace/sanctuary/check-in", TRADER),
    ("GET", "/api/workspace/academy", TRADER),
    ("GET", re.compile(r"/api/workspace/academy/lessons/[a-z0-9-]{1,64}"), TRADER),
    ("POST", re.compile(r"/api/workspace/academy/lessons/[a-z0-9-]{1,64}/attempt"), TRADER),
    ("GET", "/api/workspace/news", TRADER),
    ("POST", "/api/workspace/news/calendar/refresh", ADMIN),  # restarts the refresher (audited)
    ("GET", "/api/workspace/edge", TRADER),
    ("GET", "/api/workspace/intelligence/briefing", TRADER),
    ("POST", "/api/workspace/intelligence/ask", TRADER),
    # Gemini AI. Status, assessments (read) and the read-only assistant for every account; the
    # backend filters assistant context by role. Settings and assessment requests (provider
    # calls) are administrator-only.
    ("GET", "/api/workspace/ai/status", TRADER),
    ("POST", "/api/workspace/ai/settings", ADMIN),
    ("GET", "/api/workspace/ai/candidates", TRADER),
    ("GET", "/api/workspace/ai/assessments", TRADER),
    ("POST", "/api/workspace/ai/assessments", ADMIN),
    ("GET", "/api/workspace/ai/conversations", TRADER),
    ("GET", re.compile(r"/api/workspace/ai/conversations/[0-9a-f]{32}"), TRADER),
    ("POST", re.compile(r"/api/workspace/ai/conversations/[0-9a-f]{32}/delete"), TRADER),
    ("POST", "/api/workspace/ai/ask", TRADER),
    # administrator workspace: every administrator route is listed (default-deny)
    ("GET", "/api/admin/users", ADMIN),
    ("POST", "/api/admin/users", ADMIN),
    (
        "POST",
        re.compile(
            rf"/api/admin/users/{_HEX}/"
            r"(role|status|reset-password|revoke-sessions|manual-execution)"
        ),
        ADMIN,
    ),
    ("GET", "/api/admin/audit", ADMIN),
    ("POST", "/api/decision/cycle", ADMIN),
    ("POST", "/api/configuration", ADMIN),
    ("GET", "/api/operations/readiness", ADMIN),
    # manual trade logbook writes (reads are TRADER above); no DELETE route exists
    ("POST", "/api/trades", ADMIN),
    (
        "POST",
        re.compile(
            rf"/api/trades/{_ID}/(fills|fills/{_ID}/void|void|protection|notes|links|links/{_ID}/void)"
        ),
        ADMIN,
    ),
    # P6 shadow evaluation (research). POST /api/shadow/scheduler is the shadow scheduler's
    # enable switch (evaluation only, never orders); it is administrator-only and its use is
    # governed by the roadmap approval boundary for unattended schedulers.
    ("GET", "/api/shadow/status", ADMIN),
    ("POST", "/api/shadow/scheduler", ADMIN),
    ("GET", "/api/shadow/evaluations", ADMIN),
    ("GET", re.compile(rf"/api/shadow/evaluations/{_ID}"), ADMIN),
    ("GET", "/api/shadow/diagnostics", ADMIN),
    ("GET", "/api/shadow/intents", ADMIN),
    ("GET", re.compile(rf"/api/shadow/intents/{_ID}"), ADMIN),
    ("GET", "/api/shadow/funnel", ADMIN),
    # cost evidence: readiness and the DQ-A workbench (temporary journals only)
    ("GET", "/api/costs/readiness", ADMIN),
    ("GET", "/api/costs/workbench", ADMIN),
    ("POST", "/api/costs/workbench", ADMIN),
    ("GET", re.compile(rf"/api/costs/workbench/{_WB_SESSION}"), ADMIN),
    (
        "POST",
        re.compile(
            rf"/api/costs/workbench/{_WB_SESSION}/"
            rf"(reference-terms|evidence|holding|close|records/{_ID}/decision)"
        ),
        ADMIN,
    ),
    # monitoring and reconciliation (inactive capabilities; read-only or not_activated)
    ("GET", "/api/monitoring/reconciliation", ADMIN),
    ("GET", "/api/reconciliation/links", ADMIN),
    ("POST", "/api/reconciliation/links", ADMIN),
)

# Display-only workstation preferences (which chart and watchlist are shown, time zone, theme).
# They select what is displayed and never enable monitoring, collection or execution.
TRADER_PREFERENCE_KEYS = frozenset(
    {
        "selected_currency_pair",
        "selected_chart_timeframe",
        "currency_pair_watchlist",
        "user_timezone",
        "theme",
    }
)


def required_level(method: str, path: str) -> str:
    """The level needed for ``method path``; an unclassified route is ``DENY``."""
    for rule_method, target, level in _RULES:
        if rule_method != method:
            continue
        if isinstance(target, str):
            if path == target:
                return level
        elif target.fullmatch(path):
            return level
    return DENY


def rules() -> tuple[tuple[str, str, str], ...]:
    """The table in printable form (documentation and tests)."""
    return tuple((m, t if isinstance(t, str) else t.pattern, level) for m, t, level in _RULES)
