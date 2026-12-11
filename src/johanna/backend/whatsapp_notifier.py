"""WhatsApp notifications (owner request 2026-12-11): price alerts and approved trade candidates.

- Each user saves their own phone (E.164) and CallMeBot API key on Profile & Security, and
  switches the two kinds on or off. Nothing is sent to anyone who has not done so.
- **Price alerts**: when an alert triggers (on the Alerts page, or in the background check) the
  owner of that alert gets one message.
- **Approved trade candidates**: when the Risk Engine returns APPROVED_FOR_MANUAL_REVIEW for a
  strategy candidate (never for the user's own manual orders), every subscribed user gets one
  message with the symbol, side, entry condition, stop loss, take profit and lot size. It is
  worded as *approved for manual review, not an order*: Johanna places no orders.
- **Background alert check** (owner decision 2026-12-11, notifications only): runs only while
  at least one user has WhatsApp price alerts switched on; it reads quotes and marks alerts
  triggered exactly as the Alerts page does. It never places, modifies or closes an order.
- One message per (event, user): a unique key, so repeated assessments of the same candle or
  restarts never send twice. Delivery runs on a worker thread; it never blocks a request and a
  failure never affects analysis, risk or the journal. Phone numbers and keys are never logged
  or returned in full.
"""

from __future__ import annotations

import hashlib
import logging
import queue
import sqlite3
import threading
from collections.abc import Callable, Mapping
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from johanna.integrations.whatsapp import (
    SETUP_URL,
    CallMeBotClient,
    masked_phone,
    normalise_phone,
    valid_key,
)

LOGGER = logging.getLogger(__name__)

APPROVED = "APPROVED_FOR_MANUAL_REVIEW"
ALERT_CHECK_SECONDS = 15.0
SEND_SPACING_SECONDS = 2.0  # CallMeBot is rate-limited; messages are spaced out

_SCHEMA = """
CREATE TABLE IF NOT EXISTS whatsapp_contact (
    user_id TEXT PRIMARY KEY,
    phone TEXT,
    apikey TEXT,
    price_alerts INTEGER NOT NULL DEFAULT 0,
    approved_trades INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS whatsapp_message (
    dedup_key TEXT NOT NULL,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('price_alert', 'approved_trade', 'test')),
    created_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'sent', 'failed')),
    error TEXT,
    sent_at TEXT,
    PRIMARY KEY (dedup_key, user_id)
);
"""


class WhatsAppSettingsError(ValueError):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _num(value: Any, digits: int = 5) -> str:
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "—"


def price_alert_text(alert: Mapping[str, Any]) -> str:
    condition = "at or above" if alert.get("condition") == "above" else "at or below"
    note = str(alert.get("note") or "").strip()
    return (
        f"Johanna price alert: {alert.get('symbol')} is {condition} {_num(alert.get('price'))}"
        f" (mid {_num(alert.get('triggered_price'))}) at {alert.get('triggered_at')}."
        + (f" Note: {note[:200]}" if note else "")
    )


def approved_trade_text(result: Mapping[str, Any]) -> str | None:
    proposal = result.get("proposal") or {}
    sizing = result.get("sizing") or {}
    volume = sizing.get("volume")
    if not proposal or not isinstance(volume, (int, float)) or volume <= 0:
        return None
    side = "BUY" if result.get("direction") == "bullish" else "SELL"
    strategy = (result.get("strategy_authorisation") or {}).get("strategy_id") or "strategy"
    symbol = result.get("broker_symbol") or result.get("symbol")
    rr = result.get("net_reward_risk") or result.get("gross_reward_risk")
    lines = [
        "Johanna: trade candidate APPROVED FOR MANUAL REVIEW (not an order; Johanna places"
        " no orders).",
        f"{symbol} {side} · {str(strategy).replace('_', ' ')} · {result.get('timeframe')}",
        f"Entry: {side} at market while the {proposal.get('entry_side')} is at or"
        f" {'below' if side == 'BUY' else 'above'} {_num(proposal.get('entry_price'))}",
        f"Stop loss: {_num(proposal.get('stop_loss'))}",
        f"Take profit: {_num(proposal.get('take_profit'))}",
        f"Lot size: {volume:g}",
    ]
    if isinstance(rr, (int, float)):
        lines.append(f"Reward:risk: {rr:.2f}")
    if proposal.get("valid_until_utc"):
        lines.append(f"Valid until: {proposal['valid_until_utc']}")
    return "\n".join(lines)


def _trade_key(result: Mapping[str, Any]) -> str:
    proposal = result.get("proposal") or {}
    parts = (
        result.get("broker_symbol") or result.get("symbol"),
        result.get("timeframe"),
        (result.get("strategy_authorisation") or {}).get("strategy_id"),
        result.get("direction"),
        proposal.get("valid_until_utc"),
        proposal.get("stop_loss"),
        proposal.get("take_profit"),
    )
    return "trade:" + hashlib.sha256(repr(parts).encode()).hexdigest()[:32]


