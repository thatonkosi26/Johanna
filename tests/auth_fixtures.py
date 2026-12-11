"""Shared authentication test helpers: a fast-hashing auth service and a cookie-aware client.

Fast scrypt parameters are a test-only speed setting passed explicitly to ``AuthService``; the
production composition (``johanna.backend.server``) always uses the production parameters.
"""

from __future__ import annotations

import json
import secrets
from http.cookies import SimpleCookie
from io import BytesIO
from pathlib import Path

from johanna.backend.auth.passwords import ScryptParams
from johanna.backend.auth.service import AuthService
from johanna.persistence.accounts import AccountStore

FAST = ScryptParams(log2_n=10, r=8, p=1)
ADMIN_USERNAME = "owner.admin"
ADMIN_PASSWORD = "Seed-" + secrets.token_urlsafe(12)
TRADER_PASSWORD = "Desk-" + secrets.token_urlsafe(12)


def make_auth(directory: Path, **kwargs) -> AuthService:
    return AuthService(
        AccountStore(Path(directory) / "accounts.sqlite3"), hash_params=FAST, **kwargs
    )


def bootstrap_admin(auth: AuthService) -> None:
    """Create the first administrator through the real setup path."""
    code = auth.setup_code()
    assert code is not None
    auth.complete_setup(
        code=code,
        username=ADMIN_USERNAME,
        display_name="Owner",
        password=ADMIN_PASSWORD,
        remote="127.0.0.1",
    )


class Client:
    """A minimal WSGI client that keeps the session cookie and the CSRF token."""

    def __init__(self, app, remote: str = "127.0.0.1") -> None:
        self.app = app
        self.remote = remote
        self.cookie: str | None = None
        self.csrf: str | None = None

    def request(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        *,
        csrf: bool | str = True,
        headers: dict | None = None,
        content_type: str = "application/json",
    ):
        query = ""
        if "?" in path:
            path, query = path.split("?", 1)
        data = json.dumps(body).encode() if body is not None else b""
        environ = {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "QUERY_STRING": query,
            "REMOTE_ADDR": self.remote,
            "HTTP_HOST": "127.0.0.1:8765",
            "wsgi.input": BytesIO(data),
            "wsgi.url_scheme": "http",
        }
        if body is not None:
            environ["CONTENT_TYPE"] = content_type
            environ["CONTENT_LENGTH"] = str(len(data))
        if self.cookie:
            environ["HTTP_COOKIE"] = f"johanna_session={self.cookie}"
        if method != "GET" and csrf:
            token = csrf if isinstance(csrf, str) else self.csrf
            if token:
                environ["HTTP_X_CSRF_TOKEN"] = token
        environ.update(headers or {})
        captured: dict = {}

        def start_response(status, response_headers):
            captured["status"] = int(status.split()[0])
            captured["headers"] = response_headers

        raw = b"".join(self.app(environ, start_response))
        for name, value in captured["headers"]:
            if name == "Set-Cookie":
                jar = SimpleCookie()
                jar.load(value)
                morsel = jar["johanna_session"]
                self.cookie = morsel.value or None
        try:
            payload = json.loads(raw) if raw else {}
        except ValueError:
            payload = {"_raw": raw}
        if isinstance(payload, dict) and payload.get("csrf_token"):
            self.csrf = payload["csrf_token"]
        return captured["status"], payload, captured["headers"]

    def get(self, path: str, **kw):
        return self.request("GET", path, **kw)

    def post(self, path: str, body: dict | None = None, **kw):
        return self.request("POST", path, body if body is not None else {}, **kw)

    def login(self, username: str, password: str):
        return self.post("/auth/login", {"username": username, "password": password})
