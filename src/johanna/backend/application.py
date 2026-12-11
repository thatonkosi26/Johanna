"""Application composition root and lifecycle."""

from __future__ import annotations

import logging
import threading
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from johanna.backend.data_services import CalendarService, MarketDataService, iso_utc
from johanna.backend.operations import ReadinessEvidence
from johanna.backend.risk_service import RiskService
from johanna.backend.services import ServiceManager
from johanna.domain.execution import DisabledExecutionService
from johanna.domain.intelligence import UnimplementedIntelligenceService
from johanna.domain.news import UnimplementedNewsService
from johanna.domain.risk import UnimplementedRiskService
from johanna.domain.rules import UnimplementedRulesService
from johanna.domain.signals import UnimplementedSignalService
from johanna.execution.broker_monitoring import BrokerMonitoringService
from johanna.execution.trade_links import TradeLinkService
from johanna.execution.trade_logbook import TradeLogbook
from johanna.infrastructure.config import AppConfig, ConfigurationError
from johanna.infrastructure.instance_lock import InstanceLock
from johanna.infrastructure.notifications import DashboardInboxAdapter, NotificationCenter
from johanna.integrations.adapters.mt5 import ServerClock
from johanna.integrations.collectors import CollectorConfig, run_configured_source
from johanna.integrations.live_market import LiveMarketService
from johanna.intelligence.decision_cycle import (
    CalendarDecisionSource,
    DecisionCycleJournal,
    DecisionCycleService,
)
from johanna.intelligence.market_analysis import MarketAnalysisService
from johanna.intelligence.shadow_evaluation import ShadowEvaluationService
from johanna.persistence.app_store import PREFERENCE_DEFAULTS, ApplicationStore
from johanna.persistence.backups import BackupManager, BackupPolicy
from johanna.persistence.decision_journal import (
    LAST_CAPTURED_DECISION,
    CapturingAnalysis,
    DecisionJournal,
)
from johanna.persistence.evidence import EvidenceRegistry
from johanna.persistence.journal_store import JournalStore
from johanna.persistence.trading_config import TradingConfigStore, effective_policy, validate
from johanna.risk.account_intelligence import AccountIntelligenceService
from johanna.risk.autonomy import decide_execution, policy_status, verify_services
from johanna.risk.cost_gate import ProductionCostGate
from johanna.risk.cost_policy import CostPolicyRegistry, cost_readiness, live_broker_terms
from johanna.risk.cost_workbench import CostEvidenceWorkbench
from johanna.risk.risk_engine import set_policy_provider

LOGGER = logging.getLogger("johanna.application")


def _utc_now() -> datetime:
    return datetime.now(UTC)


Task = Any  # Callable[[threading.Event], None]; kept loose for test injection