class WhatsAppNotifier:
    def __init__(
        self,
        path: str | Path,
        *,
        client: CallMeBotClient | None = None,
        alerts: Callable[[], list[dict[str, Any]]] | None = None,
        clock: Callable[[], datetime] | None = None,
        audit: Callable[[Any, str, dict], None] | None = None,
        check_seconds: float = ALERT_CHECK_SECONDS,
        spacing_seconds: float = SEND_SPACING_SECONDS,
    ) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn:
            conn.executescript(_SCHEMA)
        self._client = client or CallMeBotClient()
        self._check_alerts = alerts  # returns newly triggered alert rows (with user_id)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._audit = audit
        self._check_seconds = check_seconds
        self._spacing = spacing_seconds
        self._queue: queue.Queue[tuple[str, str, str, str]] = queue.Queue()
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._monitor: threading.Thread | None = None
        self._stop = threading.Event()
        self._ensure_monitor()

    # ------------------------------------------------------------ storage
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _contact(self, user_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM whatsapp_contact WHERE user_id = ?", (user_id,)
            ).fetchone()
        return dict(row) if row else None

    def _subscribers(self, column: str) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"SELECT * FROM whatsapp_contact WHERE {column} = 1"  # noqa: S608 - fixed names
                " AND phone IS NOT NULL AND apikey IS NOT NULL"
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------ settings (own record only)
    def settings(self, user: Any) -> dict[str, Any]:
        contact = self._contact(user.id) or {}
        return {
            "phone": contact.get("phone"),
            "phone_masked": masked_phone(contact.get("phone")),
            "has_key": bool(contact.get("apikey")),
            "price_alerts": bool(contact.get("price_alerts")),
            "approved_trades": bool(contact.get("approved_trades")),
            "provider": "CallMeBot",
            "setup_url": SETUP_URL,
            "background_alert_check": self._monitor is not None and self._monitor.is_alive(),
            "note": "Your phone number and the message text pass through CallMeBot. Johanna "
            "never places orders; an approved candidate is for your manual review.",
        }

    def save_settings(self, user: Any, body: Any) -> dict[str, Any]:
        if not isinstance(body, Mapping):
            raise WhatsAppSettingsError("body", "send the settings as an object")
        current = self._contact(user.id) or {}
        phone = current.get("phone")
        if "phone" in body:
            raw = body.get("phone")
            if raw in (None, ""):
                phone = None
            else:
                phone = normalise_phone(raw)
                if phone is None:
                    raise WhatsAppSettingsError(
                        "phone", "enter the number with its country code, e.g. +27 82 123 4567"
                    )
        key = current.get("apikey")
        if body.get("apikey") not in (None, ""):  # empty keeps the saved key
            if not valid_key(body.get("apikey")):
                raise WhatsAppSettingsError("apikey", "the CallMeBot API key looks invalid")
            key = str(body["apikey"]).strip()
        if body.get("clear_key") is True:
            key = None
        flags = {}
        for name in ("price_alerts", "approved_trades"):
            value = body.get(name, bool(current.get(name)))
            if not isinstance(value, bool):
                raise WhatsAppSettingsError(name, f"{name} must be true or false")
            flags[name] = value
        if any(flags.values()) and not (phone and key):
            raise WhatsAppSettingsError(
                "phone", "save your phone number and CallMeBot API key before switching on"
            )
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO whatsapp_contact (user_id, phone, apikey, price_alerts,"
                " approved_trades, updated_at) VALUES (?,?,?,?,?,?)"
                " ON CONFLICT(user_id) DO UPDATE SET phone = excluded.phone,"
                " apikey = excluded.apikey, price_alerts = excluded.price_alerts,"
                " approved_trades = excluded.approved_trades, updated_at = excluded.updated_at",
                (
                    user.id,
                    phone,
                    key,
                    int(flags["price_alerts"]),
                    int(flags["approved_trades"]),
                    _iso(self._clock()),
                ),
            )
        if self._audit is not None:
            try:  # values are never copied into the audit
                self._audit(user, "WHATSAPP_SETTINGS_SAVED", {**flags, "phone_set": bool(phone),
                            "key_set": bool(key)})  # fmt: skip
            except Exception:  # noqa: BLE001
                LOGGER.exception("WhatsApp settings audit failed")
        self._ensure_monitor()
        return self.settings(user)

    def send_test(self, user: Any) -> dict[str, Any]:
        contact = self._contact(user.id) or {}
        if not (contact.get("phone") and contact.get("apikey")):
            raise WhatsAppSettingsError("phone", "save your phone number and API key first")
        ok, code = self._client.send(
            contact["phone"],
            contact["apikey"],
            "Johanna: WhatsApp notifications are set up. You will get the alerts you switched on.",
        )
        self._record(f"test:{_iso(self._clock())}", user.id, "test", "sent" if ok else "failed",
                     None if ok else code)  # fmt: skip
        return {"sent": ok, "result": code}

    # ------------------------------------------------------------ events
    def price_alerts_triggered(self, rows: list[Mapping[str, Any]]) -> None:
        """Called with newly triggered alert rows; never raises."""
        try:
            for row in rows:
                user_id = row.get("user_id")
                contact = self._contact(user_id) if user_id else None
                if not contact or not contact.get("price_alerts"):
                    continue
                self._enqueue(f"alert:{row.get('id')}", user_id, "price_alert",
                              price_alert_text(row))  # fmt: skip
        except Exception:  # noqa: BLE001
            LOGGER.exception("price alert notification failed")

    def risk_result(self, result: Mapping[str, Any]) -> None:
        """Called with every strategy Risk Engine result; only approvals are sent."""
        try:
            if result.get("status") != APPROVED or (result.get("proposal") or {}).get(
                "label", ""
            ).startswith("Your order"):
                return
            text = approved_trade_text(result)
            if text is None:
                return
            key = _trade_key(result)
            for contact in self._subscribers("approved_trades"):
                self._enqueue(key, contact["user_id"], "approved_trade", text)
        except Exception:  # noqa: BLE001
            LOGGER.exception("approved trade notification failed")

    # ------------------------------------------------------------ delivery
    def _record(self, key: str, user_id: str, kind: str, status: str, error: str | None) -> bool:
        """Insert or update one message row; False when the key was already used."""
        now = _iso(self._clock())
        with closing(self._connect()) as conn, conn:
            if status == "queued":
                cur = conn.execute(
                    "INSERT OR IGNORE INTO whatsapp_message (dedup_key, user_id, kind, created_at,"
                    " status) VALUES (?,?,?,?, 'queued')",
                    (key, user_id, kind, now),
                )
                return cur.rowcount == 1
            cur = conn.execute(
                "UPDATE whatsapp_message SET status = ?, error = ?, sent_at = ?"
                " WHERE dedup_key = ? AND user_id = ?",
                (status, error, now if status == "sent" else None, key, user_id),
            )
            if cur.rowcount == 0:
                conn.execute(
                    "INSERT OR IGNORE INTO whatsapp_message (dedup_key, user_id, kind,"
                    " created_at, status, error, sent_at) VALUES (?,?,?,?,?,?,?)",
                    (key, user_id, kind, now, status, error, now if status == "sent" else None),
                )
            return True

    def _enqueue(self, key: str, user_id: str, kind: str, text: str) -> None:
        if not self._record(key, user_id, kind, "queued", None):
            return  # already sent (or queued) once for this event and user
        self._queue.put((key, user_id, kind, text))
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(
                    target=self._deliver, name="whatsapp-delivery", daemon=True
                )
                self._worker.start()

    def _deliver(self) -> None:
        while not self._stop.is_set():
            try:
                key, user_id, kind, text = self._queue.get(timeout=5)
            except queue.Empty:
                return
            contact = self._contact(user_id) or {}
            if contact.get("phone") and contact.get("apikey"):
                ok, code = self._client.send(contact["phone"], contact["apikey"], text)
            else:
                ok, code = False, "no_contact"
            self._record(key, user_id, kind, "sent" if ok else "failed", None if ok else code)
            if not ok:
                LOGGER.warning("WhatsApp %s not delivered: %s", kind, code)
            self._stop.wait(self._spacing)

    def drain(self, timeout: float = 5.0) -> None:
        """Wait for queued messages (tests and orderly shutdown)."""
        worker = self._worker
        if worker is not None:
            worker.join(timeout)

    # ------------------------------------------------------------ background alert check
    def _ensure_monitor(self) -> None:
        if self._check_alerts is None or not self._subscribers("price_alerts"):
            return
        with self._lock:
            if self._monitor is not None and self._monitor.is_alive():
                return
            self._monitor = threading.Thread(
                target=self._watch_alerts, name="whatsapp-alert-check", daemon=True
            )
            self._monitor.start()

    def _watch_alerts(self) -> None:
        while not self._stop.wait(self._check_seconds):
            if not self._subscribers("price_alerts"):
                return  # nobody wants WhatsApp alerts any more: stop reading prices
            try:
                triggered = self._check_alerts() or []
            except Exception:  # noqa: BLE001 - no quote: try again next time
                LOGGER.exception("background alert check failed")
                continue
            if triggered:
                self.price_alerts_triggered(triggered)

    def stop(self) -> None:
        self._stop.set()
