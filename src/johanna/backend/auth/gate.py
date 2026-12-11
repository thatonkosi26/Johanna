"""Authentication and authorisation gate: WSGI middleware in front of ``BackendAPI``.

Every request passes through here first. The gate

1. applies the backend's Host/Origin checks (DNS rebinding and cross-origin protection);
2. resolves the session from the HttpOnly ``johanna_session`` cookie (server-side record);
3. looks up the route's required level in ``permissions`` (unknown routes: administrator);
4. requires the session's CSRF token in ``X-CSRF-Token`` for every state-changing request;
5. serves the authentication, own-account and user-management endpoints itself;
6. forwards everything else to the business router unchanged.

The role used for every decision comes from the account store, never from the request.
"""

from __future__ import annotations

import hmac
import io
import json
import logging
import re
from collections.abc import Callable
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs

from johanna.backend.auth.permissions import (
    ADMIN,
    DENY,
    PUBLIC,
    TRADER,
    TRADER_PREFERENCE_KEYS,
    required_level,
)
from johanna.backend.auth.service import AuthError, AuthService, ResolvedSession, Session
from johanna.persistence.accounts import ROLE_ADMIN, AccountStoreError

LOGGER = logging.getLogger("johanna.auth")
COOKIE = "johanna_session"
CSRF_HEADER = "HTTP_X_CSRF_TOKEN"
USER_ENVIRON = "johanna.user"
_STATE_CHANGING = frozenset({"POST", "PUT", "PATCH", "DELETE"})
# Routes a user with a temporary password may still use (to change it, or to sign out).
_PASSWORD_CHANGE_ALLOWED = frozenset(
    {"/auth/session", "/auth/logout", "/api/me", "/api/me/password"}
)
_ADMIN_USER = re.compile(
    r"/api/admin/users/([0-9a-f]{32})/(role|status|reset-password|revoke-sessions|manual-execution)"
)
_PREFERENCES_LIMIT = 16_384
_PRE_SESSION = frozenset({"/auth/login", "/auth/setup"})


