"""``/api/workspace/*``: operating mode, account configuration and the trader workspace features.

Served by the authentication gate after it has resolved the session, checked the route's role
level (``permissions``) and the CSRF token. The services re-check the actor where it matters
(raising the mode, approving plans, account writes, releasing the emergency stop), so a missing
permission rule can never grant more than the service allows.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from johanna.backend import integration_settings as integ
from johanna.backend.account_config import AccountConfigError, AccountConfigService
from johanna.backend.control import ControlError, ControlService, ExecutionGateway
from johanna.backend.cost_operator import CostOperatorError, CostOperatorService
from johanna.backend.guardrails_service import GuardrailService
from johanna.backend.manual_trading import ManualTradingError, ManualTradingService
from johanna.backend.owner_setup import SUGGESTED_REASON, OwnerSetupService, suggested_policy
from johanna.backend.risk_overview import RiskOverviewService
from johanna.backend.risk_policy_service import RiskPolicyService, _verified
from johanna.backend.trader_journal import TraderJournalService, TraderJournalStore
from johanna.backend.whatsapp_notifier import WhatsAppNotifier
from johanna.backend.workspace_services import (
    AcademyService,
    EdgeService,
    IntelligenceService,
    NewsService,
    NotebookService,
    SanctuaryService,
    WorkspaceError,
)
from johanna.execution.broker_gateway import MANUAL_SUBMISSION_ACTIVATED, BrokerGateway
from johanna.execution.broker_history import BrokerHistoryService, BrokerHistoryStore
from johanna.execution.manual_orders import ManualOrderLedger
from johanna.intelligence.ai.assistant import AssistantError, JohannaAssistantService
from johanna.intelligence.ai.manager import AISettingsError, AIUsageManager
from johanna.intelligence.ai.provider import AIProvider, GeminiProvider
from johanna.intelligence.ai.trading_intelligence import TradingIntelligenceService
from johanna.intelligence.event_risk import assess_opportunity, snapshot_view
from johanna.persistence.accounts import ROLE_ADMIN, User
from johanna.persistence.ai_store import AIStore
from johanna.persistence.risk_policy_store import PolicyError, RiskPolicyStore
from johanna.persistence.workspace_store import WorkspaceStore

LOGGER = logging.getLogger("johanna.workspace_api")
PREFIX = "/api/workspace"
_BODY_LIMIT = 64 * 1024
_HEX = r"[0-9a-f]{32}"
_LESSON = r"[a-z0-9-]{1,64}"
_RECORD_ULID = r"[0-9A-HJKMNP-TV-Z]{26}"  # a cost-policy record id
_TRADE = r"b:pos-[0-9a-f]{20}"  # an imported broker-verified closed position


def _verified_value(field: Any) -> Any:
    if isinstance(field, dict) and field.get("status") == "verified":
        return field.get("value")
    return None


class Workspace:
    """Every workspace service, composed once per backend process."""

    def __init__(
        self,
        store: WorkspaceStore,
        application: Any,
        auth: Any,
        execution_service: Any,
        *,
        clock: Callable[[], datetime] | None = None,
        ai_store: AIStore | None = None,
        ai_provider: AIProvider | None = None,
    ) -> None:
        clock = clock or (lambda: datetime.now(UTC))
        self.store = store
        self.account = AccountConfigService(store, application, auth, clock=clock)
        self.gateway = ExecutionGateway(application, execution_service)
        self.control = ControlService(
            store, application, auth, self.gateway, self.account, clock=clock
        )
        # Manual real-account trading (Milestone A): the broker gateway has NO adapter and is
        # not activated (MANUAL_SUBMISSION_ACTIVATED is False until Milestone F), so every
        # submission is refused before the ledger is written; the ledger file is opened lazily.
        self.manual = ManualTradingService(
            application,
            BrokerGateway(
                ledger=ManualOrderLedger(
                    Path(store.path).with_name("manual_orders.sqlite3"), clock=clock
                ),
                adapter=None,
                activated=MANUAL_SUBMISSION_ACTIVATED,
                account_identity_confirmed=False,
                clock=clock,
            ),
            emergency_stop=lambda: bool(store.control()["emergency_stop"]),
            # Explicit per-user grant (not a role), checked on every submission and audited.
            permission=auth.manual_execution_permission,
            audit=auth.record_event,
            clock=clock,
        )
        # 2026-12-10: broker-verified trade history (read-only, owner-approved before Milestone
        # D), the owner's daily guardrails and the owner's manual-order risk policy. Each has its
        # own SQLite file beside the workspace store (lazy; never data/, never the journal).
        self.broker_history = BrokerHistoryService(
            getattr(application, "live_market", None),
            BrokerHistoryStore(Path(store.path).with_name("broker_history.sqlite3")),
            enabled=True,
            currency=self._account_currency,
            clock=clock,
        )
        self.guardrails = GuardrailService(application, self.broker_history, clock=clock)
        self.risk_policy = RiskPolicyService(
            RiskPolicyStore(Path(store.path).with_name("risk_policy.sqlite3")),
            getattr(application, "account", None),
            self.broker_history,
            clock=clock,
        )
        self._clock = clock
        self._wire_risk(application)
        # M-7 operator tool (2026-12-10): record, inspect and approve cost evidence in the
        # production registry; owner only; every action in the security audit (required).
        self.costs = CostOperatorService(
            application,
            audit=lambda u, action, detail: self.manual._record(u, action, detail, required=True),
            clock=clock,
        )
        # Owner setup gate (2026-12-10): administrators settle M-1 to M-7 before the rest of the
        # platform opens. Status only: it changes nothing and relaxes no check.
        auth_config = getattr(getattr(application, "config", None), "auth", None)
        self.owner_setup = OwnerSetupService(
            self.risk_policy,
            self.costs,
            required=getattr(auth_config, "require_owner_setup", True),
        )
        # In-app integration switches (2026-12-10): saved beside the account store.
        self._application = application
        self.integration_settings = integ.IntegrationSettings(
            integ.settings_path(getattr(getattr(auth, "store", None), "path", store.path))
        )
        self.notebook = NotebookService(store, clock)
        self.sanctuary = SanctuaryService(store, clock)
        self.academy = AcademyService(store, clock)
        self.news = NewsService(application, self.account, clock)
        self.edge = EdgeService(application)
        self.intelligence = IntelligenceService(
            application, self.control, self.account, self.news, self.edge, clock
        )
        # Gemini: one provider and usage manager shared by two separate capabilities.
        self.ai_store = ai_store or AIStore(
            Path(store.path).with_name("ai.sqlite3"), now=clock().isoformat(timespec="seconds")
        )
        integrations = getattr(getattr(application, "config", None), "integrations", None)
        self.ai_provider = ai_provider or GeminiProvider(
            deployment_enabled=bool(getattr(integrations, "gemini_enabled", False))
        )
        self.ai_usage = AIUsageManager(self.ai_store, self.ai_provider, auth, clock)
        self.trading_ai = TradingIntelligenceService(
            self.ai_store,
            self.ai_usage,
            scan_source=lambda: self.control.last_scan,
            news_source=self.news.view,
            clock=clock,
        )
        self.assistant = JohannaAssistantService(
            self.ai_store,
            self.ai_usage,
            evidence=self.intelligence.evidence,
            assessments=lambda: self.ai_store.assessments(limit=5),
            catalogue=self.academy.catalogue,
            clock=clock,
        )
        # 2026-12-10: trader journal, performance and personal tools; Trader risk overview.
        self.journal = TraderJournalService(
            TraderJournalStore(Path(store.path).with_name("trader_journal.sqlite3")),
            history=self.broker_history,
            notes=store,
            application=application,
            usage=self.ai_usage,
            clock=clock,
            audit=lambda u, a, d: self.manual._record(u, a, d),
        )
        # 2026-12-11: WhatsApp notifications (CallMeBot; owner decision). Price alerts from the
        # journal (page reads and the background check) and Risk Engine approvals.
        self.whatsapp = WhatsAppNotifier(
            Path(store.path).with_name("whatsapp.sqlite3"),
            alerts=self.journal.check_all_alerts,
            clock=clock,
            audit=lambda u, a, d: self.manual._record(u, a, d),
        )
        self.journal.on_alert_triggered = self.whatsapp.price_alerts_triggered
        listeners = getattr(getattr(application, "risk", None), "result_listeners", None)
        if isinstance(listeners, list):
            listeners.append(self.whatsapp.risk_result)
        self.risk_overview = RiskOverviewService(
            application,
            guardrails=self.guardrails,
            risk_policy=self.risk_policy,
            manual=self.manual,
            history=self.broker_history,
            clock=clock,
        )
        self.manual.position_lookup = self.risk_overview.raw_position

    def save_risk_policy(self, user: Any, body: dict[str, Any]) -> dict[str, Any]:
        """Owner-only (the route is administrator-only; checked again here)."""
        if getattr(user, "role", None) != "ADMINISTRATOR":
            raise WorkspaceError("forbidden", 403, "Only the owner can change the risk policy.")
        record = getattr(self.manual, "_record", None)
        if callable(record):  # audited before it can take effect (an audit failure refuses it)
            reason = body.get("reason") if isinstance(body, dict) else None
            record(user, "RISK_POLICY_SAVE_REQUESTED", {"reason": str(reason or "")[:200]},
                   required=True)  # fmt: skip
        try:
            result = self.risk_policy.save(user, body)
        except PolicyError as exc:
            raise WorkspaceError("invalid_policy", 400, str(exc)) from None
        if callable(record):
            saved = result["saved"]
            record(
                user,
                "RISK_POLICY_SAVED",
                {"version": saved["version"], "fingerprint": saved["fingerprint"]},
            )
        return result

    def apply_suggested_setup(self, user: Any, body: Any) -> dict[str, Any]:
        """One step for the setup gate (owner request 2026-12-10): every EMPTY policy value gets
        its suggested starting value, and with ``confirm_account`` the account is confirmed from
        the connected MT5 account. Saved as one audited, editable version; nothing the owner
        already set is changed, and no cost is recorded or approved here (M-7 stays the owner's
        own approval)."""
        if getattr(user, "role", None) != "ADMINISTRATOR":
            raise WorkspaceError("forbidden", 403, "Only the owner can change the risk policy.")
        confirm = isinstance(body, dict) and body.get("confirm_account") is True
        saved, _, error = self.risk_policy.saved()
        if error:
            raise WorkspaceError("policy_unreadable", 503, error)
        live = None
        if confirm:
            account = self.risk_policy._live_account()
            if account is None:
                raise WorkspaceError(
                    "mt5_unavailable",
                    409,
                    "MT5 is not connected, so the account cannot be confirmed. Connect MT5 and "
                    "try again, or apply the suggested values without confirming the account.",
                )
            fields, provenance = account
            live = {
                "company": provenance.get("company"),
                "server": provenance.get("server"),
                "account_type": provenance.get("account_type"),
                "currency": _verified(fields.get("currency")),
            }
        policy = suggested_policy(saved, live)
        return self.save_risk_policy(user, {"reason": SUGGESTED_REASON, "policy": policy})

    # ------------------------------------------------------------ risk wiring (2026-12-10)
    def _account_currency(self) -> str | None:
        account = getattr(self.manual.application, "account", None)
        if account is None:
            return None
        try:
            summary = account.summary() or {}
        except Exception:  # noqa: BLE001
            return None
        return _verified_value((summary.get("account") or {}).get("currency"))

    def event_risk(self, symbol: str, now: datetime) -> dict[str, Any]:
        """The economic-calendar assessment for a manual order on ``symbol`` placed ``now`` (the
        same windows and data rules as opportunities). Unavailable data is a restriction."""
        cycles = getattr(self.manual.application, "decision_cycles", None)
        source = getattr(cycles, "calendar", None)
        if source is None:
            snapshot, error = None, "calendar not configured"
        else:
            snapshot, error = source.snapshot()
        view = snapshot_view(snapshot, error, now)
        return assess_opportunity(view, symbol, now, now + timedelta(minutes=2))

    def _wire_risk(self, application: Any) -> None:
        """Give the shared Risk Engine service and the decision cycle their owner inputs. The
        strategy path is untouched (these are read only in manual mode / by the resolver)."""
        risk = getattr(application, "risk", None)
        if risk is not None and hasattr(risk, "manual_policy_source"):
            risk.manual_policy_source = self.risk_policy.policy
            risk._drawdown_reference = self.risk_policy.overall_reference
            risk._daily_drawdown_reference = self.risk_policy.daily_reference
            risk.guardrails = self.guardrails.evaluate
            risk.event_risk = self.event_risk
        cycles = getattr(application, "decision_cycles", None)
        if cycles is not None and hasattr(cycles, "guardrails"):
            cycles.guardrails = self.guardrails.evaluate


def _read_json(environ: dict) -> dict[str, Any] | tuple[int, dict]:
    content_type = environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        return 415, {"error": "unsupported_media_type", "message": "Content-Type must be JSON"}
    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
        if length < 1 or length > _BODY_LIMIT:
            raise ValueError
        body = json.loads(environ["wsgi.input"].read(length))
        if not isinstance(body, dict):
            raise ValueError
    except (ValueError, KeyError, UnicodeDecodeError):
        return 400, {"error": "invalid_body", "message": "The request body is not valid JSON."}
    return body


Handler = Callable[..., Any]


class WorkspaceAPI:
    def __init__(self, workspace: Workspace) -> None:
        self.ws = workspace
        w = workspace
        # (method, pattern, handler(user, body, *groups) -> (status, payload) | payload)
        self._routes: list[tuple[str, re.Pattern[str], Handler]] = [
            ("GET", "/control", lambda u, b: w.control.state()),
            ("GET", "/control/events", lambda u, b: {"events": w.control.events()}),
            (
                "POST",
                "/control/mode",
                lambda u, b: w.control.set_mode(u, b.get("mode"), b.get("expected_version")),
            ),
            (
                "POST",
                "/control/emergency-stop",
                lambda u, b: w.control.engage_emergency_stop(u, b.get("reason")),
            ),
            (
                "POST",
                "/control/emergency-release",
                lambda u, b: w.control.release_emergency_stop(u),
            ),
            ("POST", "/control/readiness", lambda u, b: (201, w.control.run_readiness(u))),
            ("GET", "/control/attention", lambda u, b: w.control.positions_attention()),
            ("POST", "/control/scan", lambda u, b: w.control.scan(u)),
            ("GET", "/control/scan", lambda u, b: {"scan": w.control.last_scan}),
            ("GET", "/control/plans", lambda u, b: {"plans": w.control.plans()}),
            (
                "POST",
                f"/control/plans/({_HEX})/decision",
                lambda u, b, pid: {
                    "plan": w.control.decide_plan(u, pid, b.get("decision"), b.get("note"))
                },
            ),
            ("GET", "/manual/status", lambda u, b: w.manual.status(u)),
            ("GET", "/manual/orders", lambda u, b: w.manual.orders(u)),
            ("POST", "/manual/reconcile", lambda u, b: w.manual.reconcile(u)),
            (
                "POST",
                f"/manual/orders/({_HEX})/resolve",
                lambda u, b, rid: w.manual.resolve_uncertain(u, rid, b),
            ),
            ("POST", "/manual/positions/validate", lambda u, b: w.manual.validate_position(u, b)),
            ("POST", "/manual/positions/change", lambda u, b: w.manual.change_position(u, b)),
            ("POST", "/manual/validate", lambda u, b: w.manual.validate(u, b)),
            ("POST", "/manual/confirm", lambda u, b: w.manual.confirm(u, b)),
            ("POST", "/manual/submit", lambda u, b: w.manual.submit(u, b)),
            (
                "GET",
                f"/manual/orders/({_HEX})",
                lambda u, b, rid: w.manual.order_status(u, rid),
            ),
            # 2026-12-10: guardrails, risk overview, positions and the owner risk policy
            ("GET", "/guardrails/today", lambda u, b: w.guardrails.evaluate()),
            ("GET", "/risk/overview", lambda u, b: w.risk_overview.overview(u)),
            ("GET", "/risk/positions", lambda u, b: w.risk_overview.positions(u)),
            ("GET", "/risk/policy", lambda u, b: w.risk_policy.view()),
            ("GET", "/setup/status", lambda u, b: w.owner_setup.status()),
            ("POST", "/setup/suggested", lambda u, b: w.apply_suggested_setup(u, b)),
            ("GET", "/settings/integrations", lambda u, b: self._integrations(u)),
            ("POST", "/settings/integrations", lambda u, b: self._integrations(u, b)),
            ("POST", "/risk/policy", lambda u, b: w.save_risk_policy(u, b)),
            # M-7 cost evidence: inspect (owner), record (owner), decide (owner, typed back)
            ("GET", "/costs/evidence", lambda u, b: w.costs.view()),
            ("POST", "/costs/evidence", lambda u, b: (201, w.costs.record(u, b))),
            (
                "POST",
                f"/costs/evidence/({_RECORD_ULID})/decision",
                lambda u, b, rid: (201, w.costs.decide(u, rid, b)),
            ),
            # journal, performance, plans and the AI coach
            ("GET", "/journal/trades", lambda u, b: w.journal.trades(u, b)),
            ("POST", "/journal/import", lambda u, b: w.journal.import_trades(u, b)),
            ("GET", "/journal/calendar", lambda u, b: w.journal.calendar(u, b)),
            ("GET", "/journal/performance", lambda u, b: w.journal.performance(u, b)),
            (
                "POST",
                f"/journal/trades/({_TRADE})",
                lambda u, b, ref: w.journal.annotate(u, ref, b),
            ),
            (
                "GET",
                f"/journal/trades/({_TRADE})/screenshots",
                lambda u, b, ref: w.journal.screenshots(u, ref),
            ),
            (
                "POST",
                f"/journal/trades/({_TRADE})/screenshots",
                lambda u, b, ref: (201, w.journal.add_screenshot(u, ref, b)),
            ),
            (
                "POST",
                f"/journal/screenshots/({_HEX})/delete",
                lambda u, b, sid: w.journal.delete_screenshot(u, sid),
            ),
            (
                "POST",
                f"/journal/trades/({_TRADE})/reflect",
                lambda u, b, ref: w.journal.reflect(u, ref),
            ),
            ("POST", "/journal/weekly-review", lambda u, b: w.journal.weekly_review(u, b)),
            ("GET", "/journal/coach", lambda u, b: w.journal.coach_history(u)),
            ("GET", "/journal/plans", lambda u, b: w.journal.plans(u)),
            ("GET", "/journal/active-plan", lambda u, b: w.journal.active_plan(u)),
            ("POST", "/journal/active-plan", lambda u, b: w.journal.set_active_plan(u, b)),
            # notebook templates, pins and search; sanctuary sessions; price alerts
            ("GET", "/notebook/templates", lambda u, b: w.journal.templates(u)),
            ("GET", "/notebook/search", lambda u, b: w.journal.search(u, b)),
            (
                "POST",
                f"/notebook/({_HEX})/pin",
                lambda u, b, nid: w.journal.pin(u, nid, b),
            ),
            ("GET", "/sanctuary/sessions", lambda u, b: w.journal.sessions(u)),
            ("POST", "/sanctuary/sessions", lambda u, b: (201, w.journal.start_session(u, b))),
            (
                "POST",
                f"/sanctuary/sessions/({_HEX})/complete",
                lambda u, b, sid: w.journal.complete_session(u, sid, b),
            ),
            ("GET", "/me/whatsapp", lambda u, b: w.whatsapp.settings(u)),
            ("POST", "/me/whatsapp", lambda u, b: w.whatsapp.save_settings(u, b)),
            ("POST", "/me/whatsapp/test", lambda u, b: w.whatsapp.send_test(u)),
            ("GET", "/alerts", lambda u, b: w.journal.alerts(u)),
            ("POST", "/alerts", lambda u, b: (201, w.journal.add_alert(u, b))),
            (
                "POST",
                f"/alerts/({_HEX})/cancel",
                lambda u, b, aid: w.journal.cancel_alert(u, aid),
            ),
            ("GET", "/account", lambda u, b: w.account.effective()),
            ("GET", "/account/fields", lambda u, b: {"fields": w.account.field_specs()}),
            (
                "GET",
                "/account/history",
                lambda u, b: {"events": w.account.history(), "profiles": w.account.profiles()},
            ),
            ("POST", "/account/refresh", lambda u, b: w.account.refresh()),
            ("POST", "/account/profiles", lambda u, b: (201, w.account.create(u, b))),
            ("POST", f"/account/profiles/({_HEX})", lambda u, b, pid: w.account.update(u, pid, b)),
            (
                "POST",
                f"/account/profiles/({_HEX})/activate",
                lambda u, b, pid: w.account.activate(u, pid),
            ),
            ("GET", "/notebook", lambda u, b, q=None: {"notes": w.notebook.list(u, q)}),
            ("POST", "/notebook", lambda u, b: (201, {"note": w.notebook.create(u, b)})),
            (
                "POST",
                f"/notebook/({_HEX})",
                lambda u, b, nid: {"note": w.notebook.update(u, nid, b)},
            ),
            (
                "POST",
                f"/notebook/({_HEX})/delete",
                lambda u, b, nid: (w.notebook.delete(u, nid), {"deleted": True})[1],
            ),
            ("GET", "/sanctuary", lambda u, b: w.sanctuary.view(u)),
            ("POST", "/sanctuary/routine", lambda u, b: w.sanctuary.put_routine(u, b)),
            ("POST", "/sanctuary/check-in", lambda u, b: w.sanctuary.check_in(u, b)),
            ("GET", "/academy", lambda u, b: w.academy.catalogue(u)),
            ("GET", f"/academy/lessons/({_LESSON})", lambda u, b, lid: w.academy.lesson(u, lid)),
            (
                "POST",
                f"/academy/lessons/({_LESSON})/attempt",
                lambda u, b, lid: w.academy.submit(u, lid, b),
            ),
            ("GET", "/news", lambda u, b: w.news.view()),
            ("POST", "/news/calendar/refresh", lambda u, b: self._calendar_refresh(u)),
            ("GET", "/edge", lambda u, b: w.edge.report()),
            ("GET", "/intelligence/briefing", lambda u, b: w.intelligence.briefing(u.role)),
            ("POST", "/intelligence/ask", lambda u, b: w.intelligence.ask(b, u.role)),
            # Gemini (AI): status for everyone; settings and assessment requests for administrators
            ("GET", "/ai/status", lambda u, b: self._ai_status(u)),
            ("POST", "/ai/settings", lambda u, b: w.ai_usage.update(u, b)),
            (
                "GET",
                "/ai/candidates",
                lambda u, b: {"candidates": w.trading_ai.candidates(), **w.trading_ai.status()},
            ),
            (
                "GET",
                "/ai/assessments",
                lambda u, b: {
                    "assessments": w.trading_ai.history(
                        b.get("candidate"),
                        admin=u.role == "ADMINISTRATOR",
                        symbols=b.get("symbols"),
                        since=b.get("since"),
                        until=b.get("until"),
                        limit=b.get("limit"),
                    )
                },
            ),
            (
                "POST",
                "/ai/assessments",
                lambda u, b: (201, w.trading_ai.assess(u, b.get("candidate_id"))),
            ),
            (
                "GET",
                "/ai/conversations",
                lambda u, b: {
                    "conversations": w.assistant.conversations(u),
                    **w.assistant.status(),
                },
            ),
            (
                "GET",
                f"/ai/conversations/({_HEX})",
                lambda u, b, cid: w.assistant.conversation(u, cid),
            ),
            (
                "POST",
                f"/ai/conversations/({_HEX})/delete",
                lambda u, b, cid: (w.assistant.delete(u, cid), {"deleted": True})[1],
            ),
            ("POST", "/ai/ask", lambda u, b: w.assistant.ask(u, b)),
        ]
        self._compiled = [(m, re.compile(PREFIX + p), h) for m, p, h in self._routes]

    def _calendar_refresh(self, user: User) -> dict[str, Any]:
        """Administrator action: restart the automatic calendar refresh (audited). Never a direct
        provider request; the refresher's minimum fetch interval still applies."""
        if user.role != ROLE_ADMIN:
            raise WorkspaceError("forbidden", 403, "Only an administrator can restart refresh.")
        # audited before it takes effect; an audit failure refuses it (nothing is restarted)
        self.ws.manual._record(user, "CALENDAR_REFRESH_REQUESTED", {}, required=True)
        result = self.ws.news.retry_calendar()
        self.ws.manual._record(user, "CALENDAR_REFRESH_RESULT", dict(result))
        return result

    def _integrations(self, user: User, body: Any = None) -> dict[str, Any]:
        """Administrator switches for news, the calendar and the AI assistant (2026-12-10).
        Saved here, applied when Johanna next starts (the services are built at start-up)."""
        if user.role != ROLE_ADMIN:
            raise WorkspaceError("forbidden", 403, "Only an administrator can change this.")
        settings = self.ws.integration_settings
        if body is not None:
            values = (body or {}).get("switches")
            try:  # validated before the audit; the audit precedes the write
                if not isinstance(values, dict) or not values:
                    raise integ.IntegrationSettingsError("send at least one switch")
                bad = [k for k in values if k not in integ.SWITCHES]
                if bad or any(v is not None and not isinstance(v, bool) for v in values.values()):
                    raise integ.IntegrationSettingsError("switches must be true, false or null")
            except integ.IntegrationSettingsError as exc:
                raise WorkspaceError("invalid_switches", 400, str(exc)) from None
            self.ws.manual._record(
                user, "INTEGRATION_SWITCHES_SAVE_REQUESTED", {"switches": values}, required=True
            )
            settings.save(values)
            self.ws.manual._record(user, "INTEGRATION_SWITCHES_SAVED", {"switches": values})
        saved = settings.load()
        config = getattr(self.ws._application, "config", None)
        running = integ.running_state(config) if config is not None else {}
        on_next_start = (
            integ.running_state(integ.apply(config, saved)) if config is not None else {}
        )
        return {
            "switches": [
                {
                    "id": key,
                    "label": integ.LABELS[key],
                    "saved": saved[key],
                    "running": running.get(key),
                    "on_next_start": on_next_start.get(key),
                }
                for key in integ.SWITCHES
            ],
            "restart_needed": running != on_next_start,
            "note": "Saved switches override johanna.toml. They apply when Johanna next starts.",
        }

    def _ai_status(self, user: User) -> dict[str, Any]:
        view = self.ws.ai_usage.view(admin=user.role == "ADMINISTRATOR")
        view["trading_intelligence"].update(
            prompt_version=self.ws.trading_ai.status()["prompt_version"]
        )
        return view

    def handles(self, path: str) -> bool:
        return path == PREFIX or path.startswith(PREFIX + "/")

    def __call__(self, environ: dict, user: User) -> tuple[int, dict[str, Any]]:
        method = environ.get("REQUEST_METHOD", "GET")
        path = environ.get("PATH_INFO", "/")
        allowed = set()
        for route_method, pattern, handler in self._compiled:
            match = pattern.fullmatch(path)
            if not match:
                continue
            allowed.add(route_method)
            if route_method != method:
                continue
            body: Any = {}
            if method == "GET":
                # Query parameters (first value of each) for the read routes that filter.
                body = {k: v[0] for k, v in parse_qs(environ.get("QUERY_STRING", "")).items() if v}
            if method == "POST":
                body = _read_json(environ)
                if isinstance(body, tuple):
                    return body
            try:
                if path == PREFIX + "/notebook" and method == "GET":
                    query = environ.get("QUERY_STRING", "")
                    kind = dict(p.split("=", 1) for p in query.split("&") if "=" in p).get("kind")
                    result = handler(user, body, kind or None)
                else:
                    result = handler(user, body, *match.groups())
            except (ControlError, AccountConfigError, ManualTradingError) as exc:
                payload = {"error": exc.code, "message": exc.message}
                if exc.detail is not None:
                    payload["detail"] = exc.detail
                return exc.status, payload
            except (WorkspaceError, AISettingsError, AssistantError, CostOperatorError) as exc:
                return exc.status, {"error": exc.code, "message": exc.message}
            except ValueError as exc:
                return 400, {"error": "invalid_body", "message": str(exc)}
            if isinstance(result, tuple):
                return result
            return 200, result
        if allowed:
            return 405, {"error": "method_not_allowed", "allowed": sorted(allowed)}
        return 404, {"error": "not_found"}


__all__ = ["PREFIX", "Workspace", "WorkspaceAPI"]
