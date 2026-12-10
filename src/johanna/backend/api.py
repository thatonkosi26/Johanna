"""Small standard-library HTTP API for a separately deployed frontend."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from http import HTTPStatus
from mimetypes import guess_type
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from johanna.backend import chart_frame
from johanna.backend.application import JohannaApplication
from johanna.backend.operations import readiness
from johanna.execution.trade_logbook import LogbookError
from johanna.infrastructure.notifications import LIFECYCLE
from johanna.integrations.live_market import TIMEFRAMES
from johanna.intelligence.market_analysis import ANALYSIS_TIMEFRAMES
from johanna.intelligence.opportunities import CycleRequestError
from johanna.intelligence.shadow_evaluation import SchedulerActivationLocked
from johanna.persistence.app_store import MAX_WATCHLIST, SYMBOL_PATTERN
from johanna.persistence.journal_store import JournalError
from johanna.persistence.trading_config import ConfigError, VersionConflict, configuration_payload
from johanna.risk.cost_workbench import TOKEN_HEADER, WorkbenchError
from johanna.risk.risk_engine import STRATEGY_IDS

LOGGER = logging.getLogger("johanna.api")
# The frontend lives in the package-level ``web`` directory (johanna/web), beside ``backend``.
WEB_ROOT = Path(__file__).resolve().parents[1] / "web"
_CSP_BASE = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; "
)


def _csp(host: str | None) -> str:
    """Johanna's policy. ``frame-src`` allows exactly one origin: Johanna's own chart frame
    under the other loopback name on the same port (backend/chart_frame.py). R-6 review,
    2026-12-10: no longer any local port (``http://127.0.0.1:*``), so no other program on this
    computer can be framed. No third-party script runs in Johanna's own origin."""
    origin = chart_frame.frame_origin(host)
    return _CSP_BASE + f"frame-src {origin or chr(39) + 'none' + chr(39)}"


_CSP = _csp(None)  # the strictest form (nothing framed); used where no request host is known


_ROUTES: dict[str, frozenset[str]] = {
    "/": frozenset({"GET"}),
    # TradingView chart frame: a data-free page loaded in a sandboxed iframe (chart_frame.py)
    "/chart-frame": frozenset({"GET"}),
    "/health": frozenset({"GET"}),
    "/status": frozenset({"GET"}),
    "/api/dashboard": frozenset({"GET"}),
    "/api/preferences": frozenset({"POST"}),
    "/api/market/quotes": frozenset({"GET"}),
    "/api/market/bars": frozenset({"GET"}),
    "/api/market/snapshot": frozenset({"GET"}),
    "/api/market/analysis": frozenset({"GET"}),
    "/api/account/summary": frozenset({"GET"}),
    "/api/account/instruments": frozenset({"GET"}),
    "/api/risk/proposal": frozenset({"GET"}),
    # R-Phase 4/5: GET = service status and the last cycle; POST = run one explicit cycle.
    "/api/decision/cycle": frozenset({"GET", "POST"}),
    "/api/journal/decisions": frozenset({"GET"}),
    # P6.1 shadow evaluation (read-only diagnostics; the only write is the enable switch)
    "/api/shadow/status": frozenset({"GET"}),
    "/api/shadow/scheduler": frozenset({"POST"}),
    "/api/shadow/evaluations": frozenset({"GET"}),
    "/api/shadow/diagnostics": frozenset({"GET"}),
    # P6.2a shadow trade intents and funnel: GET only (HYPOTHETICAL -- NOT AN ORDER)
    "/api/shadow/intents": frozenset({"GET"}),
    "/api/shadow/funnel": frozenset({"GET"}),
    # P6.2b.2 cost readiness (diagnostic, read-only; approves nothing)
    "/api/costs/readiness": frozenset({"GET"}),
    # P6.3 monitoring (read-only; reports the last explicit observation, triggers no MT5 read)
    "/api/monitoring/status": frozenset({"GET"}),
    "/api/monitoring/reconciliation": frozenset({"GET"}),
    # P6.4 notifications (read-only list; a GET never changes a notification's state)
    "/api/notifications": frozenset({"GET"}),
    # P6.R operations readiness (diagnostic, read-only; enables nothing)
    "/api/operations/readiness": frozenset({"GET"}),
    # P6.2b.4 M-9 user-confirmed trade links: GET lists decisions (read-only); POST is the
    # future confirmation endpoint and answers 403 not_activated (separate approval needed)
    "/api/reconciliation/links": frozenset({"GET", "POST"}),
    # UI/UX redesign: the user's saved trading preferences (versioned; display only -- the risk
    # engine, strategies, scheduler and execution policy never read them)
    "/api/configuration": frozenset({"GET", "POST"}),
}
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
# Static assets: an explicit allowlist (no path is derived from the request). The frontend is
# native ES modules organised by experience: public/ (landing, sign-in, setup), shared/ (shell,
# components, charts, data layer), trader/ (trader workspace), admin/ (administrator workspace),
# and styles/ (one token layer plus component, shell, page and public layers).
_WEB_MODULES = {
    "shared": (
        "hooks",
        "state",
        "format",
        "status",
        "api",
        "components",
        "polling",
        "data",
        "pages",
        "chart",
        "overlay",
        "quotes",
        "panels",
        "analysis",
        "navigation",
        "session",
        "setup_gate",
        "ui",
        "workspace",
        "autonomy",
        "ai_annotations",
        "plain",
        "discipline",
        "tv_chart",
    ),
    "public": ("landing", "auth"),
    "trader": (
        "home",
        "account",
        "positions",
        "trades",
        "settings",
        "decisions",
        "agent",
        "guardrails",
        "performance",
        "profile",
        "trading",
        "features",
        "intelligence",
        "order_ticket",
        "review",
    ),
    "admin": (
        "strategies",
        "decision_cycle",
        "risk",
        "cost_risk",
        "shadow",
        "control",
        "cost_workbench",
        "cost_registry",
        "evidence",
        "configuration",
        "users",
        "audit",
        "admin_home",
        "research_tools",
        "account_config",
        "ai_settings",
        "market_ops",
        "engine_flow",
        "risk_policy",
        "owner_decisions",
        "integrations",
    ),
}
_STYLES = ("tokens", "base", "pages", "components", "shell", "public", "workspace")
_ASSETS = frozenset(
    {
        "app.js",
        *(f"styles/{name}.css" for name in _STYLES),
        # the sandboxed TradingView chart frame (display only; backend/chart_frame.py)
        "chart/frame.js",
        "chart/frame.css",
        *(f"{folder}/{name}.js" for folder, names in _WEB_MODULES.items() for name in names),
    }
)
# Explicit types: module scripts must be served as JavaScript (with nosniff); the platform
# MIME registry is not trusted for this.
_ASSET_TYPES = {".js": "text/javascript", ".css": "text/css", ".html": "text/html"}
# GET /api/account/instruments/{symbol}: a supported pair or its broker symbol.
_INSTRUMENT_PREFIX = "/api/account/instruments/"
# GET /api/journal/decisions/{id}: a journal decision (ULID).
_DECISION_PREFIX = "/api/journal/decisions/"
_ULID = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}")
_JOURNAL_FILTERS = {
    "outcome": ("TRADE_CANDIDATE", "MARKET_CONDITION", "NO_TRADE"),
    "eligibility": ("APPROVED", "NOT_APPROVED"),
    "execution": ("NONE", "MANUALLY_RECORDED", "BROKER_VERIFIED"),
}
_INSTRUMENT_SYMBOL = re.compile(r"[A-Za-z0-9._-]{3,20}")
# P5.2 manual trade logbook. No DELETE route exists for any trade record.
_TRADES = "/api/trades"
_ID = r"([0-9A-HJKMNP-TV-Z]{26})"
_TRADE_ROUTES: tuple[tuple[re.Pattern[str], frozenset[str], str], ...] = (
    (re.compile(rf"/api/trades/{_ID}"), frozenset({"GET"}), "detail"),
    (re.compile(rf"/api/trades/{_ID}/fills"), frozenset({"POST"}), "add_fill"),
    (re.compile(rf"/api/trades/{_ID}/fills/{_ID}/void"), frozenset({"POST"}), "void_fill"),
    (re.compile(rf"/api/trades/{_ID}/void"), frozenset({"POST"}), "void_trade"),
    (re.compile(rf"/api/trades/{_ID}/protection"), frozenset({"POST"}), "add_protection"),
    (re.compile(rf"/api/trades/{_ID}/notes"), frozenset({"POST"}), "add_note"),
    (re.compile(rf"/api/trades/{_ID}/links"), frozenset({"POST"}), "add_link"),
    (re.compile(rf"/api/trades/{_ID}/links/{_ID}/void"), frozenset({"POST"}), "void_link"),
)
# DQ-A cost-evidence workbench (temporary journals only; production writes disabled in code).
# GET = status / one session's review; every POST except session creation needs the session
# token header. No route reads or writes the production journal or registry.
_WORKBENCH = "/api/costs/workbench"
_WB_SESSION = r"([0-9a-f]{16})"
_WORKBENCH_ROUTES: tuple[tuple[re.Pattern[str], frozenset[str], str], ...] = (
    (re.compile(rf"{_WORKBENCH}/{_WB_SESSION}"), frozenset({"GET"}), "review"),
    (re.compile(rf"{_WORKBENCH}/{_WB_SESSION}/reference-terms"), frozenset({"POST"}), "terms"),
    (re.compile(rf"{_WORKBENCH}/{_WB_SESSION}/evidence"), frozenset({"POST"}), "evidence"),
    (re.compile(rf"{_WORKBENCH}/{_WB_SESSION}/holding"), frozenset({"POST"}), "holding"),
    (re.compile(rf"{_WORKBENCH}/{_WB_SESSION}/close"), frozenset({"POST"}), "close"),
    (
        re.compile(rf"{_WORKBENCH}/{_WB_SESSION}/records/{_ID}/decision"),
        frozenset({"POST"}),
        "decision",
    ),
)
_TOKEN_ENVIRON = "HTTP_" + TOKEN_HEADER.upper().replace("-", "_")
_SHADOW_PREFIX = "/api/shadow/evaluations/"
_SHADOW_FILTERS = {
    "symbol": ("EURUSD", "GBPUSD", "USDJPY"),
    "timeframe": ("H1", "H4", "D1"),
    "status": ("PENDING", "RUNNING", "COMPLETED", "SKIPPED", "MISSED", "FAILED"),
}
# GET /api/shadow/intents/{id}: one hypothetical intent (ULID). No other method exists.
_INTENT_PREFIX = "/api/shadow/intents/"
_INTENT_FILTERS = {
    "symbol": ("EURUSD", "GBPUSD", "USDJPY"),
    "timeframe": ("H1", "H4", "D1"),
    "eligibility": ("RISK_APPROVED", "REJECTED", "UNVERIFIED"),
}
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_TRADE_FILTERS = {
    "status": ("OPEN", "PARTIALLY_CLOSED", "CLOSED", "VOIDED"),
    "source": ("manual", "automated"),
}