class AuthGate:
    def __init__(
        self, inner: Callable, auth: AuthService, workspace: Callable | None = None
    ) -> None:
        self.inner = inner
        self.auth = auth
        self.workspace = workspace  # /api/workspace/* (operating mode, account, features)

    # -- WSGI entry ----------------------------------------------------------------------
    def __call__(self, environ: dict, start_response: Callable) -> list[bytes]:
        try:
            return self._handle(environ, start_response)
        except Exception:
            LOGGER.exception("Unhandled authentication gate error")
            return self._json(
                start_response, HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "internal_error"}
            )

    def _handle(self, environ: dict, start_response: Callable) -> list[bytes]:
        method = environ.get("REQUEST_METHOD", "GET")
        path = environ.get("PATH_INFO", "/")
        host_check = getattr(self.inner, "_host_allowed", None)
        if host_check is not None and not host_check(environ):
            return self._json(
                start_response, HTTPStatus.MISDIRECTED_REQUEST, {"error": "host_not_allowed"}
            )
        level = required_level(method, path)
        if level == DENY:  # default-deny: unclassified routes exist for nobody
            return self._json(start_response, HTTPStatus.NOT_FOUND, {"error": "not_found"})
        token = _cookie(environ)
        resolved = self.auth.resolve(token)
        if level != PUBLIC:
            if resolved is None:
                return self._json(
                    start_response,
                    HTTPStatus.UNAUTHORIZED,
                    {"error": "authentication_required", "message": "Please sign in."},
                    clear_cookie=token is not None,
                )
            if level == ADMIN and resolved.user.role != ROLE_ADMIN:
                return self._json(
                    start_response,
                    HTTPStatus.FORBIDDEN,
                    {"error": "forbidden", "message": "Administrator access is required."},
                )
            if resolved.user.must_change_password and path not in _PASSWORD_CHANGE_ALLOWED:
                return self._json(
                    start_response,
                    HTTPStatus.FORBIDDEN,
                    {
                        "error": "password_change_required",
                        "message": "Choose a new password to continue.",
                    },
                )
        # Sign-in and setup are pre-session (JSON-only bodies plus the Origin check above);
        # every other state-changing request needs the session's CSRF token.
        if (
            method in _STATE_CHANGING
            and path not in _PRE_SESSION
            and resolved is not None
            and not _csrf_ok(environ, resolved)
        ):
            return self._json(
                start_response,
                HTTPStatus.FORBIDDEN,
                {"error": "csrf_failed", "message": "The request could not be verified."},
            )
        environ[USER_ENVIRON] = resolved.user if resolved else None
        if (
            path == "/api/preferences"
            and method == "POST"
            and resolved is not None
            and resolved.user.role != ROLE_ADMIN
        ):
            refused = self._restrict_trader_preferences(environ, start_response)
            if refused is not None:
                return refused
        try:
            if path.startswith("/auth/"):
                return self._auth_route(environ, start_response, method, path, token, resolved)
            if path == "/api/me" or path.startswith("/api/me/"):
                assert resolved is not None
                return self._me_route(environ, start_response, method, path, resolved)
            if path.startswith("/api/admin/"):
                assert resolved is not None
                return self._admin_route(environ, start_response, method, path, resolved)
            if self.workspace is not None and self.workspace.handles(path):
                assert resolved is not None
                status, payload = self.workspace(environ, resolved.user)
                return self._json(start_response, HTTPStatus(status), payload)
        except AuthError as exc:
            headers = []
            if exc.status == 429:
                headers.append(("Retry-After", "60"))
            return self._json(
                start_response,
                HTTPStatus(exc.status),
                {"error": exc.code, "message": exc.message},
                extra=headers,
            )
        return self.inner(environ, start_response)

    def _restrict_trader_preferences(self, environ, start_response) -> list[bytes] | None:
        """Allow a trader only the display preferences; the body is re-buffered for the router."""
        body = _json_body(environ)
        if isinstance(body, tuple):
            return self._json(start_response, *body)
        refused = sorted(set(body) - TRADER_PREFERENCE_KEYS)
        if refused:
            return self._json(
                start_response,
                HTTPStatus.FORBIDDEN,
                {
                    "error": "forbidden",
                    "message": "Administrator access is required to change: " + ", ".join(refused),
                },
            )
        raw = json.dumps(body).encode("utf-8")
        environ["wsgi.input"] = io.BytesIO(raw)
        environ["CONTENT_LENGTH"] = str(len(raw))
        return None

    # -- /auth/* -------------------------------------------------------------------------
    def _auth_route(self, environ, start_response, method, path, token, resolved):
        if path == "/auth/session" and method == "GET":
            if resolved is None:
                return self._json(
                    start_response,
                    HTTPStatus.OK,
                    {"authenticated": False, "setup_required": self.auth.setup_required()},
                    clear_cookie=token is not None,
                )
            return self._json(start_response, HTTPStatus.OK, self._session_payload(resolved))
        if path == "/auth/logout" and method == "POST":
            if token and resolved is not None:
                self.auth.logout(token)
            return self._json(
                start_response, HTTPStatus.OK, {"signed_out": True}, clear_cookie=True
            )
        if path in ("/auth/login", "/auth/setup") and method == "POST":
            body = _json_body(environ)
            if isinstance(body, tuple):
                return self._json(start_response, *body)
            remote = environ.get("REMOTE_ADDR") or "unknown"
            if path == "/auth/login":
                session = self.auth.authenticate(
                    body.get("username"), body.get("password"), remote=remote
                )
                status = HTTPStatus.OK
            else:
                session = self.auth.complete_setup(
                    code=str(body.get("setup_code", "")),
                    username=body.get("username"),
                    display_name=body.get("display_name"),
                    password=body.get("password") if isinstance(body.get("password"), str) else "",
                    remote=remote,
                )
                status = HTTPStatus.CREATED
            return self._json(
                start_response,
                status,
                _new_session_payload(session),
                set_cookie=session,
                secure=environ.get("wsgi.url_scheme") == "https",
            )
        return self._json(start_response, HTTPStatus.NOT_FOUND, {"error": "not_found"})

    def _session_payload(self, resolved: ResolvedSession) -> dict:
        return {
            "authenticated": True,
            "setup_required": False,
            "user": resolved.user.public(),
            "csrf_token": resolved.record.csrf_token,
            "expires_at": resolved.record.expires_at,
            "idle_timeout_seconds": int(self.auth.idle_timeout.total_seconds()),
        }

    # -- /api/me* (own account only; no identifier is accepted) --------------------------
    def _me_route(self, environ, start_response, method, path, resolved: ResolvedSession):
        user = resolved.user
        if path == "/api/me" and method == "GET":
            return self._json(start_response, HTTPStatus.OK, {"user": user.public()})
        body = _json_body(environ) if method == "POST" else {}
        if isinstance(body, tuple):
            return self._json(start_response, *body)
        if path == "/api/me/profile" and method == "POST":
            fresh = self.auth.update_profile(resolved, body.get("display_name"))
            return self._json(start_response, HTTPStatus.OK, {"user": fresh.public()})
        if path == "/api/me/password" and method == "POST":
            self.auth.change_password(
                resolved, body.get("current_password"), body.get("new_password")
            )
            fresh = self.auth.store.get_user(user.id)
            return self._json(
                start_response,
                HTTPStatus.OK,
                {"changed": True, "user": fresh.public() if fresh else None},
            )
        if path == "/api/me/preferences":
            if method == "GET":
                prefs, version = self.auth.store.get_preferences(user.id)
                return self._json(
                    start_response, HTTPStatus.OK, {"preferences": prefs, "version": version}
                )
            prefs = body.get("preferences")
            expected = body.get("expected_version", 0)
            if not isinstance(prefs, dict) or not isinstance(expected, int):
                return self._json(
                    start_response,
                    HTTPStatus.BAD_REQUEST,
                    {
                        "error": "invalid_body",
                        "message": "preferences (object) and expected_version",
                    },
                )
            if len(json.dumps(prefs)) > _PREFERENCES_LIMIT:
                return self._json(
                    start_response, HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "too_large"}
                )
            try:
                version = self.auth.store.put_preferences(
                    user.id, prefs, expected, self.auth._iso()
                )
            except AccountStoreError:
                return self._json(
                    start_response, HTTPStatus.CONFLICT, {"error": "version_conflict"}
                )
            return self._json(
                start_response, HTTPStatus.OK, {"preferences": prefs, "version": version}
            )
        return self._json(start_response, HTTPStatus.NOT_FOUND, {"error": "not_found"})

    # -- /api/admin/* (administrator; the service re-checks the actor) -------------------
    def _admin_route(self, environ, start_response, method, path, resolved: ResolvedSession):
        actor = resolved.user
        if path == "/api/admin/users":
            if method == "GET":
                return self._json(
                    start_response, HTTPStatus.OK, {"users": self.auth.list_users(actor)}
                )
            body = _json_body(environ)
            if isinstance(body, tuple):
                return self._json(start_response, *body)
            user, temporary = self.auth.create_user(
                actor,
                username=body.get("username"),
                display_name=body.get("display_name"),
                role=body.get("role"),
            )
            return self._json(
                start_response,
                HTTPStatus.CREATED,
                {
                    "user": user.public(),
                    "temporary_password": temporary,
                    "note": "Shown once. Give it to the user through a trusted channel; they "
                    "must choose a new password at first sign-in.",
                },
            )
        if path == "/api/admin/audit" and method == "GET":
            query = parse_qs(environ.get("QUERY_STRING", ""))
            limit = _int(query.get("limit", ["200"])[0], 1, 500, 200)
            before = query.get("before", [None])[0]
            before_seq = _int(before, 1, 2**62, None) if before else None
            return self._json(
                start_response,
                HTTPStatus.OK,
                self.auth.audit(actor, limit=limit, before=before_seq),
            )
        match = _ADMIN_USER.fullmatch(path)
        if match and method == "POST":
            user_id, action = match.groups()
            body = _json_body(environ) if action in ("role", "status", "manual-execution") else {}
            if isinstance(body, tuple):
                return self._json(start_response, *body)
            if action == "role":
                user = self.auth.set_role(actor, user_id, body.get("role"))
                return self._json(start_response, HTTPStatus.OK, {"user": user.public()})
            if action == "status":
                user = self.auth.set_status(actor, user_id, body.get("status"))
                return self._json(start_response, HTTPStatus.OK, {"user": user.public()})
            if action == "manual-execution":
                # Grant or revoke manual real-account execution for one named account. Not a
                # role; audited; checked again on every manual submission.
                state = self.auth.set_manual_execution(
                    actor, user_id, body.get("granted"), body.get("reason")
                )
                return self._json(start_response, HTTPStatus.OK, {"manual_execution": state})
            if action == "reset-password":
                user, temporary = self.auth.reset_password(actor, user_id)
                return self._json(
                    start_response,
                    HTTPStatus.OK,
                    {
                        "user": user.public(),
                        "temporary_password": temporary,
                        "note": "Shown once. All of the user's sessions were signed out.",
                    },
                )
            revoked = self.auth.revoke_sessions(actor, user_id)
            return self._json(start_response, HTTPStatus.OK, {"sessions_revoked": revoked})
        return self._json(start_response, HTTPStatus.NOT_FOUND, {"error": "not_found"})

    # -- responses -----------------------------------------------------------------------
    @staticmethod
    def _json(
        start_response: Callable,
        status: HTTPStatus,
        payload: dict,
        *,
        set_cookie: Session | None = None,
        clear_cookie: bool = False,
        secure: bool = False,
        extra: list[tuple[str, str]] | None = None,
    ) -> list[bytes]:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        headers = [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
            *(extra or []),
        ]
        flags = "; HttpOnly; SameSite=Strict; Path=/" + ("; Secure" if secure else "")
        if set_cookie is not None:
            headers.append(("Set-Cookie", f"{COOKIE}={set_cookie.token}{flags}"))
        elif clear_cookie:
            headers.append(("Set-Cookie", f"{COOKIE}=; Max-Age=0{flags}"))
        start_response(f"{status.value} {status.phrase}", headers)
        return [body]


