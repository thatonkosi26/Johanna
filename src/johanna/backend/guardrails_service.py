"""Guardrail evaluation with live inputs (2026-12-10).

Reads the owner's saved limits (``TradingConfigStore``), the account balance
(``AccountIntelligenceService``, verified values only) and this week's broker-verified history
(``BrokerHistoryService``), then calls the pure ``risk.guardrails.evaluate``. When no limit is
set nothing is read from MT5 and the state is ``not_configured`` (no effect). Any failure is
``unverified`` (fail closed), never "clear".
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from johanna.execution.broker_history import BrokerHistoryError, BrokerHistoryService
from johanna.persistence.trading_config import ConfigError, validate
from johanna.risk import guardrails as g

LOGGER = logging.getLogger("johanna.guardrails")


def _verified(field: Any) -> Any:
    if isinstance(field, dict) and field.get("status") == "verified":
        return field.get("value")
    return None


class GuardrailService:
    def __init__(
        self,
        application: Any,
        history: BrokerHistoryService,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.application = application
        self.history = history
        self._clock = clock or (lambda: datetime.now(UTC))
        self.evaluations = 0

    def _saved(self) -> tuple[dict[str, Any] | None, str | None]:
        latest = self.application.trading_config.latest()
        if latest is None:
            return None, None
        try:
            return validate(latest["config"]), None
        except ConfigError as exc:
            return None, f"the saved trading configuration is invalid ({exc})"

    def evaluate(self) -> dict[str, Any]:
        now = self._clock()
        self.evaluations += 1
        try:
            saved, config_error = self._saved()
            s = g.settings(saved)
            needs_history = (
                any(
                    s[k] is not None
                    for k in (
                        "daily_loss_pct",
                        "weekly_loss_pct",
                        "daily_profit_pct",
                        "max_trades",
                    )  # fmt: skip
                )
                or s["consecutive_losses"]
            )
            needs_balance = any(
                s[k] is not None for k in ("daily_loss_pct", "weekly_loss_pct", "daily_profit_pct")
            )
            history, history_error = None, None
            if needs_history and config_error is None:
                try:
                    history = self.history.period(g.week_start(now))
                except BrokerHistoryError as exc:
                    history_error = str(exc)
            balance, currency = None, None
            if needs_balance and config_error is None:
                summary = self.application.account.summary() or {}
                account = (summary.get("account") or {}) if summary.get("status") == "LIVE" else {}
                balance = _verified(account.get("balance"))
                currency = _verified(account.get("currency"))
            return g.evaluate(
                saved,
                now=now,
                history=history,
                history_error=history_error,
                balance=balance,
                currency=currency,
                config_error=config_error,
            )
        except Exception as exc:  # noqa: BLE001 - never "clear" on an evaluation failure
            LOGGER.exception("guardrail evaluation failed")
            return g.unavailable(f"the guardrails could not be evaluated ({type(exc).__name__})",
                                 now)  # fmt: skip