class JohannaApplication:
    """Composes persistence, data services and placeholder domain services.

    Startup order: instance lock, persistence, market data, calendar, then the
    not-yet-implemented domain placeholders. Shutdown runs in reverse.
    """

    def __init__(
        self,
        config: AppConfig,
        services: ServiceManager | None = None,
        *,
        market_monitor_task: Task | None = None,
        calendar_refresh_task: Task | None = None,
        clock: Any = None,
        live_market: LiveMarketService | None = None,
    ) -> None:
        self.config = config
        data_dir = config.storage.data_dir
        self.store = ApplicationStore(data_dir / "johanna.sqlite3")
        # Saved trading preferences (versioned, display only: no trading path reads them)
        self.trading_config = TradingConfigStore(data_dir / "trading_config.sqlite3")
        self.instance_lock = InstanceLock(data_dir / "johanna.lock")
        collector_config = _collector_config(config)
        output_dir, state_dir = _collector_dirs(config, collector_config)
        self.market_data = MarketDataService(
            bar_roots=(data_dir, output_dir / "mt5"),
            collector_state_path=state_dir / "mt5.json",
            provider=config.integrations.market_data_provider,
            monitor_task=market_monitor_task or _monitor_task(config, collector_config),
            clock=clock,
        )
        calendar_max_age = (
            timedelta(hours=collector_config.calendar.max_age_hours)
            if collector_config is not None
            else timedelta(hours=6)
        )
        self.calendar = CalendarService(
            snapshot_dir=output_dir / "calendar" / "snapshots",
            collector_state_path=state_dir / "calendar.json",
            enabled=config.integrations.calendar_enabled,
            refresh_task=calendar_refresh_task or _calendar_task(config, collector_config),
            max_age=calendar_max_age,
            clock=clock,
        )
        integrations = config.integrations
        if live_market is None:
            # One clock callable for live data and analysis: it stamps MT5 retrieval times and
            # supplies the T6 evaluation time, so T2's snapshot age compares like with like.
            live_clock = _utc_now
            live_market = LiveMarketService(
                terminal_path=integrations.mt5_terminal_path,
                server_clock=ServerClock(
                    integrations.mt5_server_time_zone, integrations.mt5_server_time_shift_hours
                ),
                cached_bars=self._archived_bars,
                clock=live_clock,
            )
        else:
            # An injected live service (tests) keeps its own clock; analysis uses that callable.
            live_clock = live_market._clock
        self.live_market = live_market
        self.market_analysis = MarketAnalysisService(self.live_market, clock=live_clock)
        # Phase 3: read-only account and broker specifications, separate from T5/T6.
        self.account = AccountIntelligenceService(self.live_market, clock=live_clock)
        # Phase 4: proposed trade parameters for manual review (read-only, no execution).
        # Phase 5 (P5.1): separate fail-closed trading journal; request-time decision capture.
        self.journal_store = JournalStore(data_dir, clock=live_clock)
        self.decisions = DecisionJournal(self.journal_store, clock=live_clock)
        # P5.2: manual records of trades the user executed in MT5 (never places orders).
        self.trades = TradeLogbook(self.journal_store, self.account, clock=live_clock)
        # D16: the Risk Engine's cost terms come from one place only -- the cost-policy
        # registry's current user-approved records (ProductionCostGate; fail-closed: no
        # registry, no approval or an unreadable journal -> no terms -> UNVERIFIED).
        self._live_clock = live_clock or _utc_now
        self.cost_registry = CostPolicyRegistry(self.journal_store, clock=self._live_clock)
        self.cost_gate = ProductionCostGate(
            self.cost_registry, ready=lambda: bool(self.journal_store.ready)
        )
        self.risk = RiskService(
            CapturingAnalysis(self.market_analysis, self.decisions),
            self.account,
            self.live_market,
            clock=live_clock,
            costs=self.cost_gate,
        )
        # P6.1: background shadow evaluation (read-only; disabled until the user enables it).
        # Kept outside the ServiceManager: started after it and stopped before it.
        self.shadow = ShadowEvaluationService(
            self.journal_store,
            self.decisions,
            self.market_analysis,
            self.risk,
            self.live_market.server_clock,
            clock=live_clock,
            # RD-12 lock, lifted only by the owner's [shadow] activation_authorised = true
            # (R-14, 2026-12-11). Enabling still needs the owner's switch in the app.
            activation_authorised=config.shadow.activation_authorised,
        )
        # P6.2b.2 cost-evidence registry (v5/v6 tables): created above; since D16 it is the
        # Risk Engine's only cost source, through self.cost_gate.
        # DQ-A (2026-12-08): the cost-evidence operator workbench. Temporary journals only: it
        # builds its own stores under the system temporary directory, refuses any location in
        # or containing the production data directory, and is never given self.journal_store,
        # self.cost_registry or self.cost_gate (production writes disabled in code).
        self.cost_workbench = CostEvidenceWorkbench(
            protected_dirs=(data_dir,), clock=self._live_clock
        )
        # P6.3: read-only broker monitoring/reconciliation infrastructure. Never started here:
        # no thread, no schedule; observe() is explicit (future separately approved activation).
        self.monitoring = BrokerMonitoringService(
            self.journal_store, self.live_market, clock=self._live_clock
        )
        # P6.4: local notification infrastructure. Local dashboard inbox only (no external
        # delivery) and nothing calls notify() automatically in this phase.
        self.notifications = NotificationCenter(
            self.journal_store, (DashboardInboxAdapter(),), clock=self._live_clock
        )
        # P6.2b.4 (inactive foundations; schema v6 tables, registered in P6.2b.5, report
        # not_installed on a journal still at v5):
        # user-confirmed trade links (M-9; the confirmation endpoint answers not_activated),
        # evidence records (C-12; nothing recorded automatically), explicit-only journal
        # backups (M-7; policy disabled, no schedule) and reusable readiness evidence (M-8).
        self.trade_links = TradeLinkService(self.journal_store, clock=self._live_clock)
        self.evidence = EvidenceRegistry(self.journal_store, clock=self._live_clock)
        self.backups = BackupManager(self.journal_store, BackupPolicy(enabled=False))
        self.readiness_evidence = ReadinessEvidence()
        # R-Phase 4/5: explicit, on-demand opportunity cycles and the single final-decision
        # resolver (read-only; no loop, timer, background service or scheduler). The calendar is
        # read through the existing adapter and cache; a provider fetch happens only inside a
        # requested cycle and only when calendar_enabled and forex_factory_authorized are set.
        # Persistence uses the staged schema v7 tables (not_installed on the v6 journal).
        self.decision_cycles = DecisionCycleService(
            self.market_analysis,
            self.risk,
            self.account,
            self.live_market,
            CalendarDecisionSource(
                output_dir / "calendar" / "snapshots",
                calendar_enabled=integrations.calendar_enabled,
                forex_factory_authorized=integrations.forex_factory_authorized,
                clock=self._live_clock,
            ),
            DecisionCycleJournal(self.journal_store, clock=self._live_clock),
            clock=self._live_clock,
        )
        if services is not None:
            configured_services = [self.store, *services.services]
        else:
            configured_services = _services(
                config,
                self.store,
                self.market_data,
                self.calendar,
                self.live_market,
                self.journal_store,
            )
        self.services = ServiceManager(configured_services)
        self._started = False
        self._lifecycle_lock = threading.RLock()
        self.preferences = dict(PREFERENCE_DEFAULTS)
        self.service_configuration: dict[str, dict[str, object]] = {}
        self.cached_data: dict[str, dict[str, object]] = {}
        self.runtime_state: dict[str, object] = {}

    def start(self) -> None:
        with self._lifecycle_lock:
            if self._started:
                return
            self.instance_lock.acquire()
            try:
                self.services.start()
                try:
                    self.preferences = self.store.get_preferences()
                    self.store.save_application_config(_config_snapshot(self.config))
                    self._seed_service_config()
                    self._sync_monitoring(bool(self.preferences["market_monitoring_enabled"]))
                    self.cached_data = self.store.get_all_cached_data()
                    self.runtime_state = self.store.get_runtime_state()
                    self._started = True
                    # Saved risk preferences drive live evaluation (owner decision 2026-12-10).
                    self._previous_policy_provider = set_policy_provider(self.live_risk_policy)
                    self.shadow.start()  # never raises; resumes only if enabled
                except Exception:
                    self.services.stop()
                    raise
            except Exception:
                self.instance_lock.release()
                raise

    def live_risk_policy(self):
        """The Risk Engine policy from the latest saved trading configuration (full override).
        A saved version that no longer validates raises: live evaluation fails closed."""
        latest = self.trading_config.latest()
        if not latest:
            return effective_policy(None)
        return effective_policy(validate(latest["config"]))

    def stop(self) -> None:
        with self._lifecycle_lock:
            if not self._started:
                return
            try:
                try:
                    self.shadow.stop()
                finally:
                    self.services.stop()
            finally:
                self._started = False
                set_policy_provider(getattr(self, "_previous_policy_provider", None))
                self.cost_workbench.shutdown()
                self.instance_lock.release()

    def _seed_service_config(self) -> None:
        if not self.store.get_service_config():
            integrations = self.config.integrations
            self.store.set_service_config(
                "market_data", {"provider": integrations.market_data_provider}
            )
            self.store.set_service_config(
                "economic_calendar",
                {
                    "enabled": integrations.calendar_enabled,
                    "forex_factory_authorized": integrations.forex_factory_authorized,
                },
            )
            self.store.set_service_config("news", {"enabled": integrations.news_enabled})
            self.store.set_service_config(
                "gemini_intelligence", {"enabled": integrations.gemini_enabled}
            )

    def _sync_monitoring(self, enabled: bool) -> None:
        """The persisted preference is the single source of truth for monitoring.

        It drives the monitoring worker and is mirrored into the market-data service
        configuration so the two can never disagree.
        """
        self.market_data.set_monitoring(enabled)
        market_config = dict(self.store.get_service_config().get("market_data") or {})
        market_config.setdefault("provider", self.config.integrations.market_data_provider)
        market_config["monitoring_enabled"] = enabled
        self.store.set_service_config("market_data", market_config)
        self.service_configuration = self.store.get_service_config()

    def save_preferences(self, values: dict[str, object]) -> None:
        self.store.save_preferences(values)
        self.preferences = self.store.get_preferences()
        if "market_monitoring_enabled" in values:
            self._sync_monitoring(bool(self.preferences["market_monitoring_enabled"]))

    def cache_provider_data(
        self, cache_key: str, provider: str, kind: str, payload: object
    ) -> None:
        self.store.set_cached_data(cache_key, provider, kind, payload)
        cached = self.store.get_cached_data(cache_key)
        if cached is not None:
            self.cached_data[cache_key] = cached

    def mark_provider_update(self, provider: str, updated_at_utc: str | None = None) -> None:
        self.store.mark_provider_update(provider, updated_at_utc)
        self.runtime_state = self.store.get_runtime_state()

    def save_service_configuration(self, service: str, values: dict[str, object]) -> None:
        self.store.set_service_config(service, values)
        self.service_configuration = self.store.get_service_config()

    def _archived_bars(self, pair: str, timeframe: str) -> tuple[list[dict[str, Any]], str | None]:
        """Archived Parquet bars for the CACHED fallback when MT5 is unavailable."""
        rows, error = self.market_data.read_bars()
        return [r for r in rows if r["symbol"] == pair and r["timeframe"] == timeframe], error

    # -- Phase 5 decision journal (request-time capture; failures never affect responses) --
    def capture_analysis(self, envelope: object) -> None:
        self.decisions.capture_analysis(envelope, "analysis_request")

    def risk_proposal(
        self, symbol: str, timeframe: str, strategy_id: str = "trend_continuation"
    ) -> dict[str, Any]:
        """Phase 4 proposal for one strategy's candidate (default trend continuation); its risk
        assessment is journaled against the decision captured by the analysis made inside this
        same request."""
        token = LAST_CAPTURED_DECISION.set(None)
        try:
            result = self.risk.proposal(symbol, timeframe, strategy_id)
            self.decisions.capture_risk(result, LAST_CAPTURED_DECISION.get())
        finally:
            LAST_CAPTURED_DECISION.reset(token)
        # Added after journalling (risk evidence and its fingerprint are unchanged): the central
        # policy's decision on this proposal. A qualified strategy, the coordinator's preference
        # and a Phase 4 approval are separate decisions and never permission to execute.
        authorisation = result.get("strategy_authorisation") or {}
        result["execution_permission"] = decide_execution(
            strategy_qualified=True if result.get("setup") else None,
            coordinator_state=authorisation.get("coordinator_state"),
            phase4_status=result.get("status"),
            preferences=self.preferences,
        ).to_dict()
        return result

    def cost_readiness(self) -> dict[str, Any]:
        """P6.2b.2: why costs are (un)verified -- read-only (Phase 3 instrument read through
        the shared cache; no journal write, no approval)."""
        payload = self.account.instruments()
        live = live_broker_terms(payload) if payload.get("instruments") else {}
        registry = (
            self.cost_registry.history(live)
            if self.journal_store.ready
            else {"status": "journal_unavailable", "records": []}
        )
        terms, gate = self.risk.cost_snapshot()
        report = cost_readiness(terms, self._live_clock(), payload, registry=registry)
        report["instrument_data_status"] = payload.get("status")
        report["cost_gate"] = gate
        return report

    def health(self) -> tuple[bool, dict[str, object]]:
        """Healthy only when running, persistence is up and no service is in error."""
        return self._health(self.services.status() if self._started else {})

    def _health(self, statuses: dict[str, dict[str, object]]) -> tuple[bool, dict[str, object]]:
        if not self._started:
            return False, {"status": "unavailable", "reason": "application_not_running"}
        if statuses.get("persistence", {}).get("state") != "running":
            return False, {"status": "unavailable", "reason": "persistence_not_running"}
        failed = sorted(name for name, item in statuses.items() if item.get("state") == "error")
        if failed:
            return False, {"status": "degraded", "failed_services": failed}
        return True, {"status": "ok"}

    def status(self) -> dict[str, object]:
        services = self.services.status()
        market = services.get("market_data") or self.market_data.status()
        calendar = services.get("economic_calendar") or self.calendar.status()
        _, health = self._health(services)
        updates = {
            key.removeprefix("provider_update:"): value
            for key, value in self.runtime_state.items()
            if key.startswith("provider_update:")
        }
        if market.get("last_successful_update_utc"):
            updates["market_data"] = market["last_successful_update_utc"]
        if calendar.get("snapshot_retrieved_at_utc"):
            updates["economic_calendar"] = calendar["snapshot_retrieved_at_utc"]
        execution = policy_status(preferences=self.preferences)
        return {
            "application": "johanna",
            "state": "running" if self._started else "stopped",
            "health": health["status"],
            "trading_mode": self.preferences.get("operating_mode", "manual"),
            "autonomous_execution_preference": self.preferences.get(
                "autonomous_execution_enabled", False
            ),
            # the central autonomy policy decides (johanna.autonomy); preferences are inputs that
            # can only add denial reasons, never permission
            "autonomous_execution_active": execution["execution_permitted"],
            "execution_policy": execution,
            "market_monitoring_enabled": self.preferences.get("market_monitoring_enabled", True),
            "market_monitoring_state": market.get("monitoring_state", "not_configured"),
            "market_data_freshness": market.get("freshness"),
            "calendar_freshness": calendar.get("freshness"),
            "last_provider_updates": updates,
            "services": services,
        }

    def dashboard_data(self) -> dict[str, object]:
        preferences = self.preferences
        symbol = str(preferences.get("selected_currency_pair", "EURUSD"))
        timeframe = str(preferences.get("selected_chart_timeframe", "H1"))
        watchlist = preferences.get("currency_pair_watchlist", [symbol])
        if not isinstance(watchlist, list):
            watchlist = [symbol]
        bars, data_error = self.market_data.read_bars()
        chart_rows = [
            row for row in bars if row.get("symbol") == symbol and row.get("timeframe") == timeframe
        ][-240:]
        watch = [_watch_row(pair, bars, timeframe) for pair in watchlist]
        calendar, calendar_error = self.calendar.events()
        news = [
            {"key": key, **entry}
            for key, entry in self.cached_data.items()
            if entry.get("kind") == "news"
        ]
        status = self.status()
        return {
            "status": status,
            "preferences": preferences,
            "service_configuration": self.service_configuration,
            "market": {
                "watchlist": watch,
                "chart": {
                    "symbol": symbol,
                    "timeframe": timeframe,
                    "bars": [
                        {**row, "timestamp": _iso_timestamp(row.get("timestamp"))}
                        for row in chart_rows
                    ],
                    "available_timeframes": sorted(
                        {str(row["timeframe"]) for row in bars if row.get("symbol") == symbol}
                    ),
                    "error": data_error,
                },
                "status": status["services"].get("market_data"),
            },
            "calendar": {
                "events": calendar,
                "error": calendar_error,
                "status": status["services"].get("economic_calendar"),
            },
            "news": news,
            "activity": [
                {"provider": provider, "updated_at_utc": updated_at}
                for provider, updated_at in sorted(
                    status["last_provider_updates"].items(),
                    key=lambda item: str(item[1]),
                    reverse=True,
                )
            ],
        }


