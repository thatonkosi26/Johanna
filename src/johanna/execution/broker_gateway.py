"""The broker gateway: the only route from Johanna to a broker adapter (Milestone A, manual
real-account trading, 2026-12-10).

Rules enforced here (each has a test):

- **Activation.** Nothing reaches the broker unless real-account manual submission has been
  activated (Milestone F, owner only). In this version ``MANUAL_SUBMISSION_ACTIVATED`` is
  ``False``, the composition root wires no broker adapter at all, and no broker adapter
  implementation exists in the application (only test simulators).
- **Account identity.** The account the adapter would trade must have been confirmed by the
  owner (Milestone D). Unconfirmed: refused.
- **Manual only.** The gateway accepts only a ``ManualAuthorisation``: a manual order the
  Risk Engine approved, re-validated immediately before submission, and confirmed by the same
  user for that exact order (``ConfirmationBook.consume``). Autonomous orders have no route
  here; the central autonomy policy keeps refusing them at the existing boundary.
- **Manual execution permission.** The authorisation must carry the administrator grant that
  was checked for that user on this submission; without one it is refused.
- **Emergency stop and connection** are checked on every submission.
- **Idempotency.** The request is written to the ledger *before* the broker is contacted; a
  repeated ``request_id`` never reaches the broker again.
- **Uncertain results.** A timeout, an exception or an unrecognised answer leaves the order
  ``UNCERTAIN``. The gateway then asks the broker whether the order exists (reconciliation).
  It **never resends**: there is no code path that calls ``send`` for an existing request.
- **Truthful outcome.** An order is reported filled only when the broker reports the deal;
  the fill price, volume, slippage, position ticket and the stop-loss/take-profit actually set
  on the position are recorded. A position without its stop-loss is flagged, never hidden.

Additions (Risk Engine programme, 2026-12-10), same rules:

- **Unresolved orders block.** While any order or position action has an unknown broker
  outcome (or local and broker state disagree), no new submission is accepted: the true
  exposure is not established.
- **Position actions.** Tightening protection (``modify``) and full closing (``close``) take a
  ``PositionAuthorisation`` minted by the manual trading service after the position rules
  passed on a fresh read. They are ledgered before the broker is contacted, never resent, and
  confirmed only from the broker's position afterwards (a modification is "done" only when the
  position shows the new levels; a close only when the position is gone).
- **Reconciliation.** ``reconcile_positions`` compares filled orders with the broker's open
  positions: a missing position becomes RECONCILIATION_REQUIRED (or CLOSED when the broker's
  history confirms the close). ``resolve_not_executed`` lets the owner close an UNCERTAIN order
  only with fresh broker evidence that it does not exist.
- **Execution quality.** Every fill records slippage against the validated price, whether it was
  within the accepted deviation, and the filled share of the requested volume.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from johanna.execution.lifecycle import LEDGER_STATUS
from johanna.execution.manual_orders import ManualOrderLedger

LOGGER = logging.getLogger("johanna.broker_gateway")

# Milestone F (owner confirmation after the readiness review) is the only thing that may change
# this. Tests assert it is False; no configuration, preference or API can override it.
MANUAL_SUBMISSION_ACTIVATED = False
ORDER_MAGIC = 260_912  # identifies Johanna manual orders at the broker (reconciliation)
COMMENT_PREFIX = "JH-"


@dataclass(frozen=True)
class BrokerOrder:
    """Exactly what would be sent to the broker (shown to the user before confirmation)."""

    request_id: str
    broker_symbol: str
    side: str  # buy | sell
    volume: float
    stop_loss: float
    take_profit: float | None
    expected_price: float  # the ask (buy) or bid (sell) the Risk Engine validated
    deviation_points: int
    point: float
    magic: int = ORDER_MAGIC

    @property
    def comment(self) -> str:
        # MT5 comments are short; the request id prefix identifies the order uniquely enough
        # together with the magic number, symbol, side and volume (reconciliation matches all).
        return f"{COMMENT_PREFIX}{self.request_id[:24]}"

    def view(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "broker_symbol": self.broker_symbol,
            "side": self.side,
            "order_type": "market",
            "volume": self.volume,
            "stop_loss": self.stop_loss,
            "take_profit": self.take_profit,
            "expected_price": self.expected_price,
            "deviation_points": self.deviation_points,
            "magic": self.magic,
            "comment": self.comment,
        }


@dataclass(frozen=True)
class PreflightResult:
    ok: bool
    retcode: int | None = None
    message: str = ""


@dataclass(frozen=True)
class SendResult:
    # filled | partial | rejected | unknown
    status: str
    retcode: int | None = None
    message: str = ""
    order: int | None = None
    deal: int | None = None
    position: int | None = None
    price: float | None = None
    volume: float | None = None


@dataclass(frozen=True)
class ReconcileResult:
    # filled | partial | not_found | unavailable
    status: str
    order: int | None = None
    deal: int | None = None
    position: int | None = None
    price: float | None = None
    volume: float | None = None
    message: str = ""


class BrokerExecutionAdapter(Protocol):
    """The broker side of the gateway contract. In this version it is implemented ONLY by test
    simulators: no production implementation exists and no module in Johanna calls a broker's
    order functions. A real MT5 implementation needs the separate execution-path approval and
    the readiness review before it may be added (tests/test_execution_boundary.py)."""

    def preflight(self, order: BrokerOrder) -> PreflightResult: ...

    def send(self, order: BrokerOrder) -> SendResult: ...

    def find(self, order: BrokerOrder) -> ReconcileResult: ...

    def position(self, ticket: int) -> Mapping[str, Any] | None: ...

    # Position management (2026-12-10). Implemented only by test simulators.
    def modify_protection(
        self, ticket: int, stop_loss: float, take_profit: float | None
    ) -> SendResult: ...

    def close_position(self, ticket: int, volume: float, deviation_points: int) -> SendResult: ...

    def open_tickets(self) -> list[int] | None: ...

    def closed(self, ticket: int) -> Mapping[str, Any] | None: ...


@dataclass(frozen=True)
class PositionRequest:
    """Exactly what would be sent for an open position (shown to the user first)."""

    request_id: str
    action: str  # modify | close
    position_ticket: int
    broker_symbol: str
    side: str
    volume: float
    stop_loss: float | None = None
    take_profit: float | None = None
    deviation_points: int = 0

    def view(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "action": self.action,
            "broker_symbol": self.broker_symbol,
            "side": self.side,
            "volume": self.volume,
            "stop_loss": self.stop_loss,
            "take_profit": self.take_profit,
        }


_AUTH_KEY = object()  # only ManualTradingService.authorise (via ``issue_authorisation``) mints


@dataclass(frozen=True)
class ManualAuthorisation:
    """A confirmed, freshly re-validated manual order. ``origin`` is always ``manual``."""

    user_id: str
    order: BrokerOrder
    fingerprint: str
    risk_status: str
    # The audit sequence number of the administrator's manual execution grant that was in force
    # when the submission was checked. No grant: no authorisation.
    permission_grant_seq: int | None = None
    origin: str = field(default="manual", init=False)
    _key: object = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class PositionAuthorisation:
    """A position action the position rules permitted on a fresh read, for a user holding the
    manual execution permission (``origin`` is always ``manual``)."""

    user_id: str
    request: PositionRequest
    permission_grant_seq: int | None = None
    origin: str = field(default="manual", init=False)
    _key: object = field(default=None, repr=False, compare=False)


def issue_position_authorisation(
    *, user_id: str, request: PositionRequest, permission_grant_seq: int | None
) -> PositionAuthorisation:
    """Called by the manual trading service after the position rules passed."""
    return PositionAuthorisation(
        user_id=str(user_id),
        request=request,
        permission_grant_seq=permission_grant_seq,
        _key=_AUTH_KEY,
    )


def issue_authorisation(
    *,
    user_id: str,
    order: BrokerOrder,
    fingerprint: str,
    risk_status: str,
    permission_grant_seq: int | None,
) -> ManualAuthorisation:
    """Called by the manual trading service after ``ConfirmationBook.consume`` succeeded."""
    return ManualAuthorisation(
        user_id=str(user_id),
        order=order,
        fingerprint=fingerprint,
        risk_status=risk_status,
        permission_grant_seq=permission_grant_seq,
        _key=_AUTH_KEY,
    )


class _PositionActions:
    """Mixed into ``BrokerGateway`` (kept separate for readability)."""

    ledger: ManualOrderLedger
    adapter: BrokerExecutionAdapter | None
    broker_calls: list[str]
    _lock: threading.Lock

    def blockers(
        self, *, emergency_stop: bool, connection_ok: bool, exclude_request: str | None = None
    ) -> list[dict[str, str]]:
        raise NotImplementedError

    def _action_ok(self, authorisation: Any) -> bool:
        return (
            isinstance(authorisation, PositionAuthorisation)
            and authorisation._key is _AUTH_KEY
            and authorisation.origin == "manual"
            and authorisation.request.action in ("modify", "close")
            and type(authorisation.permission_grant_seq) is int
            and authorisation.permission_grant_seq >= 1
        )

    def change_position(
        self, authorisation: Any, *, emergency_stop: bool, connection_ok: bool
    ) -> dict[str, Any]:
        """Tighten protection or close a position in full (see module docstring)."""
        if not self._action_ok(authorisation):
            return _outcome("NOT_SENT", "gateway", ["no valid position authorisation"])
        blockers = self.blockers(emergency_stop=emergency_stop, connection_ok=connection_ok)
        if blockers:
            return _outcome("NOT_SENT", "gateway", [b["message"] for b in blockers], blockers)
        req: PositionRequest = authorisation.request
        with self._lock:
            created, record = self.ledger.begin_action(
                request_id=req.request_id,
                user_id=authorisation.user_id,
                action=req.action,
                position_ticket=req.position_ticket,
                broker_symbol=req.broker_symbol,
                payload=req.view(),
            )
            if not created:
                return _outcome(
                    "DUPLICATE",
                    "ledger",
                    [f"this change was already submitted (state: {record.get('state')})"],
                )
            return self._change(req)

    def _change(self, req: PositionRequest) -> dict[str, Any]:
        assert self.adapter is not None  # noqa: S101 - blockers() refused otherwise
        rid = req.request_id
        self.ledger.transition_action(rid, "SENT")
        try:
            if req.action == "modify":
                self.broker_calls.append("modify_protection")
                result = self.adapter.modify_protection(
                    req.position_ticket, float(req.stop_loss or 0), req.take_profit
                )
            else:
                self.broker_calls.append("close_position")
                result = self.adapter.close_position(
                    req.position_ticket, req.volume, req.deviation_points
                )
        except Exception as exc:  # noqa: BLE001 - unknown: reconcile from the position
            self.ledger.transition_action(
                rid, "UNCERTAIN", detail=f"no answer from the broker ({type(exc).__name__})"
            )
            return self.reconcile_action(rid)
        if result.status == "rejected":
            self.ledger.transition_action(
                rid, "REJECTED_BY_BROKER", retcode=result.retcode, detail=result.message[:300]
            )
            return _outcome(
                "REJECTED_BY_BROKER",
                "broker",
                [f"the broker refused the change: {result.message}"],
            )
        if result.status not in ("filled", "partial", "done"):
            self.ledger.transition_action(
                rid, "UNCERTAIN", retcode=result.retcode, detail="unrecognised broker answer"
            )
        return self.reconcile_action(rid)

    def reconcile_action(self, request_id: str) -> dict[str, Any]:
        """Confirm a position action from the broker's position (never resend)."""
        record = self.ledger.action(request_id)
        if record is None:
            return _outcome("NOT_RECONCILABLE", "ledger", ["no such position action"])
        if record["state"] not in ("SENT", "UNCERTAIN", "RECONCILIATION_REQUIRED"):
            return _outcome(record["state"], "ledger", ["already resolved"])
        if self.adapter is None:
            return _outcome("UNCERTAIN", "reconciliation", ["no broker connection to reconcile"])
        payload, ticket = record["payload"], int(record["position_ticket"])
        try:
            self.broker_calls.append("position")
            position = self.adapter.position(ticket)
        except Exception as exc:  # noqa: BLE001
            position, error = None, type(exc).__name__
        else:
            error = None
        if error is not None:
            if record["state"] == "SENT":
                self.ledger.transition_action(request_id, "UNCERTAIN", detail=error)
            return _outcome(
                "UNCERTAIN",
                "reconciliation",
                [f"the position could not be read ({error}); nothing was resent"],
            )
        if record["action"] == "modify":
            tolerance = 1e-9
            sl, tp = (position or {}).get("sl"), (position or {}).get("tp")
            wanted_tp = payload.get("take_profit")
            ok = (
                position is not None
                and isinstance(sl, int | float)
                and abs(sl - float(payload.get("stop_loss") or 0)) <= tolerance
                and (wanted_tp is None or (isinstance(tp, int | float)
                                           and abs(tp - wanted_tp) <= tolerance))
            )  # fmt: skip
            if ok:
                self.ledger.transition_action(request_id, "DONE", detail=f"SL {sl}, TP {tp}")
                return _outcome(
                    "DONE", "broker", [f"the broker shows the new protection: SL {sl}, TP {tp}"]
                )
            detail = (
                "the position was not found"
                if position is None
                else f"the broker shows SL {sl}, TP {tp}"
            )
        else:
            if position is None:
                self.ledger.transition_action(request_id, "DONE", detail="position closed")
                self._mark_closed(ticket, "closed from Johanna; confirmed by the broker")
                return _outcome("DONE", "broker", ["the broker confirms the position is closed"])
            detail = f"the position is still open ({position.get('volume')} lots)"
        if record["state"] != "RECONCILIATION_REQUIRED":
            self.ledger.transition_action(request_id, "RECONCILIATION_REQUIRED", detail=detail)
        return _outcome(
            "RECONCILIATION_REQUIRED",
            "reconciliation",
            [f"the change is not confirmed by the broker ({detail}). Check MetaTrader 5; "
             "nothing was resent."],
        )  # fmt: skip

    def _mark_closed(self, ticket: int, detail: str) -> None:
        for record in self.ledger.in_states({"FILLED", "PARTIALLY_FILLED",
                                             "RECONCILIATION_REQUIRED"}):  # fmt: skip
            if record.get("position_ticket") == ticket:
                self.ledger.transition(record["request_id"], "CLOSED", detail=detail)

    def reconcile_positions(self) -> dict[str, Any]:
        """Compare filled orders with the broker's open positions (read-only at the broker)."""
        if self.adapter is None:
            return {"status": "unavailable", "reason": "no broker connection", "changes": []}
        try:
            self.broker_calls.append("open_tickets")
            tickets = self.adapter.open_tickets()
        except Exception as exc:  # noqa: BLE001
            return {"status": "unavailable", "reason": type(exc).__name__, "changes": []}
        if tickets is None:
            return {"status": "unavailable", "reason": "no position list", "changes": []}
        open_ = set(tickets)
        changes = []
        for record in self.ledger.in_states({"FILLED", "PARTIALLY_FILLED",
                                             "RECONCILIATION_REQUIRED"}):  # fmt: skip
            ticket = record.get("position_ticket")
            if ticket in open_:
                if record["state"] == "RECONCILIATION_REQUIRED":
                    filled = record.get("filled_volume") or 0
                    state = "FILLED" if filled >= record["volume"] - 1e-9 else "PARTIALLY_FILLED"
                    self.ledger.transition(
                        record["request_id"],
                        state,
                        detail="the position is open at the broker again",
                    )
                    changes.append({"request_id": record["request_id"], "state": state})
                continue  # fmt: skip
            try:
                self.broker_calls.append("closed")
                closed = self.adapter.closed(int(ticket)) if ticket is not None else None
            except Exception:  # noqa: BLE001
                closed = None
            if closed:
                self.ledger.transition(
                    record["request_id"],
                    "CLOSED",
                    detail=json.dumps({"confirmed_by": "broker history", **dict(closed)},
                                      default=str)[:500],
                )  # fmt: skip
                changes.append({"request_id": record["request_id"], "state": "CLOSED"})
            elif record["state"] != "RECONCILIATION_REQUIRED":
                self.ledger.transition(
                    record["request_id"],
                    "RECONCILIATION_REQUIRED",
                    detail="the position is no longer open at the broker and its close is not "
                    "confirmed",
                )
                changes.append(
                    {"request_id": record["request_id"], "state": "RECONCILIATION_REQUIRED"}
                )
        return {"status": "ok", "open_positions": len(open_), "changes": changes}

    def resolve_not_executed(self, request_id: str, *, actor: str, reason: str) -> dict[str, Any]:
        """The owner closes an UNCERTAIN order, only with a fresh broker answer that the order
        does not exist (``find`` -> ``not_found`` in this call). Recorded with the actor."""
        record = self.ledger.get(request_id)
        if record is None or record["state"] != "UNCERTAIN":
            return _outcome("REFUSED", "ledger", ["only an UNCERTAIN order can be resolved"])
        if not isinstance(reason, str) or len(reason.strip()) < 10:
            return _outcome("REFUSED", "ledger", ["a reason of at least 10 characters is needed"])
        if self.adapter is None:
            return _outcome("REFUSED", "reconciliation", ["no broker connection: no evidence"])
        order = BrokerOrder(
            request_id=record["request_id"],
            broker_symbol=record["broker_symbol"],
            side=record["side"],
            volume=record["volume"],
            stop_loss=record["stop_loss"],
            take_profit=record["take_profit"],
            expected_price=0.0,
            deviation_points=0,
            point=0.0,
        )
        try:
            self.broker_calls.append("find")
            found = self.adapter.find(order)
        except Exception as exc:  # noqa: BLE001
            return _outcome("REFUSED", "reconciliation", [f"broker check failed ({exc})"])
        if found.status in ("filled", "partial"):
            return _outcome(
                "REFUSED",
                "reconciliation",
                ["the broker shows this order executed: reconcile it instead"],
            )
        if found.status != "not_found":
            return _outcome("REFUSED", "reconciliation",
                            [f"the broker could not confirm ({found.status})"])  # fmt: skip
        updated = self.ledger.transition(
            request_id,
            "NOT_EXECUTED",
            detail=json.dumps({"actor": actor, "reason": reason.strip()[:300],
                               "evidence": "broker find: not_found"}),
        )  # fmt: skip
        return _outcome("NOT_EXECUTED", "owner", ["resolved with broker evidence"], record=updated)


