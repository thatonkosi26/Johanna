"""Broker-verified trade history from MT5 deal records (2026-12-10; read-only).

The owner approved importing the connected MT5 account's closed trades into the journal and
using them as the authoritative outcome source for the daily guardrails (decision recorded in
``docs/plans/2026-12-10_EDGEFLO_GAPS_IMPLEMENTATION.md``; it precedes the manual-trading
Milestone D identity confirmation by the owner's explicit choice).

- **Read-only.** Deals come from ``LiveMarketService.reconciliation_read`` (positions, pending
  orders and ``history_deals_get`` on the existing serialised MT5 worker). Nothing here can
  place, modify or close anything.
- **Privacy.** Broker tickets and position ids are replaced by HMAC references (a per-install
  key) before anything is stored, logged or shown. Comments, magic numbers, external ids and
  account identifiers are never copied. The account is keyed by a digest of the broker company,
  server and account type (the login is never read).
- **Truthful.** A position is "closed" only when its entry volume is fully matched by exit
  volume. Its result is the broker's own ``profit + swap + commission + fee`` summed over all of
  its deals (net realised, account currency). Partially closed and open positions are never
  reported as closed; non-trade deals (deposits, credits, corrections) are ignored and counted.
- **Store.** A separate SQLite file beside the workspace store (never ``data/`` and never the
  production journal). Closed positions are immutable: insert-or-ignore, append-only triggers.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

DEAL_BUY, DEAL_SELL = 0, 1
ENTRY_IN, ENTRY_OUT, ENTRY_INOUT, ENTRY_OUT_BY = 0, 1, 2, 3
VOLUME_EPSILON = 1e-9
DEFAULT_IMPORT_DAYS = 90
MAX_IMPORT_DAYS = 365
LIVE_CACHE = timedelta(seconds=15)
# A period view reads this much earlier history too, so a position opened before the period and
# closed inside it is still matched to its entry (and counted as closed in the period).
PERIOD_LOOKBACK = timedelta(days=35)


class BrokerHistoryError(RuntimeError):
    """The history could not be read; ``code`` is a stable identifier."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    value = float(value)
    return value if value == value and abs(value) != float("inf") else None


def _when(deal: Mapping[str, Any]) -> datetime | None:
    value = deal.get("time_utc")
    if isinstance(value, datetime):
        return value.astimezone(UTC)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
        except ValueError:
            return None
    return None


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat(timespec="seconds") if value else None


def _weighted(rows: Sequence[tuple[float, float]]) -> float | None:
    volume = sum(v for v, _ in rows)
    if volume <= 0:
        return None
    return sum(v * p for v, p in rows) / volume


