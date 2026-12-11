"""Manual trading service: validate, confirm, submit (Milestone A, manual real-account trading,
2026-12-10).

    validate  -> the Risk Engine's verdict on the user's exact order (v10 manual mode), plus
                 the gateway's blockers, in plain language. Never sends anything.
    confirm   -> re-validates; only an APPROVED order gets a confirmation, bound to the user,
                 the exact order and its fingerprint, valid for the owner-decided time (M-5).
    submit    -> re-validates the confirmed order IMMEDIATELY, consumes the confirmation only if
                 the fresh result has the same fingerprint, then hands a ManualAuthorisation to
                 the broker gateway -- which refuses everything until Milestone F.

The origin of every order here is ``manual`` (set by this service, never by the request). The
autonomy setting is not consulted: manual trading never needs autonomy, and autonomy never
removes the per-order confirmation.
"""

from __future__ import annotations

import logging
import secrets
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from johanna.execution.broker_gateway import (
    BrokerGateway,
    BrokerOrder,
    PositionRequest,
    issue_authorisation,
    issue_position_authorisation,
)
from johanna.execution.lifecycle import describe as describe_statuses
from johanna.execution.lifecycle import ledger_status, risk_status
from johanna.execution.manual_orders import (
    REQUEST_ID,
    ConfirmationBook,
    ConfirmationError,
    order_fingerprint,
)
from johanna.execution.position_rules import check_close, check_modification
from johanna.risk.manual_order import ManualOrderError, ManualOrderRequest, open_decisions

LOGGER = logging.getLogger("johanna.manual_trading")
APPROVED = "APPROVED_FOR_MANUAL_REVIEW"


class ManualTradingError(Exception):
    def __init__(self, code: str, status: int, message: str, detail: Any = None) -> None:
        super().__init__(message)
        self.code, self.status, self.message, self.detail = code, status, message, detail


