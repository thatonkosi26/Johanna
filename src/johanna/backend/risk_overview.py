"""Risk overview and open positions for the Trader (Risk Engine programme, 2026-12-10).

Read-only. Every figure comes from a live, verified MT5 read or from a Risk Engine input; a
figure that cannot be verified is shown as unavailable with the reason -- never as zero and
never as "safe". The overall verdict is ``clear`` only when every applicable check is clear.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from johanna.risk import guardrails as g


def _finite(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _verified(field: Any) -> Any:
    if isinstance(field, dict) and field.get("status") == "verified":
        return field.get("value")
    return None


class RiskOverviewService:
    def __init__(
        self,
        application: Any,
        *,
        guardrails: Any,
        risk_policy: Any,
        manual: Any,
        history: Any,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.application = application
        self.guardrails = guardrails
        self.risk_policy = risk_policy
        self.manual = manual
        self.history = history
        self._clock = clock or (lambda: datetime.now(UTC))

    # ------------------------------------------------------------ reads
    def _account(self) -> dict[str, Any]:
        account = getattr(self.application, "account", None)
        try:
            summary = account.summary() if account is not None else {}
        except Exception as exc:  # noqa: BLE001
            return {"status": "UNAVAILABLE", "reason": type(exc).__name__}
        fields = summary.get("account") or {}
        live = summary.get("status") == "LIVE"
        values = {
            k: (_verified(fields.get(k)) if live else None)
            for k in (
                "balance",
                "equity",
                "margin",
                "margin_free",
                "margin_level",
                "leverage",
                "currency",
                "trade_allowed",
            )  # fmt: skip
        }
        provenance = summary.get("provenance") or {}
        return {
            "status": summary.get("status") or "UNAVAILABLE",
            "reason": summary.get("message") or summary.get("reason"),
            "retrieved_at_utc": summary.get("retrieved_at_utc"),
            "broker": provenance.get("company") if live else None,
            "server": provenance.get("server") if live else None,
            "account_type": provenance.get("account_type") if live else None,
            **values,
        }

    def _exposure(self) -> dict[str, Any]:
        live = getattr(self.application, "live_market", None)
        if live is None or not hasattr(live, "exposure_read"):
            return {"status": "unavailable", "reason": "no MT5 connection is configured"}
        try:
            payload = live.exposure_read(g.day_start(self._clock()))
        except Exception as exc:  # noqa: BLE001
            return {"status": "unavailable", "reason": getattr(exc, "code", type(exc).__name__)}
        return {"status": "available", **(payload.get("value") or {})}

    def _ref(self, ticket: Any) -> str:
        try:
            return self.history.store.reference("positions", ticket)
        except Exception:  # noqa: BLE001
            return "pos-unavailable"

    def raw_position(self, ref: str) -> dict[str, Any] | None:
        """The broker position behind a reference (fresh read), for the manual service only."""
        exposure = self._exposure()
        if exposure["status"] != "available":
            return None
        for item in exposure.get("positions") or []:
            if self._ref(item.get("ticket")) == ref:
                return dict(item)
        return None

    def positions(self, user: Any = None) -> dict[str, Any]:
        exposure = self._exposure()
        if exposure["status"] != "available":
            return {"status": "unavailable", "reason": exposure.get("reason"), "positions": [],
                    "orders": []}  # fmt: skip
        out = []
        for item in exposure.get("positions") or []:
            risk = item.get("risk_to_stop") or {}
            sl, tp = item.get("sl") or 0, item.get("tp") or 0
            protection = "unprotected" if not sl else ("protected" if tp else "stop-loss only")
            out.append(
                {
                    "ref": self._ref(item.get("ticket")),
                    "symbol": item.get("symbol"),
                    "side": item.get("side"),
                    "volume": item.get("volume"),
                    "open_price": item.get("price_open"),
                    "current_price": item.get("price_current"),
                    "stop_loss": sl or None,
                    "take_profit": tp or None,
                    "floating": item.get("profit"),
                    "swap": item.get("swap"),
                    "risk_to_stop": risk.get("amount")
                    if risk.get("status") == "verified"
                    else None,
                    "risk_status": risk.get("status") or "unverified",
                    "protection": protection,
                    "origin": "Johanna manual order"
                    if str(item.get("comment") or "").startswith("JH-")
                    else "placed outside Johanna",
                    # Modification and closing go through the broker gateway, which is not
                    # activated (Milestone F): shown as unavailable, never as a dead button.
                    "modify_available": False,
                    "close_available": False,
                    "actions_note": "Changing or closing positions from Johanna needs real-account "
                    "activation (not activated). Use MetaTrader 5.",
                }
            )
        orders = [
            {
                "ref": self._ref(o.get("ticket")),
                "symbol": o.get("symbol"),
                "side": o.get("side"),
                "volume": o.get("volume_current"),
                "price": o.get("price_open"),
                "stop_loss": o.get("sl") or None,
                "take_profit": o.get("tp") or None,
                "risk_to_stop": (o.get("risk_to_stop") or {}).get("amount"),
                "risk_status": (o.get("risk_to_stop") or {}).get("status") or "unverified",
            }
            for o in exposure.get("orders") or []
        ]
        return {"status": "available", "positions": out, "orders": orders}

    # ------------------------------------------------------------ overview
    def overview(self, user: Any) -> dict[str, Any]:
        account = self._account()
        guard = self.guardrails.evaluate()
        policy_view = self.risk_policy.view()
        policy = self.risk_policy.policy()
        positions = self.positions(user)
        equity = account.get("equity")

        def drawdown(reference: Any, limit: Any, label: str) -> dict[str, Any]:
            if limit is None:
                return {"status": "not_decided", "label": label, "limit_pct": None,
                        "detail": "The owner has not set this limit (decision M-1)."}  # fmt: skip
            if not _finite(reference) or not _finite(equity):
                return {"status": "unverified", "label": label, "limit_pct": limit * 100,
                        "detail": "The reference or the equity is unavailable."}  # fmt: skip
            used = max(0.0, (reference - equity) / reference)
            return {
                "status": "breached" if used > limit else "within",
                "label": label,
                "reference": round(reference, 2),
                "current_pct": round(used * 100, 2),
                "limit_pct": round(limit * 100, 4),
                "remaining": round(max(0.0, reference * limit - (reference - equity)), 2),
            }

        try:
            daily_ref = self.risk_policy.daily_reference()
        except Exception:  # noqa: BLE001
            daily_ref = None
        try:
            overall_ref = self.risk_policy.overall_reference()
        except Exception:  # noqa: BLE001
            overall_ref = None
        daily = drawdown(
            daily_ref, policy.daily_drawdown.max_fraction if policy.daily_drawdown else None,
            "Daily drawdown",
        )  # fmt: skip
        overall = drawdown(
            overall_ref, policy.drawdown.max_fraction if policy.drawdown else None,
            "Overall drawdown",
        )  # fmt: skip
        open_risk = None
        if positions["status"] == "available":
            risks = [p["risk_to_stop"] for p in positions["positions"]]
            risks += [o["risk_to_stop"] for o in positions["orders"]]
            open_risk = round(sum(risks), 2) if all(_finite(r) for r in risks) else None
        margin_use = None
        if _finite(account.get("margin")) and _finite(equity) and equity > 0:
            margin_use = round(account["margin"] / equity * 100, 2)
        unprotected = [p for p in positions["positions"] if p["protection"] == "unprotected"]
        try:
            manual = self.manual.status(user)
        except Exception:  # noqa: BLE001
            manual = {}
        unresolved = (manual.get("gateway") or {}).get("unresolved_orders", 0)
        costs = self._costs()
        issues: list[dict[str, str]] = []

        def issue(level: str, title: str, detail: str) -> None:
            issues.append({"level": level, "title": title, "detail": detail})

        if account["status"] != "LIVE":
            why = account.get("reason") or "no connection"
            issue("blocked", "Account not verified",
                  f"Johanna cannot read your account right now ({why}).")  # fmt: skip
        for check in guard.get("blocking") or []:
            issue(
                "blocked" if check["status"] == "blocked" else "unverified",
                "Trading restricted" if check["status"] == "blocked" else "Cannot verify",
                f"{check['label']}: {check['detail']}",
            )
        for d in (daily, overall):
            if d["status"] == "breached":
                issue("blocked", f"{d['label']} limit reached",
                      f"{d['current_pct']}% used of {d['limit_pct']}%.")  # fmt: skip
        if unprotected:
            issue("danger", "Position without a stop-loss",
                  f"{len(unprotected)} open position(s) have no stop-loss. Protect them in "
                  "MetaTrader 5.")  # fmt: skip
        if unresolved:
            issue("danger", "Unresolved order",
                  f"{unresolved} order(s) have an unknown broker outcome. Check MetaTrader 5; "
                  "nothing will be resent.")  # fmt: skip
        if policy_view["open_decisions"]:
            issue("unverified", "Risk policy incomplete",
                  "Manual orders stay blocked until the owner sets: "
                  + ", ".join(policy_view["open_decisions"]) + ".")  # fmt: skip
        if costs["status"] != "verified":
            issue("unverified", "Trading costs not verified",
                  "Cost evidence is not approved (decision M-7): orders that depend on costs "
                  "are blocked.")  # fmt: skip
        if not (manual.get("manual_execution") or {}).get("permitted"):
            issue("info", "Manual execution not granted",
                  "An administrator has not granted you manual execution.")  # fmt: skip
        levels = {i["level"] for i in issues}
        if levels & {"blocked", "danger"}:
            verdict = "restricted"
        elif "unverified" in levels:
            verdict = "unverified"
        else:
            verdict = "clear"
        if verdict == "restricted":
            headline = next(i["title"] for i in issues if i["level"] in ("blocked", "danger"))
        elif verdict == "unverified":
            headline = "Some conditions cannot be verified"
        else:
            headline = "No restriction is active"
        return {
            "evaluated_at_utc": self._clock().astimezone(UTC).isoformat(timespec="seconds"),
            "verdict": verdict,
            "headline": headline,
            "issues": issues,
            "account": account,
            "drawdown": {"daily": daily, "overall": overall},
            "open_risk": open_risk,
            "open_risk_note": None
            if open_risk is not None
            else "The risk of one or more open positions or orders cannot be verified.",
            "margin_use_pct": margin_use,
            "positions": positions,
            "guardrails": guard,
            "policy": {
                "open_decisions": policy_view["open_decisions"],
                "version": policy_view["version"],
            },
            "costs": costs,
            "execution": {
                "permission": manual.get("manual_execution"),
                "gateway": manual.get("gateway"),
                "unresolved_orders": unresolved,
                "submission": "not activated",
            },
        }

    def _costs(self) -> dict[str, Any]:
        risk = getattr(self.application, "risk", None)
        try:
            _, source = risk.cost_snapshot()
        except Exception:  # noqa: BLE001
            return {"status": "unverified", "detail": "the cost source could not be read"}
        status = str((source or {}).get("status") or "unverified")
        return {
            "status": "verified" if status == "configured" else "unverified",
            "source": (source or {}).get("source"),
            "detail": status,
        }