def reconstruct(
    deals: Iterable[Mapping[str, Any]], reference: Callable[[Any], str]
) -> dict[str, Any]:
    """Closed positions, open entries and ignored deals from raw MT5 deals (pure).

    ``reference`` maps a broker position id to its HMAC reference. Returns ``closed`` (completed
    positions, oldest close first), ``entries`` (one per position: the first entry deal, for
    counting trades opened in a period, including positions still open) and ``ignored`` counts.
    """
    by_position: dict[Any, list[Mapping[str, Any]]] = {}
    realised: list[dict[str, Any]] = []
    ignored = {"non_trade": 0, "unreadable": 0}
    for deal in deals:
        if deal.get("type") not in (DEAL_BUY, DEAL_SELL):
            ignored["non_trade"] += 1
            continue
        position = deal.get("position_id")
        if position in (None, 0, "") or _when(deal) is None:
            ignored["unreadable"] += 1
            continue
        if _number(deal.get("volume")) is None or _number(deal.get("price")) is None:
            ignored["unreadable"] += 1
            continue
        by_position.setdefault(position, []).append(deal)
        # every trade deal's booked money (realised P&L, by deal time; the broker's own figures)
        realised.append(
            {
                "at": _iso(_when(deal)),
                "money": round(
                    sum(
                        _number(deal.get(k)) or 0.0 for k in ("profit", "swap", "commission", "fee")
                    ),
                    2,
                ),
            }
        )
    closed: list[dict[str, Any]] = []
    entries: list[dict[str, Any]] = []
    for position, items in by_position.items():
        items = sorted(items, key=lambda d: _when(d) or datetime.min.replace(tzinfo=UTC))
        ins = [d for d in items if d.get("entry") in (ENTRY_IN, ENTRY_INOUT)]
        outs = [d for d in items if d.get("entry") in (ENTRY_OUT, ENTRY_OUT_BY, ENTRY_INOUT)]
        ref = reference(position)
        if ins:
            first = ins[0]
            entries.append(
                {
                    "ref": ref,
                    "symbol": first.get("symbol"),
                    "side": "buy" if first.get("type") == DEAL_BUY else "sell",
                    "opened_at": _iso(_when(first)),
                    "_opened": _when(first),
                }
            )
        if not ins or not outs:
            continue
        in_volume = sum(float(d["volume"]) for d in ins)
        out_volume = sum(float(d["volume"]) for d in outs)
        if abs(in_volume - out_volume) > VOLUME_EPSILON * max(1.0, in_volume):
            continue  # partially closed: not a completed outcome
        money = [
            sum(_number(d.get(k)) or 0.0 for k in ("profit", "swap", "commission", "fee"))
            for d in items
        ]
        costs = sum(
            sum(_number(d.get(k)) or 0.0 for k in ("swap", "commission", "fee")) for d in items
        )
        net = round(sum(money), 2)
        first, last = ins[0], outs[-1]
        closed.append(
            {
                "ref": ref,
                "symbol": first.get("symbol"),
                "side": "buy" if first.get("type") == DEAL_BUY else "sell",
                "volume": round(in_volume, 8),
                "opened_at": _iso(_when(first)),
                "closed_at": _iso(_when(last)),
                "open_price": _weighted([(float(d["volume"]), float(d["price"])) for d in ins]),
                "close_price": _weighted([(float(d["volume"]), float(d["price"])) for d in outs]),
                "gross": round(net - costs, 2),
                "costs": round(costs, 2),
                "net": net,
                "deals": len(items),
                "verified": True,
                "completed": True,
            }
        )
    closed.sort(key=lambda p: p["closed_at"] or "")
    entries.sort(key=lambda e: e["opened_at"] or "")
    realised.sort(key=lambda r: r["at"] or "")
    return {"closed": closed, "entries": entries, "realised": realised, "ignored": ignored}


