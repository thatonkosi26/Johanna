"""Broker-execution boundary (contract only; execution is unavailable in Phase 1).

This module deliberately imports no broker adapter. The only implementation,
``DisabledExecutionService``, refuses every request. MT5 stays read-only.

Day 4: the refusal is the central autonomy policy's decision (``johanna.autonomy``). ``submit``
asks the policy first and raises ``ExecutionPermissionRefused`` (an
``ExecutionUnavailableError``) carrying that decision; it never reaches anything that could send
an order. ``refuses_all_orders`` is what the composition root verifies before registering it.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, Protocol, runtime_checkable

from johanna.domain import ServiceNotImplementedError, UnimplementedService
from johanna.risk.autonomy import (
    ExecutionPermissionDenied,
    PermissionDecision,
    require_execution_permission,
)

Side = Literal["buy", "sell"]
OrderType = Literal["market", "limit", "stop"]
Origin = Literal["manual", "autonomous"]


class ExecutionUnavailableError(ServiceNotImplementedError):
    """Broker execution is not available; no order was sent."""


class ExecutionPermissionRefused(ExecutionUnavailableError):
    """The central autonomy policy denied execution; no order was sent."""

    def __init__(self, decision: PermissionDecision) -> None:
        self.decision = decision
        super().__init__(
            f"Broker execution refused by {decision.policy_id} v{decision.policy_version} "
            f"(execution policy {decision.policy_state}; {', '.join(decision.reasons)}); "
            "no order was sent"
        )


@dataclass(frozen=True)
class OrderIntent:
    """A request to trade. Creating one never contacts a broker."""

    symbol: str
    side: Side
    volume: Decimal
    order_type: OrderType
    origin: Origin
    price: Decimal | None = None
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None


@dataclass(frozen=True)
class ExecutionResult:
    accepted: bool
    message: str
    broker_reference: str | None = None


@runtime_checkable
class ExecutionService(Protocol):
    name: str

    def start(self) -> None: ...

    def stop(self) -> None: ...

    def status(self) -> dict[str, object]: ...

    def submit(self, intent: OrderIntent, authorisation: Any = None) -> ExecutionResult: ...


class DisabledExecutionService(UnimplementedService):
    contract = "johanna.domain.execution.ExecutionService"

    refuses_all_orders = True  # verified by johanna.autonomy.verify_execution_service

    def __init__(self) -> None:
        super().__init__("broker_execution", enabled=False)

    def submit(self, intent: OrderIntent, authorisation: Any = None) -> ExecutionResult:
        """Always refused: the central policy decides first, at this boundary, whatever the
        caller (manual or autonomous origin, qualified strategy, approved proposal) claims."""
        try:
            require_execution_permission(
                authorisation=authorisation,
                requested_mode="execution",
                shadow=False,
            )
        except ExecutionPermissionDenied as denied:
            raise ExecutionPermissionRefused(denied.decision) from None
        raise ExecutionUnavailableError(  # pragma: no cover - the policy never permits
            "Broker execution is not available in this phase; no order was sent"
        )
