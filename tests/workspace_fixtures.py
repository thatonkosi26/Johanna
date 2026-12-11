"""Shared fixtures for the workspace, operating-mode, account-configuration and AI tests.

``FakeApp`` stands in for ``JohannaApplication`` with scripted, deterministic answers (no MT5,
no network). ``FakeExecution`` records submissions; by default it refuses exactly like the real
``DisabledExecutionService``. ``make_workspace`` composes the real ``Workspace`` behind the real
authentication gate, with temporary stores and a controllable clock.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from auth_fixtures import (
    ADMIN_PASSWORD,
    ADMIN_USERNAME,
    TRADER_PASSWORD,
    Client,
    bootstrap_admin,
    make_auth,
)

from johanna.backend.auth.gate import AuthGate
from johanna.backend.workspace_api import Workspace, WorkspaceAPI
from johanna.domain.execution import DisabledExecutionService
from johanna.intelligence.ai.provider import MockProvider
from johanna.persistence.workspace_store import WorkspaceStore

T0 = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)


class Clock:
    def __init__(self, start: datetime = T0) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


def account_summary(
    clock: Clock,
    *,
    currency: str = "USC",
    leverage: int = 500,
    server: str = "Exness-MT5Trial",
    status: str = "LIVE",
    age: timedelta = timedelta(0),
    balance: float = 100000.0,
) -> dict[str, Any]:
    def verified(value, unit=None):
        return {"value": value, "status": "verified", "unit": unit}

    return {
        "status": status,
        "validation": "verified",
        "retrieved_at_utc": (clock() - age).isoformat(),
        "age_seconds": age.total_seconds(),
        "provenance": {
            "company": "Exness Technologies Ltd",
            "server": server,
            "status": "established",
        },
        "account": {
            "currency": verified(currency),
            "leverage": verified(leverage),
            "trade_mode": verified("demo"),
            "margin_mode": verified("retail_hedging"),
            "trade_allowed": verified(True),
            "balance": verified(balance, currency),
            "equity": verified(balance, currency),
            "margin": verified(0.0, currency),
            "margin_free": verified(balance, currency),
            "margin_level": verified(None),
            "profit": verified(0.0, currency),
        },
    }


SYMBOLS = ("EURUSDc", "GBPUSDc", "USDJPYc")


class FakeAccount:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.summary_value: dict[str, Any] = account_summary(clock)
        self.symbols = list(SYMBOLS)
        self.invalidated = 0

    def summary(self) -> dict[str, Any]:
        value = dict(self.summary_value)
        if value.get("status") == "LIVE" and "fixed_time" not in value:
            value["retrieved_at_utc"] = self.clock().isoformat()
        return value

    def instruments(self) -> dict[str, Any]:
        return {"instruments": [{"symbol": s, "validation": "verified"} for s in self.symbols]}

    def supported_pair(self, symbol: str) -> str | None:
        return symbol if symbol in self.symbols else None

    def invalidate(self) -> None:
        self.invalidated += 1


def opportunity(
    oid: str = "opp-1",
    symbol: str = "EURUSDc",
    direction: str = "bullish",
    strategy: str = "trend_continuation",
) -> dict[str, Any]:
    return {
        "opportunity_id": oid,
        "symbol": symbol,
        "timeframe": "M15",
        "strategy_id": strategy,
        "direction": direction,
        "classification": "ELIGIBLE",
        "classification_reasons": ["H1 trend aligned", "pullback held structure"],
        "re": {
            "status": "APPROVED_FOR_MANUAL_REVIEW",
            "net_reward_risk": 2.1,
            "risk_amount": 500.0,
        },
        "calendar": None,
    }


def cycle(state: str = "REVIEW_MANUAL", opportunities: list[dict] | None = None):
    opps = opportunities if opportunities is not None else [opportunity()]
    return {
        "cycle_id": "cycle-1",
        "final_decision": {
            "state": state,
            "reasons": [f"final state {state}"],
            "explanation": "deterministic decision",
            "opportunities": [
                {"opportunity_id": o["opportunity_id"], "state": state} for o in opps
            ],
        },
        "opportunity_set": {
            "opportunities": opps,
            "ranking": [{"opportunity_ids": [o["opportunity_id"] for o in opps]}],
        },
    }


def proposal(
    setup_id: str = "setup-1",
    status: str = "APPROVED_FOR_MANUAL_REVIEW",
    volume: float | None = 0.05,
    valid_minutes: int = 60,
    clock: Clock | None = None,
):
    until = ((clock() if clock else T0) + timedelta(minutes=valid_minutes)).isoformat()
    return {
        "status": status,
        "broker_symbol": "EURUSDc",
        "setup": {"setup_id": setup_id},
        "proposal": {
            "entry_price": 1.1000,
            "entry_condition": "market",
            "stop_loss": 1.0950,
            "take_profit": 1.1105,
            "valid_until_utc": until,
        },
        "sizing": {"volume": volume, "final_loss": 250.0, "currency": "USC"},
        "rejection_reasons": [] if status == "APPROVED_FOR_MANUAL_REVIEW" else ["rejected"],
    }


class FakeCycles:
    def __init__(self) -> None:
        self.next = cycle()
        self.runs: list[list[dict]] = []

    def run(self, members):
        self.runs.append(list(members))
        return self.next

    def status(self):
        return {"journal": {"state": "installed"}}


class FakeMonitoring:
    def __init__(self) -> None:
        self.observed = 0
        self._observation = {
            "positions": [
                {
                    "symbol": "EURUSDc",
                    "type": "buy",
                    "volume": 0.05,
                    "price_open": 1.1,
                    "sl": 1.095,
                    "tp": 1.11,
                }
            ],
            "orders": [
                {
                    "symbol": "GBPUSDc",
                    "type": "buy_limit",
                    "volume_current": 0.02,
                    "price_open": 1.25,
                    "sl": 1.24,
                    "tp": 1.27,
                }
            ],
        }

    def observe(self):
        self.observed += 1
        return {"status": "OBSERVED", "reason": None}


class FakeCalendar:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.freshness = "fresh"
        self.event_list: list[dict] = [
            {
                "event_name": "US CPI",
                "currency": "USD",
                "impact": "high",
                "scheduled_at_utc": (clock.now + timedelta(minutes=60)).isoformat(),
                "actual": None,
                "forecast": "0.3%",
                "previous": "0.2%",
                "source": "fixture",
            },
            {
                "event_name": "JPY Tankan",
                "currency": "JPY",
                "impact": "medium",
                "scheduled_at_utc": (clock.now + timedelta(hours=5)).isoformat(),
                "actual": None,
                "forecast": None,
                "previous": None,
                "source": "fixture",
            },
        ]

    def events(self):
        return [{**e, "freshness": self.freshness} for e in self.event_list], None

    def retry_refresh(self):  # the real CalendarService never fetches here either
        self.retries = getattr(self, "retries", 0) + 1
        return {"result": "running", "message": "Automatic refresh is already running."}

    def status(self):
        return {
            "state": "idle",
            "freshness": self.freshness,
            "snapshot_retrieved_at_utc": self.clock.now.isoformat(),
            "snapshot_source": "fixture",
        }


class FakeDecisions:
    def list(self, **kwargs):
        return {
            "decisions": [
                {
                    "id": "01J0000000000000000000000A",
                    "symbol": "EURUSD",
                    "timeframe": "M15",
                    "as_of_utc": T0.isoformat(),
                    "analysis_outcome": "NO_SETUP",
                    "risk_status": "NOT_EVALUATED",
                    "trade_eligibility": "NOT_APPROVED",
                    "state": "CLOSED",
                }
            ]
        }


class FakeApp:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.account = FakeAccount(clock)
        self.decision_cycles = FakeCycles()
        self.monitoring = FakeMonitoring()
        self.calendar = FakeCalendar(clock)
        self.decisions = FakeDecisions()
        self.preferences = {"currency_pair_watchlist": ["EURUSDc"]}
        self.costs_configured = True
        self.proposals: list[dict] = [proposal(clock=clock)]
        self.proposal_calls = 0
        self.trades = None
        self.state = "running"

    def status(self):
        return {"state": self.state}

    def cost_readiness(self):
        return {"production_terms_configured": self.costs_configured}

    def risk_proposal(self, symbol, timeframe, strategy):
        self.proposal_calls += 1
        return self.proposals[min(self.proposal_calls - 1, len(self.proposals) - 1)]


class FakeExecution:
    """Records every submission and refuses it like the real disabled boundary."""

    contract = "johanna.domain.execution.ExecutionService"

    def __init__(self) -> None:
        self.real = DisabledExecutionService()
        self.submitted: list[Any] = []

    def submit(self, intent, authorisation=None):
        self.submitted.append(intent)
        return self.real.submit(intent, authorisation)


USC_PROFILE = {
    "broker": "Exness",
    "platform": "MetaTrader 5",
    "account_type": "Standard Cent",
    "account_currency": "USC",
    "server": "Exness-MT5Trial",
    "leverage": 500,
    "trade_mode": "demo",
    "instruments": ["EURUSDc", "GBPUSDc"],
}


class Env:
    def __init__(self, tmp_path: Path, provider: MockProvider | None = None) -> None:
        self.clock = Clock()
        self.app = FakeApp(self.clock)
        self.auth = make_auth(tmp_path / "auth")
        bootstrap_admin(self.auth)
        self.execution = FakeExecution()
        self.provider = provider or MockProvider()
        self.workspace = Workspace(
            WorkspaceStore(tmp_path / "ws" / "workspace.sqlite3", now=T0.isoformat()),
            self.app,
            self.auth,
            self.execution,
            clock=self.clock,
            ai_provider=self.provider,
        )
        self.gate = AuthGate(_NotFound(), self.auth, WorkspaceAPI(self.workspace))
        self.admin_user = self.auth.store.find_user(ADMIN_USERNAME)

    def client(self, *, trader: bool = False) -> Client:
        client = Client(self.gate)
        if trader:
            if self.auth.store.find_user("desk.trader") is None:
                _, temporary = self.auth.create_user(
                    self.admin_user, username="desk.trader", display_name="Desk", role="TRADER"
                )
                client.login("desk.trader", temporary)
                client.post(
                    "/api/me/password",
                    {"current_password": temporary, "new_password": TRADER_PASSWORD},
                )
            client.login("desk.trader", TRADER_PASSWORD)
        else:
            client.login(ADMIN_USERNAME, ADMIN_PASSWORD)
        return client

    @property
    def trader_user(self):
        return self.auth.store.find_user("desk.trader")

    def setup_profile(self, fields: dict | None = None) -> dict:
        return self.workspace.account.create(
            self.admin_user, {"label": "Exness cent", "fields": fields or USC_PROFILE}
        )


class _NotFound:
    def __call__(self, environ, start_response):
        start_response("404 Not Found", [("Content-Type", "application/json")])
        return [b'{"error":"not_found"}']
