"""Workspace store: operating-mode control, agent plans and approvals, account profiles, and the
personal workspace (notebook, Sanctuary routines and reflections, Academy progress).

A separate SQLite file beside the account store (default ``%LOCALAPPDATA%\\Johanna``), never in
the protected ``data/`` directory and never the production decision journal: nothing here
migrates or writes the production journal schema.

Concurrency: every write runs in ``BEGIN IMMEDIATE`` (one writer at a time across threads and
processes); the control state carries a version for compare-and-set updates. The control and
account-profile event logs are append-only (UPDATE/DELETE are refused by triggers).
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS control_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    mode TEXT NOT NULL CHECK (mode IN ('MANUAL', 'ASSISTED', 'AUTONOMOUS')),
    emergency_stop INTEGER NOT NULL CHECK (emergency_stop IN (0, 1)),
    emergency_reason TEXT,
    emergency_at TEXT,
    emergency_by TEXT,
    invalidated_at TEXT,
    version INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT
);
CREATE TABLE IF NOT EXISTS control_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    actor_id TEXT,
    actor_username TEXT,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS control_events_no_update BEFORE UPDATE ON control_events
BEGIN SELECT RAISE(ABORT, 'control events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS control_events_no_delete BEFORE DELETE ON control_events
BEGIN SELECT RAISE(ABORT, 'control events are append-only'); END;
CREATE TABLE IF NOT EXISTS readiness (
    id TEXT PRIMARY KEY,
    checked_at TEXT NOT NULL,
    actor_username TEXT,
    passed INTEGER NOT NULL,
    checks TEXT NOT NULL,
    account_fingerprint TEXT
);
CREATE TABLE IF NOT EXISTS proposals (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    origin_mode TEXT NOT NULL,
    cycle_id TEXT,
    opportunity_id TEXT,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    direction TEXT,
    strategy_id TEXT,
    plan TEXT NOT NULL,
    evidence TEXT NOT NULL,
    status TEXT NOT NULL,
    decided_by TEXT,
    decided_at TEXT,
    decision_note TEXT,
    submission TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS proposals_status ON proposals (status, created_at);
CREATE TABLE IF NOT EXISTS account_profiles (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    fields TEXT NOT NULL,
    identifier_digest TEXT,
    identifier_hint TEXT,
    active INTEGER NOT NULL CHECK (active IN (0, 1)),
    version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    created_by TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS account_profile_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    profile_id TEXT NOT NULL,
    actor_username TEXT,
    action TEXT NOT NULL,
    changes TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS profile_events_no_update BEFORE UPDATE ON account_profile_events
BEGIN SELECT RAISE(ABORT, 'account profile history is append-only'); END;
CREATE TRIGGER IF NOT EXISTS profile_events_no_delete BEFORE DELETE ON account_profile_events
BEGIN SELECT RAISE(ABORT, 'account profile history is append-only'); END;
CREATE TABLE IF NOT EXISTS notebook (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('NOTE', 'TRADE_PLAN', 'REVIEW')),
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    symbol TEXT,
    timeframe TEXT,
    direction TEXT,
    plan TEXT NOT NULL,
    links TEXT NOT NULL,
    tags TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS notebook_user ON notebook (user_id, updated_at);
CREATE TABLE IF NOT EXISTS sanctuary_routine (
    user_id TEXT PRIMARY KEY,
    items TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sanctuary_entries (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    day TEXT NOT NULL,
    checklist TEXT NOT NULL,
    mood INTEGER,
    focus TEXT,
    reflection TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (user_id, day)
);
CREATE TABLE IF NOT EXISTS academy_progress (
    user_id TEXT NOT NULL,
    lesson_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('STARTED', 'COMPLETED')),
    score INTEGER,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, lesson_id)
);
"""


class WorkspaceStoreError(RuntimeError):
    """A workspace request could not be completed (conflict, missing record)."""


def _loads(value: str | None) -> Any:
    return json.loads(value) if value else None


def _new_id() -> str:
    return uuid.uuid4().hex


