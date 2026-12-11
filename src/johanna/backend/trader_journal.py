"""Trader journal, performance and personal tools (EdgeFlo gap programme, 2026-12-10).

Everything here is the trader's own record or a read-only view of broker-verified history:

- **Trades**: closed positions imported from MT5 (``BrokerHistoryStore``; immutable, broker
  figures) with the trader's own annotations (emotions, notes, plan, followed-plan, mistakes,
  the risk amount they planned) and screenshots (PNG/JPEG only, at most 2 MB each).
- **Calendar** (day/week/month) and **performance** (period filter Day/Week/14D/30D; money,
  percent of the period's starting balance, or R where the trader recorded the risk). Profit
  factor = gross profit / gross loss; with no losing trade it is reported as not defined.
- **Plans**: results and compliance per trade plan, and one active plan per trader.
- **AI coach**: a weekly review and post-trade reflection questions through the existing Gemini
  assistant capability (redacted, schema-validated, labelled AI-generated). It never gives
  signals, entries or advice to trade. Unavailable: a labelled rule-based summary instead.
- **Notebook** templates, pins and search; **Sanctuary** focus sessions; **price alerts**
  (checked when the trader opens the alerts view; no scheduler, no background thread).

Own SQLite file (``trader_journal.sqlite3``) beside the workspace store: no change to any
existing table, never ``data/``, never the production journal.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import math
import secrets
import sqlite3
import threading
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from johanna.backend.workspace_services import WorkspaceError
from johanna.execution.broker_history import BrokerHistoryError

LOGGER = logging.getLogger("johanna.trader_journal")

SAST = ZoneInfo("Africa/Johannesburg")
EMOTIONS = (
    "calm", "confident", "focused", "patient", "anxious", "fearful", "greedy", "frustrated",
    "impatient", "overconfident", "bored", "revenge",
)  # fmt: skip
MISTAKES = (
    "no_plan", "moved_stop", "early_exit", "late_entry", "oversized", "chased", "ignored_news",
    "overtraded", "broke_rules",
)  # fmt: skip
PERIODS = {"day": 1, "week": 7, "14d": 14, "30d": 30}
UNITS = ("money", "percent", "r")
MAX_IMAGE = 2 * 1024 * 1024
MAX_IMAGES_PER_TRADE = 6
PNG, JPEG = b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"
ALERT_SYMBOLS = ("EURUSD", "GBPUSD", "USDJPY")
SESSION_KINDS = ("focus", "breathing", "review")
NOTE_TEMPLATES = (
    {
        "id": "pre-market",
        "kind": "NOTE",
        "title": "Pre-market plan",
        "body": "Market bias:\n\nKey levels:\n\nEvents today:\n\nWhat I will trade:\n\n"
        "What I will not trade:\n",
    },
    {
        "id": "trade-plan",
        "kind": "TRADE_PLAN",
        "title": "Trade plan",
        "body": "Setup:\n\nEntry condition:\n\nInvalidation:\n\nRisk per trade:\n\n"
        "Management rules:\n",
    },
    {
        "id": "post-trade",
        "kind": "REVIEW",
        "title": "Post-trade review",
        "body": "What happened:\n\nDid I follow my plan?\n\nWhat I felt:\n\n"
        "What I would repeat:\n\nWhat I would change:\n",
    },
    {
        "id": "weekly-review",
        "kind": "REVIEW",
        "title": "Weekly review",
        "body": "Results this week:\n\nBest decision:\n\nWorst decision:\n\nRule breaks:\n\n"
        "Focus for next week:\n",
    },
)
REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "strengths": {"type": "array", "items": {"type": "string"}},
        "improvements": {"type": "array", "items": {"type": "string"}},
        "questions": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "strengths", "improvements", "questions"],
}
REFLECTION_SCHEMA = {
    "type": "object",
    "properties": {"questions": {"type": "array", "items": {"type": "string"}}},
    "required": ["questions"],
}
COACH_SYSTEM = (
    "You are Johanna's trading-journal coach. You review the trader's own past, broker-verified "
    "results and journal notes to help them reflect on process and discipline. Never give trade "
    "signals, entries, exits, price predictions or advice to buy or sell anything; never claim "
    "certainty about markets. Use only the data provided; if something is not in the data, say "
    "so. Be concise, specific and kind. Answer in the requested JSON shape."
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS annotation (
    user_id TEXT NOT NULL,
    trade_ref TEXT NOT NULL,
    emotions TEXT NOT NULL DEFAULT '[]',
    mistakes TEXT NOT NULL DEFAULT '[]',
    note TEXT NOT NULL DEFAULT '',
    plan_id TEXT,
    followed_plan INTEGER,
    risk_amount REAL,
    rating INTEGER,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, trade_ref)
);
CREATE TABLE IF NOT EXISTS screenshot (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    trade_ref TEXT NOT NULL,
    mime TEXT NOT NULL CHECK (mime IN ('image/png', 'image/jpeg')),
    data BLOB NOT NULL,
    size INTEGER NOT NULL,
    caption TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS screenshot_trade ON screenshot (user_id, trade_ref);
CREATE TABLE IF NOT EXISTS coach_entry (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('weekly_review', 'reflection')),
    subject TEXT NOT NULL,
    created_at TEXT NOT NULL,
    ai_generated INTEGER NOT NULL,
    content TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS coach_entry_no_update BEFORE UPDATE ON coach_entry
BEGIN SELECT RAISE(ABORT, 'append-only'); END;
CREATE TABLE IF NOT EXISTS price_alert (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    condition TEXT NOT NULL CHECK (condition IN ('above', 'below')),
    price REAL NOT NULL CHECK (price > 0),
    note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (status IN ('active', 'triggered', 'cancelled')),
    created_at TEXT NOT NULL,
    triggered_at TEXT,
    triggered_price REAL
);
CREATE TABLE IF NOT EXISTS note_pin (
    user_id TEXT NOT NULL,
    note_id TEXT NOT NULL,
    pinned_at TEXT NOT NULL,
    PRIMARY KEY (user_id, note_id)
);
CREATE TABLE IF NOT EXISTS focus_session (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    planned_seconds INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    completed_seconds INTEGER,
    completed_at TEXT,
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS active_plan (
    user_id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL,
    set_at TEXT NOT NULL
);
"""


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _bad(field: str, message: str) -> WorkspaceError:
    return WorkspaceError("invalid_field", 400, f"{field}: {message}")