# (headline, what the user can do) by (area, check id); then by category. The engine's own
# specific detail is always shown under the headline (never a generic message alone).
_BY_CHECK: dict[tuple[str, str], tuple[str, str]] = {
    ("data", "quote_fresh"): (
        "Order blocked: market data is stale. Waiting for a fresh quote.",
        "Validation repeats automatically when a fresh quote arrives.",
    ),
    ("data", "quote"): (
        "Order blocked: market data is stale. Waiting for a fresh quote.",
        "Validation repeats automatically when a fresh quote arrives.",
    ),
    ("data", "instrument_live"): (
        "Order blocked: the instrument's live specification is unavailable.",
        "Check that MetaTrader 5 is connected; validation repeats automatically.",
    ),
    ("manual", "permitted_volume"): (
        "Order blocked: your estimated risk exceeds the permitted limit.",
        "Reduce the volume to the permitted maximum shown, or move the stop-loss closer.",
    ),
    ("per_trade_risk", "limit"): (
        "Order blocked: your estimated risk exceeds the permitted limit.",
        "Reduce the volume or move the stop-loss closer.",
    ),
    ("per_trade_risk", "final_budget"): (
        "Order blocked: your estimated risk exceeds the permitted limit.",
        "Reduce the volume or move the stop-loss closer.",
    ),
    ("per_trade_risk", "volume_minimum"): (
        "Order blocked: even the smallest permitted volume would exceed your risk limit.",
        "Move the stop-loss closer to the entry.",
    ),
    ("manual", "spread"): (
        "Order blocked: the current spread exceeds the permitted threshold.",
        "Wait for the spread to narrow; validation repeats automatically.",
    ),
    ("construction", "stop_direction"): (
        "Order blocked: the stop-loss is invalid for this instrument.",
        "Place the stop-loss on the other side of the current price.",
    ),
    ("broker", "stops_level"): (
        "Order blocked: the stop-loss or take-profit is too close to the price.",
        "Move it further than the broker's minimum distance.",
    ),
    ("broker", "price_precision"): (
        "Order blocked: a price is not on this instrument's price grid.",
        "Use a price with the instrument's number of decimals.",
    ),
    ("construction", "take_profit"): (
        "Order blocked: a take-profit is required.",
        "Set a take-profit at least twice as far from the entry as the stop-loss.",
    ),
    ("construction", "target_direction"): (
        "Order blocked: the take-profit is on the wrong side of the entry.",
        "Place the take-profit beyond the entry in the direction of the trade.",
    ),
    ("construction", "reward_risk"): (
        "Order blocked: the potential reward is too small for the risk.",
        "Move the take-profit further away or the stop-loss closer (minimum 1:2).",
    ),
    ("manual", "volume_grid"): (
        "Order blocked: this volume is not permitted for the instrument.",
        "Choose a volume within the broker's minimum, maximum and step.",
    ),
    ("daily_risk", "allowance"): (
        "Order blocked: the daily loss limit has been reached.",
        "No further orders can be approved today.",
    ),
    ("daily_risk", "limit"): (
        "Order blocked: this order would exceed the daily loss limit.",
        "Reduce the volume or wait until tomorrow.",
    ),
    ("daily_risk", "final_limit"): (
        "Order blocked: this order would exceed the daily loss limit.",
        "Reduce the volume or wait until tomorrow.",
    ),
    ("manual", "drawdown"): (
        "Order blocked: this order could take the account past the drawdown limit.",
        "Reduce the volume or move the stop-loss closer.",
    ),
    ("manual", "drawdown_reference"): (
        "Order blocked: the drawdown reference is not available.",
        "The drawdown check needs its reference equity; contact your administrator.",
    ),
    ("broker", "account_trading"): (
        "Order blocked: the broker does not allow trading on this account now.",
        "Check the account in MetaTrader 5.",
    ),
    ("broker", "symbol_trade_mode"): (
        "Order blocked: the broker does not allow this trade on the instrument now.",
        "Check the instrument's trading session and permissions.",
    ),
}
_BY_CATEGORY: dict[str, tuple[str, str]] = {
    "COST_EVIDENCE": (
        "Order blocked: Johanna cannot verify the required trading costs.",
        "Approved cost evidence (commission, slippage, holding period) is required.",
    ),
    "BLOCKED_BY_COSTS": (
        "Order blocked: Johanna cannot verify the required trading costs.",
        "Approved cost evidence (commission, slippage, holding period) is required.",
    ),
    "COST_LIMIT": (
        "Order blocked: after trading costs the reward is too small for the risk.",
        "Move the take-profit further away or the stop-loss closer.",
    ),
    "OWNER_DECISION": (
        "Order blocked: a required owner decision is still open.",
        "The owner must make this decision before any manual order can be approved.",
    ),
    "MARGIN": (
        "Order blocked: available margin is insufficient.",
        "Reduce the volume.",
    ),
    "EXPOSURE": (
        "Order blocked: this order would exceed your open-position or currency exposure limits.",
        "Reduce the volume or close an existing position first.",
    ),
    "CORRELATION": (
        "Order blocked: this order would exceed the limit for closely related positions.",
        "Reduce the volume, or wait until correlation data is available.",
    ),
    "INPUT_UNAVAILABLE": (
        "Order blocked: required account or market information is unavailable.",
        "Check the MetaTrader 5 connection; validation repeats automatically.",
    ),
    "CALCULATION_INCOMPLETE": (
        "Order blocked: Johanna could not confirm the money at risk.",
        "Try again shortly; if it persists, contact your administrator.",
    ),
    "BROKER_SPECIFICATION": (
        "Order blocked: the instrument's broker specification could not be verified.",
        "Check the MetaTrader 5 connection; contact your administrator if it persists.",
    ),
    "RISK_LIMIT": (
        "Order blocked: your estimated risk exceeds the permitted limit.",
        "Reduce the volume or move the stop-loss closer.",
    ),
    "CONSTRUCTION": (
        "Order blocked: the order's prices are not valid.",
        "Check the stop-loss and take-profit.",
    ),
}