def _watch_row(pair: str, bars: list[dict[str, Any]], timeframe: str) -> dict[str, object]:
    """Latest price and change for one pair, never mixing timeframes.

    Uses the selected chart timeframe when the pair has it; otherwise the timeframe whose
    newest bar is most recent.
    """
    by_timeframe: dict[str, list[dict[str, Any]]] = {}
    for row in bars:
        if row.get("symbol") == pair:
            by_timeframe.setdefault(str(row["timeframe"]), []).append(row)
    if not by_timeframe:
        return {"symbol": pair, "timeframe": None, "price": None, "change": None, "timestamp": None}
    chosen = (
        timeframe
        if timeframe in by_timeframe
        else max(by_timeframe, key=lambda key: by_timeframe[key][-1]["timestamp"])
    )
    rows = by_timeframe[chosen]
    newest = rows[-1]
    previous = rows[-2] if len(rows) > 1 else None
    return {
        "symbol": pair,
        "timeframe": chosen,
        "price": newest.get("close"),
        "change": newest["close"] - previous["close"] if previous else None,
        "timestamp": _iso_timestamp(newest.get("timestamp")),
    }


def _collector_config(config: AppConfig) -> CollectorConfig | None:
    path = config.integrations.collectors_config
    if path is None:
        return None
    try:
        return CollectorConfig.from_file(path)
    except Exception as exc:
        raise ConfigurationError(f"Invalid collectors configuration {path}: {exc}") from exc