def _finite(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _tags(value: Any, allowed: tuple[str, ...], field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > len(allowed):
        raise _bad(field, "a list of known tags")
    out = []
    for item in value:
        if item not in allowed:
            raise _bad(field, f"unknown tag {item!r}")
        if item not in out:
            out.append(item)
    return out


def summarise(trades: Iterable[Mapping[str, Any]], *, start_balance: float | None = None):
    """Performance figures for closed trades (pure). Money figures are the broker's net
    results. ``percent`` needs the period's starting balance; ``r`` uses only trades with a
    recorded risk amount (and says how many)."""
    rows = [t for t in trades if _finite(t.get("net"))]
    wins = [float(t["net"]) for t in rows if t["net"] > 0]
    losses = [float(t["net"]) for t in rows if t["net"] < 0]
    gross_win, gross_loss = sum(wins), -sum(losses)
    net = round(sum(float(t["net"]) for t in rows), 2)
    streak = worst_streak = 0
    for t in sorted(rows, key=lambda t: t.get("closed_at") or ""):
        streak = streak + 1 if t["net"] < 0 else 0
        worst_streak = max(worst_streak, streak)
    with_r = [t for t in rows if _finite(t.get("risk_amount")) and t["risk_amount"] > 0]
    r_values = [float(t["net"]) / float(t["risk_amount"]) for t in with_r]
    curve, running = [], 0.0
    for t in sorted(rows, key=lambda t: t.get("closed_at") or ""):
        running += float(t["net"])
        curve.append({"at": t.get("closed_at"), "net": round(running, 2)})
    decided = len(wins) + len(losses)
    return {
        "trades": len(rows),
        "wins": len(wins),
        "losses": len(losses),
        "breakeven": len(rows) - decided,
        "win_rate": round(len(wins) / decided * 100, 1) if decided else None,
        "net": net,
        "gross_profit": round(gross_win, 2),
        "gross_loss": round(gross_loss, 2),
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else None,
        "profit_factor_note": None
        if gross_loss > 0
        else ("not defined: no losing trade" if wins else "not defined: no trades"),
        "average_win": round(gross_win / len(wins), 2) if wins else None,
        "average_loss": round(-gross_loss / len(losses), 2) if losses else None,
        "expectancy": round(net / len(rows), 2) if rows else None,
        "best": round(max(wins), 2) if wins else None,
        "worst": round(min(losses), 2) if losses else None,
        "max_consecutive_losses": worst_streak,
        "percent": round(net / start_balance * 100, 2)
        if _finite(start_balance) and (start_balance or 0) > 0
        else None,
        "r": {
            "total": round(sum(r_values), 2) if r_values else None,
            "average": round(sum(r_values) / len(r_values), 2) if r_values else None,
            "trades_with_risk": len(with_r),
            "trades_without_risk": len(rows) - len(with_r),
        },
        "equity_curve": curve,
    }


class TraderJournalStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA)
        return conn

    def rows(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with closing(self.connect()) as conn:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]

    def write(self, sql: str, args: tuple = ()) -> int:
        with self._lock, closing(self.connect()) as conn, conn:
            return conn.execute(sql, args).rowcount


class TraderJournalService:
    def __init__(
        self,
        store: TraderJournalStore,
        *,
        history: Any,
        notes: Any,
        application: Any,
        usage: Any = None,
        clock: Callable[[], datetime] | None = None,
        audit: Callable[[Any, str, dict], None] | None = None,
    ) -> None:
        self.store = store
        # Journal writes are recorded in the append-only security audit (2026-12-10): which
        # trade, which fields, when. Note text and images are never copied into the audit.
        self._audit_sink = audit
        self.history = history  # BrokerHistoryService
        self.notes = notes  # WorkspaceStore (notebook)
        self.application = application
        self.usage = usage  # AIUsageManager (optional)
        self._clock = clock or (lambda: datetime.now(UTC))
        # Called with newly triggered alert rows (WhatsApp notifications); never required.
        self.on_alert_triggered: Callable[[list[dict[str, Any]]], None] | None = None

    # ------------------------------------------------------------ helpers
    def _audit(self, user: Any, action: str, detail: dict[str, Any]) -> None:
        if self._audit_sink is None:
            return
        try:
            self._audit_sink(user, action, detail)
        except Exception:  # noqa: BLE001 - the write itself already succeeded
            LOGGER.exception("journal audit write failed (%s)", action)

    def _now(self) -> datetime:
        return self._clock()

    def _annotations(self, user_id: str) -> dict[str, dict[str, Any]]:
        out = {}
        for row in self.store.rows("SELECT * FROM annotation WHERE user_id = ?", (user_id,)):
            row["emotions"] = json.loads(row["emotions"])
            row["mistakes"] = json.loads(row["mistakes"])
            row["followed_plan"] = (
                None if row["followed_plan"] is None else bool(row["followed_plan"])
            )
            out[row["trade_ref"]] = row
        return out

    def _shots(self, user_id: str) -> dict[str, int]:
        counts: dict[str, int] = defaultdict(int)
        for row in self.store.rows(
            "SELECT trade_ref, COUNT(*) AS n FROM screenshot WHERE user_id = ? GROUP BY trade_ref",
            (user_id,),
        ):
            counts[row["trade_ref"]] = row["n"]
        return counts

    def _trades(self, user: Any, *, since: datetime | None = None, until: datetime | None = None):
        store = self.history.store
        rows = store.closed(
            since=_iso(since) if since else None, until=_iso(until) if until else None
        )
        notes = self._annotations(user.id)
        shots = self._shots(user.id)
        out = []
        for row in rows:
            ref = f"b:{row['ref']}"
            a = notes.get(ref) or {}
            out.append(
                {
                    "trade_ref": ref,
                    "symbol": row["symbol"],
                    "side": row["side"],
                    "volume": row["volume"],
                    "opened_at": row["opened_at"],
                    "closed_at": row["closed_at"],
                    "open_price": row["open_price"],
                    "close_price": row["close_price"],
                    "gross": row["gross"],
                    "costs": row["costs"],
                    "net": row["net"],
                    "currency": row["currency"],
                    "source": "MT5 (broker-verified)",
                    "emotions": a.get("emotions", []),
                    "mistakes": a.get("mistakes", []),
                    "note": a.get("note", ""),
                    "plan_id": a.get("plan_id"),
                    "followed_plan": a.get("followed_plan"),
                    "risk_amount": a.get("risk_amount"),
                    "rating": a.get("rating"),
                    "screenshots": shots.get(ref, 0),
                }
            )
        return out

    def _trade(self, user: Any, ref: str) -> dict[str, Any]:
        if not isinstance(ref, str) or not ref.startswith("b:pos-") or len(ref) > 40:
            raise WorkspaceError("not_found", 404, "No such trade.")
        for trade in self._trades(user):
            if trade["trade_ref"] == ref:
                return trade
        raise WorkspaceError("not_found", 404, "No such trade.")

    def _balance(self) -> float | None:
        account = getattr(self.application, "account", None)
        if account is None:
            return None
        try:
            summary = account.summary() or {}
        except Exception:  # noqa: BLE001
            return None
        if summary.get("status") != "LIVE":
            return None
        field = (summary.get("account") or {}).get("balance") or {}
        value = field.get("value") if field.get("status") == "verified" else None
        return float(value) if _finite(value) else None

    # ------------------------------------------------------------ trades and import
    def import_trades(self, user: Any, body: Mapping[str, Any]) -> dict[str, Any]:
        days = body.get("days", 90)
        try:
            result = self.history.import_history(user, days=days)
        except BrokerHistoryError as exc:
            raise WorkspaceError(exc.code.lower(), 409, str(exc)) from None
        return {"import": result, "status": self.history.status()}

    def trades(self, user: Any, query: Mapping[str, Any]) -> dict[str, Any]:
        since = _parse(query.get("since"))
        until = _parse(query.get("until"))
        rows = self._trades(user, since=since, until=until)
        return {
            "trades": rows,
            "import": self.history.status(),
            "emotions": list(EMOTIONS),
            "mistakes": list(MISTAKES),
            "note": "Closed positions imported from MT5 with the broker's own results "
            "(profit, swap, commission, fees). Open and partly closed positions are not listed.",
        }

    def annotate(self, user: Any, ref: str, body: Mapping[str, Any]) -> dict[str, Any]:
        self._trade(user, ref)
        allowed = {"emotions", "mistakes", "note", "plan_id", "followed_plan", "risk_amount",
                   "rating"}  # fmt: skip
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise _bad("annotation", f"unknown fields {', '.join(unknown)}")
        current = self._annotations(user.id).get(ref) or {}
        emotions = _tags(body.get("emotions", current.get("emotions")), EMOTIONS, "emotions")
        mistakes = _tags(body.get("mistakes", current.get("mistakes")), MISTAKES, "mistakes")
        note = body.get("note", current.get("note", ""))
        if not isinstance(note, str) or len(note) > 5000:
            raise _bad("note", "text of at most 5000 characters")
        plan_id = body.get("plan_id", current.get("plan_id"))
        if plan_id is not None:
            plan = self.notes.note(user.id, str(plan_id))
            if plan is None or plan.get("kind") != "TRADE_PLAN":
                raise _bad("plan_id", "not one of your trade plans")
        followed = body.get("followed_plan", current.get("followed_plan"))
        if followed not in (None, True, False):
            raise _bad("followed_plan", "true, false or empty")
        risk = body.get("risk_amount", current.get("risk_amount"))
        if risk is not None and (not _finite(risk) or risk <= 0 or risk > 1e9):
            raise _bad("risk_amount", "a positive amount (account currency)")
        rating = body.get("rating", current.get("rating"))
        if rating is not None and (
            isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5
        ):
            raise _bad("rating", "a whole number from 1 to 5")
        new_values = {
            "emotions": emotions, "mistakes": mistakes, "note": note.strip(), "plan_id": plan_id,
            "followed_plan": followed, "risk_amount": risk, "rating": rating,
        }  # fmt: skip
        changed = sorted(k for k, v in new_values.items() if current.get(k) != v)
        self.store.write(
            "INSERT INTO annotation (user_id, trade_ref, emotions, mistakes, note, plan_id,"
            " followed_plan, risk_amount, rating, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(user_id, trade_ref) DO UPDATE SET emotions=excluded.emotions,"
            " mistakes=excluded.mistakes, note=excluded.note, plan_id=excluded.plan_id,"
            " followed_plan=excluded.followed_plan, risk_amount=excluded.risk_amount,"
            " rating=excluded.rating, updated_at=excluded.updated_at",
            (
                user.id,
                ref,
                json.dumps(emotions),
                json.dumps(mistakes),
                note.strip(),
                plan_id,
                None if followed is None else int(followed),
                None if risk is None else float(risk),
                rating,
                _iso(self._now()),
            ),
        )
        self._audit(user, "JOURNAL_ANNOTATION_SAVED", {"trade_ref": ref, "fields": changed})
        return {"trade": self._trade(user, ref)}

    def add_screenshot(self, user: Any, ref: str, body: Mapping[str, Any]) -> dict[str, Any]:
        self._trade(user, ref)
        data = body.get("data")
        caption = body.get("caption") or ""
        if not isinstance(caption, str) or len(caption) > 200:
            raise _bad("caption", "at most 200 characters")
        if not isinstance(data, str) or len(data) > MAX_IMAGE * 4 // 3 + 100:
            raise _bad("data", "a base64 PNG or JPEG image of at most 2 MB")
        if data.startswith("data:"):
            data = data.split(",", 1)[-1]
        try:
            raw = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            raise _bad("data", "not valid base64") from None
        if raw.startswith(PNG):
            mime = "image/png"
        elif raw.startswith(JPEG):
            mime = "image/jpeg"
        else:
            raise _bad("data", "only PNG and JPEG images are accepted")
        if len(raw) > MAX_IMAGE:
            raise _bad("data", "the image is larger than 2 MB")
        existing = self.store.rows(
            "SELECT COUNT(*) AS n FROM screenshot WHERE user_id = ? AND trade_ref = ?",
            (user.id, ref),
        )
        if existing and existing[0]["n"] >= MAX_IMAGES_PER_TRADE:
            raise WorkspaceError("limit_reached", 409, "At most 6 screenshots per trade.")
        sid = secrets.token_hex(16)
        self.store.write(
            "INSERT INTO screenshot (id, user_id, trade_ref, mime, data, size, caption,"
            " created_at) VALUES (?,?,?,?,?,?,?,?)",
            (sid, user.id, ref, mime, raw, len(raw), caption.strip(), _iso(self._now())),
        )
        self._audit(
            user,
            "JOURNAL_SCREENSHOT_ADDED",
            {"trade_ref": ref, "screenshot": sid, "size": len(raw)},
        )
        return {"screenshot": {"id": sid, "mime": mime, "size": len(raw)}}

    def screenshots(self, user: Any, ref: str) -> dict[str, Any]:
        self._trade(user, ref)
        rows = self.store.rows(
            "SELECT id, mime, data, size, caption, created_at FROM screenshot"
            " WHERE user_id = ? AND trade_ref = ? ORDER BY created_at",
            (user.id, ref),
        )
        return {
            "screenshots": [
                {
                    **{k: r[k] for k in ("id", "mime", "size", "caption", "created_at")},
                    "data_url": f"data:{r['mime']};base64,"
                    + base64.b64encode(r["data"]).decode("ascii"),
                }
                for r in rows
            ]
        }

    def delete_screenshot(self, user: Any, sid: str) -> dict[str, Any]:
        removed = self.store.write(
            "DELETE FROM screenshot WHERE id = ? AND user_id = ?", (sid, user.id)
        )
        if not removed:
            raise WorkspaceError("not_found", 404, "No such screenshot.")
        self._audit(user, "JOURNAL_SCREENSHOT_DELETED", {"screenshot": sid})
        return {"deleted": True}

    # ------------------------------------------------------------ calendar and performance
    def calendar(self, user: Any, query: Mapping[str, Any]) -> dict[str, Any]:
        month = str(query.get("month") or "")
        now = self._now().astimezone(SAST)
        try:
            year, mon = (int(x) for x in month.split("-")) if month else (now.year, now.month)
            first = datetime(year, mon, 1, tzinfo=SAST)
        except ValueError:
            raise _bad("month", "YYYY-MM") from None
        nxt = datetime(year + (mon == 12), mon % 12 + 1, 1, tzinfo=SAST)
        trades = self._trades(user, since=first, until=nxt)
        days: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for t in trades:
            when = _parse(t["closed_at"])
            if when:
                days[when.astimezone(SAST).date().isoformat()].append(t)
        weeks: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for day, items in days.items():
            d = datetime.fromisoformat(day)
            monday = (d - timedelta(days=d.weekday())).date().isoformat()
            weeks[monday].extend(items)
        return {
            "month": f"{year:04d}-{mon:02d}",
            "time_zone": "Africa/Johannesburg (trading day starts 00:00 SAST)",
            "days": {
                day: {k: v for k, v in summarise(items).items() if k != "equity_curve"}
                for day, items in sorted(days.items())
            },
            "weeks": {
                week: {k: v for k, v in summarise(items).items() if k != "equity_curve"}
                for week, items in sorted(weeks.items())
            },
            "month_summary": {k: v for k, v in summarise(trades).items() if k != "equity_curve"},
        }

    def performance(self, user: Any, query: Mapping[str, Any]) -> dict[str, Any]:
        period = str(query.get("period") or "30d").lower()
        if period not in PERIODS:
            raise _bad("period", "day, week, 14d or 30d")
        now = self._now()
        if period == "day":
            start = now.astimezone(SAST).replace(hour=0, minute=0, second=0, microsecond=0)
        elif period == "week":
            local = now.astimezone(SAST).replace(hour=0, minute=0, second=0, microsecond=0)
            start = local - timedelta(days=local.weekday())
        else:
            start = now - timedelta(days=PERIODS[period])
        trades = self._trades(user, since=start)
        net = sum(float(t["net"]) for t in trades if _finite(t.get("net")))
        balance = self._balance()
        # the period's starting balance: today's balance less what was realised since (only
        # imported trades are known; the percentage says so)
        start_balance = balance - net if balance is not None else None
        stats = summarise(trades, start_balance=start_balance)
        return {
            "period": period,
            "from_utc": _iso(start),
            "to_utc": _iso(now),
            "units": list(UNITS),
            "stats": stats,
            "start_balance": round(start_balance, 2) if start_balance is not None else None,
            "percent_note": None
            if start_balance is not None
            else "Percent needs a live, verified balance from MT5.",
            "r_note": "R uses only trades where you recorded the planned risk amount.",
            "currency": next((t["currency"] for t in trades if t.get("currency")), None),
            "import": self.history.status(),
            # Manual vs automated (2026-12-10). Automatic execution does not exist in this
            # version: the order ledger only accepts origin 'manual' and every agent plan is
            # refused at the execution boundary. So every trade here was placed by a person, and
            # the automated figures are zero by construction -- stated, never estimated.
            "by_origin": {
                "manual": {"trades": stats.get("trades", len(trades)), "net": stats.get("net")},
                "automated": {
                    "trades": 0,
                    "available": False,
                    "note": "Johanna has never placed a trade by itself: automatic trading is not "
                    "available in this version, so every result here is a manual trade.",
                },
            },
        }

    # ------------------------------------------------------------ plans
    def plans(self, user: Any) -> dict[str, Any]:
        plans = [n for n in self.notes.notes(user.id, kind="TRADE_PLAN")]
        trades = self._trades(user)
        active = self.store.rows("SELECT plan_id, set_at FROM active_plan WHERE user_id = ?",
                                 (user.id,))  # fmt: skip
        active_id = active[0]["plan_id"] if active else None
        out = []
        for plan in plans:
            linked = [t for t in trades if t.get("plan_id") == plan["id"]]
            judged = [t for t in linked if t.get("followed_plan") is not None]
            stats = {k: v for k, v in summarise(linked).items() if k != "equity_curve"}
            out.append(
                {
                    "id": plan["id"],
                    "title": plan["title"],
                    "status": plan.get("status"),
                    "symbol": plan.get("symbol"),
                    "active": plan["id"] == active_id,
                    "stats": stats,
                    "compliance": round(
                        sum(1 for t in judged if t["followed_plan"]) / len(judged) * 100, 1
                    )
                    if judged
                    else None,
                    "compliance_trades": len(judged),
                }
            )
        return {"plans": out, "active_plan_id": active_id}

    def set_active_plan(self, user: Any, body: Mapping[str, Any]) -> dict[str, Any]:
        plan_id = body.get("plan_id")
        if plan_id is None:
            self.store.write("DELETE FROM active_plan WHERE user_id = ?", (user.id,))
            return self.active_plan(user)
        plan = self.notes.note(user.id, str(plan_id))
        if plan is None or plan.get("kind") != "TRADE_PLAN":
            raise _bad("plan_id", "not one of your trade plans")
        if plan.get("status") in ("DONE", "ARCHIVED"):
            raise _bad("plan_id", "a finished or archived plan cannot be active")
        self.store.write(
            "INSERT INTO active_plan (user_id, plan_id, set_at) VALUES (?,?,?) ON CONFLICT"
            "(user_id) DO UPDATE SET plan_id=excluded.plan_id, set_at=excluded.set_at",
            (user.id, plan["id"], _iso(self._now())),
        )
        return self.active_plan(user)

    def active_plan(self, user: Any) -> dict[str, Any]:
        rows = self.store.rows("SELECT plan_id, set_at FROM active_plan WHERE user_id = ?",
                               (user.id,))  # fmt: skip
        if not rows:
            return {"plan": None}
        plan = self.notes.note(user.id, rows[0]["plan_id"])
        if plan is None or plan.get("status") in ("DONE", "ARCHIVED"):
            return {"plan": None}
        return {
            "plan": {
                k: plan.get(k)
                for k in ("id", "title", "symbol", "direction", "plan", "body", "status")
            },  # fmt: skip
            "set_at": rows[0]["set_at"],
        }

    # ------------------------------------------------------------ AI coach
    def _coach(self, user: Any, kind: str, subject: str, payload: dict, schema: dict,
               fallback: dict) -> dict[str, Any]:  # fmt: skip
        content, ai, status = fallback, False, "fallback"
        message = None
        if self.usage is not None:
            state = self.usage.capability_state("assistant")
            if state.get("state") == "ENABLED":
                from johanna.intelligence.ai.context import redact
                from johanna.intelligence.ai.provider import ProviderError

                try:
                    result = self.usage.call(
                        "assistant",
                        user_id=user.id,
                        system=COACH_SYSTEM,
                        user=redact(json.dumps(payload, default=str)),
                        schema=schema,
                    )
                    parsed = json.loads(result.text)
                    content = _clean_coach(parsed, schema)
                    ai, status = True, "ok"
                except ProviderError as exc:
                    message = f"The AI coach is unavailable ({exc.message}); a summary is shown."
                except (ValueError, TypeError):
                    message = "The AI answer was not usable; a summary is shown."
            else:
                message = f"The AI coach is unavailable: {state.get('reason')}"
        else:
            message = "The AI coach is not configured; a summary is shown."
        entry_id = secrets.token_hex(16)
        at = _iso(self._now())
        self.store.write(
            "INSERT INTO coach_entry (id, user_id, kind, subject, created_at, ai_generated,"
            " content) VALUES (?,?,?,?,?,?,?)",
            (entry_id, user.id, kind, subject, at, int(ai), json.dumps(content)),
        )
        return {
            "id": entry_id,
            "kind": kind,
            "subject": subject,
            "created_at": at,
            "ai_generated": ai,
            "status": status,
            "label": "AI-generated reflection, not trading advice" if ai else "Rule-based summary",
            "message": message,
            "content": content,
        }

    def weekly_review(self, user: Any, body: Mapping[str, Any]) -> dict[str, Any]:
        now = self._now().astimezone(SAST).replace(hour=0, minute=0, second=0, microsecond=0)
        start = now - timedelta(days=now.weekday())
        if body.get("week") == "previous":
            start -= timedelta(days=7)
        end = start + timedelta(days=7)
        trades = self._trades(user, since=start, until=end)
        stats = {k: v for k, v in summarise(trades).items() if k != "equity_curve"}
        emotions: dict[str, int] = defaultdict(int)
        mistakes: dict[str, int] = defaultdict(int)
        for t in trades:
            for e in t["emotions"]:
                emotions[e] += 1
            for m in t["mistakes"]:
                mistakes[m] += 1
        payload = {
            "week_start": start.date().isoformat(),
            "results": stats,
            "emotion_tags": dict(emotions),
            "mistake_tags": dict(mistakes),
            "trades": [
                {k: t[k] for k in ("symbol", "side", "net", "closed_at", "followed_plan", "note")}
                for t in trades[:50]
            ],
            "task": "Write a weekly review: summary, strengths, improvements, and 3 reflection "
            "questions for next week. Process and discipline only.",
        }
        fallback = _rule_review(stats, emotions, mistakes)
        return self._coach(user, "weekly_review", start.date().isoformat(), payload,
                           REVIEW_SCHEMA, fallback)  # fmt: skip

    def reflect(self, user: Any, ref: str) -> dict[str, Any]:
        trade = self._trade(user, ref)
        payload = {
            "trade": {k: trade[k] for k in ("symbol", "side", "net", "opened_at", "closed_at",
                                            "emotions", "mistakes", "note", "followed_plan")},
            "task": "Ask 3 to 5 short reflection questions about this trade's process.",
        }  # fmt: skip
        fallback = {"questions": _rule_questions(trade)}
        return self._coach(user, "reflection", ref, payload, REFLECTION_SCHEMA, fallback)

    def coach_history(self, user: Any) -> dict[str, Any]:
        rows = self.store.rows(
            "SELECT * FROM coach_entry WHERE user_id = ? ORDER BY created_at DESC LIMIT 30",
            (user.id,),
        )
        return {
            "entries": [
                {**{k: r[k] for k in ("id", "kind", "subject", "created_at")},
                 "ai_generated": bool(r["ai_generated"]), "content": json.loads(r["content"])}
                for r in rows
            ]
        }  # fmt: skip

    # ------------------------------------------------------------ notebook extras
    def templates(self, user: Any) -> dict[str, Any]:
        return {"templates": [dict(t) for t in NOTE_TEMPLATES]}

    def pins(self, user: Any) -> list[str]:
        return [
            r["note_id"]
            for r in self.store.rows(
                "SELECT note_id FROM note_pin WHERE user_id = ? ORDER BY pinned_at DESC",
                (user.id,),
            )
        ]

    def pin(self, user: Any, note_id: str, body: Mapping[str, Any]) -> dict[str, Any]:
        if self.notes.note(user.id, note_id) is None:
            raise WorkspaceError("not_found", 404, "No such note.")
        if body.get("pinned") is False:
            self.store.write("DELETE FROM note_pin WHERE user_id = ? AND note_id = ?",
                             (user.id, note_id))  # fmt: skip
        else:
            self.store.write(
                "INSERT OR IGNORE INTO note_pin (user_id, note_id, pinned_at) VALUES (?,?,?)",
                (user.id, note_id, _iso(self._now())),
            )
        return {"pins": self.pins(user)}

    def search(self, user: Any, query: Mapping[str, Any]) -> dict[str, Any]:
        text = str(query.get("q") or "").strip().lower()
        if len(text) > 100:
            raise _bad("q", "at most 100 characters")
        pins = self.pins(user)
        notes = self.notes.notes(user.id)
        if text:
            notes = [
                n
                for n in notes
                if text in (n.get("title") or "").lower()
                or text in (n.get("body") or "").lower()
                or any(text in str(t).lower() for t in n.get("tags") or [])
                or text == str(n.get("symbol") or "").lower()
            ]
        notes.sort(key=lambda n: (n["id"] not in pins, -_ts(n.get("updated_at"))))
        return {"notes": [{**n, "pinned": n["id"] in pins} for n in notes], "pins": pins}

    # ------------------------------------------------------------ sanctuary sessions
    def start_session(self, user: Any, body: Mapping[str, Any]) -> dict[str, Any]:
        kind = body.get("kind", "focus")
        minutes = body.get("minutes")
        if kind not in SESSION_KINDS:
            raise _bad("kind", ", ".join(SESSION_KINDS))
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not 1 <= minutes <= 120:
            raise _bad("minutes", "a whole number from 1 to 120")
        sid = secrets.token_hex(16)
        self.store.write(
            "INSERT INTO focus_session (id, user_id, kind, planned_seconds, started_at)"
            " VALUES (?,?,?,?,?)",
            (sid, user.id, kind, minutes * 60, _iso(self._now())),
        )
        return {"session": {"id": sid, "kind": kind, "planned_seconds": minutes * 60}}

    def complete_session(self, user: Any, sid: str, body: Mapping[str, Any]) -> dict[str, Any]:
        rows = self.store.rows(
            "SELECT * FROM focus_session WHERE id = ? AND user_id = ?", (sid, user.id)
        )
        if not rows:
            raise WorkspaceError("not_found", 404, "No such session.")
        if rows[0]["completed_at"]:
            raise WorkspaceError("conflict", 409, "This session is already finished.")
        started = _parse(rows[0]["started_at"]) or self._now()
        elapsed = int(max(0, min((self._now() - started).total_seconds(),
                                 rows[0]["planned_seconds"])))  # fmt: skip
        note = body.get("note") or ""
        if not isinstance(note, str) or len(note) > 1000:
            raise _bad("note", "at most 1000 characters")
        self.store.write(
            "UPDATE focus_session SET completed_seconds = ?, completed_at = ?, note = ?"
            " WHERE id = ? AND user_id = ?",
            (elapsed, _iso(self._now()), note.strip(), sid, user.id),
        )
        return self.sessions(user)

    def sessions(self, user: Any) -> dict[str, Any]:
        rows = self.store.rows(
            "SELECT * FROM focus_session WHERE user_id = ? ORDER BY started_at DESC LIMIT 30",
            (user.id,),
        )
        week = _iso(self._now() - timedelta(days=7))
        done = [r for r in rows if r["completed_at"]]
        return {
            "sessions": rows,
            "minutes_last_7_days": round(
                sum(r["completed_seconds"] or 0 for r in done if r["started_at"] >= week) / 60
            ),
        }

    # ------------------------------------------------------------ price alerts
    def _quotes(self, symbols: list[str]) -> dict[str, dict[str, Any]]:
        live = getattr(self.application, "live_market", None)
        if live is None or not symbols:
            return {}
        try:
            payload = live.quotes(symbols)
        except Exception:  # noqa: BLE001 - no quote: alerts stay active (never triggered)
            return {}
        return {
            q.get("symbol"): q
            for q in payload.get("quotes") or []
            if _finite(q.get("bid")) and _finite(q.get("ask"))
        }

    def alerts(self, user: Any) -> dict[str, Any]:
        """Lists alerts and checks the active ones against the current quote (mid price)."""
        rows = self.store.rows(
            "SELECT * FROM price_alert WHERE user_id = ? ORDER BY created_at DESC LIMIT 100",
            (user.id,),
        )
        active = [r for r in rows if r["status"] == "active"]
        fired, quotes = self._trigger(active)
        return {
            "alerts": rows,
            "triggered_now": [r["id"] for r in fired],
            "quotes_checked": sorted(quotes),
            "note": "Alerts are checked when this view is open, and in the background while "
            "WhatsApp price alerts are switched on.",
        }

    def _trigger(self, active: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict]:
        """Marks every active alert whose price was reached (mid price) as triggered, once
        (the UPDATE only changes a row that is still active), and reports the new ones."""
        quotes = self._quotes(sorted({r["symbol"] for r in active}))
        now = _iso(self._now())
        fired = []
        for r in active:
            q = quotes.get(r["symbol"])
            if q is None:
                continue
            mid = (float(q["bid"]) + float(q["ask"])) / 2
            if (r["condition"] == "above" and mid >= r["price"]) or (
                r["condition"] == "below" and mid <= r["price"]
            ):
                changed = self.store.write(
                    "UPDATE price_alert SET status = 'triggered', triggered_at = ?,"
                    " triggered_price = ? WHERE id = ? AND status = 'active'",
                    (now, mid, r["id"]),
                )
                r.update(status="triggered", triggered_at=now, triggered_price=mid)
                if changed:
                    fired.append(r)
        if fired and self.on_alert_triggered is not None:
            try:
                self.on_alert_triggered([dict(r) for r in fired])
            except Exception:  # noqa: BLE001 - a notification never affects the journal
                LOGGER.exception("alert notification hook failed")
        return fired, quotes

    def check_all_alerts(self) -> list[dict[str, Any]]:
        """Background check (WhatsApp price alerts): every user's active alerts at once."""
        active = self.store.rows("SELECT * FROM price_alert WHERE status = 'active'", ())
        if not active:
            return []
        fired, _ = self._trigger(active)
        return fired

    def add_alert(self, user: Any, body: Mapping[str, Any]) -> dict[str, Any]:
        symbol = str(body.get("symbol") or "").upper()
        if symbol not in ALERT_SYMBOLS:
            raise _bad("symbol", ", ".join(ALERT_SYMBOLS))
        condition = body.get("condition")
        if condition not in ("above", "below"):
            raise _bad("condition", "above or below")
        price = body.get("price")
        if not _finite(price) or price <= 0 or price > 1e6:
            raise _bad("price", "a positive price")
        note = body.get("note") or ""
        if not isinstance(note, str) or len(note) > 200:
            raise _bad("note", "at most 200 characters")
        count = self.store.rows(
            "SELECT COUNT(*) AS n FROM price_alert WHERE user_id = ? AND status = 'active'",
            (user.id,),
        )
        if count and count[0]["n"] >= 50:
            raise WorkspaceError("limit_reached", 409, "At most 50 active alerts.")
        aid = secrets.token_hex(16)
        self.store.write(
            "INSERT INTO price_alert (id, user_id, symbol, condition, price, note, status,"
            " created_at) VALUES (?,?,?,?,?,?,'active',?)",
            (aid, user.id, symbol, condition, float(price), note.strip(), _iso(self._now())),
        )
        return self.alerts(user)

    def cancel_alert(self, user: Any, aid: str) -> dict[str, Any]:
        changed = self.store.write(
            "UPDATE price_alert SET status = 'cancelled' WHERE id = ? AND user_id = ?"
            " AND status = 'active'",
            (aid, user.id),
        )
        if not changed:
            raise WorkspaceError("not_found", 404, "No such active alert.")
        return self.alerts(user)


def _ts(value: Any) -> float:
    moment = _parse(value)
    return moment.timestamp() if moment else 0.0


def _clean_coach(parsed: Any, schema: dict) -> dict[str, Any]:
    if not isinstance(parsed, dict):
        raise ValueError("not an object")
    out: dict[str, Any] = {}
    for key, spec in schema["properties"].items():
        value = parsed.get(key)
        if spec["type"] == "string":
            if not isinstance(value, str) or not value.strip():
                raise ValueError(key)
            out[key] = value.strip()[:1500]
        else:
            if not isinstance(value, list):
                raise ValueError(key)
            out[key] = [str(v).strip()[:300] for v in value if str(v).strip()][:6]
    return out


def _rule_review(stats: dict, emotions: Mapping[str, int], mistakes: Mapping[str, int]) -> dict:
    if not stats["trades"]:
        return {
            "summary": "No closed trades were imported for this week.",
            "strengths": [],
            "improvements": [],
            "questions": ["Did you stick to your plan of which setups to wait for?"],
        }
    pf = stats["profit_factor"]
    summary = (
        f"{stats['trades']} closed trade(s): {stats['wins']} win(s), {stats['losses']} loss(es), "
        f"net {stats['net']:+.2f}"
        + (f", profit factor {pf}" if pf is not None else "")
        + f". Longest losing run: {stats['max_consecutive_losses']}."
    )
    strengths, improvements = [], []
    if stats["win_rate"] is not None and stats["win_rate"] >= 50:
        strengths.append(f"Win rate {stats['win_rate']}%.")
    if pf is not None and pf >= 1:
        strengths.append("Winners outweighed losers in money terms.")
    if mistakes:
        top = max(mistakes, key=lambda k: mistakes[k])
        improvements.append(f"Most tagged mistake: {top.replace('_', ' ')} ({mistakes[top]}x).")
    if emotions:
        top = max(emotions, key=lambda k: emotions[k])
        improvements.append(f"Most tagged emotion: {top} ({emotions[top]}x).")
    return {
        "summary": summary,
        "strengths": strengths,
        "improvements": improvements,
        "questions": [
            "Which trade best matched your plan, and why?",
            "Where did you deviate from your rules?",
            "What one thing will you focus on next week?",
        ],
    }


def _rule_questions(trade: Mapping[str, Any]) -> list[str]:
    questions = ["What was your reason for entering this trade?"]
    if (trade.get("net") or 0) < 0:
        questions.append("Was the loss within the risk you planned before entering?")
    else:
        questions.append("Was this result from following your plan or from luck?")
    if trade.get("followed_plan") is False:
        questions.append("What made you step away from your plan?")
    if trade.get("emotions"):
        questions.append(f"How did feeling {', '.join(trade['emotions'])} affect your decisions?")
    questions.append("What would you do the same or differently next time?")
    return questions
