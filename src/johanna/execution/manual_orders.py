"""Manual orders: the validated-order fingerprint, single-use confirmations and the
idempotency ledger (Milestone A, manual real-account trading, 2026-12-10).

Nothing here talks to a broker. ``johanna.execution.broker_gateway`` is the only module that
can pass an order to a broker adapter, and it requires a confirmation consumed here.

- **Fingerprint.** A SHA-256 over every material parameter of the order *as the Risk Engine
  validated it*: account identity (hashed), broker symbol, side, volume, stop-loss,
  take-profit, bid, ask, spread, the result's status, volume, estimated and final loss, margin,
  the risk-policy, cost-terms and manual-policy fingerprints and the account's balance, equity
  and free margin. Any change gives a different fingerprint. It is recorded with the order.
- **Identity.** The part of the order that must never change between confirmation and
  submission: account identity, broker symbol, the exact order (side, volume, stop-loss,
  take-profit), direction, verdict, sized volume and the rule versions (risk policy, cost terms,
  manual policy).
- **Confirmation.** Issued only for an ``APPROVED_FOR_MANUAL_REVIEW`` result, bound to one
  user, valid for the owner-decided time (M-5; undecided: none is issued), and consumed at most
  once. At submission the order is re-validated by the Risk Engine on fresh data and must be
  approved again with the same identity. Market prices move between confirmation and
  submission, so the entry price may differ by at most the owner's accepted deviation (M-3,
  in points, the same slippage the broker order allows). With M-3 undecided the full
  fingerprint must match exactly (fail closed). Changed 2026-12-10 (R-8): the exact bid/ask
  binding refused nearly every live-market submission.
- **Ledger.** One row per ``request_id`` (unique), written *before* the broker is called, so a
  duplicate request never reaches the broker twice and an interrupted submission is found and
  reconciled after a restart. The SQLite file is opened lazily on the first write.
"""

from __future__ import annotations

import functools
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from johanna.execution.lifecycle import LEDGER_TRANSITIONS, UNRESOLVED

APPROVED = "APPROVED_FOR_MANUAL_REVIEW"
REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

# Ledger states and their valid transitions: ``johanna.execution.lifecycle`` (2026-12-10; the
# submission states are unchanged, the position states RECONCILIATION_REQUIRED and CLOSED and
# the owner-resolved NOT_EXECUTED were added). UNCERTAIN: the broker's answer is unknown; only
# reconciliation (or the owner, with broker evidence) may move it on -- never a resend.
STATES = tuple(LEDGER_TRANSITIONS)
# No transition leaves these states.
TERMINAL = frozenset(s for s, nxt in LEDGER_TRANSITIONS.items() if not nxt)


