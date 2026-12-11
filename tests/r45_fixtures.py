"""R-Phase 4/5 test fixtures.

Genuine Phase 3 envelopes (``risk_fixtures.REAL_BUY`` / ``REAL_SELL``: the real T2 -> T4 -> T5 ->
T6 pipeline and the real four-strategy suite) re-labelled with ``bind_record`` exactly as the
existing M15 tests do, the real ``RiskService`` (RE) over ``FakeMT5`` and the real
``DecisionCycleService``. Cost terms are SYNTHETIC, test-only (``synthetic_terms``): production
``COST_TERMS`` is empty and stays UNVERIFIED. Re-labelled envelopes keep their genuine context ids;
they do not prove a same-market integration across members (each member is its own analysis).
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta

from risk_fixtures import (
    BUY_LEVEL,
    BUY_SYMBOLS,
    PINNED_AT,
    SELL_LEVEL,
    SELL_SYMBOLS,
    bind_record,
    envelope,
    evidence_time,
    iso,
    pinned_fake,
    stack,
    synthetic_terms,
)
from test_market_analysis import FixedClock

from johanna.integrations.adapters.economic_calendar import (
    CalendarEvent,
    CalendarSnapshot,
    Freshness,
)
from johanna.intelligence.decision_cycle import DecisionCycleService

AT = PINNED_AT  # Wednesday 2026-11-18 12:00:30 UTC (mid-session, no rollover to next close)


def costs(at: datetime = AT):
    """Synthetic VERIFIED test terms (``synthetic_terms``), unchanged.

    The cost module supports holding-period assumptions for H1, H4 and D1 only
    (``cost_evidence.TIMEFRAMES``); none is invented for M15. An M15 proposal is approved only
    when no holding assumption is needed (a swap credit or zero for the direction), exactly as
    in ``test_m15``; otherwise the net reward:risk stays UNVERIFIED (fail closed).
    """
    return synthetic_terms(when=evidence_time(at))


def relabel(env: dict, *, timeframe: str, at: datetime = AT, symbol: str = "EURUSD") -> dict:
    """Re-label a genuine envelope to ``timeframe`` (records bound with ``bind_record``)."""
    env = copy.deepcopy(env)
    if timeframe == "M15":
        as_of = iso(at.replace(second=0, microsecond=0))
    else:
        as_of = env["result"]["as_of_utc"]
    env["timeframe"] = env["result"]["timeframe"] = timeframe
    env["symbol"] = env["result"]["symbol"] = symbol
    env["result"]["as_of_utc"] = as_of
    suite = env["strategies"]["suite"]
    suite["timeframe"], suite["as_of_utc"], suite["symbol"] = timeframe, as_of, symbol
    for record in suite["results"].values():
        bind_record(record, as_of_utc=as_of, timeframe=timeframe, symbol=symbol)
    return env


def buy(timeframe: str = "M15", at: datetime = AT, **kw) -> dict:
    return relabel(
        envelope("bullish", level=BUY_LEVEL, evaluated_at=at), timeframe=timeframe, at=at, **kw
    )


def sell(timeframe: str = "M15", at: datetime = AT, **kw) -> dict:
    return relabel(
        envelope("bearish", level=SELL_LEVEL, evaluated_at=at), timeframe=timeframe, at=at, **kw
    )


class MultiAnalysis:
    """Stands in for MarketAnalysisService: one envelope (or exception) per (pair, timeframe)."""

    def __init__(self, envs: dict) -> None:
        self.envs, self.calls = envs, []

    def analyse(self, symbol: str, timeframe: str) -> dict:
        self.calls.append((symbol, timeframe))
        got = self.envs.get((symbol, timeframe))
        if got is None:
            raise RuntimeError(f"no analysis for {symbol} {timeframe}")
        if isinstance(got, Exception):
            raise got
        return copy.deepcopy(got)


def event(name, currency, impact, when, *, retrieved=None):
    retrieved = retrieved or (AT - timedelta(hours=1))
    return CalendarEvent(
        event_name=name,
        currency=currency,
        scheduled_at_utc=when,
        impact=impact,
        actual=None,
        forecast=None,
        previous=None,
        source="test fixture (synthetic)",
        retrieved_at_utc=retrieved,
        freshness=Freshness.FRESH,
    )


def snapshot(events=(), *, retrieved: datetime | None = None) -> CalendarSnapshot:
    retrieved = retrieved or (AT - timedelta(hours=1))
    return CalendarSnapshot(
        week_start=(retrieved - timedelta(days=retrieved.weekday())).date(),
        retrieved_at_utc=retrieved,
        source="test fixture (synthetic)",
        events=tuple(events),
        freshness=Freshness.FRESH,
    )


class StubCalendar:
    """A calendar source returning a fixed snapshot (or none, with an error)."""

    def __init__(self, snap=None, error: str | None = None) -> None:
        self.snap = snap if snap is not None or error else snapshot()
        self.error = error
        self.calls = 0

    def snapshot(self):
        self.calls += 1
        return self.snap, self.error

    def status(self) -> dict:
        return {"mode": "test stub"}


def build(
    envs: dict,
    *,
    symbols: dict | None = None,
    calendar=None,
    journal=None,
    at: datetime = AT,
    cost_terms=None,
    fake=None,
):
    """(service, fake, analysis) over the real RE, account and live services."""
    fake = fake or pinned_fake(copy.deepcopy(symbols or BUY_SYMBOLS), at=at)
    analysis = MultiAnalysis(envs)
    live, account, risk = stack(fake, analysis, costs=cost_terms or costs(at), clock=FixedClock(at))
    service = DecisionCycleService(
        analysis,
        risk,
        account,
        live,
        calendar if calendar is not None else StubCalendar(),
        journal,
        clock=FixedClock(at),
    )
    return service, fake, analysis


def run(envs: dict, members, **kw) -> dict:
    service, _, _ = build(envs, **kw)
    return service.run(members)


M15 = [{"symbol": "EURUSDc", "timeframe": "M15"}]
SELL_QUOTES = SELL_SYMBOLS
UTC_ = UTC