def blocking_messages(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every reason the Risk Engine did not approve, grouped under plain headlines."""
    grouped: dict[str, dict[str, Any]] = {}
    for kind in ("rejection_reasons", "unverified"):
        for item in result.get(kind) or []:
            key = (item.get("area"), item.get("id"))
            headline, action = _BY_CHECK.get(key) or _BY_CATEGORY.get(
                item.get("category") or "", ("Order blocked.", "")
            )
            entry = grouped.setdefault(
                headline,
                {"message": headline, "action": action, "details": [], "kind": kind},
            )
            if kind == "rejection_reasons":
                entry["kind"] = kind
            detail = str(item.get("reason") or "")
            if detail and detail not in entry["details"]:
                entry["details"].append(detail)
    return list(grouped.values())


class ManualTradingService:
    def __init__(
        self,
        application: Any,
        gateway: BrokerGateway,
        *,
        emergency_stop: Callable[[], bool],
        permission: Callable[[Any], Mapping[str, Any]] | None = None,
        audit: Callable[[Any, str, dict], None] | None = None,
        book: ConfirmationBook | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.application = application
        self.gateway = gateway
        self._emergency_stop = emergency_stop
        # Manual execution permission (explicit per-user grant, default absent) and the security
        # audit. Missing either one denies every confirmation and submission (fail closed).
        self._permission = permission
        self._audit = audit
        self._clock = clock or (lambda: datetime.now(UTC))
        self.book = book or ConfirmationBook(self._clock)
        # ref -> the raw broker position (ticket, symbol, side, volume, sl, tp); set by the
        # workspace (RiskOverviewService.raw_position). None: position actions are unavailable.
        self.position_lookup: Callable[[str], Mapping[str, Any] | None] | None = None

    # ------------------------------------------------------------ state
    def _risk(self) -> Any:
        return self.application.risk

    def _policy(self) -> Any:
        """The owner's current manual-order policy (as the Risk Engine reads it)."""
        risk = self._risk()
        current = getattr(risk, "current_manual_policy", None)
        return current() if callable(current) else risk.manual_policy

    def _connection_ok(self) -> bool:
        try:
            return self.application.live_market.status().get("state") == "connected"
        except Exception:  # noqa: BLE001 - unknown is not connected
            return False

    def _stop_engaged(self) -> bool:
        try:
            return bool(self._emergency_stop())
        except Exception:  # noqa: BLE001 - unknown: treat as engaged (fail closed)
            return True

    def permission(self, user: Any) -> dict[str, Any]:
        """The caller's manual execution permission, read fresh. Fails closed."""
        if self._permission is None:
            return {"permitted": False, "code": "PERMISSION_SERVICE_UNAVAILABLE"}
        try:
            state = dict(self._permission(user))
        except Exception:  # noqa: BLE001 - unknown is denied
            LOGGER.exception("manual execution permission check failed")
            return {"permitted": False, "code": "PERMISSION_CHECK_FAILED"}
        state["permitted"] = state.get("permitted") is True
        return state

    def _require_permission(self, user: Any, stage: str) -> dict[str, Any]:
        state = self.permission(user)
        if not state["permitted"]:
            self._record(user, "MANUAL_EXECUTION_REFUSED", {"stage": stage, "code": state["code"]})
            raise ManualTradingError(
                "MANUAL_EXECUTION_NOT_PERMITTED",
                403,
                "Order blocked: your account has not been given manual execution permission. "
                "What you can do: ask an administrator to grant it to your account.",
                {"code": state["code"]},
            )
        return state

    def _record(self, user: Any, action: str, detail: dict, *, required: bool = False) -> None:
        """Write to the security audit. ``required``: a failure refuses the operation."""
        try:
            if self._audit is None:
                raise RuntimeError("no audit sink")
            self._audit(user, action, detail)
        except Exception:  # noqa: BLE001
            LOGGER.exception("manual execution audit write failed (%s)", action)
            if required:
                raise ManualTradingError(
                    "AUDIT_UNAVAILABLE",
                    503,
                    "Order blocked: the submission could not be recorded in the audit trail, so "
                    "nothing was sent.",
                ) from None

    def status(self, user: Any = None) -> dict[str, Any]:
        policy = self._policy()
        stop = self._stop_engaged()
        connected = self._connection_ok()
        return {
            "gateway": self.gateway.status(),
            "blockers": self.gateway.blockers(emergency_stop=stop, connection_ok=connected),
            "open_owner_decisions": open_decisions(policy),
            "manual_policy": policy.view(),
            "emergency_stop": stop,
            "connection_ok": connected,
            "submission_available": not self.gateway.blockers(
                emergency_stop=stop, connection_ok=connected
            ),
            "origin": "manual",
            "autonomy_required": False,
            "manual_execution": self.permission(user)
            if user is not None
            else {"permitted": False, "code": "NO_USER"},
        }

    # ------------------------------------------------------------ parsing
    @staticmethod
    def _parse(body: Any) -> tuple[str, ManualOrderRequest]:
        if not isinstance(body, Mapping):
            raise ManualTradingError("INVALID_ORDER", 400, "the order must be an object")
        symbol = body.get("symbol")
        if not isinstance(symbol, str) or not symbol.strip():
            raise ManualTradingError("INVALID_ORDER", 400, "symbol is required")
        fields = {k: v for k, v in body.items() if k != "symbol"}
        try:
            return symbol.strip(), ManualOrderRequest.from_body(fields)
        except ManualOrderError as exc:
            raise ManualTradingError("INVALID_ORDER", 400, str(exc)) from None

    def _evaluate(
        self, symbol: str, order: ManualOrderRequest, *, fresh: bool = False
    ) -> dict[str, Any]:
        try:
            return self._risk().manual_order(symbol, order, fresh=fresh)
        except ValueError as exc:
            raise ManualTradingError("UNSUPPORTED_SYMBOL", 400, str(exc)) from None

    def _broker_order(self, request_id: str, result: Mapping[str, Any]) -> BrokerOrder | None:
        order = result.get("manual_order") or {}
        proposal = result.get("proposal") or {}
        deviation = self._policy().max_deviation_points
        point = proposal.get("point")
        if (
            not result.get("broker_symbol")
            or proposal.get("entry_price") is None
            or deviation is None
            or not isinstance(point, int | float)
            or point <= 0
        ):
            return None
        return BrokerOrder(
            request_id=request_id,
            broker_symbol=str(result["broker_symbol"]),
            side=order["side"],
            volume=float(order["volume"]),
            stop_loss=float(order["stop_loss"]),
            take_profit=None if order.get("take_profit") is None else float(order["take_profit"]),
            expected_price=float(proposal["entry_price"]),
            deviation_points=int(deviation),
            point=float(point),
        )

    def _view(self, symbol: str, result: dict[str, Any]) -> dict[str, Any]:
        stop, connected = self._stop_engaged(), self._connection_ok()
        gateway = self.gateway.blockers(emergency_stop=stop, connection_ok=connected)
        approved = result.get("status") == APPROVED
        preview = self._broker_order("0" * 32, result) if approved else None
        return {
            "symbol": symbol,
            "risk": result,
            "risk_status": result.get("status"),
            "lifecycle_status": risk_status(result),
            "eligible_for_confirmation": approved,
            "blocking": blocking_messages(result),
            "submission_blockers": gateway,
            "submission_available": approved and not gateway,
            "order_preview": preview.view() if preview else None,
            "note": "Validation never places an order. A confirmed order is re-validated "
            "immediately before it is sent.",
        }

    # ------------------------------------------------------------ actions
    def validate(self, user: Any, body: Any) -> dict[str, Any]:
        symbol, order = self._parse(body)
        return self._view(symbol, self._evaluate(symbol, order))

    def confirm(self, user: Any, body: Any) -> dict[str, Any]:
        symbol, order = self._parse(body)
        self._require_permission(user, "confirm")
        result = self._evaluate(symbol, order, fresh=True)
        view = self._view(symbol, result)
        if result.get("status") != APPROVED:
            raise ManualTradingError(
                "NOT_APPROVED", 409, "the Risk Engine does not approve this order", view
            )
        try:
            issued = self.book.issue(
                user_id=user.id,
                symbol=symbol,
                result=result,
                ttl_seconds=self._policy().confirmation_ttl_seconds,
            )
        except ConfirmationError as exc:
            raise ManualTradingError(exc.code, 409, str(exc), view) from None
        order_view = self._broker_order(issued["request_id"], result)
        view["confirmation"] = {
            "token": issued["token"],
            "request_id": issued["request_id"],
            "expires_at_utc": issued["expires_at_utc"],
            "order": order_view.view() if order_view else None,
            "fingerprint": issued["fingerprint"],
        }
        view["lifecycle_status"] = "APPROVED_FOR_CONFIRMATION"
        return view

    def submit(self, user: Any, body: Any) -> dict[str, Any]:
        if not isinstance(body, Mapping) or set(body) - {"token", "confirm"}:
            raise ManualTradingError("INVALID_SUBMISSION", 400, "send only the confirmation")
        if body.get("confirm") is not True:
            raise ManualTradingError(
                "NOT_CONFIRMED", 400, "the order must be explicitly confirmed (confirm: true)"
            )
        # The explicit manual execution permission is checked on EVERY submission, first.
        grant = self._require_permission(user, "submit")
        token = body.get("token")
        pending = self.book.peek(token, user_id=user.id)
        if pending is None:
            raise ManualTradingError(
                "CONFIRMATION_UNKNOWN", 409, "the confirmation is unknown, used or expired"
            )
        # Re-validate the confirmed order NOW (Risk Engine, fresh market and account data).
        order = ManualOrderRequest(**pending["order"])
        fresh = self._evaluate(pending["symbol"], order, fresh=True)
        try:
            item = self.book.consume(
                token,
                user_id=user.id,
                symbol=pending["symbol"],
                fresh_result=fresh,
                price_tolerance_points=self._policy().max_deviation_points,
            )
        except ConfirmationError as exc:
            raise ManualTradingError(
                exc.code, 409, str(exc), self._view(pending["symbol"], fresh)
            ) from None
        broker_order = self._broker_order(item.request_id, fresh)
        if broker_order is None:
            return {
                "outcome": "NOT_SENT",
                "stage": "service",
                "reasons": ["the validated order is incomplete (deviation or prices)"],
                "sent_to_broker": False,
            }
        # Recorded BEFORE anything can reach the gateway; if this cannot be written, refuse.
        self._record(
            user,
            "MANUAL_ORDER_SUBMISSION",
            {
                "request_id": item.request_id,
                "symbol": broker_order.broker_symbol,
                "side": broker_order.side,
                "volume": broker_order.volume,
                "permission": "GRANTED",
                "grant_seq": grant.get("grant_seq"),
            },
            required=True,
        )
        authorisation = issue_authorisation(
            user_id=user.id,
            order=broker_order,
            fingerprint=order_fingerprint(fresh),
            risk_status=str(fresh.get("status")),
            permission_grant_seq=grant.get("grant_seq"),
        )
        outcome = self.gateway.submit(
            authorisation,
            emergency_stop=self._stop_engaged(),
            connection_ok=self._connection_ok(),
        )
        outcome["request_id"] = item.request_id
        self._record(
            user,
            "MANUAL_ORDER_OUTCOME",
            {
                "request_id": item.request_id,
                "outcome": outcome.get("outcome"),
                "sent_to_broker": outcome.get("sent_to_broker"),
            },
        )
        LOGGER.info(
            "manual order %s %s %s: %s",
            broker_order.broker_symbol,
            broker_order.side,
            broker_order.volume,
            outcome["outcome"],
        )
        return outcome

    def order_status(self, user: Any, request_id: str) -> dict[str, Any]:
        if not isinstance(request_id, str) or not REQUEST_ID.match(request_id):
            raise ManualTradingError("INVALID_REQUEST_ID", 400, "invalid request id")
        record = self.gateway.ledger.get(request_id)
        admin = getattr(user, "role", None) == "ADMINISTRATOR"
        if record is None or (not admin and record.get("user_id") != str(user.id)):
            raise ManualTradingError("NOT_FOUND", 404, "no such order")
        return {
            "order": {k: v for k, v in record.items() if k not in ("user_id", "fingerprint")},
            "status": ledger_status(record),
            "events": self.gateway.ledger.events(request_id),
        }

    # ------------------------------------------------------------ history and reconciliation
    def orders(self, user: Any) -> dict[str, Any]:
        """The caller's manual orders (administrators: everyone's) with lifecycle status."""
        admin = getattr(user, "role", None) == "ADMINISTRATOR"
        rows = self.gateway.ledger.recent(None if admin else str(user.id))
        return {
            "orders": [
                {
                    **{k: v for k, v in r.items() if k not in ("user_id", "fingerprint")},
                    "status": ledger_status(r),
                }
                for r in rows
            ],
            "unresolved": self.gateway.unresolved_count() if self.gateway.ledger.opened else 0,
            "statuses": describe_statuses(),
        }

    def reconcile(self, user: Any) -> dict[str, Any]:
        """Explicit reconciliation (administrator): uncertain orders, pending position actions
        and filled positions against the broker. Never resends; read-only at the broker."""
        self._record(user, "MANUAL_RECONCILIATION_REQUESTED", {})
        orders = self.gateway.resume() if self.gateway.ledger.opened else []
        actions = [
            self.gateway.reconcile_action(a["request_id"])
            for a in (
                self.gateway.ledger.unresolved_actions() if self.gateway.ledger.opened else []
            )
        ]
        positions = self.gateway.reconcile_positions()
        return {"orders": orders, "position_actions": actions, "positions": positions}

    def resolve_uncertain(self, user: Any, request_id: str, body: Any) -> dict[str, Any]:
        if getattr(user, "role", None) != "ADMINISTRATOR":
            raise ManualTradingError("FORBIDDEN", 403, "Only the owner can resolve an order.")
        if not isinstance(request_id, str) or not REQUEST_ID.match(request_id):
            raise ManualTradingError("INVALID_REQUEST_ID", 400, "invalid request id")
        reason = (body or {}).get("reason") if isinstance(body, Mapping) else None
        self._record(user, "MANUAL_ORDER_RESOLUTION_REQUESTED", {"request_id": request_id},
                     required=True)  # fmt: skip
        return self.gateway.resolve_not_executed(
            request_id, actor=str(getattr(user, "username", user.id)), reason=str(reason or "")
        )

    # ------------------------------------------------------------ open positions
    def _position(self, ref: Any) -> Mapping[str, Any]:
        if self.position_lookup is None or not isinstance(ref, str) or len(ref) > 40:
            raise ManualTradingError("POSITION_UNAVAILABLE", 409, "open positions are unavailable")
        position = self.position_lookup(ref)
        if position is None:
            raise ManualTradingError("POSITION_NOT_FOUND", 404, "the position was not found")
        return position

    def _instrument_view(self, symbol: str) -> dict[str, Any]:
        account = getattr(self._risk(), "account", None)
        payload = account.instrument(symbol) if account is not None else None
        item = (payload or {}).get("instrument") or {}
        fields, quote = item.get("fields") or {}, item.get("quote") or {}

        def v(field: Any) -> Any:
            return field.get("value") if isinstance(field, dict) and field.get(
                "status") == "verified" else None  # fmt: skip

        live = quote.get("freshness") == "LIVE"
        return {
            "bid": v(quote.get("bid")) if live else None,
            "ask": v(quote.get("ask")) if live else None,
            "point": v(fields.get("point")),
            "tick_size": v(fields.get("tick_size")),
            "stops_level": v(fields.get("stops_level")),
            "freeze_level": v(fields.get("freeze_level")),
        }

    def _position_request(self, body: Any) -> tuple[PositionRequest, list[str]]:
        if not isinstance(body, Mapping):
            raise ManualTradingError("INVALID_REQUEST", 400, "the request must be an object")
        allowed = {"ref", "action", "stop_loss", "take_profit", "volume", "request_id", "confirm"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise ManualTradingError(
                "INVALID_REQUEST", 400, f"unknown fields: {', '.join(unknown)}"
            )
        action = body.get("action")
        if action not in ("modify", "close"):
            raise ManualTradingError("INVALID_REQUEST", 400, "action must be modify or close")
        position = self._position(body.get("ref"))
        if action == "modify":
            problems = check_modification(
                {"side": position.get("side"), "sl": position.get("sl"), "tp": position.get("tp")},
                self._instrument_view(str(position.get("symbol") or "")),
                stop_loss=body.get("stop_loss"),
                take_profit=body.get("take_profit"),
            )
        else:
            problems = check_close(
                position,
                ticket=position.get("ticket"),
                symbol=position.get("symbol"),
                side=position.get("side"),
                volume=body.get("volume"),
            )
        rid = body.get("request_id") or secrets.token_hex(16)
        if not isinstance(rid, str) or not REQUEST_ID.match(rid):
            raise ManualTradingError("INVALID_REQUEST_ID", 400, "invalid request id")
        deviation = self._policy().max_deviation_points
        if action == "close" and deviation is None:
            problems.append("the maximum accepted deviation has not been decided (M-3)")
        request = PositionRequest(
            request_id=rid,
            action=action,
            position_ticket=int(position.get("ticket") or 0),
            broker_symbol=str(position.get("symbol") or ""),
            side=str(position.get("side") or ""),
            volume=float(position.get("volume") or 0),
            stop_loss=body.get("stop_loss") if action == "modify" else None,
            take_profit=body.get("take_profit") if action == "modify" else None,
            deviation_points=int(deviation or 0),
        )
        return request, problems

    def validate_position(self, user: Any, body: Any) -> dict[str, Any]:
        request, problems = self._position_request(body)
        stop, connected = self._stop_engaged(), self._connection_ok()
        blockers = self.gateway.blockers(emergency_stop=stop, connection_ok=connected)
        return {
            "permitted_by_rules": not problems,
            "problems": problems,
            "submission_blockers": blockers,
            "submission_available": not problems and not blockers,
            "request": request.view(),
            "note": "Stop-losses can only be tightened, never removed or loosened. A close is "
            "confirmed only when the broker no longer shows the position.",
        }

    def change_position(self, user: Any, body: Any) -> dict[str, Any]:
        if not isinstance(body, Mapping) or body.get("confirm") is not True:
            raise ManualTradingError("NOT_CONFIRMED", 400, "the change must be confirmed")
        grant = self._require_permission(user, "position")
        request, problems = self._position_request(body)  # fresh read and fresh rule check
        if problems:
            raise ManualTradingError("NOT_PERMITTED", 409, "; ".join(problems))
        self._record(
            user,
            "MANUAL_POSITION_CHANGE",
            {"request_id": request.request_id, "action": request.action,
             "symbol": request.broker_symbol},
            required=True,
        )  # fmt: skip
        outcome = self.gateway.change_position(
            issue_position_authorisation(
                user_id=user.id, request=request, permission_grant_seq=grant.get("grant_seq")
            ),
            emergency_stop=self._stop_engaged(),
            connection_ok=self._connection_ok(),
        )
        outcome["request_id"] = request.request_id
        self._record(
            user,
            "MANUAL_POSITION_OUTCOME",
            {"request_id": request.request_id, "outcome": outcome.get("outcome")},
        )
        return outcome