class WorkspaceStore:
    def __init__(self, path: str | Path, *, now: str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._lock, self._connect() as conn:
            conn.executescript(_SCHEMA)
        with self.transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            conn.execute(
                "INSERT OR IGNORE INTO meta (key, value) VALUES ('identifier_secret', ?)",
                (secrets.token_hex(32),),
            )
            conn.execute(
                "INSERT OR IGNORE INTO control_state (id, mode, emergency_stop, version, "
                "updated_at) VALUES (1, 'MANUAL', 0, 1, ?)",
                (now,),
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")

    def identifier_secret(self) -> bytes:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = 'identifier_secret'").fetchone()
        return bytes.fromhex(row["value"])

    # ------------------------------------------------------------ control state
    @staticmethod
    def _control(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "mode": row["mode"],
            "emergency_stop": bool(row["emergency_stop"]),
            "emergency_reason": row["emergency_reason"],
            "emergency_at": row["emergency_at"],
            "emergency_by": row["emergency_by"],
            "invalidated_at": row["invalidated_at"],
            "version": row["version"],
            "updated_at": row["updated_at"],
            "updated_by": row["updated_by"],
        }

    def control(self, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
        if conn is not None:
            return self._control(
                conn.execute("SELECT * FROM control_state WHERE id = 1").fetchone()
            )
        with self._connect() as c:
            return self._control(c.execute("SELECT * FROM control_state WHERE id = 1").fetchone())

    def update_control(
        self,
        conn: sqlite3.Connection,
        expected_version: int,
        *,
        at: str,
        by: str | None,
        **values: Any,
    ) -> dict[str, Any]:
        allowed = {
            "mode",
            "emergency_stop",
            "emergency_reason",
            "emergency_at",
            "emergency_by",
            "invalidated_at",
        }
        if set(values) - allowed:
            raise WorkspaceStoreError(f"unknown control fields: {sorted(set(values) - allowed)}")
        sets = ", ".join(f"{k} = ?" for k in values)
        args = [int(v) if isinstance(v, bool) else v for v in values.values()]
        cursor = conn.execute(
            f"UPDATE control_state SET {sets}{', ' if sets else ''}version = version + 1, "
            "updated_at = ?, updated_by = ? WHERE id = 1 AND version = ?",
            (*args, at, by, expected_version),
        )
        if cursor.rowcount != 1:
            raise WorkspaceStoreError("the control state changed meanwhile; reload and retry")
        return self.control(conn)

    def append_control_event(
        self,
        conn: sqlite3.Connection,
        *,
        at: str,
        actor_id: str | None,
        actor_username: str | None,
        kind: str,
        detail: dict[str, Any],
    ) -> int:
        cursor = conn.execute(
            "INSERT INTO control_events (at, actor_id, actor_username, kind, detail) "
            "VALUES (?, ?, ?, ?, ?)",
            (at, actor_id, actor_username, kind, json.dumps(detail, sort_keys=True)),
        )
        return int(cursor.lastrowid)

    def control_events(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM control_events ORDER BY seq DESC LIMIT ?", (limit,)
            ).fetchall()
        return [{**dict(r), "detail": _loads(r["detail"])} for r in rows]

    # ------------------------------------------------------------ readiness
    def add_readiness(
        self,
        *,
        checked_at: str,
        actor_username: str | None,
        passed: bool,
        checks: list[dict[str, Any]],
        account_fingerprint: str | None,
    ) -> dict[str, Any]:
        record = {
            "id": _new_id(),
            "checked_at": checked_at,
            "actor_username": actor_username,
            "passed": passed,
            "checks": checks,
            "account_fingerprint": account_fingerprint,
        }
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO readiness VALUES (?, ?, ?, ?, ?, ?)",
                (
                    record["id"],
                    checked_at,
                    actor_username,
                    int(passed),
                    json.dumps(checks),
                    account_fingerprint,
                ),
            )
        return record

    def latest_readiness(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM readiness ORDER BY checked_at DESC, rowid DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        return {**dict(row), "passed": bool(row["passed"]), "checks": _loads(row["checks"])}

    # ------------------------------------------------------------ proposals (agent plans)
    @staticmethod
    def _proposal(row: sqlite3.Row) -> dict[str, Any]:
        out = dict(row)
        for key in ("plan", "evidence", "submission"):
            out[key] = _loads(out[key])
        return out

    def add_proposal(self, conn: sqlite3.Connection, **values: Any) -> dict[str, Any]:
        record = {
            "id": _new_id(),
            "submission": None,
            "decided_by": None,
            "decided_at": None,
            "decision_note": None,
            **values,
        }
        record["updated_at"] = record["created_at"]
        conn.execute(
            "INSERT INTO proposals (id, created_at, origin_mode, cycle_id, opportunity_id, symbol, "
            "timeframe, direction, strategy_id, plan, evidence, status, decided_by, decided_at, "
            "decision_note, submission, updated_at) VALUES "
            "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record["id"],
                record["created_at"],
                record["origin_mode"],
                record.get("cycle_id"),
                record.get("opportunity_id"),
                record["symbol"],
                record["timeframe"],
                record.get("direction"),
                record.get("strategy_id"),
                json.dumps(record["plan"]),
                json.dumps(record["evidence"]),
                record["status"],
                None,
                None,
                None,
                None,
                record["updated_at"],
            ),
        )
        return record

    def proposal(self, proposal_id: str, conn: sqlite3.Connection | None = None):
        if conn is not None:
            row = conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
            return self._proposal(row) if row else None
        with self._connect() as c:
            row = c.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
        return self._proposal(row) if row else None

    def proposals(self, *, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        sql, args = "SELECT * FROM proposals", []
        if status:
            sql += " WHERE status = ?"
            args.append(status)
        sql += " ORDER BY created_at DESC LIMIT ?"
        with self._connect() as conn:
            return [self._proposal(r) for r in conn.execute(sql, (*args, limit)).fetchall()]

    def open_proposal_for(self, conn: sqlite3.Connection, opportunity_id: str) -> bool:
        return (
            conn.execute(
                "SELECT 1 FROM proposals WHERE opportunity_id = ? AND status IN "
                "('PENDING_APPROVAL', 'APPROVED')",
                (opportunity_id,),
            ).fetchone()
            is not None
        )

    def update_proposal(
        self,
        conn: sqlite3.Connection,
        proposal_id: str,
        *,
        expected_status: tuple[str, ...],
        at: str,
        **values: Any,
    ) -> dict[str, Any]:
        allowed = {"status", "decided_by", "decided_at", "decision_note", "submission"}
        if set(values) - allowed:
            raise WorkspaceStoreError("unknown proposal fields")
        sets = ", ".join(f"{k} = ?" for k in values)
        args = [json.dumps(v) if k == "submission" else v for k, v in values.items()]
        marks = ", ".join("?" for _ in expected_status)
        cursor = conn.execute(
            f"UPDATE proposals SET {sets}, updated_at = ? WHERE id = ? AND status IN ({marks})",
            (*args, at, proposal_id, *expected_status),
        )
        if cursor.rowcount != 1:
            raise WorkspaceStoreError("the plan is not in a state that allows this")
        return self.proposal(proposal_id, conn)

    def withdraw_open_proposals(self, conn: sqlite3.Connection, *, at: str, note: str) -> int:
        cursor = conn.execute(
            "UPDATE proposals SET status = 'WITHDRAWN', decision_note = ?, updated_at = ? "
            "WHERE status IN ('PENDING_APPROVAL', 'APPROVED')",
            (note, at),
        )
        return cursor.rowcount

    # ------------------------------------------------------------ account profiles
    @staticmethod
    def _profile(row: sqlite3.Row) -> dict[str, Any]:
        out = dict(row)
        out["fields"] = _loads(out["fields"])
        out["active"] = bool(out["active"])
        out.pop("identifier_digest", None)  # never leaves the store
        return out

    def profiles(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM account_profiles ORDER BY created_at").fetchall()
        return [self._profile(r) for r in rows]

    def active_profile(self, conn: sqlite3.Connection | None = None) -> dict[str, Any] | None:
        sql = "SELECT * FROM account_profiles WHERE active = 1"
        if conn is not None:
            row = conn.execute(sql).fetchone()
        else:
            with self._connect() as c:
                row = c.execute(sql).fetchone()
        return self._profile(row) if row else None

    def profile(self, profile_id: str, conn: sqlite3.Connection):
        row = conn.execute("SELECT * FROM account_profiles WHERE id = ?", (profile_id,)).fetchone()
        return self._profile(row) if row else None

    def create_profile(
        self,
        conn: sqlite3.Connection,
        *,
        label: str,
        fields: dict[str, Any],
        at: str,
        by: str | None,
        identifier: dict[str, str] | None,
        activate: bool,
    ) -> dict[str, Any]:
        pid = _new_id()
        if activate:
            conn.execute("UPDATE account_profiles SET active = 0 WHERE active = 1")
        conn.execute(
            "INSERT INTO account_profiles VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)",
            (
                pid,
                label,
                json.dumps(fields),
                (identifier or {}).get("digest"),
                (identifier or {}).get("hint"),
                int(activate),
                at,
                by,
                at,
            ),
        )
        return self.profile(pid, conn)

    def update_profile(
        self,
        conn: sqlite3.Connection,
        profile_id: str,
        *,
        expected_version: int,
        at: str,
        label: str | None = None,
        fields: dict[str, Any] | None = None,
        identifier: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        current = self.profile(profile_id, conn)
        if current is None:
            raise WorkspaceStoreError("no such account profile")
        cursor = conn.execute(
            "UPDATE account_profiles SET label = ?, fields = ?, "
            "identifier_digest = COALESCE(?, identifier_digest), "
            "identifier_hint = COALESCE(?, identifier_hint), version = version + 1, "
            "updated_at = ? WHERE id = ? AND version = ?",
            (
                label or current["label"],
                json.dumps(fields if fields is not None else current["fields"]),
                (identifier or {}).get("digest"),
                (identifier or {}).get("hint"),
                at,
                profile_id,
                expected_version,
            ),
        )
        if cursor.rowcount != 1:
            raise WorkspaceStoreError("the account profile changed meanwhile; reload and retry")
        return self.profile(profile_id, conn)

    def activate_profile(self, conn: sqlite3.Connection, profile_id: str, *, at: str) -> None:
        if self.profile(profile_id, conn) is None:
            raise WorkspaceStoreError("no such account profile")
        conn.execute("UPDATE account_profiles SET active = 0 WHERE active = 1")
        conn.execute(
            "UPDATE account_profiles SET active = 1, updated_at = ? WHERE id = ?", (at, profile_id)
        )

    def append_profile_event(
        self,
        conn: sqlite3.Connection,
        *,
        at: str,
        profile_id: str,
        actor_username: str | None,
        action: str,
        changes: dict[str, Any],
    ) -> None:
        conn.execute(
            "INSERT INTO account_profile_events (at, profile_id, actor_username, action, changes) "
            "VALUES (?, ?, ?, ?, ?)",
            (at, profile_id, actor_username, action, json.dumps(changes, sort_keys=True)),
        )

    def profile_events(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM account_profile_events ORDER BY seq DESC LIMIT ?", (limit,)
            ).fetchall()
        return [{**dict(r), "changes": _loads(r["changes"])} for r in rows]

    # ------------------------------------------------------------ notebook
    @staticmethod
    def _note(row: sqlite3.Row) -> dict[str, Any]:
        out = dict(row)
        for key in ("plan", "links", "tags"):
            out[key] = _loads(out[key])
        return out

    def notes(self, user_id: str, *, kind: str | None = None, limit: int = 200):
        sql, args = "SELECT * FROM notebook WHERE user_id = ?", [user_id]
        if kind:
            sql += " AND kind = ?"
            args.append(kind)
        sql += " ORDER BY updated_at DESC LIMIT ?"
        with self._connect() as conn:
            return [self._note(r) for r in conn.execute(sql, (*args, limit)).fetchall()]

    def note(self, user_id: str, note_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM notebook WHERE id = ? AND user_id = ?", (note_id, user_id)
            ).fetchone()
        return self._note(row) if row else None

    def create_note(self, user_id: str, values: dict[str, Any], at: str) -> dict[str, Any]:
        nid = _new_id()
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO notebook VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
                (
                    nid,
                    user_id,
                    values["kind"],
                    values["title"],
                    values["body"],
                    values.get("symbol"),
                    values.get("timeframe"),
                    values.get("direction"),
                    json.dumps(values.get("plan") or {}),
                    json.dumps(values.get("links") or {}),
                    json.dumps(values.get("tags") or []),
                    values.get("status") or "OPEN",
                    at,
                    at,
                ),
            )
        return self.note(user_id, nid)

    def update_note(
        self, user_id: str, note_id: str, values: dict[str, Any], *, expected_version: int, at: str
    ) -> dict[str, Any]:
        current = self.note(user_id, note_id)
        if current is None:
            raise WorkspaceStoreError("no such note")
        merged = {**current, **values}
        with self.transaction() as conn:
            cursor = conn.execute(
                "UPDATE notebook SET kind = ?, title = ?, body = ?, symbol = ?, timeframe = ?, "
                "direction = ?, plan = ?, links = ?, tags = ?, status = ?, updated_at = ?, "
                "version = version + 1 WHERE id = ? AND user_id = ? AND version = ?",
                (
                    merged["kind"],
                    merged["title"],
                    merged["body"],
                    merged.get("symbol"),
                    merged.get("timeframe"),
                    merged.get("direction"),
                    json.dumps(merged["plan"] or {}),
                    json.dumps(merged["links"] or {}),
                    json.dumps(merged["tags"] or []),
                    merged["status"],
                    at,
                    note_id,
                    user_id,
                    expected_version,
                ),
            )
            if cursor.rowcount != 1:
                raise WorkspaceStoreError("the note changed meanwhile; reload and retry")
        return self.note(user_id, note_id)

    def delete_note(self, user_id: str, note_id: str) -> bool:
        with self.transaction() as conn:
            return (
                conn.execute(
                    "DELETE FROM notebook WHERE id = ? AND user_id = ?", (note_id, user_id)
                ).rowcount
                == 1
            )

    # ------------------------------------------------------------ sanctuary
    def routine(self, user_id: str) -> list[dict[str, Any]] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT items FROM sanctuary_routine WHERE user_id = ?", (user_id,)
            ).fetchone()
        return _loads(row["items"]) if row else None

    def put_routine(self, user_id: str, items: list[dict[str, Any]], at: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO sanctuary_routine (user_id, items, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT (user_id) DO UPDATE SET items = excluded.items, "
                "updated_at = excluded.updated_at",
                (user_id, json.dumps(items), at),
            )

    def sanctuary_entries(self, user_id: str, limit: int = 60) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sanctuary_entries WHERE user_id = ? ORDER BY day DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [{**dict(r), "checklist": _loads(r["checklist"])} for r in rows]

    def put_sanctuary_entry(self, user_id: str, day: str, values: dict[str, Any], at: str):
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO sanctuary_entries (id, user_id, day, checklist, mood, focus, "
                "reflection, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (user_id, day) DO UPDATE SET checklist = excluded.checklist, "
                "mood = excluded.mood, focus = excluded.focus, reflection = excluded.reflection, "
                "updated_at = excluded.updated_at",
                (
                    _new_id(),
                    user_id,
                    day,
                    json.dumps(values.get("checklist") or {}),
                    values.get("mood"),
                    values.get("focus"),
                    values.get("reflection"),
                    at,
                    at,
                ),
            )
        return next(e for e in self.sanctuary_entries(user_id, 400) if e["day"] == day)

    # ------------------------------------------------------------ academy
    def academy_progress(self, user_id: str) -> dict[str, dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM academy_progress WHERE user_id = ?", (user_id,)
            ).fetchall()
        return {r["lesson_id"]: dict(r) for r in rows}

    def put_academy_progress(
        self, user_id: str, lesson_id: str, status: str, score: int | None, at: str
    ) -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO academy_progress VALUES (?, ?, ?, ?, ?) ON CONFLICT (user_id, "
                "lesson_id) DO UPDATE SET status = CASE WHEN academy_progress.status = "
                "'COMPLETED' THEN 'COMPLETED' ELSE excluded.status END, "
                "score = COALESCE(MAX(academy_progress.score, excluded.score), excluded.score, "
                "academy_progress.score), updated_at = excluded.updated_at",
                (user_id, lesson_id, status, score, at),
            )
