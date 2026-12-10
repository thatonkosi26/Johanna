"""Account persistence: users, server-side sessions, per-user preferences and the audit log.

A separate SQLite file, never inside the protected production ``data/`` directory (the default
lives in the user's local application-data folder; see ``johanna.backend.server``).

* Passwords are stored only as hashes (``johanna.backend.auth.passwords``).
* Session tokens are stored only as SHA-256 digests: a copy of this file does not yield usable
  sessions.
* The audit log is append-only: SQLite triggers refuse UPDATE and DELETE, and every row carries
  the SHA-256 of the previous row (``verify_audit_chain`` detects edits made outside SQLite's
  triggers, e.g. by rewriting the file).

This module stores and returns records; authentication decisions live in the auth service.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

ROLE_ADMIN = "ADMINISTRATOR"
ROLE_TRADER = "TRADER"
ROLES = (ROLE_ADMIN, ROLE_TRADER)
STATUS_ACTIVE = "ACTIVE"
STATUS_SUSPENDED = "SUSPENDED"
SCHEMA_VERSION = 1
GENESIS = "0" * 64

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('{ROLE_ADMIN}', '{ROLE_TRADER}')),
    status TEXT NOT NULL CHECK (status IN ('{STATUS_ACTIVE}', '{STATUS_SUSPENDED}')),
    password_hash TEXT NOT NULL,
    must_change_password INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    created_by TEXT,
    updated_at TEXT NOT NULL,
    last_login_at TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    token_digest TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    csrf_token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    revoked_reason TEXT
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);
CREATE TABLE IF NOT EXISTS preferences (
    user_id TEXT PRIMARY KEY REFERENCES users(id),
    payload TEXT NOT NULL,
    version INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    actor_id TEXT,
    actor_username TEXT,
    action TEXT NOT NULL,
    target_id TEXT,
    target_username TEXT,
    detail TEXT NOT NULL,
    prev_digest TEXT NOT NULL,
    digest TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
BEGIN SELECT RAISE(ABORT, 'audit records are append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
BEGIN SELECT RAISE(ABORT, 'audit records are append-only'); END;
"""


class AccountStoreError(RuntimeError):
    """The account store could not complete a request."""


@dataclass(frozen=True)
class User:
    id: str
    username: str
    display_name: str
    role: str
    status: str
    password_hash: str
    must_change_password: bool
    created_at: str
    created_by: str | None
    updated_at: str
    last_login_at: str | None

    def public(self) -> dict[str, object]:
        """The account fields a client may see (never the password hash)."""
        return {
            "id": self.id,
            "username": self.username,
            "display_name": self.display_name,
            "role": self.role,
            "status": self.status,
            "must_change_password": self.must_change_password,
            "created_at": self.created_at,
            "created_by": self.created_by,
            "updated_at": self.updated_at,
            "last_login_at": self.last_login_at,
        }


@dataclass(frozen=True)
class SessionRecord:
    token_digest: str
    user_id: str
    csrf_token: str
    created_at: str
    last_seen_at: str
    expires_at: str
    revoked_at: str | None


