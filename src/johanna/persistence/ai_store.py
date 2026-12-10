"""AI records: Gemini settings, Trading Intelligence assessments, conversations and usage.

A separate SQLite file next to the workspace store (per-user application data; never the
production journal and never inside ``data/``). Separation of records:

- ``ai_settings`` (singleton, optimistic version) + ``ai_settings_events`` (append-only history);
- ``ai_assessments`` (append-only; shadow-only annotations of candidates, never decisions);
- ``ai_conversations`` / ``ai_messages`` (each user's own; subject to retention);
- ``ai_usage`` (append-only provider calls: status, latency, tokens, estimated cost, error).

No credential is stored here: the provider key is read from the environment at call time.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

DEFAULT_SETTINGS: dict[str, Any] = {
    "master_enabled": False,
    "trading_intelligence_enabled": False,
    "assistant_enabled": False,
    "model": "gemini-2.5-flash",
    "timeout_seconds": 20,
    "max_retries": 1,
    "requests_per_minute": 10,
    "requests_per_day": 200,
    "assistant_requests_per_user_per_hour": 30,
    "price_input_per_million": None,  # administrator-entered; no price is assumed
    "price_output_per_million": None,
    "price_currency": "USD",
    "conversation_retention_days": 90,
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    settings TEXT NOT NULL,
    version INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT
);
CREATE TABLE IF NOT EXISTS ai_settings_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    actor_username TEXT NOT NULL,
    previous TEXT NOT NULL,
    current TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS ai_settings_events_no_update BEFORE UPDATE ON ai_settings_events
BEGIN SELECT RAISE(ABORT, 'AI settings history is append-only'); END;
CREATE TRIGGER IF NOT EXISTS ai_settings_events_no_delete BEFORE DELETE ON ai_settings_events
BEGIN SELECT RAISE(ABORT, 'AI settings history is append-only'); END;
CREATE TABLE IF NOT EXISTS ai_assessments (
    id TEXT PRIMARY KEY,
    candidate_id TEXT NOT NULL,
    symbol TEXT,
    strategy_id TEXT,
    direction TEXT,
    created_at TEXT NOT NULL,
    requested_by TEXT,
    provider TEXT NOT NULL,
    model TEXT,
    prompt_version TEXT NOT NULL,
    schema_version TEXT NOT NULL,
    context_hash TEXT NOT NULL,
    context TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('VALID', 'INVALID_RESPONSE', 'UNAVAILABLE',
                                           'INSUFFICIENT_CONTEXT')),
    classification TEXT CHECK (classification IS NULL OR classification IN
        ('SUPPORTIVE', 'NEUTRAL', 'CAUTION', 'INSUFFICIENT_EVIDENCE')),
    assessment TEXT,
    validation TEXT NOT NULL,
    raw_response TEXT,
    mode TEXT NOT NULL CHECK (mode = 'SHADOW')
);
CREATE INDEX IF NOT EXISTS ai_assessments_candidate ON ai_assessments (candidate_id, created_at);
CREATE TRIGGER IF NOT EXISTS ai_assessments_no_update BEFORE UPDATE ON ai_assessments
BEGIN SELECT RAISE(ABORT, 'assessments are append-only'); END;
CREATE TRIGGER IF NOT EXISTS ai_assessments_no_delete BEFORE DELETE ON ai_assessments
BEGIN SELECT RAISE(ABORT, 'assessments are append-only'); END;
CREATE TABLE IF NOT EXISTS ai_conversations (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ai_conversations_user ON ai_conversations (user_id, updated_at);
CREATE TABLE IF NOT EXISTS ai_messages (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES ai_conversations (id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    meta TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_usage (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    capability TEXT NOT NULL,
    user_id TEXT,
    provider TEXT NOT NULL,
    model TEXT,
    status TEXT NOT NULL,
    latency_ms INTEGER,
    input_tokens INTEGER,
    output_tokens INTEGER,
    estimated_cost REAL,
    cost_currency TEXT,
    error TEXT
);
CREATE TRIGGER IF NOT EXISTS ai_usage_no_update BEFORE UPDATE ON ai_usage
BEGIN SELECT RAISE(ABORT, 'usage records are append-only'); END;
"""


def _loads(value: str | None) -> Any:
    return json.loads(value) if value else None