def account_key(identity: Mapping[str, Any] | None) -> str | None:
    """A digest of broker company, server and account type; ``None`` when not established."""
    identity = identity or {}
    parts = [identity.get(k) for k in ("company", "server", "account_type")]
    if not all(isinstance(p, str) and p.strip() for p in parts[:2]):
        return None
    text = "|".join(str(p or "").strip() for p in parts)
    return "acct-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS closed_position (
    account_key TEXT NOT NULL,
    ref TEXT NOT NULL,
    symbol TEXT,
    side TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    volume REAL NOT NULL,
    opened_at TEXT NOT NULL,
    closed_at TEXT NOT NULL,
    open_price REAL,
    close_price REAL,
    gross REAL NOT NULL,
    costs REAL NOT NULL,
    net REAL NOT NULL,
    currency TEXT,
    imported_at TEXT NOT NULL,
    PRIMARY KEY (account_key, ref)
);
CREATE INDEX IF NOT EXISTS closed_position_time ON closed_position (account_key, closed_at);
CREATE TRIGGER IF NOT EXISTS closed_position_no_update BEFORE UPDATE ON closed_position
BEGIN SELECT RAISE(ABORT, 'broker-verified positions are immutable'); END;
CREATE TRIGGER IF NOT EXISTS closed_position_no_delete BEFORE DELETE ON closed_position
BEGIN SELECT RAISE(ABORT, 'broker-verified positions are immutable'); END;
CREATE TABLE IF NOT EXISTS import_run (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    account_key TEXT,
    actor_username TEXT,
    from_utc TEXT NOT NULL,
    to_utc TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS import_run_no_update BEFORE UPDATE ON import_run
BEGIN SELECT RAISE(ABORT, 'import runs are append-only'); END;
CREATE TRIGGER IF NOT EXISTS import_run_no_delete BEFORE DELETE ON import_run
BEGIN SELECT RAISE(ABORT, 'import runs are append-only'); END;
"""


class BrokerHistoryStore:
    """Immutable broker-verified closed positions in their own SQLite file (lazy)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._key: bytes | None = None

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA)
        return conn

    def hmac_key(self) -> bytes:
        """The per-install reference key (created once, never shown)."""
        if self._key is not None:
            return self._key
        with self._lock, closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT value FROM meta WHERE key = 'ref_key'").fetchone()
            if row is None:
                value = secrets.token_hex(32)
                conn.execute("INSERT INTO meta VALUES ('ref_key', ?)", (value,))
            else:
                value = row["value"]
        self._key = bytes.fromhex(value)
        return self._key

    def reference(self, account: str, broker_id: Any) -> str:
        message = f"{account}|{broker_id}".encode()
        return "pos-" + hmac.new(self.hmac_key(), message, hashlib.sha256).hexdigest()[:20]

    def add_closed(
        self, account: str, rows: Sequence[Mapping[str, Any]], currency: str | None, at: str
    ) -> int:
        added = 0
        with self._lock, closing(self._connect()) as conn, conn:
            for p in rows:
                cursor = conn.execute(
                    "INSERT OR IGNORE INTO closed_position VALUES "
                    "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        account,
                        p["ref"],
                        p.get("symbol"),
                        p["side"],
                        p["volume"],
                        p["opened_at"],
                        p["closed_at"],
                        p.get("open_price"),
                        p.get("close_price"),
                        p["gross"],
                        p["costs"],
                        p["net"],
                        currency,
                        at,
                    ),
                )
                added += cursor.rowcount
        return added

    def record_run(self, **row: Any) -> None:
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO import_run (at, account_key, actor_username, from_utc, to_utc, "
                "status, detail) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    row["at"],
                    row.get("account_key"),
                    row.get("actor_username"),
                    row["from_utc"],
                    row["to_utc"],
                    row["status"],
                    json.dumps(row.get("detail") or {}, sort_keys=True),
                ),
            )

    def closed(
        self,
        account: str | None = None,
        *,
        since: str | None = None,
        until: str | None = None,
        limit: int = 2000,
    ) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        sql, args = "SELECT * FROM closed_position WHERE 1 = 1", []
        if account:
            sql += " AND account_key = ?"
            args.append(account)
        if since:
            sql += " AND closed_at >= ?"
            args.append(since)
        if until:
            sql += " AND closed_at < ?"
            args.append(until)
        sql += " ORDER BY closed_at DESC LIMIT ?"
        args.append(max(1, min(int(limit), 5000)))
        with closing(self._connect()) as conn:
            rows = conn.execute(sql, args).fetchall()
        return [{**dict(r), "source": "broker", "verified": True} for r in rows]

    def last_run(self) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM import_run ORDER BY seq DESC LIMIT 1").fetchone()
        if row is None:
            return None
        return {**dict(row), "detail": json.loads(row["detail"])}

    def accounts(self) -> list[str]:
        if not self.path.exists():
            return []
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT DISTINCT account_key FROM closed_position").fetchall()
        return [r["account_key"] for r in rows]