def now_iso(clock: datetime | None = None) -> str:
    return (clock or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="seconds")


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _audit_digest(
    prev: str, at: str, actor: str | None, action: str, target: str | None, detail: str
) -> str:
    material = json.dumps([prev, at, actor, action, target, detail], separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


class AccountStore:
    """Thread-safe SQLite account store (one connection per operation, WAL journal)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
            conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA journal_mode = WAL")
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """``BEGIN IMMEDIATE``: one writer at a time, across threads and processes."""
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")

    # -- users ---------------------------------------------------------------------------
    @staticmethod
    def _user(row: sqlite3.Row | None) -> User | None:
        if row is None:
            return None
        return User(
            id=row["id"],
            username=row["username"],
            display_name=row["display_name"],
            role=row["role"],
            status=row["status"],
            password_hash=row["password_hash"],
            must_change_password=bool(row["must_change_password"]),
            created_at=row["created_at"],
            created_by=row["created_by"],
            updated_at=row["updated_at"],
            last_login_at=row["last_login_at"],
        )

    def count_admins(
        self, conn: sqlite3.Connection | None = None, *, active_only: bool = True
    ) -> int:
        sql = "SELECT COUNT(*) FROM users WHERE role = ?"
        args: tuple = (ROLE_ADMIN,)
        if active_only:
            sql += " AND status = ?"
            args += (STATUS_ACTIVE,)
        if conn is not None:
            return int(conn.execute(sql, args).fetchone()[0])
        with self._connect() as c:
            return int(c.execute(sql, args).fetchone()[0])

    def user_count(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])

    def insert_user(
        self,
        conn: sqlite3.Connection,
        *,
        username: str,
        display_name: str,
        role: str,
        password_hash: str,
        must_change_password: bool,
        created_by: str | None,
        at: str,
    ) -> User:
        user_id = uuid.uuid4().hex
        try:
            conn.execute(
                "INSERT INTO users(id, username, display_name, role, status, password_hash,"
                " must_change_password, created_at, created_by, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    user_id,
                    username,
                    display_name,
                    role,
                    STATUS_ACTIVE,
                    password_hash,
                    int(must_change_password),
                    at,
                    created_by,
                    at,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise AccountStoreError("username_taken") from exc
        user = self.get_user(user_id, conn)
        assert user is not None
        return user

    def get_user(self, user_id: str, conn: sqlite3.Connection | None = None) -> User | None:
        sql = "SELECT * FROM users WHERE id = ?"
        if conn is not None:
            return self._user(conn.execute(sql, (user_id,)).fetchone())
        with self._connect() as c:
            return self._user(c.execute(sql, (user_id,)).fetchone())

    def find_user(self, username: str) -> User | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)
            ).fetchone()
            return self._user(row)

    def list_users(self) -> list[User]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY created_at, username").fetchall()
            return [u for u in (self._user(r) for r in rows) if u is not None]

    def update_user(
        self, conn: sqlite3.Connection, user_id: str, at: str, **fields: object
    ) -> None:
        allowed = {
            "display_name",
            "role",
            "status",
            "password_hash",
            "must_change_password",
            "last_login_at",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise AccountStoreError(f"unknown user fields: {sorted(unknown)}")
        assignments = ", ".join(f"{name} = ?" for name in fields)
        values = [int(v) if isinstance(v, bool) else v for v in fields.values()]
        conn.execute(
            f"UPDATE users SET {assignments}, updated_at = ? WHERE id = ?",
            (*values, at, user_id),
        )

    # -- sessions ------------------------------------------------------------------------
    def insert_session(
        self,
        conn: sqlite3.Connection,
        *,
        digest: str,
        user_id: str,
        csrf_token: str,
        at: str,
        expires_at: str,
    ) -> None:
        conn.execute(
            "INSERT INTO sessions(token_digest, user_id, csrf_token, created_at, last_seen_at,"
            " expires_at) VALUES (?, ?, ?, ?, ?, ?)",
            (digest, user_id, csrf_token, at, at, expires_at),
        )

    def get_session(self, digest: str) -> SessionRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE token_digest = ?", (digest,)
            ).fetchone()
        if row is None:
            return None
        return SessionRecord(
            token_digest=row["token_digest"],
            user_id=row["user_id"],
            csrf_token=row["csrf_token"],
            created_at=row["created_at"],
            last_seen_at=row["last_seen_at"],
            expires_at=row["expires_at"],
            revoked_at=row["revoked_at"],
        )

    def touch_session(self, digest: str, at: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET last_seen_at = ?"
                " WHERE token_digest = ? AND revoked_at IS NULL",
                (at, digest),
            )

    def revoke_session(self, conn: sqlite3.Connection, digest: str, at: str, reason: str) -> bool:
        cur = conn.execute(
            "UPDATE sessions SET revoked_at = ?, revoked_reason = ?"
            " WHERE token_digest = ? AND revoked_at IS NULL",
            (at, reason, digest),
        )
        return cur.rowcount > 0

    def revoke_user_sessions(
        self,
        conn: sqlite3.Connection,
        user_id: str,
        at: str,
        reason: str,
        *,
        except_digest: str | None = None,
    ) -> int:
        sql = (
            "UPDATE sessions SET revoked_at = ?, revoked_reason = ?"
            " WHERE user_id = ? AND revoked_at IS NULL"
        )
        args: tuple = (at, reason, user_id)
        if except_digest is not None:
            sql += " AND token_digest != ?"
            args += (except_digest,)
        return conn.execute(sql, args).rowcount

    def active_session_counts(self, at: str) -> dict[str, int]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT user_id, COUNT(*) AS n FROM sessions"
                " WHERE revoked_at IS NULL AND expires_at > ? GROUP BY user_id",
                (at,),
            ).fetchall()
        return {r["user_id"]: int(r["n"]) for r in rows}

    # -- preferences (owner-scoped) ------------------------------------------------------
    def get_preferences(self, user_id: str) -> tuple[dict, int]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload, version FROM preferences WHERE user_id = ?", (user_id,)
            ).fetchone()
        if row is None:
            return {}, 0
        return json.loads(row["payload"]), int(row["version"])

    def put_preferences(self, user_id: str, payload: dict, expected_version: int, at: str) -> int:
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT version FROM preferences WHERE user_id = ?", (user_id,)
            ).fetchone()
            current = int(row["version"]) if row else 0
            if current != expected_version:
                raise AccountStoreError("version_conflict")
            text = json.dumps(payload, sort_keys=True, separators=(",", ":"))
            conn.execute(
                "INSERT INTO preferences(user_id, payload, version, updated_at)"
                " VALUES (?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET"
                " payload = excluded.payload,"
                " version = excluded.version, updated_at = excluded.updated_at",
                (user_id, text, current + 1, at),
            )
            return current + 1

    # -- audit ---------------------------------------------------------------------------
    def append_audit(
        self,
        conn: sqlite3.Connection,
        *,
        at: str,
        actor: User | None,
        action: str,
        target: User | None = None,
        detail: dict[str, object] | None = None,
        actor_label: str | None = None,
    ) -> None:
        detail_text = json.dumps(detail or {}, sort_keys=True, separators=(",", ":"))
        row = conn.execute("SELECT digest FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
        prev = row["digest"] if row else GENESIS
        actor_id = actor.id if actor else None
        target_id = target.id if target else None
        digest = _audit_digest(prev, at, actor_id, action, target_id, detail_text)
        conn.execute(
            "INSERT INTO audit(at, actor_id, actor_username, action, target_id, target_username,"
            " detail, prev_digest, digest) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                at,
                actor_id,
                actor.username if actor else actor_label,
                action,
                target_id,
                target.username if target else None,
                detail_text,
                prev,
                digest,
            ),
        )

    def audit_records(self, limit: int = 200, before_seq: int | None = None) -> list[dict]:
        sql = "SELECT * FROM audit"
        args: tuple = ()
        if before_seq is not None:
            sql += " WHERE seq < ?"
            args = (before_seq,)
        sql += " ORDER BY seq DESC LIMIT ?"
        with self._connect() as conn:
            rows = conn.execute(sql, (*args, limit)).fetchall()
        return [
            {
                "seq": r["seq"],
                "at": r["at"],
                "actor_id": r["actor_id"],
                "actor_username": r["actor_username"],
                "action": r["action"],
                "target_id": r["target_id"],
                "target_username": r["target_username"],
                "detail": json.loads(r["detail"]),
            }
            for r in rows
        ]

    def latest_target_event(self, target_id: str, actions: tuple[str, ...]) -> dict | None:
        """The most recent audit row about ``target_id`` whose action is one of ``actions``
        (read-only). Used to derive the manual execution permission from its grant and revoke
        records, so the permission needs no schema change and inherits the audit chain."""
        if not actions:
            return None
        marks = ", ".join("?" for _ in actions)
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT seq, at, actor_username, action, detail FROM audit"  # noqa: S608
                f" WHERE target_id = ? AND action IN ({marks}) ORDER BY seq DESC LIMIT 1",
                (target_id, *actions),
            ).fetchone()
        return dict(row) if row else None

    def login_events_since(self, since_iso: str) -> list[dict]:
        """Raw sign-in audit rows (``LOGIN_FAILED`` / ``LOGIN_SUCCEEDED``) at or after
        ``since_iso``, oldest first. Read-only; used to rebuild the sign-in rate limiter after a
        restart (B-3). ``detail`` is returned as stored text: the caller parses defensively."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT at, action, actor_username, target_username, detail FROM audit"
                " WHERE action IN ('LOGIN_FAILED', 'LOGIN_SUCCEEDED') AND at >= ?"
                " ORDER BY seq",
                (since_iso,),
            ).fetchall()
        return [dict(r) for r in rows]

    def verify_audit_chain(self) -> tuple[bool, int | None]:
        """(intact, first broken sequence number or None)."""
        prev = GENESIS
        with self._connect() as conn:
            for r in conn.execute("SELECT * FROM audit ORDER BY seq"):
                expected = _audit_digest(
                    prev, r["at"], r["actor_id"], r["action"], r["target_id"], r["detail"]
                )
                if r["prev_digest"] != prev or r["digest"] != expected:
                    return False, int(r["seq"])
                prev = r["digest"]
        return True, None