def _new_session_payload(session: Session) -> dict:
    return {
        "authenticated": True,
        "user": session.user.public(),
        "csrf_token": session.csrf_token,
        "expires_at": session.expires_at,
    }


def _cookie(environ: dict) -> str | None:
    raw = environ.get("HTTP_COOKIE")
    if not raw:
        return None
    try:
        jar = SimpleCookie()
        jar.load(raw)
    except CookieError:
        return None
    morsel = jar.get(COOKIE)
    return morsel.value if morsel and morsel.value else None


def _csrf_ok(environ: dict, resolved: ResolvedSession) -> bool:
    supplied = environ.get(CSRF_HEADER, "")
    return bool(supplied) and hmac.compare_digest(
        supplied.encode("utf-8"), resolved.record.csrf_token.encode("utf-8")
    )


def _json_body(environ: dict) -> dict | tuple[HTTPStatus, dict]:
    content_type = environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        return HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {
            "error": "unsupported_media_type",
            "message": "Content-Type must be JSON",
        }
    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
        if length < 1 or length > _PREFERENCES_LIMIT + 1024:
            raise ValueError("request body has an invalid size")
        payload = json.loads(environ["wsgi.input"].read(length))
        if not isinstance(payload, dict):
            raise ValueError("request body must be a JSON object")
    except (ValueError, KeyError, UnicodeDecodeError):
        return HTTPStatus.BAD_REQUEST, {
            "error": "invalid_body",
            "message": "The request body is not valid JSON.",
        }
    return payload


def _int(value: object, low: int, high: int, default):
    try:
        number = int(str(value))
    except ValueError:
        return default
    return number if low <= number <= high else default


__all__ = ["COOKIE", "TRADER", "AuthGate"]