def _collector_dirs(
    config: AppConfig, collector_config: CollectorConfig | None
) -> tuple[Path, Path]:
    """Where collectors write. Defaults match collectors.example.toml under data_dir."""
    if collector_config is not None:
        return collector_config.output_dir, collector_config.state_dir
    data_dir = config.storage.data_dir
    return data_dir / "collectors", data_dir / "collector_state"


def _monitor_task(config: AppConfig, collector_config: CollectorConfig | None) -> Task | None:
    """Existing read-only MT5 collector as the market-monitoring worker, if configured."""
    if collector_config is None or config.integrations.market_data_provider != "mt5":
        return None

    def run(stop_event: threading.Event) -> None:
        run_configured_source(collector_config, "mt5", stop_event=stop_event)

    return run


def _calendar_task(config: AppConfig, collector_config: CollectorConfig | None) -> Task | None:
    """Existing cache-aware calendar collector as the refresh worker, if configured."""
    integrations = config.integrations
    if collector_config is None or not integrations.calendar_enabled:
        return None

    def run(stop_event: threading.Event) -> None:
        if not integrations.forex_factory_authorized:
            raise PermissionError(
                "integrations.forex_factory_authorized is false; calendar refresh refused"
            )
        run_configured_source(collector_config, "calendar", stop_event=stop_event)

    return run