class BackendAPI:
    # B-2 (2026-12-09): the journal's shadow_scheduler_setting.actor is fixed to 'user' by a
    # CHECK constraint (changing it would be a journal migration), so the signed-in account is
    # recorded by mirroring each attempt into the accounts security audit through this hook.
    # Set by ``server.build_wsgi_app``; ``None`` (tests, embedded use) records nothing extra.
    audit_hook: Callable[[Any, str, dict], None] | None = None
    USER_ENVIRON = "johanna.user"  # the same key AuthGate sets (auth/gate.py USER_ENVIRON)

    def __init__(self, application: JohannaApplication) -> None:
        self.application = application
        configured = application.config.server.host.strip().lower()
        self._allow_any_host = configured in {"0.0.0.0", "::", ""}
        self._allowed_hosts = _LOOPBACK_HOSTS | {configured}

    def _audit(self, environ: dict, action: str, detail: dict) -> None:
        """Attribute an operator action to the signed-in account (B-2). Never raises: an audit
        failure is logged and the response is unchanged (the journal keeps its own record)."""
        if self.audit_hook is None:
            return
        try:
            self.audit_hook(environ.get(self.USER_ENVIRON), action, detail)
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).warning("security audit hook failed for %s", action)

    def __call__(self, environ: dict, start_response: Callable) -> list[bytes]:
        try:
            method = environ.get("REQUEST_METHOD", "GET")
            path = environ.get("PATH_INFO", "/")
            if not self._host_allowed(environ):
                return self._response(
                    start_response, HTTPStatus.MISDIRECTED_REQUEST, {"error": "host_not_allowed"}
                )
            if path.startswith("/assets/"):
                if method != "GET":
                    return self._method_not_allowed(start_response, {"GET"})
                asset = path.removeprefix("/assets/")
                if asset not in _ASSETS:
                    return self._response(
                        start_response, HTTPStatus.NOT_FOUND, {"error": "not_found"}
                    )
                return self._static(start_response, asset, environ.get("HTTP_HOST"))
            if path == _TRADES or path.startswith(_TRADES + "/"):
                return self._trades(environ, method, path, start_response)
            if path == _WORKBENCH or path.startswith(_WORKBENCH + "/"):
                return self._cost_workbench(environ, method, path, start_response)
            if path.startswith(_INTENT_PREFIX):
                if method != "GET":
                    return self._method_not_allowed(start_response, {"GET"})
                return self._shadow_intent(path, start_response)
            if path.startswith(_SHADOW_PREFIX):
                if method != "GET":
                    return self._method_not_allowed(start_response, {"GET"})
                return self._shadow_cycle(path, start_response)
            if path.startswith("/api/shadow/"):
                allowed = _ROUTES.get(path)
                if allowed is None:
                    return self._response(
                        start_response, HTTPStatus.NOT_FOUND, {"error": "not_found"}
                    )
                if method not in allowed:
                    return self._method_not_allowed(start_response, allowed)
                return self._shadow(environ, path, start_response)
            if path.startswith(_DECISION_PREFIX):
                if method != "GET":
                    return self._method_not_allowed(start_response, {"GET"})
                return self._journal_decision(path, start_response)
            if path.startswith(_INSTRUMENT_PREFIX):
                if method != "GET":
                    return self._method_not_allowed(start_response, {"GET"})
                return self._account_instrument(path, start_response)
            allowed = _ROUTES.get(path)
            if allowed is None:
                return self._response(start_response, HTTPStatus.NOT_FOUND, {"error": "not_found"})
            if method not in allowed:
                return self._method_not_allowed(start_response, allowed)
            if path == "/":
                return self._static(start_response, "index.html", environ.get("HTTP_HOST"))
            if path == "/chart-frame":
                return self._chart_frame(environ, start_response)
            if path == "/health":
                healthy, payload = self.application.health()
                status = HTTPStatus.OK if healthy else HTTPStatus.SERVICE_UNAVAILABLE
                return self._response(start_response, status, payload)
            if path == "/status":
                return self._response(start_response, HTTPStatus.OK, self.application.status())
            if path == "/api/dashboard":
                return self._response(
                    start_response, HTTPStatus.OK, self.application.dashboard_data()
                )
            if path == "/api/market/quotes":
                return self._market_quotes(environ, start_response)
            if path == "/api/market/bars":
                return self._market_bars(environ, start_response)
            if path == "/api/market/snapshot":
                return self._market_bars(environ, start_response, snapshot=True)
            if path == "/api/market/analysis":
                return self._market_analysis(environ, start_response)
            if path == "/api/journal/decisions":
                return self._journal_decisions(environ, start_response)
            if path == "/api/monitoring/status":
                return self._response(
                    start_response, HTTPStatus.OK, self.application.monitoring.status()
                )
            if path == "/api/monitoring/reconciliation":
                unavailable = self._journal_unavailable(start_response)
                if unavailable is not None:
                    return unavailable
                return self._response(
                    start_response, HTTPStatus.OK, self.application.monitoring.latest()
                )
            if path == "/api/operations/readiness":
                return self._response(start_response, HTTPStatus.OK, readiness(self.application))
            if path == "/api/notifications":
                return self._notifications(environ, start_response)
            if path == "/api/reconciliation/links":
                if method == "POST":  # inactive: no body is read, nothing is written
                    return self._response(
                        start_response,
                        HTTPStatus.FORBIDDEN,
                        {
                            "error": "not_activated",
                            "message": "user-confirmed trade linking is not activated "
                            "(separate approval required)",
                        },
                    )
                payload = self.application.trade_links.links()
                payload["service"] = self.application.trade_links.status()
                return self._response(start_response, HTTPStatus.OK, payload)
            if path == "/api/costs/readiness":
                return self._response(
                    start_response, HTTPStatus.OK, self.application.cost_readiness()
                )
            if path == "/api/decision/cycle":
                return self._decision_cycle(environ, start_response, method)
            if path == "/api/risk/proposal":
                return self._risk_proposal(environ, start_response)
            if path == "/api/account/summary":
                return self._account_payload(start_response, self.application.account.summary())
            if path == "/api/account/instruments":
                payload = self.application.account.instruments()
                return self._account_payload(start_response, payload)
            if path == "/api/configuration":
                return self._configuration(environ, start_response, method)
            return self._save_preferences(environ, start_response)
        except Exception:
            LOGGER.exception("Unhandled backend request error")
            return self._response(
                start_response, HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "internal_error"}
            )

    def _host_allowed(self, environ: dict) -> bool:
        """Reject DNS-rebinding hosts and cross-origin browser requests.

        A missing Host header (only possible for HTTP/1.0 or in-process WSGI calls) is
        allowed. Binding to 0.0.0.0/:: disables the Host check by explicit operator choice;
        the Origin check still applies.
        """
        host = environ.get("HTTP_HOST")
        if host and not self._allow_any_host and _hostname(host) not in self._allowed_hosts:
            return False
        origin = environ.get("HTTP_ORIGIN")
        if origin and origin != "null":
            parsed = urlsplit(origin)
            if not host or parsed.netloc.lower() != host.lower():
                return False
        elif origin == "null":
            return False
        return True

    def _method_not_allowed(self, start_response: Callable, allowed: set | frozenset):
        return self._response(
            start_response,
            HTTPStatus.METHOD_NOT_ALLOWED,
            {"error": "method_not_allowed"},
            extra_headers=[("Allow", ", ".join(sorted(allowed)))],
        )

    def _market_quotes(self, environ: dict, start_response: Callable) -> list[bytes]:
        query = parse_qs(environ.get("QUERY_STRING", ""))
        requested = query.get("symbols", [""])[0]
        if requested:
            symbols = [item.strip().upper() for item in requested.split(",") if item.strip()]
        else:
            symbols = list(self.application.preferences.get("currency_pair_watchlist") or [])
        invalid = [symbol for symbol in symbols if not SYMBOL_PATTERN.fullmatch(symbol)]
        message = None
        if not symbols:
            message = "No symbols requested and the watchlist is empty."
        elif len(symbols) > MAX_WATCHLIST:
            message = (
                f"At most {MAX_WATCHLIST} symbols per request (the watchlist limit); "
                f"received {len(symbols)}."
            )
        elif invalid:
            message = f"Invalid instrument symbols: {invalid[:5]}"
        if message:
            return self._response(
                start_response,
                HTTPStatus.BAD_REQUEST,
                {"error": "invalid_symbols", "message": message},
            )
        payload = self.application.live_market.quotes(symbols)
        return self._response(start_response, HTTPStatus.OK, payload)

    def _market_bars(
        self, environ: dict, start_response: Callable, *, snapshot: bool = False
    ) -> list[bytes]:
        query = parse_qs(environ.get("QUERY_STRING", ""))
        symbol = query.get("symbol", [""])[0].strip().upper()
        timeframe = query.get("timeframe", ["H1"])[0].strip().upper()
        try:
            count = int(query.get("count", ["300"])[0])
        except ValueError:
            count = -1
        if (
            not SYMBOL_PATTERN.fullmatch(symbol)
            or timeframe not in TIMEFRAMES
            or not 10 <= count <= 1000
        ):
            return self._response(
                start_response,
                HTTPStatus.BAD_REQUEST,
                {
                    "error": "invalid_bar_request",
                    "message": "Need a valid symbol, a timeframe in "
                    f"{', '.join(TIMEFRAMES)} and a count between 10 and 1000.",
                },
            )
        live = self.application.live_market
        payload = (live.snapshot if snapshot else live.bars)(symbol, timeframe, count)
        return self._response(start_response, HTTPStatus.OK, payload)

    def _market_analysis(self, environ: dict, start_response: Callable) -> list[bytes]:
        """T6 analysis of a new snapshot (read-only). Only ``symbol`` and ``timeframe`` are
        read; the evaluation time and bar count are decided by the backend."""
        query = parse_qs(environ.get("QUERY_STRING", ""))
        symbol = query.get("symbol", [""])[0].strip().upper()
        timeframe = query.get("timeframe", ["H1"])[0].strip().upper()
        if not SYMBOL_PATTERN.fullmatch(symbol) or timeframe not in TIMEFRAMES:
            return self._response(
                start_response,
                HTTPStatus.BAD_REQUEST,
                {
                    "error": "invalid_analysis_request",
                    "message": f"Need a valid symbol and a timeframe in {', '.join(TIMEFRAMES)}.",
                },
            )
        if timeframe not in ANALYSIS_TIMEFRAMES:
            return self._response(
                start_response,
                HTTPStatus.BAD_REQUEST,
                {
                    "error": "analysis_unsupported_timeframe",
                    "message": f"Analysis supports {', '.join(ANALYSIS_TIMEFRAMES)}.",
                },
            )
        payload = self.application.market_analysis.analyse(symbol, timeframe)
        # P5.1 request-time journal capture: isolated, never alters or delays this response.
        self.application.capture_analysis(payload)
        return self._response(start_response, HTTPStatus.OK, payload)

    def _journal_unavailable(self, start_response: Callable) -> list[bytes] | None:
        store = self.application.journal_store
        if store.ready:
            return None
        status = store.status()
        return self._response(
            start_response,
            HTTPStatus.SERVICE_UNAVAILABLE,
            {
                "error": "journal_unavailable",
                "reason": status["reason"] or status["state"],
                "journal": status,
            },
        )

    def _journal_decisions(self, environ: dict, start_response: Callable) -> list[bytes]:
        """P5.1 decision history (read-only). Every response discloses request-time coverage."""
        unavailable = self._journal_unavailable(start_response)
        if unavailable is not None:
            return unavailable
        query = parse_qs(environ.get("QUERY_STRING", ""))
        filters: dict[str, object] = {}
        for name in ("symbol", "timeframe", "outcome", "eligibility", "execution"):
            value = query.get(name, [""])[0].strip()
            if not value:
                continue
            value = value.upper()
            allowed = _JOURNAL_FILTERS.get(name)
            valid = (
                value in allowed
                if allowed
                else (SYMBOL_PATTERN.fullmatch(value) if name == "symbol" else value in TIMEFRAMES)
            )
            if not valid:
                return self._response(
                    start_response,
                    HTTPStatus.BAD_REQUEST,
                    {"error": "invalid_journal_request", "message": f"invalid {name}"},
                )
            filters[name] = value
        try:
            limit = int(query.get("limit", ["50"])[0])
            cursor_text = query.get("cursor", [""])[0]
            cursor = int(cursor_text) if cursor_text else None
            if not 1 <= limit <= 100 or (cursor is not None and cursor < 1):
                raise ValueError
        except ValueError:
            return self._response(
                start_response,
                HTTPStatus.BAD_REQUEST,
                {"error": "invalid_journal_request", "message": "limit 1-100; cursor from a page"},
            )
        payload = self.application.decisions.list(**filters, cursor=cursor, limit=limit)
        payload["journal"] = self._journal_status()
        return self._response(start_response, HTTPStatus.OK, payload)

    def _journal_decision(self, path: str, start_response: Callable) -> list[bytes]:
        decision_id = path.removeprefix(_DECISION_PREFIX)
        if not _ULID.fullmatch(decision_id):
            return self._response(start_response, HTTPStatus.NOT_FOUND, {"error": "not_found"})
        unavailable = self._journal_unavailable(start_response)
        if unavailable is not None:
            return unavailable
        payload = self.application.decisions.get(decision_id)
        if payload is None:
            return self._response(start_response, HTTPStatus.NOT_FOUND, {"error": "not_found"})
        payload["journal"] = self._journal_status()
        return self._response(start_response, HTTPStatus.OK, payload)

    # -- P5.2 manual trade logbook ------------------------------------------------------
    def _trades(
        self, environ: dict, method: str, path: str, start_response: Callable
    ) -> list[bytes]:
        if path == _TRADES:
            route, allowed, ids = "collection", frozenset({"GET", "POST"}), ()
        else:
            for pattern, allowed, route in _TRADE_ROUTES:
                match = pattern.fullmatch(path)
                if match:
                    ids = match.groups()
                    break
            else:
                return self._response(start_response, HTTPStatus.NOT_FOUND, {"error": "not_found"})
        if method not in allowed:
            return self._method_not_allowed(start_response, allowed)
        logbook = self.application.trades
        try:
            if method == "GET":
                unavailable = self._journal_unavailable(start_response)
                if unavailable is not None:
                    return unavailable
                if route == "collection":
                    return self._trade_list(environ, start_response)
                payload = logbook.get(ids[0])
                if payload is None:
                    return self._response(
                        start_response, HTTPStatus.NOT_FOUND, {"error": "not_found"}
                    )
                payload["journal"] = self.application.journal_store.status()
                return self._response(start_response, HTTPStatus.OK, payload)
            body = self._json_body(environ)
            if isinstance(body, tuple):
                return self._response(start_response, *body)
            if route == "collection":
                status, payload = logbook.create_trade(body)
            else:
                status, payload = getattr(logbook, route)(*ids, body)
            return self._response(start_response, HTTPStatus(status), payload)
        except LogbookError as exc:
            if exc.status == HTTPStatus.SERVICE_UNAVAILABLE:
                return self._journal_unavailable(start_response) or self._response(
                    start_response,
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    {"error": "journal_unavailable", "reason": exc.message},
                )
            return self._response(
                start_response,
                HTTPStatus(exc.status),
                {"error": exc.code, "message": exc.message},
            )

    def _cost_workbench(
        self, environ: dict, method: str, path: str, start_response: Callable
    ) -> list[bytes]:
        """DQ-A workbench routes. Temporary journals only (``cost_workbench``): nothing here
        can reach the production journal, registry, cost gate or a risk proposal."""
        workbench = self.application.cost_workbench
        if path == _WORKBENCH:
            if method == "GET":
                return self._response(start_response, HTTPStatus.OK, workbench.status())
            if method != "POST":
                return self._method_not_allowed(start_response, {"GET", "POST"})
            body = self._json_body(environ)
            if isinstance(body, tuple):
                return self._response(start_response, *body)
            if body != {"mode": "temporary"}:
                return self._response(
                    start_response,
                    HTTPStatus.BAD_REQUEST,
                    {
                        "error": "temporary_mode_required",
                        "message": 'a session is created only with {"mode": "temporary"}',
                    },
                )
            return self._workbench_call(start_response, workbench.create_session, created=True)
        for pattern, allowed, route in _WORKBENCH_ROUTES:
            match = pattern.fullmatch(path)
            if match is None:
                continue
            if method not in allowed:
                return self._method_not_allowed(start_response, allowed)
            session_id = match.group(1)
            if route == "review":
                return self._workbench_call(start_response, lambda: workbench.review(session_id))
            body = self._json_body(environ)
            if isinstance(body, tuple):
                return self._response(start_response, *body)
            token = environ.get(_TOKEN_ENVIRON)
            if route == "terms":
                action = lambda: workbench.set_reference_terms(session_id, token, body)  # noqa: E731
            elif route == "evidence":
                action = lambda: workbench.record_evidence(session_id, token, body)  # noqa: E731
            elif route == "holding":
                action = lambda: workbench.record_holding(session_id, token, body)  # noqa: E731
            elif route == "close":
                action = lambda: workbench.close_session(session_id, token, body)  # noqa: E731
            else:
                record_id = match.group(2)
                action = lambda: workbench.decide(session_id, token, record_id, body)  # noqa: E731
            return self._workbench_call(
                start_response, action, created=route not in ("terms", "close")
            )
        return self._response(start_response, HTTPStatus.NOT_FOUND, {"error": "not_found"})

    def _workbench_call(
        self, start_response: Callable, action: Callable[[], dict], *, created: bool = False
    ) -> list[bytes]:
        try:
            payload = action()
        except WorkbenchError as exc:
            return self._response(
                start_response,
                HTTPStatus(exc.status),
                {"error": exc.code, "message": exc.message},
            )
        # a duplicate record creates nothing (review WB-7): 200, not 201
        created = created and not payload.get("duplicate", False)
        status = HTTPStatus.CREATED if created else HTTPStatus.OK
        return self._response(start_response, status, payload)

    @staticmethod
    def _json_body(environ: dict) -> object:
        """A JSON object body, or ``(status, payload)`` describing why it was refused."""
        content_type = environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            return (
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                {"error": "unsupported_media_type", "message": "Content-Type must be JSON"},
            )
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
            if length < 1 or length > 16_384:
                raise ValueError("request body must be between 1 and 16384 bytes")
            payload = json.loads(environ["wsgi.input"].read(length))
            if not isinstance(payload, dict):
                raise ValueError("request body must be a JSON object")
        except (ValueError, KeyError, UnicodeDecodeError) as exc:
            return HTTPStatus.BAD_REQUEST, {"error": "invalid_body", "message": str(exc)}
        return payload

    def _trade_list(self, environ: dict, start_response: Callable) -> list[bytes]:
        query = parse_qs(environ.get("QUERY_STRING", ""))
        filters: dict[str, object] = {}
        try:
            for name in ("status", "source"):
                value = query.get(name, [""])[0].strip()
                if value:
                    value = value.lower() if name == "source" else value.upper()
                    if value not in _TRADE_FILTERS[name]:
                        raise ValueError(f"invalid {name}")
                    filters[name] = value
            symbol = query.get("symbol", [""])[0].strip()
            if symbol:
                filters["symbol"] = symbol
            limit = int(query.get("limit", ["50"])[0])
            cursor_text = query.get("cursor", [""])[0]
            cursor = int(cursor_text) if cursor_text else None
            if not 1 <= limit <= 100 or (cursor is not None and cursor < 1):
                raise ValueError("limit 1-100; cursor from a page")
            payload = self.application.trades.list(
                **filters, cursor=cursor, limit=limit, unrealised=True
            )
        except LogbookError as exc:
            return self._response(
                start_response, HTTPStatus.BAD_REQUEST, {"error": exc.code, "message": exc.message}
            )
        except ValueError as exc:
            return self._response(
                start_response,
                HTTPStatus.BAD_REQUEST,
                {"error": "invalid_trade_request", "message": str(exc)},
            )
        payload["journal"] = self.application.journal_store.status()
        return self._response(start_response, HTTPStatus.OK, payload)

    # -- P6.1 shadow evaluation --------------------------------------------------------
    def _shadow(self, environ: dict, path: str, start_response: Callable) -> list[bytes]:
        service = self.application.shadow
        if path == "/api/shadow/status":
            payload = service.status()
            payload["journal"] = self.application.journal_store.status()
            return self._response(start_response, HTTPStatus.OK, payload)
        unavailable = self._journal_unavailable(start_response)
        if unavailable is not None:
            return unavailable
        if path == "/api/shadow/scheduler":
            body = self._json_body(environ)
            if isinstance(body, tuple):
                return self._response(start_response, *body)
            if set(body) != {"enabled"} or not isinstance(body["enabled"], bool):
                self._audit(environ, "SHADOW_SCHEDULER_SETTING_INVALID", {})
                return self._response(
                    start_response,
                    HTTPStatus.BAD_REQUEST,
                    {"error": "invalid_body", "message": 'body must be {"enabled": true|false}'},
                )
            requested = {"requested_enabled": body["enabled"]}
            try:
                payload = service.set_enabled(body["enabled"])
            except SchedulerActivationLocked as exc:
                self._audit(
                    environ, "SHADOW_SCHEDULER_SETTING_REFUSED", {**requested, "reason": exc.code}
                )
                return self._response(
                    start_response,
                    HTTPStatus.FORBIDDEN,
                    {"error": exc.code, "message": exc.message},
                )
            except JournalError:
                self._audit(
                    environ,
                    "SHADOW_SCHEDULER_SETTING_FAILED",
                    {**requested, "reason": "journal_unavailable"},
                )
                return self._journal_unavailable(start_response) or self._response(
                    start_response,
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    {"error": "journal_unavailable"},
                )
            self._audit(environ, "SHADOW_SCHEDULER_SETTING_CHANGED", requested)
            return self._response(start_response, HTTPStatus.OK, payload)
        if path == "/api/shadow/diagnostics":
            return self._response(start_response, HTTPStatus.OK, service.diagnostics())
        if path in ("/api/shadow/intents", "/api/shadow/funnel"):
            return self._shadow_intents(environ, path, start_response)
        query = parse_qs(environ.get("QUERY_STRING", ""))
        filters: dict[str, object] = {}
        try:
            for name, allowed in _SHADOW_FILTERS.items():
                value = query.get(name, [""])[0].strip().upper()
                if value:
                    if name == "symbol" and value.endswith("C"):
                        value = value[:-1]  # broker form EURUSDc
                    if value not in allowed:
                        raise ValueError(f"invalid {name}")
                    filters[name] = value
            limit = int(query.get("limit", ["50"])[0])
            cursor_text = query.get("cursor", [""])[0]
            cursor = int(cursor_text) if cursor_text else None
            if not 1 <= limit <= 100 or (cursor is not None and cursor < 1):
                raise ValueError("limit 1-100; cursor from a page")
        except ValueError as exc:
            return self._response(
                start_response,
                HTTPStatus.BAD_REQUEST,
                {"error": "invalid_shadow_request", "message": str(exc)},
            )
        payload = service.cycles(**filters, cursor=cursor, limit=limit)
        return self._response(start_response, HTTPStatus.OK, payload)

    def _shadow_cycle(self, path: str, start_response: Callable) -> list[bytes]:
        cycle_id = path.removeprefix(_SHADOW_PREFIX)
        if not _ULID.fullmatch(cycle_id):
            return self._response(start_response, HTTPStatus.NOT_FOUND, {"error": "not_found"})
        unavailable = self._journal_unavailable(start_response)
        if unavailable is not None:
            return unavailable
        payload = self.application.shadow.cycle(cycle_id)
        if payload is None:
            return self._response(start_response, HTTPStatus.NOT_FOUND, {"error": "not_found"})
        return self._response(start_response, HTTPStatus.OK, payload)

    def _shadow_intents(self, environ: dict, path: str, start_response: Callable) -> list[bytes]:
        """P6.2a: list of hypothetical intents or the opportunity funnel. Reads the journal
        only; every filter is validated against a fixed list or format."""
        query = parse_qs(environ.get("QUERY_STRING", ""))
        try:
            start, end = _date_range(query)
            if path == "/api/shadow/funnel":
                if set(query) - {"from", "to"}:
                    raise ValueError("funnel filters: from, to (YYYY-MM-DD)")
                payload = self.application.shadow.funnel(start, end)
                return self._response(start_response, HTTPStatus.OK, payload)
            unknown = set(query) - {*_INTENT_FILTERS, "from", "to", "limit", "cursor"}
            if unknown:
                raise ValueError(f"unknown filter {sorted(unknown)[0]}")
            filters: dict[str, object] = {}
            for name, allowed in _INTENT_FILTERS.items():
                value = query.get(name, [""])[0].strip().upper()
                if value:
                    if name == "symbol" and value.endswith("C"):
                        value = value[:-1]  # broker form EURUSDc
                    if value not in allowed:
                        raise ValueError(f"invalid {name}")
                    filters[name] = value
            limit = int(query.get("limit", ["50"])[0])
            cursor_text = query.get("cursor", [""])[0]
            cursor = int(cursor_text) if cursor_text else None
            if not 1 <= limit <= 100 or (cursor is not None and cursor < 1):
                raise ValueError("limit 1-100; cursor from a page")
        except ValueError as exc:
            return self._response(
                start_response,
                HTTPStatus.BAD_REQUEST,
                {"error": "invalid_shadow_request", "message": str(exc)},
            )
        payload = self.application.shadow.intents(
            **filters, start=start, end=end, cursor=cursor, limit=limit
        )
        return self._response(start_response, HTTPStatus.OK, payload)

    def _shadow_intent(self, path: str, start_response: Callable) -> list[bytes]:
        intent_id = path.removeprefix(_INTENT_PREFIX)
        if not _ULID.fullmatch(intent_id):
            return self._response(start_response, HTTPStatus.NOT_FOUND, {"error": "not_found"})
        unavailable = self._journal_unavailable(start_response)
        if unavailable is not None:
            return unavailable
        payload = self.application.shadow.intent(intent_id)
        if payload is None:
            return self._response(start_response, HTTPStatus.NOT_FOUND, {"error": "not_found"})
        return self._response(start_response, HTTPStatus.OK, payload)

    def _notifications(self, environ: dict, start_response: Callable) -> list[bytes]:
        unavailable = self._journal_unavailable(start_response)
        if unavailable is not None:
            return unavailable
        query = parse_qs(environ.get("QUERY_STRING", ""))
        try:
            if set(query) - {"state", "limit"}:
                raise ValueError("filters: state, limit")
            state = query.get("state", [""])[0].strip().lower() or None
            if state is not None and state not in LIFECYCLE:
                raise ValueError(f"state must be one of {', '.join(LIFECYCLE)}")
            limit = int(query.get("limit", ["50"])[0])
            if not 1 <= limit <= 100:
                raise ValueError("limit 1-100")
            payload = self.application.notifications.list(state=state, limit=limit)
        except ValueError as exc:
            return self._response(
                start_response,
                HTTPStatus.BAD_REQUEST,
                {"error": "invalid_notification_request", "message": str(exc)},
            )
        payload["service"] = self.application.notifications.status()
        return self._response(start_response, HTTPStatus.OK, payload)

    def _journal_status(self) -> dict[str, object]:
        return {**self.application.journal_store.status(), **self.application.decisions.status()}

    def _risk_proposal(self, environ: dict, start_response: Callable) -> list[bytes]:
        """Phase 4 proposed trade parameters (read-only). Only ``symbol``, ``timeframe`` and
        ``strategy`` (which strategy's candidate; default trend continuation) are read: the risk
        policy is fixed in code and cannot be set through the API."""
        query = parse_qs(environ.get("QUERY_STRING", ""))
        # The symbol keeps its case: a broker symbol such as EURUSDc is accepted (F3).
        symbol = query.get("symbol", [""])[0].strip()
        timeframe = query.get("timeframe", ["H1"])[0].strip().upper()
        strategy = query.get("strategy", ["trend_continuation"])[0].strip()
        service = self.application.risk
        problem = (
            "invalid symbol"
            if not SYMBOL_PATTERN.fullmatch(symbol)
            else "unknown strategy"
            if strategy not in STRATEGY_IDS
            else service.supported(symbol, timeframe)
        )
        if problem:
            return self._response(
                start_response,
                HTTPStatus.BAD_REQUEST,
                {"error": "invalid_risk_request", "message": problem},
            )
        payload = self.application.risk_proposal(symbol, timeframe, strategy)  # journaled
        return self._response(start_response, HTTPStatus.OK, payload)

    def _decision_cycle(self, environ: dict, start_response: Callable, method: str) -> list[bytes]:
        """R-Phase 4/5 combined decision (read-only; no order is ever placed).

        ``GET``: the service status and the last cycle result (no new evaluation).
        ``POST {"members": [{"symbol": "EURUSD", "timeframe": "M15"}, ...]}``: run one explicit
        cycle of 1-4 members. Only M15 is decision-eligible; H1/H4/D1 members are research-only.
        An invalid request is refused (400); nothing is truncated or repaired."""
        service = self.application.decision_cycles
        if method == "GET":
            return self._response(
                start_response, HTTPStatus.OK, {"status": service.status(), "last": service.last}
            )
        body = self._json_body(environ)
        if isinstance(body, tuple):
            return self._response(start_response, *body)
        if set(body) != {"members"}:
            return self._response(
                start_response,
                HTTPStatus.BAD_REQUEST,
                {"error": "invalid_body", "message": 'body must be {"members": [...]}'},
            )
        try:
            payload = service.run(body["members"])
        except CycleRequestError as exc:
            return self._response(
                start_response,
                HTTPStatus.BAD_REQUEST,
                {"error": "invalid_cycle_request", "message": str(exc)},
            )
        return self._response(start_response, HTTPStatus.OK, payload)

    def _account_payload(self, start_response: Callable, payload: dict) -> list[bytes]:
        """Phase 3 read-only account data. 503 when MT5 is unavailable and nothing validated
        is cached; otherwise 200 with explicit ``status`` (LIVE/CACHED) and validation."""
        if payload["status"] == "UNAVAILABLE":
            return self._response(
                start_response,
                HTTPStatus.SERVICE_UNAVAILABLE,
                {"error": "account_unavailable", **payload},
            )
        return self._response(start_response, HTTPStatus.OK, payload)

    def _account_instrument(self, path: str, start_response: Callable) -> list[bytes]:
        symbol = path.removeprefix(_INSTRUMENT_PREFIX)
        service = self.application.account
        if not _INSTRUMENT_SYMBOL.fullmatch(symbol) or service.supported_pair(symbol) is None:
            return self._response(
                start_response,
                HTTPStatus.NOT_FOUND,
                {
                    "error": "unsupported_symbol",
                    "message": f"Supported instruments: {', '.join(service.pairs)}.",
                },
            )
        payload = service.instrument(symbol)
        if payload is None:
            return self._response(
                start_response,
                HTTPStatus.NOT_FOUND,
                {
                    "error": "unsupported_symbol",
                    "message": "That broker symbol is not the one this broker uses for the pair.",
                },
            )
        return self._account_payload(start_response, payload)

    def _configuration(self, environ: dict, start_response: Callable, method: str) -> list[bytes]:
        """GET: saved vs active trading configuration; POST: save a new version (fail closed:
        an invalid configuration is refused whole and nothing is written)."""
        store = self.application.trading_config
        now = datetime.now(UTC)
        if method == "POST":
            body = self._json_body(environ)
            if isinstance(body, tuple):
                return self._response(start_response, body[0], body[1])
            expected = body.get("expected_version")
            if expected is not None and (
                isinstance(expected, bool) or not isinstance(expected, int)
            ):
                return self._response(
                    start_response,
                    HTTPStatus.BAD_REQUEST,
                    {"error": "invalid_body", "message": "expected_version must be an integer"},
                )
            try:
                store.save(body.get("config"), expected)
            except ConfigError as exc:
                return self._response(
                    start_response,
                    HTTPStatus.BAD_REQUEST,
                    {"error": "invalid_configuration", "errors": exc.errors},
                )
            except VersionConflict as exc:
                return self._response(
                    start_response,
                    HTTPStatus.CONFLICT,
                    {"error": "version_conflict", "current_version": exc.current},
                )
        return self._response(start_response, HTTPStatus.OK, configuration_payload(store, now))

    def _save_preferences(self, environ: dict, start_response: Callable) -> list[bytes]:
        content_type = environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            # Browsers send text/plain or form bodies cross-site without a CORS preflight;
            # requiring JSON forces a preflight that this API never approves.
            return self._response(
                start_response,
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                {"error": "unsupported_media_type", "message": "Content-Type must be JSON"},
            )
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
            if length < 1 or length > 16_384:
                raise ValueError("request body must be between 1 and 16384 bytes")
            raw = environ["wsgi.input"].read(length)
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError("preferences body must be a JSON object")
            self.application.save_preferences(payload)
        except (ValueError, KeyError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            return self._response(
                start_response,
                HTTPStatus.BAD_REQUEST,
                {"error": "invalid_preferences", "message": str(exc)},
            )
        return self._response(
            start_response,
            HTTPStatus.OK,
            {"preferences": self.application.preferences},
        )

    @staticmethod
    def _chart_frame(environ: dict, start_response: Callable) -> list[bytes]:
        """The sandboxed TradingView frame: allowlisted instrument and timeframe only."""
        query = parse_qs(environ.get("QUERY_STRING", ""))
        try:
            chart_frame.check_destination(environ.get("HTTP_SEC_FETCH_DEST"))
            parent = chart_frame.check_parent(
                query.get("parent", [""])[0], environ.get("HTTP_HOST")
            )
            page = chart_frame.render(
                query.get("symbol", ["EURUSD"])[0], query.get("timeframe", ["H1"])[0], parent
            )
        except chart_frame.ChartFrameError as exc:
            return BackendAPI._response(
                start_response,
                HTTPStatus.BAD_REQUEST,
                {"error": "invalid_chart", "message": str(exc)},
            )
        body = page.encode("utf-8")
        start_response(
            "200 OK",
            [
                ("Content-Type", "text/html; charset=utf-8"),
                ("Content-Length", str(len(body))),
                *chart_frame.headers(parent),
            ],
        )
        return [body]

    @staticmethod
    def _static(start_response: Callable, filename: str, host: str | None = None) -> list[bytes]:
        asset_path = WEB_ROOT / filename
        body = asset_path.read_bytes()
        content_type = (
            _ASSET_TYPES.get(Path(filename).suffix)
            or guess_type(filename)[0]
            or "application/octet-stream"
        )
        start_response(
            "200 OK",
            [
                ("Content-Type", f"{content_type}; charset=utf-8"),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-cache"),
                ("X-Content-Type-Options", "nosniff"),
                ("X-Frame-Options", "DENY"),
                ("Content-Security-Policy", _csp(host)),
                ("Referrer-Policy", "no-referrer"),
            ],
        )
        return [body]

    @staticmethod
    def _response(
        start_response: Callable,
        status: HTTPStatus,
        payload: dict,
        *,
        extra_headers: list[tuple[str, str]] | None = None,
    ) -> list[bytes]:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        start_response(
            f"{status.value} {status.phrase}",
            [
                ("Content-Type", "application/json; charset=utf-8"),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"),
                *(extra_headers or []),
            ],
        )
        return [body]


def _date_range(query: dict) -> tuple[str | None, str | None]:
    """``from`` / ``to`` as UTC calendar dates (YYYY-MM-DD, both inclusive) -> candle-close
    bounds [start, end) in the journal's ``window_close_utc`` format."""
    bounds: list[str | None] = []
    days = []
    for name in ("from", "to"):
        text = query.get(name, [""])[0].strip()
        if not text:
            bounds.append(None)
            days.append(None)
            continue
        if not _DATE.fullmatch(text):
            raise ValueError(f"{name} must be a date YYYY-MM-DD")
        day = date.fromisoformat(text)
        days.append(day)
        bounds.append(
            (day if name == "from" else day + timedelta(days=1)).isoformat() + "T00:00:00Z"
        )
    if days[0] is not None and days[1] is not None and days[0] > days[1]:
        raise ValueError("from must not be after to")
    return bounds[0], bounds[1]


def _hostname(host_header: str) -> str:
    """Host header without port; handles bracketed IPv6 such as ``[::1]:8765``."""
    value = host_header.strip().lower()
    if value.startswith("["):
        return value[1 : value.find("]")] if "]" in value else value
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value
