"""Authentication, sessions, first-run setup and account administration.

Decisions are made here from server-side account data only; a client never supplies a role.
Every privileged operation re-checks that the actor is an active administrator (the HTTP gate
checks too: defence in depth). Every security event is written to the append-only audit log in
the same transaction as the change it records.

No password, temporary password, setup code or session token is ever written to the audit log or
to application logs.
"""

from __future__ import annotations

import hmac
import json
import logging
import re
import secrets
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from johanna.backend.auth.passwords import (
    PRODUCTION,
    PasswordPolicyError,
    ScryptParams,
    check_policy,
    generate_setup_code,
    generate_temporary_password,
    hash_password,
    needs_rehash,
    verify_password,
)
from johanna.persistence.accounts import (
    ROLE_ADMIN,
    ROLE_TRADER,
    ROLES,
    STATUS_ACTIVE,
    STATUS_SUSPENDED,
    AccountStore,
    AccountStoreError,
    SessionRecord,
    User,
    now_iso,
    token_digest,
)

_log = logging.getLogger(__name__)

# Manual real-account execution permission (2026-12-10). It is NOT a role: an administrator
# grants it to a named user, it defaults to absent, and its state is derived from these
# append-only, hash-chained audit records (no schema change). A broken chain denies it.
MANUAL_EXECUTION_GRANTED = "MANUAL_EXECUTION_GRANTED"
MANUAL_EXECUTION_REVOKED = "MANUAL_EXECUTION_REVOKED"
_MANUAL_EXECUTION_EVENTS = (MANUAL_EXECUTION_GRANTED, MANUAL_EXECUTION_REVOKED)

# 3-64 characters: an optional leading "@" (handle style, e.g. "@thato_n"), then a letter or digit,
# then letters, digits and . _ @ + -. No spaces.
USERNAME = re.compile(r"(?=.{3,64}\Z)@?[A-Za-z0-9][A-Za-z0-9._@+-]*")
_TOUCH_INTERVAL = timedelta(seconds=60)