class ConfirmationError(Exception):
    """A confirmation is missing, expired, used, foreign or no longer matches the order."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _account_identity(result: Mapping[str, Any]) -> str | None:
    """A hash of the broker company, server and account type the result was evaluated
    against. The login is never read by the engine (by design); confirming the login is
    Milestone D, and the gateway refuses every submission until it is confirmed."""
    account = (result.get("provenance") or {}).get("account") or {}
    parts = [account.get(k) for k in ("company", "server", "account_type")]
    if not all(parts):
        return None
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()


def order_fingerprint(result: Mapping[str, Any]) -> str:
    """Fingerprint of a manual-order Risk Engine result (see module docstring)."""
    proposal = result.get("proposal") or {}
    sizing = result.get("sizing") or {}
    margin = result.get("margin") or {}
    material = {
        "account": _account_identity(result),
        "broker_symbol": result.get("broker_symbol"),
        "order": result.get("manual_order"),
        "direction": result.get("direction"),
        "bid": proposal.get("current_bid"),
        "ask": proposal.get("current_ask"),
        "entry": proposal.get("entry_price"),
        "stop_loss": proposal.get("stop_loss"),
        "take_profit": proposal.get("take_profit"),
        "spread_points": _spread(result),
        "status": result.get("status"),
        "volume": sizing.get("volume"),
        "estimated_loss": sizing.get("estimated_loss"),
        "final_loss": sizing.get("final_loss"),
        "margin": margin,
        "equity": sizing.get("equity"),
        "daily_risk": _daily_view(result.get("daily_risk")),
        "versions": result.get("versions"),
    }
    text = json.dumps(material, sort_keys=True, separators=(",", ":"), default=str)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def order_identity(result: Mapping[str, Any]) -> str:
    """What must be identical between confirmation and submission (see module docstring)."""
    material = {
        "account": _account_identity(result),
        "broker_symbol": result.get("broker_symbol"),
        "order": result.get("manual_order"),
        "direction": result.get("direction"),
        "status": result.get("status"),
        "volume": (result.get("sizing") or {}).get("volume"),
        "versions": result.get("versions"),
    }
    text = json.dumps(material, sort_keys=True, separators=(",", ":"), default=str)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _entry(result: Mapping[str, Any]) -> tuple[float | None, float | None]:
    proposal = result.get("proposal") or {}
    entry, point = proposal.get("entry_price"), proposal.get("point")
    ok = all(isinstance(v, int | float) and not isinstance(v, bool) for v in (entry, point))
    return (float(entry), float(point)) if ok and point > 0 else (None, None)


def _daily_view(daily: Any) -> Any:
    if not isinstance(daily, Mapping):
        return None
    return {k: daily.get(k) for k in sorted(daily) if not str(k).startswith("_")}


def _spread(result: Mapping[str, Any]) -> Any:
    for check in ((result.get("validations") or {}).get("manual") or {}).get("checks") or []:
        if check.get("id") == "spread":
            return check.get("detail")
    return None


@dataclass
class _Confirmation:
    token_hash: str
    user_id: str
    fingerprint: str
    symbol: str
    order: dict[str, Any]
    request_id: str
    issued_at: datetime
    expires_at: datetime
    identity: str = ""
    entry: float | None = None
    point: float | None = None
    used: bool = False


class ConfirmationBook:
    """Single-use, user-bound, fingerprint-bound confirmations (in memory: a restart voids
    every outstanding confirmation, which is the safe direction)."""

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))
        self._items: dict[str, _Confirmation] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def issue(
        self,
        *,
        user_id: str,
        symbol: str,
        result: Mapping[str, Any],
        ttl_seconds: float | None,
    ) -> dict[str, Any]:
        if result.get("mode") != "manual_order" or result.get("status") != APPROVED:
            raise ConfirmationError(
                "NOT_APPROVED", "only an order the Risk Engine approved can be confirmed"
            )
        if ttl_seconds is None:
            raise ConfirmationError(
                "CONFIRMATION_EXPIRY_UNDECIDED",
                "how long a confirmation stays valid has not been decided (decision M-5)",
            )
        now = self._clock()
        token = secrets.token_urlsafe(32)
        request_id = secrets.token_hex(16)  # the order's idempotency key (32 hex characters)
        item = _Confirmation(
            token_hash=self._hash(token),
            user_id=str(user_id),
            fingerprint=order_fingerprint(result),
            symbol=symbol,
            order=dict(result.get("manual_order") or {}),
            request_id=request_id,
            issued_at=now,
            expires_at=now + timedelta(seconds=float(ttl_seconds)),
            identity=order_identity(result),
            entry=_entry(result)[0],
            point=_entry(result)[1],
        )
        with self._lock:
            self._purge(now)
            self._items[item.token_hash] = item
        return {
            "token": token,
            "request_id": request_id,
            "fingerprint": item.fingerprint,
            "expires_at_utc": item.expires_at.isoformat(timespec="seconds"),
        }

    def consume(
        self,
        token: Any,
        *,
        user_id: str,
        symbol: str,
        fresh_result: Mapping[str, Any],
        price_tolerance_points: int | None = None,
    ) -> _Confirmation:
        """Use a confirmation for the freshly re-validated order. Raises on any mismatch; the
        confirmation is spent (or voided) either way, so it can never be replayed.

        ``price_tolerance_points``: the owner's accepted deviation (M-3). None: the full
        fingerprint must match exactly."""
        if not isinstance(token, str) or not token:
            raise ConfirmationError("CONFIRMATION_MISSING", "no confirmation was supplied")
        now = self._clock()
        with self._lock:
            self._purge(now)
            item = self._items.pop(self._hash(token), None)
        if item is None:
            raise ConfirmationError(
                "CONFIRMATION_UNKNOWN", "the confirmation is unknown, already used or expired"
            )
        if not hmac.compare_digest(item.user_id, str(user_id)):
            raise ConfirmationError(
                "CONFIRMATION_FOREIGN", "the confirmation belongs to someone else"
            )
        if now >= item.expires_at:
            raise ConfirmationError("CONFIRMATION_EXPIRED", "the confirmation has expired")
        if item.symbol != symbol or item.order != dict(fresh_result.get("manual_order") or {}):
            raise ConfirmationError(
                "CONFIRMATION_INVALIDATED", "the order changed after it was confirmed"
            )
        if fresh_result.get("status") != APPROVED:
            raise ConfirmationError(
                "CONFIRMATION_INVALIDATED",
                f"the Risk Engine no longer approves this order ({fresh_result.get('status')})",
            )
        if not hmac.compare_digest(item.identity, order_identity(fresh_result)):
            raise ConfirmationError(
                "CONFIRMATION_INVALIDATED",
                "the account, the sized volume or the risk rules changed since you confirmed; "
                "review the updated order and confirm again",
            )
        if not self._price_ok(item, fresh_result, price_tolerance_points):
            raise ConfirmationError(
                "CONFIRMATION_INVALIDATED",
                "the price moved more than the accepted deviation since you confirmed; review "
                "the updated order and confirm again",
            )
        item.used = True
        return item

    @staticmethod
    def _price_ok(item: _Confirmation, fresh: Mapping[str, Any], tolerance: int | None) -> bool:
        if tolerance is None or isinstance(tolerance, bool) or not isinstance(tolerance, int):
            return hmac.compare_digest(item.fingerprint, order_fingerprint(fresh))
        entry, point = _entry(fresh)
        if entry is None or item.entry is None or point != item.point or tolerance < 0:
            return False
        # Compared in whole points (rounded), so float noise never decides.
        return round(abs(entry - item.entry) / point) <= tolerance

    def peek(self, token: Any, *, user_id: str) -> dict[str, Any] | None:
        """The symbol and order a live confirmation was issued for (not consumed), so the
        caller can re-validate exactly that order before consuming it."""
        if not isinstance(token, str) or not token:
            return None
        with self._lock:
            self._purge(self._clock())
            item = self._items.get(self._hash(token))
        if item is None or not hmac.compare_digest(item.user_id, str(user_id)):
            return None
        return {"symbol": item.symbol, "order": dict(item.order), "request_id": item.request_id}

    def outstanding(self) -> int:
        with self._lock:
            self._purge(self._clock())
            return len(self._items)

    def _purge(self, now: datetime) -> None:
        for key in [k for k, v in self._items.items() if now >= v.expires_at]:
            del self._items[key]


class LedgerError(Exception):
    pass


_SCHEMA = """
CREATE TABLE IF NOT EXISTS manual_orders (
    request_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    origin TEXT NOT NULL CHECK (origin = 'manual'),
    broker_symbol TEXT NOT NULL,
    side TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    volume REAL NOT NULL CHECK (volume > 0),
    stop_loss REAL NOT NULL CHECK (stop_loss > 0),
    take_profit REAL,
    fingerprint TEXT NOT NULL,
    state TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    broker_order INTEGER,
    broker_deal INTEGER,
    position_ticket INTEGER,
    fill_price REAL,
    filled_volume REAL,
    slippage_points REAL,
    retcode INTEGER,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS manual_order_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL REFERENCES manual_orders(request_id),
    at TEXT NOT NULL,
    state TEXT NOT NULL,
    detail TEXT
);
CREATE TRIGGER IF NOT EXISTS manual_order_events_append_only
BEFORE UPDATE ON manual_order_events BEGIN SELECT RAISE(ABORT, 'append-only'); END;
CREATE TRIGGER IF NOT EXISTS manual_order_events_no_delete
BEFORE DELETE ON manual_order_events BEGIN SELECT RAISE(ABORT, 'append-only'); END;
CREATE TRIGGER IF NOT EXISTS manual_orders_no_delete
BEFORE DELETE ON manual_orders BEGIN SELECT RAISE(ABORT, 'orders are never deleted'); END;
CREATE TABLE IF NOT EXISTS position_actions (
    request_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('modify', 'close')),
    position_ticket INTEGER NOT NULL,
    broker_symbol TEXT NOT NULL,
    payload TEXT NOT NULL,
    state TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    retcode INTEGER,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS position_action_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL REFERENCES position_actions(request_id),
    at TEXT NOT NULL,
    state TEXT NOT NULL,
    detail TEXT
);
CREATE TRIGGER IF NOT EXISTS position_action_events_append_only
BEFORE UPDATE ON position_action_events BEGIN SELECT RAISE(ABORT, 'append-only'); END;
CREATE TRIGGER IF NOT EXISTS position_action_events_no_delete
BEFORE DELETE ON position_action_events BEGIN SELECT RAISE(ABORT, 'append-only'); END;
CREATE TRIGGER IF NOT EXISTS position_actions_no_delete
BEFORE DELETE ON position_actions BEGIN SELECT RAISE(ABORT, 'never deleted'); END;
"""

# Position actions (modify protection, close): PENDING -> SENT -> DONE | REJECTED_BY_BROKER |
# UNCERTAIN | RECONCILIATION_REQUIRED; UNCERTAIN/RECONCILIATION_REQUIRED -> DONE only when the
# broker's position confirms it. Never resent.
ACTION_TRANSITIONS: dict[str, frozenset[str]] = {
    "PENDING": frozenset({"SENT", "NOT_SENT"}),
    "SENT": frozenset({"DONE", "REJECTED_BY_BROKER", "UNCERTAIN", "RECONCILIATION_REQUIRED"}),
    "UNCERTAIN": frozenset({"DONE", "RECONCILIATION_REQUIRED"}),
    "RECONCILIATION_REQUIRED": frozenset({"DONE"}),
    "DONE": frozenset(),
    "REJECTED_BY_BROKER": frozenset(),
    "NOT_SENT": frozenset(),
}
ACTION_UNRESOLVED = frozenset({"PENDING", "SENT", "UNCERTAIN", "RECONCILIATION_REQUIRED"})


def _serialised(method):
    """Run a ledger read under the ledger lock (see ``_lock`` in ``__init__``)."""

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapper


class ManualOrderLedger:
    """Idempotency and lifecycle record of manual orders (opened lazily)."""

    def __init__(self, path: Path, clock: Callable[[], datetime] | None = None) -> None:
        self.path = Path(path)
        self._clock = clock or (lambda: datetime.now(UTC))
        # One connection is shared by every thread, so every use of it (reads included) holds
        # this lock. Reentrant: write paths call the read methods while holding it. Unserialised
        # reads during a write misuse the connection (sqlite3 InterfaceError) and made the
        # gateway's unresolved-order check fail closed for no real reason (2026-12-10).
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    @property
    def opened(self) -> bool:
        return self._conn is not None

    def _db(self) -> sqlite3.Connection:
        with self._lock:
            if self._conn is None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA foreign_keys=ON")
                conn.executescript(_SCHEMA)
                self._conn = conn
            return self._conn

    def _now(self) -> str:
        return self._clock().astimezone(UTC).isoformat(timespec="milliseconds")

    def begin(
        self,
        *,
        request_id: str,
        user_id: str,
        broker_symbol: str,
        order: Mapping[str, Any],
        fingerprint: str,
    ) -> tuple[bool, dict[str, Any]]:
        """Record a new request. ``(False, existing)`` when the id was already used (a
        duplicate: the caller must not contact the broker again)."""
        if not isinstance(request_id, str) or not REQUEST_ID.match(request_id):
            raise LedgerError("request_id must be 16-64 letters, digits, '-' or '_'")
        with self._lock:
            db = self._db()
            now = self._now()
            try:
                db.execute("BEGIN IMMEDIATE")
                existing = db.execute(
                    "SELECT * FROM manual_orders WHERE request_id = ?", (request_id,)
                ).fetchone()
                if existing is not None:
                    db.execute("COMMIT")
                    return False, dict(existing)
                db.execute(
                    "INSERT INTO manual_orders (request_id, user_id, origin, broker_symbol, side,"
                    " volume, stop_loss, take_profit, fingerprint, state, created_at, updated_at)"
                    " VALUES (?, ?, 'manual', ?, ?, ?, ?, ?, ?, 'PENDING', ?, ?)",
                    (
                        request_id,
                        str(user_id),
                        broker_symbol,
                        order["side"],
                        float(order["volume"]),
                        float(order["stop_loss"]),
                        None if order.get("take_profit") is None else float(order["take_profit"]),
                        fingerprint,
                        now,
                        now,
                    ),
                )
                db.execute(
                    "INSERT INTO manual_order_events (request_id, at, state, detail)"
                    " VALUES (?, ?, 'PENDING', NULL)",
                    (request_id, now),
                )
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise
            return True, self.get(request_id) or {}

    def transition(self, request_id: str, state: str, **fields: Any) -> dict[str, Any]:
        if state not in STATES:
            raise LedgerError(f"unknown state {state!r}")
        allowed = {
            "broker_order",
            "broker_deal",
            "position_ticket",
            "fill_price",
            "filled_volume",
            "slippage_points",
            "retcode",
            "detail",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise LedgerError(f"unknown fields {sorted(unknown)}")
        with self._lock:
            db = self._db()
            now = self._now()
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT state FROM manual_orders WHERE request_id = ?", (request_id,)
                ).fetchone()
                if row is None:
                    raise LedgerError("unknown request")
                if state not in LEDGER_TRANSITIONS[row["state"]]:
                    raise LedgerError(
                        f"request is {row['state']}; {state} is not a valid next state"
                    )
                # column names come only from the allow-list above (never from input)
                sets = "".join(f", {k} = ?" for k in fields)
                db.execute(
                    f"UPDATE manual_orders SET state = ?, updated_at = ?{sets}"
                    " WHERE request_id = ?",
                    (state, now, *fields.values(), request_id),
                )
                db.execute(
                    "INSERT INTO manual_order_events (request_id, at, state, detail)"
                    " VALUES (?, ?, ?, ?)",
                    (request_id, now, state, fields.get("detail")),
                )
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise
        return self.get(request_id) or {}

    @_serialised
    def get(self, request_id: str) -> dict[str, Any] | None:
        if not self.opened and not self.path.exists():
            return None
        row = (
            self._db()
            .execute("SELECT * FROM manual_orders WHERE request_id = ?", (request_id,))
            .fetchone()
        )
        return dict(row) if row else None

    def unresolved(self) -> list[dict[str, Any]]:
        """Requests whose true broker exposure is not established (PENDING, SENT, UNCERTAIN,
        RECONCILIATION_REQUIRED)."""
        return self.in_states(UNRESOLVED)

    @_serialised
    def in_states(self, states: frozenset[str] | set[str]) -> list[dict[str, Any]]:
        if not self.opened and not self.path.exists():
            return []
        ordered = sorted(states)
        marks = ", ".join("?" for _ in ordered)
        rows = (
            self._db()
            .execute(
                f"SELECT * FROM manual_orders WHERE state IN ({marks}) ORDER BY created_at",
                ordered,
            )
            .fetchall()
        )
        return [dict(r) for r in rows]

    @_serialised
    def recent(self, user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if not self.opened and not self.path.exists():
            return []
        sql, args = "SELECT * FROM manual_orders", []
        if user_id is not None:
            sql += " WHERE user_id = ?"
            args.append(str(user_id))
        sql += " ORDER BY created_at DESC LIMIT ?"
        args.append(max(1, min(int(limit), 500)))
        return [dict(r) for r in self._db().execute(sql, args).fetchall()]

    @_serialised
    def events(self, request_id: str) -> list[dict[str, Any]]:
        if not self.opened and not self.path.exists():
            return []
        rows = (
            self._db()
            .execute(
                "SELECT at, state, detail FROM manual_order_events"
                " WHERE request_id = ? ORDER BY id",
                (request_id,),
            )
            .fetchall()
        )
        return [dict(r) for r in rows]

    # ------------------------------------------------------------ position actions
    def begin_action(
        self,
        *,
        request_id: str,
        user_id: str,
        action: str,
        position_ticket: int,
        broker_symbol: str,
        payload: Mapping[str, Any],
    ) -> tuple[bool, dict[str, Any]]:
        if not isinstance(request_id, str) or not REQUEST_ID.match(request_id):
            raise LedgerError("request_id must be 16-64 letters, digits, '-' or '_'")
        with self._lock:
            db = self._db()
            now = self._now()
            db.execute("BEGIN IMMEDIATE")
            try:
                existing = db.execute(
                    "SELECT * FROM position_actions WHERE request_id = ?", (request_id,)
                ).fetchone()
                if existing is not None:
                    db.execute("COMMIT")
                    return False, dict(existing)
                db.execute(
                    "INSERT INTO position_actions (request_id, user_id, action, position_ticket,"
                    " broker_symbol, payload, state, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, 'PENDING', ?, ?)",
                    (
                        request_id,
                        str(user_id),
                        action,
                        int(position_ticket),
                        broker_symbol,
                        json.dumps(dict(payload), sort_keys=True),
                        now,
                        now,
                    ),
                )
                db.execute(
                    "INSERT INTO position_action_events (request_id, at, state) VALUES (?, ?, ?)",
                    (request_id, now, "PENDING"),
                )
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise
        return True, self.action(request_id) or {}

    def transition_action(
        self, request_id: str, state: str, *, retcode: int | None = None, detail: str | None = None
    ) -> dict[str, Any]:
        with self._lock:
            db = self._db()
            now = self._now()
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT state FROM position_actions WHERE request_id = ?", (request_id,)
                ).fetchone()
                if row is None:
                    raise LedgerError("unknown position action")
                if state not in ACTION_TRANSITIONS.get(row["state"], frozenset()):
                    raise LedgerError(
                        f"position action is {row['state']}; {state} is not a valid next state"
                    )
                db.execute(
                    "UPDATE position_actions SET state = ?, updated_at = ?, retcode = ?,"
                    " detail = ? WHERE request_id = ?",
                    (state, now, retcode, detail, request_id),
                )
                db.execute(
                    "INSERT INTO position_action_events (request_id, at, state, detail)"
                    " VALUES (?, ?, ?, ?)",
                    (request_id, now, state, detail),
                )
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise
        return self.action(request_id) or {}

    @_serialised
    def action(self, request_id: str) -> dict[str, Any] | None:
        if not self.opened and not self.path.exists():
            return None
        row = (
            self._db()
            .execute("SELECT * FROM position_actions WHERE request_id = ?", (request_id,))
            .fetchone()
        )
        if row is None:
            return None
        out = dict(row)
        out["payload"] = json.loads(out["payload"])
        return out

    @_serialised
    def unresolved_actions(self) -> list[dict[str, Any]]:
        if not self.opened and not self.path.exists():
            return []
        ordered = sorted(ACTION_UNRESOLVED)
        marks = ", ".join("?" for _ in ordered)
        rows = (
            self._db()
            .execute(
                f"SELECT * FROM position_actions WHERE state IN ({marks}) ORDER BY created_at",
                ordered,
            )
            .fetchall()
        )
        return [dict(r) for r in rows]

    @_serialised
    def action_events(self, request_id: str) -> list[dict[str, Any]]:
        if not self.opened and not self.path.exists():
            return []
        rows = (
            self._db()
            .execute(
                "SELECT at, state, detail FROM position_action_events WHERE request_id = ?"
                " ORDER BY id",
                (request_id,),
            )
            .fetchall()
        )
        return [dict(r) for r in rows]

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