class BrokerGateway(_PositionActions):
    name = "manual_broker_gateway"

    def __init__(
        self,
        *,
        ledger: ManualOrderLedger,
        adapter: BrokerExecutionAdapter | None = None,
        activated: bool = MANUAL_SUBMISSION_ACTIVATED,
        account_identity_confirmed: bool = False,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.ledger = ledger
        self.adapter = adapter
        self.activated = activated is True
        self.account_identity_confirmed = account_identity_confirmed is True
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.Lock()  # one submission at a time (the MT5 runner is serial)
        self.broker_calls: list[str] = []  # diagnostics/tests: preflight/send/find/position

    # ------------------------------------------------------------ readiness
    def blockers(
        self, *, emergency_stop: bool, connection_ok: bool, exclude_request: str | None = None
    ) -> list[dict[str, str]]:
        """Why nothing can be sent now (empty: the gateway itself would proceed).

        ``exclude_request``: the order being submitted. Its own ledger record never blocks it, so
        a repeated or concurrent submission of the same request reaches the ledger's
        idempotency check and is answered DUPLICATE (never resent), not NOT_SENT."""
        out = []
        if not self.activated:
            out.append(
                {
                    "code": "NOT_ACTIVATED",
                    "message": "Order blocked: real-account order submission has not been "
                    "activated. Activation needs the owner's confirmation after the readiness "
                    "review.",
                }
            )
        if self.adapter is None:
            out.append(
                {
                    "code": "NO_BROKER_CONNECTION",
                    "message": "Order blocked: no broker execution connection is configured.",
                }
            )
        if not self.account_identity_confirmed:
            out.append(
                {
                    "code": "ACCOUNT_IDENTITY_UNCONFIRMED",
                    "message": "Order blocked: the trading account's identity has not been "
                    "confirmed by the owner.",
                }
            )
        if emergency_stop:
            out.append(
                {
                    "code": "EMERGENCY_STOP",
                    "message": "Order blocked: the emergency stop is active. An administrator "
                    "must clear it.",
                }
            )
        if not connection_ok:
            out.append(
                {
                    "code": "CONNECTION_UNAVAILABLE",
                    "message": "Order blocked: the account connection is unavailable. Check "
                    "MetaTrader 5.",
                }
            )
        unresolved = self.unresolved_count(exclude_request)
        if unresolved:
            out.append(
                {
                    "code": "UNRESOLVED_ORDERS",
                    "message": f"Order blocked: {unresolved} earlier order(s) or position "
                    "change(s) have an unknown broker outcome. Johanna must reconcile them with "
                    "the broker first; nothing is resent.",
                }
            )
        return out

    def unresolved_count(self, exclude_request: str | None = None) -> int:
        try:
            orders = [r for r in self.ledger.unresolved() if r.get("request_id") != exclude_request]
            return len(orders) + len(self.ledger.unresolved_actions())
        except Exception:  # noqa: BLE001 - unreadable ledger: exposure unknown (fail closed)
            return 1

    def status(self) -> dict[str, Any]:
        return {
            "activated": self.activated,
            "adapter_configured": self.adapter is not None,
            "account_identity_confirmed": self.account_identity_confirmed,
            "ledger_opened": self.ledger.opened,
            "unresolved_orders": self.unresolved_count() if self.ledger.opened else 0,
        }

    # ------------------------------------------------------------ submission
    def submit(
        self,
        authorisation: Any,
        *,
        emergency_stop: bool,
        connection_ok: bool,
    ) -> dict[str, Any]:
        if (
            not isinstance(authorisation, ManualAuthorisation)
            or authorisation._key is not _AUTH_KEY
            or authorisation.origin != "manual"
            or authorisation.risk_status != "APPROVED_FOR_MANUAL_REVIEW"
            or type(authorisation.permission_grant_seq) is not int
            or authorisation.permission_grant_seq < 1
        ):
            return _outcome("NOT_SENT", "gateway", ["no valid manual-order authorisation"])
        order = authorisation.order
        blockers = self.blockers(
            emergency_stop=emergency_stop,
            connection_ok=connection_ok,
            exclude_request=order.request_id,
        )
        if blockers:  # checked before the ledger: nothing is written, nothing is sent
            return _outcome("NOT_SENT", "gateway", [b["message"] for b in blockers], blockers)
        with self._lock:
            created, record = self.ledger.begin(
                request_id=order.request_id,
                user_id=authorisation.user_id,
                broker_symbol=order.broker_symbol,
                order={
                    "side": order.side,
                    "volume": order.volume,
                    "stop_loss": order.stop_loss,
                    "take_profit": order.take_profit,
                },
                fingerprint=authorisation.fingerprint,
            )
            if not created:
                return _outcome(
                    "DUPLICATE",
                    "ledger",
                    [
                        "this request was already submitted; it was not sent again "
                        f"(current state: {record.get('state')})"
                    ],
                    record=record,
                )
            return self._send(order)

    def _send(self, order: BrokerOrder) -> dict[str, Any]:
        assert self.adapter is not None  # noqa: S101 - blockers() refused otherwise
        rid = order.request_id
        try:
            self.broker_calls.append("preflight")
            check = self.adapter.preflight(order)
        except Exception as exc:  # noqa: BLE001 - nothing was sent: a preflight places nothing
            record = self.ledger.transition(
                rid, "NOT_SENT", detail=f"broker preflight failed ({type(exc).__name__})"
            )
            return _outcome(
                "NOT_SENT",
                "preflight",
                [f"the broker preflight could not run ({type(exc).__name__})"],
                record=record,
            )
        if not check.ok:
            record = self.ledger.transition(
                rid, "NOT_SENT", retcode=check.retcode, detail=check.message[:500]
            )
            return _outcome(
                "NOT_SENT",
                "preflight",
                [f"the broker's preflight refused the order: {check.message}"],
                record=record,
            )
        self.ledger.transition(rid, "SENT")
        try:
            self.broker_calls.append("send")
            result = self.adapter.send(order)
        except Exception as exc:  # noqa: BLE001 - the outcome is unknown: reconcile, never resend
            self.ledger.transition(
                rid, "UNCERTAIN", detail=f"no answer from the broker ({type(exc).__name__})"
            )
            return self.reconcile(order, reason=f"no answer ({type(exc).__name__})")
        if result.status in ("filled", "partial"):
            return self._filled(order, result)
        if result.status == "rejected":
            record = self.ledger.transition(
                rid,
                "REJECTED_BY_BROKER",
                retcode=result.retcode,
                detail=result.message[:500],
            )
            return _outcome(
                "REJECTED_BY_BROKER",
                "broker",
                [f"the broker rejected the order: {result.message}"],
                record=record,
            )
        self.ledger.transition(
            rid,
            "UNCERTAIN",
            retcode=result.retcode,
            detail=f"unrecognised broker answer: {result.message}"[:500],
        )
        return self.reconcile(order, reason="unrecognised broker answer")

    def reconcile(self, order: BrokerOrder, *, reason: str = "requested") -> dict[str, Any]:
        """Ask the broker whether the order exists. Filled: recorded. Not found or
        unavailable: stays UNCERTAIN (never resent; the user is told to check MT5)."""
        record = self.ledger.get(order.request_id)
        if record is None or record["state"] not in ("SENT", "UNCERTAIN"):
            return _outcome("NOT_RECONCILABLE", "ledger", ["nothing to reconcile"], record=record)
        if self.adapter is None:
            return _outcome(
                "UNCERTAIN", "reconciliation", ["no broker connection to reconcile"], record=record
            )
        try:
            self.broker_calls.append("find")
            found = self.adapter.find(order)
        except Exception as exc:  # noqa: BLE001 - still unknown
            found = ReconcileResult("unavailable", message=type(exc).__name__)
        if found.status in ("filled", "partial"):
            return self._filled(
                order,
                SendResult(
                    status=found.status,
                    order=found.order,
                    deal=found.deal,
                    position=found.position,
                    price=found.price,
                    volume=found.volume,
                    message=f"confirmed by reconciliation ({reason})",
                ),
            )
        if record["state"] != "UNCERTAIN":
            record = self.ledger.transition(
                order.request_id, "UNCERTAIN", detail=f"reconciliation: {found.status}"
            )
        return _outcome(
            "UNCERTAIN",
            "reconciliation",
            [
                "Johanna could not confirm whether the broker executed this order "
                f"({reason}; broker check: {found.status}). It will not be sent again. Check "
                "your positions in MetaTrader 5; Johanna keeps reconciling."
            ],
            record=self.ledger.get(order.request_id),
        )

    def resume(self) -> list[dict[str, Any]]:
        """After a restart: PENDING orders never reached ``send`` (a preflight places
        nothing), so they are NOT_SENT; SENT/UNCERTAIN orders are reconciled."""
        out = []
        for record in self.ledger.in_states({"PENDING", "SENT", "UNCERTAIN"}):
            order = BrokerOrder(
                request_id=record["request_id"],
                broker_symbol=record["broker_symbol"],
                side=record["side"],
                volume=record["volume"],
                stop_loss=record["stop_loss"],
                take_profit=record["take_profit"],
                expected_price=0.0,
                deviation_points=0,
                point=0.0,
            )
            if record["state"] == "PENDING":
                self.ledger.transition(
                    order.request_id, "NOT_SENT", detail="interrupted before it was sent"
                )
                out.append(_outcome("NOT_SENT", "resume", ["interrupted before it was sent"]))
            else:
                out.append(self.reconcile(order, reason="restart"))
        return out

    def _filled(self, order: BrokerOrder, result: SendResult) -> dict[str, Any]:
        price, volume = result.price, result.volume
        slippage = None
        if price is not None and order.point and order.expected_price:
            adverse = (
                price - order.expected_price
                if order.side == "buy"
                else (order.expected_price - price)
            )
            slippage = round(adverse / order.point, 1)
        protection = self._protection(order, result.position)
        state = "FILLED" if result.status == "filled" else "PARTIALLY_FILLED"
        quality = {
            "slippage_points": slippage,
            "within_deviation": None
            if slippage is None
            else slippage <= order.deviation_points + 1e-9,
            "filled_share": round(volume / order.volume, 6)
            if isinstance(volume, int | float) and order.volume
            else None,
            "requested_price": order.expected_price or None,
            "fill_price": price,
        }
        record = self.ledger.transition(
            order.request_id,
            state,
            broker_order=result.order,
            broker_deal=result.deal,
            position_ticket=result.position,
            fill_price=price,
            filled_volume=volume,
            slippage_points=slippage,
            retcode=result.retcode,
            detail=json.dumps(
                {
                    "message": result.message[:300],
                    "protection": protection,
                    "execution_quality": quality,
                }
            ),
        )
        reasons = [
            f"the broker confirmed {volume} lots at {price}"
            + (" (partial fill)" if state == "PARTIALLY_FILLED" else "")
        ]
        if protection["status"] != "verified":
            reasons.append(
                "ALERT: the stop-loss/take-profit on the position could not be confirmed "
                f"({protection['detail']}). Check the position in MetaTrader 5 now."
            )
        if quality["within_deviation"] is False:
            reasons.append(
                f"ALERT: the fill slipped {slippage} points, beyond the accepted "
                f"{order.deviation_points} points."
            )
        out = _outcome(state, "broker", reasons, record=record, protection=protection)
        out["execution_quality"] = quality
        return out

    def _protection(self, order: BrokerOrder, ticket: int | None) -> dict[str, Any]:
        if ticket is None or self.adapter is None:
            return {"status": "unverified", "detail": "no position ticket reported"}
        try:
            self.broker_calls.append("position")
            position = self.adapter.position(ticket)
        except Exception as exc:  # noqa: BLE001
            return {
                "status": "unverified",
                "detail": f"position read failed ({type(exc).__name__})",
            }
        if not position:
            return {"status": "unverified", "detail": "the position was not found"}
        sl, tp = position.get("sl"), position.get("tp")
        tolerance = (order.point or 0) / 2 + 1e-12
        sl_ok = isinstance(sl, int | float) and sl > 0 and abs(sl - order.stop_loss) <= tolerance
        tp_ok = order.take_profit is None or (
            isinstance(tp, int | float) and abs(tp - order.take_profit) <= tolerance
        )
        if sl_ok and tp_ok:
            return {"status": "verified", "detail": f"SL {sl}, TP {tp} set at the broker"}
        return {
            "status": "mismatch",
            "detail": f"broker shows SL {sl} and TP {tp}; expected SL {order.stop_loss} and TP "
            f"{order.take_profit}",
        }


def _outcome(
    outcome: str,
    stage: str,
    reasons: list[str],
    blockers: list[dict[str, str]] | None = None,
    *,
    record: Mapping[str, Any] | None = None,
    protection: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {"outcome": outcome, "stage": stage, "reasons": reasons}
    out["status"] = LEDGER_STATUS.get(outcome, outcome)
    if blockers:
        out["blockers"] = blockers
    if record is not None:
        out["order"] = {
            k: record.get(k)
            for k in (
                "request_id",
                "state",
                "broker_symbol",
                "side",
                "volume",
                "stop_loss",
                "take_profit",
                "fill_price",
                "filled_volume",
                "slippage_points",
                "position_ticket",
                "retcode",
                "updated_at",
            )
        }
    if protection is not None:
        out["protection"] = dict(protection)
    # True: the broker received it. "unknown": it may have (UNCERTAIN). False: it did not.
    out["sent_to_broker"] = (
        True
        if outcome in ("FILLED", "PARTIALLY_FILLED", "REJECTED_BY_BROKER")
        else "unknown"
        if outcome == "UNCERTAIN"
        else False
    )
    return out