class AuthError(Exception):
    """A refused authentication or account request. ``message`` is safe to show to users."""

    def __init__(self, code: str, status: int, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.status = status
        self.message = message


@dataclass(frozen=True)
class Session:
    token: str  # only returned at creation (sent once as an HttpOnly cookie)
    csrf_token: str
    user: User
    expires_at: str


@dataclass(frozen=True)
class ResolvedSession:
    user: User
    record: SessionRecord


class RateLimiter:
    """Sliding-window failure counter per key, in memory. After a restart it is rebuilt from the
    sign-in audit (``seed``, B-3), so restarting the backend does not grant fresh attempts."""

    def __init__(self, max_failures: int, window: timedelta) -> None:
        self.max_failures = max_failures
        self.window = window
        self._failures: dict[str, deque[datetime]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: datetime) -> deque[datetime]:
        q = self._failures.setdefault(key, deque())
        while q and now - q[0] >= self.window:
            q.popleft()
        return q

    def retry_after(self, keys: list[str], now: datetime) -> int:
        """Seconds until every key is below the limit (0 = allowed)."""
        wait = 0.0
        with self._lock:
            for key in keys:
                q = self._prune(key, now)
                if len(q) >= self.max_failures:
                    wait = max(wait, (q[0] + self.window - now).total_seconds())
        return int(wait) + (1 if wait else 0)

    def failure(self, keys: list[str], now: datetime) -> None:
        with self._lock:
            for key in keys:
                self._prune(key, now).append(now)

    def reset(self, keys: list[str]) -> None:
        with self._lock:
            for key in keys:
                self._failures.pop(key, None)

    def seed(self, events: list[tuple[datetime, list[str], str]], now: datetime) -> None:
        """Replay ``(at, keys, kind)`` events in time order; ``kind`` is ``failure`` or
        ``reset``. Events outside the window are pruned by the normal rules."""
        for at, keys, kind in sorted(events, key=lambda e: e[0]):
            if now - at >= self.window or at > now:
                continue  # expired, or a future time that must not extend a lock-out
            if kind == "failure":
                self.failure(keys, at)
            elif kind == "reset":
                self.reset(keys)


class AuthService:
    def __init__(
        self,
        store: AccountStore,
        *,
        idle_timeout: timedelta = timedelta(minutes=120),
        absolute_lifetime: timedelta = timedelta(hours=12),
        hash_params: ScryptParams = PRODUCTION,
        max_failures: int = 5,
        failure_window: timedelta = timedelta(minutes=15),
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store
        self.idle_timeout = idle_timeout
        self.absolute_lifetime = absolute_lifetime
        self.hash_params = hash_params
        self.limiter = RateLimiter(max_failures, failure_window)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._setup_lock = threading.Lock()
        self._dummy_hash = hash_password(secrets.token_urlsafe(16), hash_params)
        self._setup_code: str | None = generate_setup_code() if self.setup_required() else None
        self.seeded_events, self.seed_skipped = self._seed_limiter()

    def _seed_limiter(self) -> tuple[int, int]:
        """B-3: rebuild the sign-in limiter from the audit of the last window. Never blocks
        start-up or sign-in: on any read failure the limiter starts empty (the old behaviour).
        Keys are rebuilt conservatively and never invented: a failure for an unknown username
        restores only its IP key. Setup-code failures are not audited and stay in memory."""
        now = self.now()
        try:
            rows = self.store.login_events_since(self._iso(now - self.limiter.window))
        except Exception:  # noqa: BLE001 - seeding is best effort
            _log.warning("sign-in limiter: audit unavailable, starting empty")
            return 0, 0
        events, skipped = [], 0
        for row in rows:
            try:
                at = datetime.fromisoformat(str(row["at"]).replace("Z", "+00:00"))
                if at.tzinfo is None:
                    raise ValueError("naive time")
                remote = json.loads(row["detail"]).get("remote")
                if not isinstance(remote, str) or not remote:
                    raise ValueError("no remote")
            except (KeyError, TypeError, ValueError, AttributeError):
                skipped += 1
                continue
            keys = [f"ip:{remote}"]
            if row["action"] == "LOGIN_FAILED":
                if row.get("target_username"):
                    keys.insert(0, f"user:{str(row['target_username']).lower()}")
                events.append((at.astimezone(UTC), keys, "failure"))
            else:
                if row.get("actor_username"):
                    keys.insert(0, f"user:{str(row['actor_username']).lower()}")
                events.append((at.astimezone(UTC), keys, "reset"))
        self.limiter.seed(events, now)
        if skipped:
            _log.warning("sign-in limiter: %d malformed audit row(s) skipped", skipped)
        return len(events), skipped

    # -- helpers -------------------------------------------------------------------------
    def now(self) -> datetime:
        return self._clock().astimezone(UTC)

    def _iso(self, moment: datetime | None = None) -> str:
        return now_iso(moment or self.now())

    def _new_session(self, conn, user: User) -> Session:
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32)
        now = self.now()
        expires = self._iso(now + self.absolute_lifetime)
        self.store.insert_session(
            conn,
            digest=token_digest(token),
            user_id=user.id,
            csrf_token=csrf,
            at=self._iso(now),
            expires_at=expires,
        )
        return Session(token=token, csrf_token=csrf, user=user, expires_at=expires)

    @staticmethod
    def _validate_username(username: object) -> str:
        if not isinstance(username, str) or not USERNAME.fullmatch(username.strip()):
            raise AuthError(
                "invalid_username",
                400,
                "Username must be 3-64 characters with no spaces: letters, digits and . _ @ + -, "
                "starting with a letter, a digit or @ followed by a letter or digit",
            )
        return username.strip()

    @staticmethod
    def _validate_display_name(name: object, fallback: str) -> str:
        if name is None or (isinstance(name, str) and not name.strip()):
            return fallback
        if not isinstance(name, str) or len(name.strip()) > 80:
            raise AuthError("invalid_display_name", 400, "Display name must be 1-80 characters.")
        return name.strip()

    def _require_admin(self, actor: User) -> User:
        current = self.store.get_user(actor.id)
        if current is None or current.role != ROLE_ADMIN or current.status != STATUS_ACTIVE:
            raise AuthError("forbidden", 403, "Administrator access is required.")
        return current

    def _target(self, conn, user_id: str) -> User:
        target = self.store.get_user(user_id, conn)
        if target is None:
            raise AuthError("not_found", 404, "Account not found.")
        return target

    # -- first-run setup -----------------------------------------------------------------
    def setup_required(self) -> bool:
        return self.store.count_admins(active_only=False) == 0

    def setup_code(self) -> str | None:
        """The one-time setup code (for the local launcher/console only; never served)."""
        return self._setup_code if self.setup_required() else None

    def complete_setup(
        self, *, code: str, username: str, display_name: str | None, password: str, remote: str
    ) -> Session:
        keys = [f"setup:{remote}"]
        now = self.now()
        wait = self.limiter.retry_after(keys, now)
        if wait:
            raise AuthError("rate_limited", 429, f"Too many attempts. Try again in {wait} s.")
        with self._setup_lock:
            expected = self._setup_code
            if not self.setup_required() or expected is None:
                raise AuthError("setup_unavailable", 403, "Initial setup is not available.")
            if not isinstance(code, str) or not hmac.compare_digest(
                code.strip().upper().encode(), expected.encode()
            ):
                self.limiter.failure(keys, now)
                raise AuthError("invalid_setup_code", 403, "The setup code is not valid.")
            name = self._validate_username(username)
            try:
                check_policy(password, username=name)
            except PasswordPolicyError as exc:
                raise AuthError("weak_password", 400, str(exc)) from exc
            with self.store.transaction() as conn:
                # Atomic re-check under the database write lock: a concurrent request (thread or
                # process) that got here first has already created the administrator.
                if self.store.count_admins(conn, active_only=False) != 0:
                    raise AuthError("setup_unavailable", 403, "Initial setup is not available.")
                at = self._iso()
                user = self.store.insert_user(
                    conn,
                    username=name,
                    display_name=self._validate_display_name(display_name, name),
                    role=ROLE_ADMIN,
                    password_hash=hash_password(password, self.hash_params),
                    must_change_password=False,
                    created_by=None,
                    at=at,
                )
                self.store.append_audit(
                    conn, at=at, actor=user, action="SETUP_ADMIN_CREATED", target=user
                )
                session = self._new_session(conn, user)
            self._setup_code = None
            self.limiter.reset(keys)
            return session

    # -- sign-in / sessions --------------------------------------------------------------
    def authenticate(self, username: object, password: object, *, remote: str) -> Session:
        name = username.strip() if isinstance(username, str) else ""
        keys = [f"user:{name.lower()}", f"ip:{remote}"]
        now = self.now()
        wait = self.limiter.retry_after(keys, now)
        if wait:
            raise AuthError(
                "rate_limited", 429, f"Too many failed sign-in attempts. Try again in {wait} s."
            )
        user = self.store.find_user(name) if name else None
        secret = password if isinstance(password, str) else ""
        valid = verify_password(secret, user.password_hash if user else self._dummy_hash)
        if not (user and valid and user.status == STATUS_ACTIVE):
            self.limiter.failure(keys, now)
            reason = "bad_credentials" if user is None or not valid else "suspended"
            with self.store.transaction() as conn:
                self.store.append_audit(
                    conn,
                    at=self._iso(now),
                    actor=None,
                    actor_label="anonymous",
                    action="LOGIN_FAILED",
                    target=user,
                    detail={"reason": reason, "remote": remote},
                )
            raise AuthError("invalid_credentials", 401, "Username or password is incorrect.")
        self.limiter.reset(keys)
        with self.store.transaction() as conn:
            at = self._iso(now)
            fields: dict[str, object] = {"last_login_at": at}
            if needs_rehash(user.password_hash, self.hash_params):
                fields["password_hash"] = hash_password(secret, self.hash_params)
            self.store.update_user(conn, user.id, at, **fields)
            self.store.append_audit(
                conn, at=at, actor=user, action="LOGIN_SUCCEEDED", detail={"remote": remote}
            )
            fresh = self.store.get_user(user.id, conn)
            assert fresh is not None
            return self._new_session(conn, fresh)

    def resolve(self, token: str | None) -> ResolvedSession | None:
        if not token:
            return None
        digest = token_digest(token)
        record = self.store.get_session(digest)
        if record is None or record.revoked_at is not None:
            return None
        now = self.now()
        if datetime.fromisoformat(record.expires_at) <= now:
            return None
        last_seen = datetime.fromisoformat(record.last_seen_at)
        if last_seen + self.idle_timeout <= now:
            with self.store.transaction() as conn:
                self.store.revoke_session(conn, digest, self._iso(now), "idle_timeout")
            return None
        user = self.store.get_user(record.user_id)
        if user is None or user.status != STATUS_ACTIVE:
            return None
        if now - last_seen >= _TOUCH_INTERVAL:
            self.store.touch_session(digest, self._iso(now))
        return ResolvedSession(user=user, record=record)

    def logout(self, token: str) -> None:
        digest = token_digest(token)
        record = self.store.get_session(digest)
        with self.store.transaction() as conn:
            if self.store.revoke_session(conn, digest, self._iso(), "logout") and record:
                user = self.store.get_user(record.user_id, conn)
                self.store.append_audit(conn, at=self._iso(), actor=user, action="LOGOUT")

    def change_password(self, resolved: ResolvedSession, current: object, new: object) -> None:
        user = resolved.user
        if not isinstance(current, str) or not verify_password(current, user.password_hash):
            raise AuthError("invalid_credentials", 403, "The current password is incorrect.")
        if not isinstance(new, str):
            raise AuthError("weak_password", 400, "A new password is required.")
        try:
            check_policy(new, username=user.username)
        except PasswordPolicyError as exc:
            raise AuthError("weak_password", 400, str(exc)) from exc
        if verify_password(new, user.password_hash):
            raise AuthError("weak_password", 400, "The new password must be different.")
        with self.store.transaction() as conn:
            at = self._iso()
            self.store.update_user(
                conn,
                user.id,
                at,
                password_hash=hash_password(new, self.hash_params),
                must_change_password=False,
            )
            revoked = self.store.revoke_user_sessions(
                conn, user.id, at, "password_changed", except_digest=resolved.record.token_digest
            )
            self.store.append_audit(
                conn,
                at=at,
                actor=user,
                action="PASSWORD_CHANGED",
                target=user,
                detail={"other_sessions_revoked": revoked},
            )

    def update_profile(self, resolved: ResolvedSession, display_name: object) -> User:
        user = resolved.user
        name = self._validate_display_name(display_name, user.username)
        with self.store.transaction() as conn:
            self.store.update_user(conn, user.id, self._iso(), display_name=name)
            fresh = self.store.get_user(user.id, conn)
        assert fresh is not None
        return fresh

    # -- administration ------------------------------------------------------------------
    def list_users(self, actor: User) -> list[dict[str, object]]:
        self._require_admin(actor)
        counts = self.store.active_session_counts(self._iso())
        intact = self.store.verify_audit_chain()[0]
        return [
            {
                **u.public(),
                "active_sessions": counts.get(u.id, 0),
                "manual_execution": bool(
                    self.manual_execution_permission(u, chain_intact=intact)["permitted"]
                ),
            }
            for u in self.store.list_users()
        ]

    def create_user(
        self, actor: User, *, username: object, display_name: object, role: object
    ) -> tuple[User, str]:
        admin = self._require_admin(actor)
        name = self._validate_username(username)
        if role not in ROLES:
            raise AuthError("invalid_role", 400, "Role must be ADMINISTRATOR or TRADER.")
        temporary = generate_temporary_password()
        with self.store.transaction() as conn:
            at = self._iso()
            try:
                user = self.store.insert_user(
                    conn,
                    username=name,
                    display_name=self._validate_display_name(display_name, name),
                    role=str(role),
                    password_hash=hash_password(temporary, self.hash_params),
                    must_change_password=True,
                    created_by=admin.id,
                    at=at,
                )
            except AccountStoreError as exc:
                raise AuthError("username_taken", 409, "That username is already in use.") from exc
            self.store.append_audit(
                conn,
                at=at,
                actor=admin,
                action="USER_CREATED",
                target=user,
                detail={"role": user.role},
            )
        return user, temporary

    def _guard_last_admin(self, conn, target: User, *, losing_admin: bool) -> None:
        if (
            losing_admin
            and target.role == ROLE_ADMIN
            and target.status == STATUS_ACTIVE
            and self.store.count_admins(conn) <= 1
        ):
            raise AuthError(
                "last_administrator",
                409,
                "This is the last active administrator. Create or reactivate another "
                "administrator first.",
            )

    def set_role(self, actor: User, user_id: str, role: object) -> User:
        admin = self._require_admin(actor)
        if role not in ROLES:
            raise AuthError("invalid_role", 400, "Role must be ADMINISTRATOR or TRADER.")
        with self.store.transaction() as conn:
            target = self._target(conn, user_id)
            if target.role == role:
                return target
            self._guard_last_admin(conn, target, losing_admin=role != ROLE_ADMIN)
            at = self._iso()
            self.store.update_user(conn, target.id, at, role=str(role))
            revoked = self.store.revoke_user_sessions(conn, target.id, at, "role_changed")
            self.store.append_audit(
                conn,
                at=at,
                actor=admin,
                action="ROLE_CHANGED",
                target=target,
                detail={"from": target.role, "to": role, "sessions_revoked": revoked},
            )
            fresh = self.store.get_user(target.id, conn)
        assert fresh is not None
        return fresh

    def set_status(self, actor: User, user_id: str, status: object) -> User:
        admin = self._require_admin(actor)
        if status not in (STATUS_ACTIVE, STATUS_SUSPENDED):
            raise AuthError("invalid_status", 400, "Status must be ACTIVE or SUSPENDED.")
        with self.store.transaction() as conn:
            target = self._target(conn, user_id)
            if target.status == status:
                return target
            self._guard_last_admin(conn, target, losing_admin=status == STATUS_SUSPENDED)
            at = self._iso()
            self.store.update_user(conn, target.id, at, status=str(status))
            detail: dict[str, object] = {}
            if status == STATUS_SUSPENDED:
                detail["sessions_revoked"] = self.store.revoke_user_sessions(
                    conn, target.id, at, "suspended"
                )
            self.store.append_audit(
                conn,
                at=at,
                actor=admin,
                action="USER_SUSPENDED" if status == STATUS_SUSPENDED else "USER_REACTIVATED",
                target=target,
                detail=detail,
            )
            fresh = self.store.get_user(target.id, conn)
        assert fresh is not None
        return fresh

    def reset_password(self, actor: User, user_id: str) -> tuple[User, str]:
        admin = self._require_admin(actor)
        temporary = generate_temporary_password()
        with self.store.transaction() as conn:
            target = self._target(conn, user_id)
            at = self._iso()
            self.store.update_user(
                conn,
                target.id,
                at,
                password_hash=hash_password(temporary, self.hash_params),
                must_change_password=True,
            )
            revoked = self.store.revoke_user_sessions(conn, target.id, at, "password_reset")
            self.store.append_audit(
                conn,
                at=at,
                actor=admin,
                action="PASSWORD_RESET",
                target=target,
                detail={"sessions_revoked": revoked},
            )
            fresh = self.store.get_user(target.id, conn)
        assert fresh is not None
        return fresh, temporary

    def revoke_sessions(self, actor: User, user_id: str) -> int:
        admin = self._require_admin(actor)
        with self.store.transaction() as conn:
            target = self._target(conn, user_id)
            at = self._iso()
            revoked = self.store.revoke_user_sessions(conn, target.id, at, "revoked_by_admin")
            self.store.append_audit(
                conn,
                at=at,
                actor=admin,
                action="SESSIONS_REVOKED",
                target=target,
                detail={"sessions_revoked": revoked},
            )
        return revoked

    # -- manual real-account execution permission ---------------------------------------
    def manual_execution_permission(
        self, user: User | object, *, chain_intact: bool | None = None
    ) -> dict[str, object]:
        """Whether ``user`` may submit manual real-account orders, read fresh on every call.
        Denied unless ALL hold: the account exists and is ACTIVE now, the audit chain is
        intact, and the latest grant/revoke record for the account is a grant."""
        denied = {"permitted": False, "grant_seq": None, "granted_at": None, "granted_by": None}
        user_id = getattr(user, "id", None)
        current = self.store.get_user(user_id) if isinstance(user_id, str) else None
        if current is None or current.status != STATUS_ACTIVE:
            return {**denied, "code": "ACCOUNT_NOT_ACTIVE"}
        intact = self.store.verify_audit_chain()[0] if chain_intact is None else chain_intact
        if not intact:
            return {**denied, "code": "AUDIT_CHAIN_BROKEN"}
        latest = self.store.latest_target_event(current.id, _MANUAL_EXECUTION_EVENTS)
        if latest is None:
            return {**denied, "code": "NOT_GRANTED"}
        if latest["action"] != MANUAL_EXECUTION_GRANTED:
            return {**denied, "code": "REVOKED"}
        return {
            "permitted": True,
            "code": "GRANTED",
            "grant_seq": int(latest["seq"]),
            "granted_at": latest["at"],
            "granted_by": latest["actor_username"],
        }

    def set_manual_execution(
        self, actor: User, user_id: str, granted: object, reason: object
    ) -> dict[str, object]:
        """Grant or revoke the manual execution permission (administrators only; audited)."""
        admin = self._require_admin(actor)
        if granted is not True and granted is not False:
            raise AuthError("invalid_grant", 400, "granted must be true or false.")
        if not isinstance(reason, str) or not 3 <= len(reason.strip()) <= 200:
            raise AuthError("invalid_reason", 400, "A reason (3-200 characters) is required.")
        with self.store.transaction() as conn:
            target = self._target(conn, user_id)
            if granted and target.status != STATUS_ACTIVE:
                raise AuthError(
                    "user_not_active", 409, "Only an active account can be given this permission."
                )
        before = self.manual_execution_permission(target)
        if before["code"] == "AUDIT_CHAIN_BROKEN":
            raise AuthError(
                "audit_chain_broken", 409, "The security audit is not intact; nothing changed."
            )
        if bool(before["permitted"]) is granted:
            return {"user_id": target.id, "changed": False, **before}
        with self.store.transaction() as conn:
            self.store.append_audit(
                conn,
                at=self._iso(),
                actor=admin,
                action=MANUAL_EXECUTION_GRANTED if granted else MANUAL_EXECUTION_REVOKED,
                target=target,
                detail={"reason": reason.strip()},
            )
        return {"user_id": target.id, "changed": True, **self.manual_execution_permission(target)}

    def record_event(self, actor: User | None, action: str, detail: dict) -> None:
        """Append an attributed operator event to the security audit (B-2). ``actor`` None is
        recorded as 'anonymous' (it cannot happen behind the gate for administrator routes)."""
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{2,63}", action):
            raise ValueError("audit action must be an upper-case code")
        with self.store.transaction() as conn:
            self.store.append_audit(
                conn,
                at=self._iso(),
                actor=actor,
                actor_label=None if actor else "anonymous",
                action=action,
                detail=dict(detail),
            )

    def audit(self, actor: User, *, limit: int = 200, before: int | None = None) -> dict:
        self._require_admin(actor)
        intact, broken = self.store.verify_audit_chain()
        return {
            "records": self.store.audit_records(limit=limit, before_seq=before),
            "chain_intact": intact,
            "first_broken_seq": broken,
        }


__all__ = [
    "ROLE_ADMIN",
    "ROLE_TRADER",
    "AuthError",
    "AuthService",
    "ResolvedSession",
    "Session",
]