class BrokerHistoryService:
    """On-demand import and live period views over the connected MT5 account (read-only)."""

    def __init__(
        self,
        live_market: Any,
        store: BrokerHistoryStore,
        *,
        enabled: bool = True,
        currency: Callable[[], str | None] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.live_market = live_market
        self.store = store
        self.enabled = enabled is True
        self._currency = currency or (lambda: None)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._cache: dict[str, Any] | None = None
        self._lock = threading.Lock()
        self.reads = 0

    def _read(self, start: datetime, end: datetime) -> tuple[str, dict[str, Any]]:
        if not self.enabled:
            raise BrokerHistoryError(
                "IMPORT_DISABLED", "Broker history import is switched off in this installation."
            )
        reader = getattr(self.live_market, "reconciliation_read", None)
        if reader is None:
            raise BrokerHistoryError("NO_BROKER_CONNECTION", "No MT5 connection is configured.")
        self.reads += 1
        try:
            payload = reader(start, end)
        except Exception as exc:  # noqa: BLE001 - any read failure is "unavailable", never empty
            raise BrokerHistoryError(
                "HISTORY_UNAVAILABLE", f"The MT5 trade history could not be read ({exc})."
            ) from None
        account = account_key(payload.get("identity"))
        if account is None:
            raise BrokerHistoryError(
                "ACCOUNT_UNIDENTIFIED", "The connected MT5 account could not be identified."
            )
        value = payload.get("value") or {}
        if not isinstance(value.get("deals"), list):
            raise BrokerHistoryError("HISTORY_UNAVAILABLE", "MT5 returned no deal list.")
        return account, value

    def import_history(self, actor: Any = None, *, days: int = DEFAULT_IMPORT_DAYS) -> dict:
        """Import closed positions from the last ``days`` days (idempotent)."""
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_IMPORT_DAYS:
            raise BrokerHistoryError(
                "INVALID_PERIOD", f"days must be a whole number from 1 to {MAX_IMPORT_DAYS}"
            )
        now = self._clock()
        start = now - timedelta(days=days)
        at = _iso(now) or ""
        username = getattr(actor, "username", None)
        try:
            account, value = self._read(start, now)
        except BrokerHistoryError as exc:
            self.store.record_run(
                at=at,
                actor_username=username,
                from_utc=_iso(start),
                to_utc=at,
                status=exc.code,
                detail={"message": str(exc)},
            )
            raise
        result = reconstruct(value["deals"], lambda pid: self.store.reference(account, pid))
        added = self.store.add_closed(account, result["closed"], self._currency(), at)
        detail = {
            "closed_found": len(result["closed"]),
            "added": added,
            "already_imported": len(result["closed"]) - added,
            "open_or_partial": len(result["entries"]) - len(result["closed"]),
            "ignored": result["ignored"],
        }
        self.store.record_run(
            at=at,
            account_key=account,
            actor_username=username,
            from_utc=_iso(start),
            to_utc=at,
            status="OK",
            detail=detail,
        )
        return {"status": "OK", "account": account, "from_utc": _iso(start), "to_utc": at, **detail}

    def period(self, start: datetime) -> dict[str, Any]:
        """Live, broker-verified outcomes and entries since ``start`` (cached for 15 s).

        Raises ``BrokerHistoryError`` when the history cannot be read: callers treat that as
        unverified (never as "no trades")."""
        now = self._clock()
        with self._lock:
            cached = self._cache
            if (
                cached is not None
                and cached["start"] <= start
                and timedelta(0) <= now - cached["at"] <= LIVE_CACHE
            ):
                view = cached["view"]
            else:
                account, value = self._read(start - PERIOD_LOOKBACK, now)
                result = reconstruct(value["deals"], lambda pid: self.store.reference(account, pid))
                view = {"account": account, **result, "retrieved_at": _iso(now)}
                self._cache = {"start": start, "at": now, "view": view}
        iso = _iso(start) or ""
        return {
            **view,
            "closed": [p for p in view["closed"] if (p["closed_at"] or "") >= iso],
            "entries": [e for e in view["entries"] if (e["opened_at"] or "") >= iso],
            "realised": [r for r in view.get("realised", []) if (r["at"] or "") >= iso],
        }

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "mode": "on demand, read-only (history_deals_get on the existing MT5 worker)",
            "last_import": self.store.last_run(),
        }