def _services(
    config: AppConfig,
    store: ApplicationStore,
    market_data: MarketDataService,
    calendar: CalendarService,
    live_market: LiveMarketService,
    journal_store: JournalStore,
) -> list[Any]:
    integrations = config.integrations
    services = [
        store,
        journal_store,  # never raises on start: a refused journal leaves the rest running
        live_market,
        market_data,
        calendar,
        # Typed Phase 1 contracts with refusing stubs (see johanna.domain).
        news_service(config),
        UnimplementedIntelligenceService(enabled=integrations.gemini_enabled),
        UnimplementedSignalService(),
        UnimplementedRulesService(),
        UnimplementedRiskService(),
        DisabledExecutionService(),
    ]
    verify_services(services)  # only a refusing, disabled execution boundary may be registered
    return services


def news_service(config: AppConfig) -> Any:
    """The owner-authorised feed reader when news is enabled AND at least one source is
    authorised; otherwise the refusing contract stub (reported as not implemented)."""
    integrations = config.integrations
    if integrations.news_enabled and integrations.news_sources:
        from johanna.integrations.adapters.news_feeds import FeedNewsService

        return FeedNewsService(integrations.news_sources, enabled=True)
    return UnimplementedNewsService(enabled=integrations.news_enabled)


def _config_snapshot(config: AppConfig) -> dict[str, object]:
    snapshot = asdict(config)
    snapshot["storage"]["data_dir"] = str(config.storage.data_dir)
    collectors = config.integrations.collectors_config
    snapshot["integrations"]["collectors_config"] = str(collectors) if collectors else None
    return snapshot


def _iso_timestamp(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return iso_utc(value)
    return str(value)
