"""Phase 4 orchestration: gather the inputs, run the pure risk engine (read-only).

Per request: one T6 evaluation (``MarketAnalysisService``, single-flight per key), the Phase 3
account and instrument snapshot (shared 5 s cache), one exposure read (positions, pending
orders, today's deals) and one MT5 calculator call for the sized proposal. All MT5 work runs on
the existing quotes worker; nothing here can place, modify or close an order. Requests for the
same key share one evaluation.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from johanna.correlation import CorrelationService
from johanna.cost_gate import ProductionCostGate, static_view
from johanna.live_market import MarketUnavailable
from johanna.market_analysis import ANALYSIS_TIMEFRAMES
from johanna.risk_engine import (
    COST_TERMS,
    RISK_POLICY,
    STRATEGY_IDS,
    TREND_CONTINUATION,
    CostTerms,
    RiskInputs,
    RiskPolicy,
    finalise,
    plan_trade,
    trading_day_start,
)

LOGGER = logging.getLogger("johanna.risk_service")


class RiskService:
    name = "risk_proposals"

    def __init__(
        self,
        analysis: Any,
        account: Any,
        live_market: Any,
        *,
        clock: Callable[[], datetime] | None = None,
        policy: RiskPolicy = RISK_POLICY,
        costs: CostTerms | ProductionCostGate = COST_TERMS,
        correlation: CorrelationService | None = None,
    ) -> None:
        self.analysis = analysis
        self.account = account
        self.live_market = live_market
        self._clock = clock or (lambda: datetime.now(UTC))
        self.policy = policy
        # Transaction-cost terms (F1). D16: either static terms (tests; the empty default) or the
        # ProductionCostGate, which supplies only current user-approved registry records and is
        # read once per evaluation. The engine re-checks every record; nothing here approves.
        self.cost_gate: ProductionCostGate | None = None
        self._static_costs: CostTerms = COST_TERMS
        self.costs = costs
        # Phase 7: read-only H1 correlation estimates for the open exposure (evidence only)
        self.correlation = correlation or CorrelationService(live_market, clock=self._clock)
        self._locks: dict[tuple[str, str], threading.Lock] = {}
        self._guard = threading.Lock()
        self.evaluations = 0  # diagnostics and tests

    @property
    def costs(self) -> CostTerms:
        """The terms the next evaluation would use (diagnostics: cost readiness)."""
        return self.cost_snapshot()[0]

    @costs.setter
    def costs(self, value: CostTerms | ProductionCostGate) -> None:
        """Replace the cost source (static terms in tests, or a gate)."""
        if isinstance(value, ProductionCostGate):
            self.cost_gate, self._static_costs = value, COST_TERMS
        elif isinstance(value, CostTerms):
            self.cost_gate, self._static_costs = None, value
        else:
            raise TypeError("costs must be CostTerms or a ProductionCostGate")

    def cost_snapshot(self) -> tuple[CostTerms, dict[str, Any]]:
        if self.cost_gate is not None:
            return self.cost_gate.snapshot()
        return self._static_costs, static_view(self._static_costs)

    def supported(self, symbol: str, timeframe: str) -> str | None:
        """Why a request cannot be evaluated (``None`` when it can). Decided without MT5."""
        if timeframe not in ANALYSIS_TIMEFRAMES:
            return f"proposals use the T6 analysis timeframes {', '.join(ANALYSIS_TIMEFRAMES)}"
        if self.account.supported_pair(symbol) is None:
            return (
                f"supported instruments: {', '.join(self.account.pairs)} (or their broker symbols)"
            )
        return None

    def proposal(
        self, symbol: str, timeframe: str, strategy_id: str = TREND_CONTINUATION
    ) -> dict[str, Any]:
        """``symbol`` may be the pair (``EURUSD``) or the broker symbol (``EURUSDc``); it is
        mapped to the pair with Phase 3's ``supported_pair`` and the engine checks that a
        broker-form request names this broker's actual symbol (no substitution).
        ``strategy_id`` selects which strategy's qualified candidate Phase 4 constructs (the
        same engine and policy for all four)."""
        pair = self.account.supported_pair(symbol)
        if pair is None:
            raise ValueError(f"unsupported symbol {symbol!r}")
        if strategy_id not in STRATEGY_IDS:
            raise ValueError(f"unknown strategy {strategy_id!r}")
        with self._guard:
            lock = self._locks.setdefault((pair, timeframe), threading.Lock())
        with lock:  # one evaluation per key at a time
            self.evaluations += 1
            return self._evaluate(
                pair, timeframe, requested=symbol.strip(), strategy_id=strategy_id
            )

    def assess(
        self,
        symbol: str,
        timeframe: str,
        analysis: dict[str, Any],
        *,
        strategy_id: str = TREND_CONTINUATION,
    ) -> dict[str, Any]:
        """P6.1 shadow evaluation: the unchanged Phase 4 assessment of an analysis envelope the
        caller already obtained (no second analysis, no request-time decision capture).
        ``strategy_id`` (R-Phase 4/5 decision cycle) selects which strategy's candidate is
        assessed, exactly as ``proposal`` does; the engine still recomputes the coordination and
        refuses any candidate the coordinator did not authorise."""
        pair = self.account.supported_pair(symbol)
        if pair is None:
            raise ValueError(f"unsupported symbol {symbol!r}")
        if strategy_id not in STRATEGY_IDS:
            raise ValueError(f"unknown strategy {strategy_id!r}")
        with self._guard:
            lock = self._locks.setdefault((pair, timeframe), threading.Lock())
        with lock:
            self.evaluations += 1
            return self._evaluate(
                pair,
                timeframe,
                requested=symbol.strip(),
                analysis=analysis,
                strategy_id=strategy_id,
            )

    def _evaluate(
        self,
        symbol: str,
        timeframe: str,
        *,
        requested: str,
        analysis: dict[str, Any] | None = None,
        strategy_id: str = TREND_CONTINUATION,
    ) -> dict[str, Any]:
        analysis_error = None
        if analysis is None:
            try:
                analysis = self.analysis.analyse(symbol, timeframe)
            except Exception as exc:  # MarketAnalysisError or unexpected: fail closed
                analysis_error = f"{type(exc).__name__}: {exc}"
        account = self.account.summary()
        instrument = self.account.instrument(symbol)
        day_start = trading_day_start(self._clock(), self.live_market.server_clock)
        try:
            payload = self.live_market.exposure_read(day_start)
            exposure = {"status": "available", **payload}
        except MarketUnavailable as exc:
            exposure = {"status": "unavailable", "reason": exc.code}
        evaluated_at = self._clock()
        correlations = self._correlations(symbol, exposure, evaluated_at)
        costs, cost_source = self.cost_snapshot()
        inputs = RiskInputs(
            symbol=symbol,
            timeframe=timeframe,
            analysis=analysis,
            analysis_error=analysis_error,
            account=account,
            instrument=instrument,
            exposure=exposure,
            evaluated_at=evaluated_at,
            day_start_utc=day_start,
            policy=self.policy,
            requested_symbol=requested,
            costs=costs,
            strategy_id=strategy_id,
            correlations=correlations,
            cost_source=cost_source,
        )
        plan = plan_trade(inputs)
        calculations, calc_error = None, None
        if plan["calc_requests"]:
            try:
                calculations = self.live_market.risk_calculations(plan["calc_requests"])["value"]
            except MarketUnavailable as exc:
                calc_error = exc.code
        result = finalise(plan, calculations, calc_error)
        LOGGER.info(
            "risk proposal %s %s: %s (%d rejection(s), %d unverified)",
            symbol,
            timeframe,
            result["status"],
            len(result["rejection_reasons"]),
            len(result["unverified"]),
        )
        return result

    def _correlations(
        self, pair: str, exposure: dict[str, Any], at: datetime
    ) -> dict[str, dict[str, Any]]:
        """Correlation estimates between ``pair`` and every open position / pending order's
        instrument (keyed by the symbol as read). An unsupported instrument or a failed read is
        recorded as unavailable -- never as zero correlation. No exposure, no reads."""
        if exposure.get("status") != "available":
            return {}
        value = exposure.get("value") or {}
        symbols = {
            item.get("symbol")
            for key in ("positions", "orders")
            for item in (value.get(key) or [])
            if isinstance(item, dict) and isinstance(item.get("symbol"), str)
        }
        out: dict[str, dict[str, Any]] = {}
        for symbol in sorted(symbols):
            other = self.account.supported_pair(symbol)
            if other is None:
                out[symbol] = {
                    "status": "unavailable",
                    "reason": f"{symbol} is not a supported instrument (no price history read)",
                }
                continue
            try:
                out[symbol] = self.correlation.pair(pair, other, at)
            except Exception as exc:  # noqa: BLE001 - unavailable evidence, never zero
                out[symbol] = {"status": "unavailable", "reason": type(exc).__name__}
        return out