class AIStore:
    def __init__(self, path: str | Path, *, now: str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._lock, self._connect() as conn:
            conn.executescript(_SCHEMA)
        with self.transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO ai_settings (id, settings, version, updated_at) "
                "VALUES (1, ?, 1, ?)",
                (json.dumps(DEFAULT_SETTINGS), now),
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA foreign_keys = ON")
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

    # ------------------------------------------------------------ settings
    def settings(self, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
        def read(c):
            row = c.execute("SELECT * FROM ai_settings WHERE id = 1").fetchone()
            return {
                "settings": {**DEFAULT_SETTINGS, **_loads(row["settings"])},
                "version": row["version"],
                "updated_at": row["updated_at"],
                "updated_by": row["updated_by"],
            }

        if conn is not None:
            return read(conn)
        with self._connect() as c:
            return read(c)

    def put_settings(
        self,
        conn: sqlite3.Connection,
        values: dict[str, Any],
        *,
        expected_version: int,
        at: str,
        by: str,
    ) -> bool:
        cursor = conn.execute(
            "UPDATE ai_settings SET settings = ?, version = version + 1, updated_at = ?, "
            "updated_by = ? WHERE id = 1 AND version = ?",
            (json.dumps(values, sort_keys=True), at, by, expected_version),
        )
        return cursor.rowcount == 1

    def append_settings_event(self, conn, *, at: str, actor: str, previous: dict, current: dict):
        conn.execute(
            "INSERT INTO ai_settings_events (at, actor_username, previous, current) "
            "VALUES (?, ?, ?, ?)",
            (at, actor, json.dumps(previous, sort_keys=True), json.dumps(current, sort_keys=True)),
        )

    def settings_events(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM ai_settings_events ORDER BY seq DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {**dict(r), "previous": _loads(r["previous"]), "current": _loads(r["current"])}
            for r in rows
        ]

    # ------------------------------------------------------------ assessments
    @staticmethod
    def _assessment(row: sqlite3.Row) -> dict[str, Any]:
        out = dict(row)
        for key in ("context", "assessment", "validation"):
            out[key] = _loads(out[key])
        return out

    def add_assessment(self, record: dict[str, Any]) -> dict[str, Any]:
        record = {"id": uuid.uuid4().hex, "mode": "SHADOW", **record}
        columns = (
            "id",
            "candidate_id",
            "symbol",
            "strategy_id",
            "direction",
            "created_at",
            "requested_by",
            "provider",
            "model",
            "prompt_version",
            "schema_version",
            "context_hash",
            "context",
            "status",
            "classification",
            "assessment",
            "validation",
            "raw_response",
            "mode",
        )
        values = []
        for column in columns:
            value = record.get(column)
            if column in ("context", "assessment", "validation") and value is not None:
                value = json.dumps(value, sort_keys=True)
            values.append(value)
        with self.transaction() as conn:
            conn.execute(
                f"INSERT INTO ai_assessments ({', '.join(columns)}) "
                f"VALUES ({', '.join('?' for _ in columns)})",
                values,
            )
        return self.assessment(record["id"])

    def assessment(self, assessment_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM ai_assessments WHERE id = ?", (assessment_id,)
            ).fetchone()
        return self._assessment(row) if row else None

    def find_valid_assessment(self, candidate_id: str, prompt_version: str, context_hash: str):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM ai_assessments WHERE candidate_id = ? AND prompt_version = ? "
                "AND context_hash = ? AND status = 'VALID' ORDER BY created_at DESC LIMIT 1",
                (candidate_id, prompt_version, context_hash),
            ).fetchone()
        return self._assessment(row) if row else None

    def assessments(
        self,
        *,
        candidate_id: str | None = None,
        symbols: tuple[str, ...] = (),
        since: str | None = None,
        until: str | None = None,
        limit: int = 50,
    ):
        """Newest first. ``since``/``until`` are UTC ISO strings in the stored format
        (inclusive); ``symbols`` matches the candidate symbol case-insensitively."""
        clauses, args = [], []
        if candidate_id:
            clauses.append("candidate_id = ?")
            args.append(candidate_id)
        if symbols:
            clauses.append(f"upper(symbol) IN ({', '.join('?' for _ in symbols)})")
            args.extend(s.upper() for s in symbols)
        if since:
            clauses.append("created_at >= ?")
            args.append(since)
        if until:
            clauses.append("created_at <= ?")
            args.append(until)
        sql = "SELECT * FROM ai_assessments"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        with self._connect() as conn:
            rows = conn.execute(sql, (*args, limit)).fetchall()
        return [self._assessment(r) for r in rows]

    # ------------------------------------------------------------ conversations
    def conversations(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT c.*, (SELECT COUNT(*) FROM ai_messages m WHERE m.conversation_id = c.id) "
                "AS messages FROM ai_conversations c WHERE user_id = ? "
                "ORDER BY updated_at DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def conversation(self, user_id: str, conversation_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM ai_conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchone()
            if row is None:
                return None
            messages = conn.execute(
                "SELECT * FROM ai_messages WHERE conversation_id = ? ORDER BY seq",
                (conversation_id,),
            ).fetchall()
        return {**dict(row), "messages": [{**dict(m), "meta": _loads(m["meta"])} for m in messages]}

    def create_conversation(self, user_id: str, title: str, at: str) -> str:
        cid = uuid.uuid4().hex
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO ai_conversations (id, user_id, title, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (cid, user_id, title, at, at),
            )
        return cid

    def add_message(self, conversation_id: str, role: str, content: str, meta: dict, at: str):
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO ai_messages (conversation_id, role, content, meta, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (conversation_id, role, content, json.dumps(meta, sort_keys=True), at),
            )
            conn.execute(
                "UPDATE ai_conversations SET updated_at = ? WHERE id = ?", (at, conversation_id)
            )

    def delete_conversation(self, user_id: str, conversation_id: str) -> bool:
        with self.transaction() as conn:
            return (
                conn.execute(
                    "DELETE FROM ai_conversations WHERE id = ? AND user_id = ?",
                    (conversation_id, user_id),
                ).rowcount
                == 1
            )

    def purge_conversations(self, before: str) -> int:
        """Retention: remove conversations not updated since ``before`` (messages cascade)."""
        with self.transaction() as conn:
            return conn.execute(
                "DELETE FROM ai_conversations WHERE updated_at < ?", (before,)
            ).rowcount

    # ------------------------------------------------------------ usage
    def add_usage(self, **values: Any) -> None:
        columns = (
            "at",
            "capability",
            "user_id",
            "provider",
            "model",
            "status",
            "latency_ms",
            "input_tokens",
            "output_tokens",
            "estimated_cost",
            "cost_currency",
            "error",
        )
        with self.transaction() as conn:
            conn.execute(
                f"INSERT INTO ai_usage ({', '.join(columns)}) "
                f"VALUES ({', '.join('?' for _ in columns)})",
                [values.get(c) for c in columns],
            )

    def usage_since(
        self,
        since: str,
        *,
        capability: str | None = None,
        user_id: str | None = None,
        sent_only: bool = True,
    ) -> int:
        sql, args = "SELECT COUNT(*) FROM ai_usage WHERE at >= ?", [since]
        if sent_only:
            sql += " AND status NOT IN ('BLOCKED', 'RATE_LIMITED')"
        if capability:
            sql += " AND capability = ?"
            args.append(capability)
        if user_id:
            sql += " AND user_id = ?"
            args.append(user_id)
        with self._connect() as conn:
            return int(conn.execute(sql, args).fetchone()[0])

    def usage_summary(self, since: str) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT capability, status, COUNT(*) AS n, SUM(input_tokens) AS tin, "
                "SUM(output_tokens) AS tout, SUM(estimated_cost) AS cost, "
                "AVG(latency_ms) AS latency FROM ai_usage WHERE at >= ? "
                "GROUP BY capability, status",
                (since,),
            ).fetchall()
            last_ok = conn.execute(
                "SELECT at, model FROM ai_usage WHERE status = 'OK' ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            errors = conn.execute(
                "SELECT at, capability, status, error FROM ai_usage WHERE status NOT IN ('OK') "
                "ORDER BY seq DESC LIMIT 10"
            ).fetchall()
        return {
            "groups": [dict(r) for r in rows],
            "last_success": dict(last_ok) if last_ok else None,
            "recent_errors": [dict(r) for r in errors],
        }
