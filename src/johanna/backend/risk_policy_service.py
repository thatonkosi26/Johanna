"""Owner risk policy and drawdown references for the Risk Engine (2026-12-10).

- ``policy()``: the ``ManualOrderPolicy`` from the owner's latest saved version (none saved, or
  unreadable: every decision open, so nothing can be approved).
- ``overall_reference()``: M-1 overall reference. ``fixed_amount``: the owner's amount.
  ``high_water_mark``: the highest verified equity observed for this account since the policy
  version was saved (append-only observations: a restart or reconnection never lowers it).
- ``daily_reference()``: the trading day's starting balance = verified balance now minus the
  broker-verified realised P&L since 00:00 SAST (derived from MT5 history, so it survives a
  restart). Any missing input: ``None`` (the Risk Engine check is unverified).
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from johanna.execution.broker_history import BrokerHistoryError
from johanna.persistence.risk_policy_store import (
    DAILY_REFERENCE,
    EMPTY,
    FIELDS,
    PolicyError,
    RiskPolicyStore,
    to_policy,
    validate,
)
from johanna.risk import guardrails as g
from johanna.risk.manual_order import DECISIONS, ManualOrderPolicy, open_decisions

LOGGER = logging.getLogger("johanna.risk_policy")


def _verified(field: Any) -> Any:
    if isinstance(field, dict) and field.get("status") == "verified":
        return field.get("value")
    return None


class RiskPolicyService:
    def __init__(
        self,
        store: RiskPolicyStore,
        account: Any,
        history: Any,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store
        self.account = account
        self.history = history
        self._clock = clock or (lambda: datetime.now(UTC))

    # ------------------------------------------------------------ policy
    def saved(self) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str | None]:
        """(policy, version row, error)."""
        try:
            row = self.store.latest()
        except Exception as exc:  # noqa: BLE001
            return None, None, f"the risk policy could not be read ({type(exc).__name__})"
        if row is None:
            return None, None, None
        try:
            return validate(row["policy"]), row, None
        except PolicyError as exc:
            return None, row, f"the saved risk policy is invalid ({exc})"

    def policy(self) -> ManualOrderPolicy:
        saved, _, error = self.saved()
        if error or saved is None:
            return ManualOrderPolicy()
        try:
            return to_policy(saved)
        except PolicyError:
            return ManualOrderPolicy()

    def open_decisions(self) -> list[str]:
        """Open decisions of the saved policy, without any MT5 read. Raises when the saved
        policy cannot be read or no longer validates (callers fail closed)."""
        _, _, error = self.saved()
        if error:
            raise RuntimeError(error)
        return open_decisions(self.policy())

    def save(self, actor: Any, body: Any) -> dict[str, Any]:
        if not isinstance(body, dict):
            raise PolicyError("the request must be an object")
        row = self.store.save(
            body.get("policy"),
            actor_id=str(getattr(actor, "id", "")),
            actor_username=str(getattr(actor, "username", "")),
            reason=body.get("reason", ""),
            at=self._clock().astimezone(UTC).isoformat(timespec="seconds"),
        )
        return {"saved": {k: row[k] for k in ("version", "saved_at", "fingerprint")}, **self.view()}

    # ------------------------------------------------------------ references
    def _live_account(self) -> tuple[dict[str, Any], dict[str, Any]] | None:
        summary = self.account.summary() or {}
        if summary.get("status") != "LIVE":
            return None
        return summary.get("account") or {}, summary.get("provenance") or {}

    @staticmethod
    def _account_key(provenance: dict[str, Any]) -> str | None:
        parts = [provenance.get(k) for k in ("company", "server", "account_type")]
        if not all(parts):
            return None
        return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()

    def overall_reference(self) -> float | None:
        saved, row, error = self.saved()
        if error or not saved or saved.get("overall_reference") is None:
            return None
        if saved["overall_reference"] == "fixed_amount":
            return saved["overall_reference_amount"]
        live = self._live_account()
        if live is None:
            return None
        fields, provenance = live
        key = self._account_key(provenance)
        equity = _verified(fields.get("equity"))
        if key is None or not isinstance(equity, int | float) or equity <= 0:
            return None
        now = self._clock().astimezone(UTC).isoformat(timespec="seconds")
        self.store.observe(key, now, float(equity))
        hwm = self.store.high_water_mark(key, str(row["saved_at"]) if row else "")
        return hwm["value"] if hwm else None

    def daily_reference(self) -> float | None:
        live = self._live_account()
        if live is None:
            return None
        balance = _verified(live[0].get("balance"))
        if not isinstance(balance, int | float) or balance <= 0:
            return None
        now = self._clock()
        try:
            period = self.history.period(g.day_start(now))
        except BrokerHistoryError:
            return None
        realised = sum(float(r.get("money") or 0.0) for r in period.get("realised") or [])
        start = float(balance) - realised
        return round(start, 2) if start > 0 else None

    # ------------------------------------------------------------ view
    def view(self) -> dict[str, Any]:
        saved, row, error = self.saved()
        policy = self.policy()
        return {
            "fields": list(FIELDS),
            "policy": saved or dict(EMPTY),
            "version": None
            if row is None
            else {
                k: row.get(k)
                for k in ("version", "saved_at", "actor_username", "reason", "fingerprint")
            },  # fmt: skip
            "error": error,
            "open_decisions": open_decisions(policy),
            "decisions": [dict(d) for d in DECISIONS],
            "daily_reference_method": DAILY_REFERENCE,
            "engine_policy": policy.view(),
            "history": [
                {
                    k: r.get(k)
                    for k in ("version", "saved_at", "actor_username", "reason", "fingerprint")
                }  # fmt: skip
                for r in self.store.history(20)
            ],
            "note": "Empty fields are open decisions: the Risk Engine blocks every manual order "
            "that depends on them. Johanna never fills them in.",
        }
