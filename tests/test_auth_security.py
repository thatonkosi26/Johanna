"""Authentication and role-based authorisation, tested directly against the WSGI application.

The gate is exercised in front of the real ``BackendAPI`` (temporary data directory, in-process
fake MT5). No browser is involved: these are the backend's own guarantees.
"""

from __future__ import annotations

import ast
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from auth_fixtures import (
    ADMIN_PASSWORD,
    ADMIN_USERNAME,
    FAST,
    TRADER_PASSWORD,
    Client,
    bootstrap_admin,
    make_auth,
)
from test_decision_journal import _app

from johanna.backend import api as api_module
from johanna.backend.api import BackendAPI
from johanna.backend.auth import permissions
from johanna.backend.auth.gate import AuthGate
from johanna.backend.auth.service import AuthService
from johanna.backend.server import auth_store_path, build_wsgi_app
from johanna.backend.workspace_api import WorkspaceAPI
from johanna.infrastructure.config import AppConfig, AuthConfig, ConfigurationError
from johanna.persistence.accounts import AccountStore

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "johanna"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def system(tmp_path, clock):
    app = _app(tmp_path / "data")
    app.start()
    auth = make_auth(tmp_path / "auth", clock=clock)
    gate = build_wsgi_app(app, auth)
    try:
        yield gate, auth
    finally:
        app.stop()


@pytest.fixture
def admin(system):
    gate, auth = system
    bootstrap_admin(auth)
    client = Client(gate)
    status, payload, _ = client.login(ADMIN_USERNAME, ADMIN_PASSWORD)
    assert status == 200 and payload["user"]["role"] == "ADMINISTRATOR"
    return client


def _new_trader(admin: Client, gate, username: str = "trader.one") -> tuple[Client, str]:
    status, payload, _ = admin.post(
        "/api/admin/users", {"username": username, "display_name": "Trader", "role": "TRADER"}
    )
    assert status == 201, payload
    user_id = payload["user"]["id"]
    trader = Client(gate)
    status, _, _ = trader.login(username, payload["temporary_password"])
    assert status == 200
    status, body, _ = trader.post(
        "/api/me/password",
        {"current_password": payload["temporary_password"], "new_password": TRADER_PASSWORD},
    )
    assert status == 200, body
    return trader, user_id


# -- first-run setup ----------------------------------------------------------------------


def test_setup_is_required_on_a_fresh_store_and_reveals_no_accounts(system) -> None:
    gate, auth = system
    status, payload, _ = Client(gate).get("/auth/session")
    assert status == 200
    assert payload == {"authenticated": False, "setup_required": True}
    assert auth.setup_code() is not None


def test_setup_needs_the_one_time_code(system) -> None:
    gate, _ = system
    client = Client(gate)
    body = {"username": "owner", "password": ADMIN_PASSWORD, "setup_code": "WRONG-CODE"}
    status, payload, _ = client.post("/auth/setup", body)
    assert status == 403 and payload["error"] == "invalid_setup_code"
    assert client.cookie is None


def test_setup_rejects_weak_passwords(system) -> None:
    gate, auth = system
    body = {"username": "owner", "password": "short", "setup_code": auth.setup_code()}
    status, payload, _ = Client(gate).post("/auth/setup", body)
    assert status == 400 and payload["error"] == "weak_password"
    assert auth.setup_required()


def test_setup_creates_the_first_administrator_once(system) -> None:
    gate, auth = system
    code = auth.setup_code()
    client = Client(gate)
    status, payload, headers = client.post(
        "/auth/setup", {"username": "owner", "password": ADMIN_PASSWORD, "setup_code": code}
    )
    assert status == 201 and payload["user"]["role"] == "ADMINISTRATOR"
    cookie = next(v for k, v in headers if k == "Set-Cookie")
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Path=/" in cookie
    assert not auth.setup_required() and auth.setup_code() is None
    # the same code cannot be replayed, by anyone
    again = {"username": "intruder", "password": ADMIN_PASSWORD, "setup_code": code}
    status, payload, _ = Client(gate).post("/auth/setup", again)
    assert status == 403 and payload["error"] == "setup_unavailable"
    status, payload, _ = client.post("/auth/setup", again)
    assert status == 403
    assert [u.username for u in auth.store.list_users()] == ["owner"]


def test_concurrent_setup_creates_exactly_one_administrator(system) -> None:
    gate, auth = system
    code = auth.setup_code()
    results: list[int] = []
    barrier = threading.Barrier(8)

    def attempt(i: int) -> None:
        barrier.wait()
        status, _, _ = Client(gate).post(
            "/auth/setup",
            {"username": f"owner{i}", "password": ADMIN_PASSWORD, "setup_code": code},
        )
        results.append(status)

    threads = [threading.Thread(target=attempt, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [201] + [403] * 7
    assert auth.store.count_admins(active_only=False) == 1


def test_setup_is_atomic_across_processes_sharing_the_store(tmp_path) -> None:
    """Two backends on one account file each hold their own code; only one admin results."""
    first = make_auth(tmp_path)
    second = AuthService(AccountStore(tmp_path / "accounts.sqlite3"), hash_params=FAST)
    outcomes = []
    barrier = threading.Barrier(2)

    def attempt(service: AuthService, name: str) -> None:
        barrier.wait()
        try:
            service.complete_setup(
                code=service.setup_code() or "",
                username=name,
                display_name=None,
                password=ADMIN_PASSWORD,
                remote="x",
            )
            outcomes.append("created")
        except Exception as exc:  # noqa: BLE001 - recording the refusal
            outcomes.append(getattr(exc, "code", type(exc).__name__))

    a = threading.Thread(target=attempt, args=(first, "first"))
    b = threading.Thread(target=attempt, args=(second, "second"))
    a.start(), b.start()
    a.join(), b.join()
    assert sorted(outcomes) == ["created", "setup_unavailable"]
    assert first.store.count_admins(active_only=False) == 1


def test_setup_attempts_are_rate_limited(system) -> None:
    gate, auth = system
    client = Client(gate)
    for _ in range(5):
        client.post(
            "/auth/setup",
            {"username": "x1", "password": ADMIN_PASSWORD, "setup_code": "AAAA-AAAA-AAAA-AAAA"},
        )
    status, payload, _ = client.post(
        "/auth/setup",
        {"username": "x1", "password": ADMIN_PASSWORD, "setup_code": auth.setup_code()},
    )
    assert status == 429 and payload["error"] == "rate_limited"
    assert auth.setup_required()


# -- sign-in, sessions, CSRF, rate limiting -------------------------------------------------


def test_valid_and_invalid_sign_in(system) -> None:
    gate, auth = system
    bootstrap_admin(auth)
    bad = Client(gate)
    status, payload, _ = bad.login(ADMIN_USERNAME, "not-the-password")
    assert status == 401 and payload["error"] == "invalid_credentials"
    unknown = Client(gate)
    status, payload2, _ = unknown.login("nobody.here", "not-the-password")
    assert status == 401 and payload2 == payload  # no account enumeration
    good = Client(gate)
    status, payload, _ = good.login(ADMIN_USERNAME.upper(), ADMIN_PASSWORD)
    assert status == 200 and good.cookie and good.csrf
    status, me, _ = good.get("/api/me")
    assert status == 200 and me["user"]["username"] == ADMIN_USERNAME
    assert "password_hash" not in me["user"]


def test_unauthenticated_requests_to_every_protected_route_are_refused(system) -> None:
    gate, _ = system
    client = Client(gate)
    for path, methods in api_module._ROUTES.items():
        for method in methods:
            if permissions.required_level(method, path) == permissions.PUBLIC:
                continue
            body = {} if method == "POST" else None
            status, payload, _ = client.request(method, path, body)
            assert status == 401, (method, path, payload)
            assert payload["error"] == "authentication_required"
    for method, path in (
        ("GET", "/api/trades"),
        ("POST", "/api/trades"),
        ("GET", "/api/costs/workbench"),
        ("GET", "/api/shadow/intents/01JZZZZZZZZZZZZZZZZZZZZZZZ"),
        ("GET", "/api/admin/users"),
        ("GET", "/api/admin/audit"),
        ("GET", "/api/me"),
    ):
        status, _, _ = client.request(method, path, {} if method == "POST" else None)
        assert status == 401, (method, path)
    # default-deny: an unclassified route does not exist for anyone (404, never 401/403)
    status, payload, _ = client.request("GET", "/api/an/unknown/route", None)
    assert status == 404 and payload["error"] == "not_found"


def test_public_routes_are_limited_to_the_shell_and_sign_in(system) -> None:
    gate, _ = system
    public = {(m, p) for m, p, level in permissions.rules() if level == permissions.PUBLIC}
    assert public == {
        ("GET", "/"),
        ("GET", r"/assets/[A-Za-z0-9_./-]+"),
        ("GET", "/health"),
        # TradingView chart frame (2026-12-10, decision R-6 -- pending independent review): a
        # data-free page served under the other loopback host name, where no session cookie
        # exists by design; the API stays protected (tests/test_chart_frame.py)
        ("GET", "/chart-frame"),
        ("GET", "/auth/session"),
        ("POST", "/auth/login"),
        ("POST", "/auth/setup"),
        ("POST", "/auth/logout"),
    }
    assert permissions.required_level("GET", "/api/some/new/route") == permissions.DENY
    assert permissions.required_level("DELETE", "/api/trades") == permissions.DENY


def _sample_paths():
    """Every route the backend, workspace API and gate register, as concrete sample paths."""
    ulid, hex32, wb = "01JZZZZZZZZZZZZZZZZZZZZZZZ", "0" * 32, "0" * 16
    out = [(m, p) for p, methods in api_module._ROUTES.items() for m in methods]
    out += [("GET", "/api/trades"), ("POST", "/api/trades"), ("GET", f"/api/trades/{ulid}")]
    for route in (
        "fills",
        f"fills/{ulid}/void",
        "void",
        "protection",
        "notes",
        "links",
        f"links/{ulid}/void",
    ):
        out.append(("POST", f"/api/trades/{ulid}/{route}"))
    out += [
        ("GET", "/api/costs/workbench"),
        ("POST", "/api/costs/workbench"),
        ("GET", f"/api/costs/workbench/{wb}"),
    ]
    for route in ("reference-terms", "evidence", "holding", "close", f"records/{ulid}/decision"):
        out.append(("POST", f"/api/costs/workbench/{wb}/{route}"))
    out += [
        ("GET", f"/api/shadow/evaluations/{ulid}"),
        ("GET", f"/api/shadow/intents/{ulid}"),
        ("GET", f"/api/journal/decisions/{ulid}"),
        ("GET", "/api/account/instruments/EURUSDc"),
    ]
    out += [("GET", "/api/admin/users"), ("POST", "/api/admin/users"), ("GET", "/api/admin/audit")]
    for action in ("role", "status", "reset-password", "revoke-sessions"):
        out.append(("POST", f"/api/admin/users/{hex32}/{action}"))
    out += [
        ("GET", "/api/me"),
        ("POST", "/api/me/profile"),
        ("POST", "/api/me/password"),
        ("GET", "/api/me/preferences"),
        ("POST", "/api/me/preferences"),
    ]
    return out


def test_every_registered_route_is_explicitly_classified() -> None:
    """Default-deny must not lock out a real route: each one has an explicit rule."""
    unclassified = [
        (m, p) for m, p in _sample_paths() if permissions.required_level(m, p) == permissions.DENY
    ]
    assert unclassified == []


def test_previously_defaulted_routes_keep_administrator_level() -> None:
    """The routes that relied on the old administrator fallback keep exactly that level."""
    ulid, hex32 = "01JZZZZZZZZZZZZZZZZZZZZZZZ", "0" * 32
    for method, path in (
        ("POST", "/api/shadow/scheduler"),
        ("GET", "/api/shadow/status"),
        ("GET", "/api/costs/readiness"),
        ("POST", "/api/costs/workbench"),
        ("GET", "/api/monitoring/reconciliation"),
        ("POST", "/api/reconciliation/links"),
        ("POST", "/api/trades"),
        ("POST", f"/api/trades/{ulid}/fills"),
        ("POST", f"/api/admin/users/{hex32}/role"),
    ):
        assert permissions.required_level(method, path) == permissions.ADMIN, (method, path)


def test_unclassified_routes_are_refused_even_for_an_administrator(system) -> None:
    gate, auth = system
    bootstrap_admin(auth)
    client = Client(gate)
    client.login(ADMIN_USERNAME, ADMIN_PASSWORD)
    for method, path in (
        ("GET", "/api/some/new/route"),
        ("DELETE", "/api/trades"),
        ("POST", "/api/workspace/not-a-route"),
        ("GET", "/api/admin/users/" + "0" * 32 + "/delete"),
        ("PUT", "/api/configuration"),
    ):
        status, payload, _ = client.request(method, path, {} if method != "GET" else None)
        assert status == 404 and payload["error"] == "not_found", (method, path, payload)


def test_session_absolute_expiry(system, clock) -> None:
    gate, auth = system
    bootstrap_admin(auth)
    client = Client(gate)
    client.login(ADMIN_USERNAME, ADMIN_PASSWORD)
    for _ in range(13):  # stay active (no idle timeout) past the 12-hour absolute lifetime
        clock.advance(hours=1)
        status, _, _ = client.get("/api/me")
    assert status == 401


def test_session_idle_expiry(system, clock) -> None:
    gate, auth = system
    bootstrap_admin(auth)
    client = Client(gate)
    client.login(ADMIN_USERNAME, ADMIN_PASSWORD)
    clock.advance(minutes=119)
    assert client.get("/api/me")[0] == 200
    clock.advance(minutes=121)
    status, payload, _ = client.get("/api/me")
    assert status == 401 and payload["error"] == "authentication_required"


def test_logout_revokes_the_server_side_session(system) -> None:
    gate, auth = system
    bootstrap_admin(auth)
    client = Client(gate)
    client.login(ADMIN_USERNAME, ADMIN_PASSWORD)
    stolen = client.cookie
    status, _, headers = client.post("/auth/logout")
    assert status == 200
    assert any(k == "Set-Cookie" and "Max-Age=0" in v for k, v in headers)
    replay = Client(gate)
    replay.cookie = stolen
    assert replay.get("/api/me")[0] == 401


def test_state_changing_requests_need_the_session_csrf_token(admin, system) -> None:
    body = {"username": "csrf.check", "display_name": "x", "role": "TRADER"}
    status, payload, _ = admin.post("/api/admin/users", body, csrf=False)
    assert status == 403 and payload["error"] == "csrf_failed"
    status, payload, _ = admin.post("/api/admin/users", body, csrf="forged-token")
    assert status == 403 and payload["error"] == "csrf_failed"
    status, _, _ = admin.post("/auth/logout", csrf=False)
    assert status == 403  # logout is state-changing too
    status, _, _ = admin.post("/api/admin/users", body)
    assert status == 201


def test_sign_in_is_rate_limited_per_account_and_per_address(system) -> None:
    gate, auth = system
    bootstrap_admin(auth)
    for i in range(5):
        Client(gate, remote=f"10.0.0.{i}").login(ADMIN_USERNAME, "wrong-password")
    status, payload, headers = Client(gate, remote="10.0.0.99").login(
        ADMIN_USERNAME, ADMIN_PASSWORD
    )
    assert status == 429 and payload["error"] == "rate_limited"
    assert ("Retry-After", "60") in headers
    attacker = Client(gate, remote="10.9.9.9")
    for i in range(5):
        attacker.login(f"guess{i}", "wrong-password")
    status, _, _ = attacker.login("another.guess", "wrong-password")
    assert status == 429


def test_rate_limit_window_expires(system, clock) -> None:
    gate, auth = system
    bootstrap_admin(auth)
    for _ in range(5):
        Client(gate).login(ADMIN_USERNAME, "wrong-password")
    assert Client(gate).login(ADMIN_USERNAME, ADMIN_PASSWORD)[0] == 429
    clock.advance(minutes=16)
    assert Client(gate).login(ADMIN_USERNAME, ADMIN_PASSWORD)[0] == 200


def test_cross_origin_and_foreign_host_requests_are_refused(system) -> None:
    gate, auth = system
    bootstrap_admin(auth)
    evil_origin = Client(gate).request(
        "POST",
        "/auth/login",
        {"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
        headers={"HTTP_ORIGIN": "http://evil.example"},
    )
    assert evil_origin[0] == 421
    evil_host = Client(gate).request("GET", "/auth/session", headers={"HTTP_HOST": "evil.example"})
    assert evil_host[0] == 421
    form = Client(gate).request(
        "POST",
        "/auth/login",
        {"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
        content_type="application/x-www-form-urlencoded",
    )
    assert form[0] == 415


# -- roles ---------------------------------------------------------------------------------

TRADER_ALLOWED = (
    "/status",
    "/api/dashboard",
    "/api/market/quotes",
    "/api/account/summary",
    "/api/account/instruments",
    "/api/decision/cycle",
    "/api/journal/decisions",
    "/api/trades",
    "/api/notifications",
    "/api/monitoring/status",
    "/api/configuration",
    "/api/me/preferences",
)

ADMIN_ONLY = (
    ("GET", "/api/shadow/status"),
    ("POST", "/api/shadow/scheduler"),
    ("GET", "/api/shadow/evaluations"),
    ("GET", "/api/shadow/intents"),
    ("GET", "/api/shadow/funnel"),
    ("GET", "/api/costs/readiness"),
    ("GET", "/api/costs/workbench"),
    ("POST", "/api/costs/workbench"),
    ("GET", "/api/operations/readiness"),
    ("GET", "/api/monitoring/reconciliation"),
    ("GET", "/api/reconciliation/links"),
    ("POST", "/api/configuration"),
    ("POST", "/api/decision/cycle"),
    ("POST", "/api/trades"),
    ("GET", "/api/admin/users"),
    ("POST", "/api/admin/users"),
    ("GET", "/api/admin/audit"),
)


def test_trader_can_use_the_trader_workspace(admin, system) -> None:
    gate, _ = system
    trader, _ = _new_trader(admin, gate)
    for path in TRADER_ALLOWED:
        status, payload, _ = trader.get(path)
        assert status not in (401, 403), (path, status, payload)


def test_trader_is_refused_every_administrator_endpoint(admin, system) -> None:
    gate, _ = system
    trader, trader_id = _new_trader(admin, gate)
    for method, path in ADMIN_ONLY:
        status, payload, _ = trader.request(method, path, {} if method == "POST" else None)
        assert status == 403 and payload["error"] == "forbidden", (method, path, payload)
    for action in ("role", "status", "reset-password", "revoke-sessions"):
        status, _, _ = trader.post(
            f"/api/admin/users/{trader_id}/{action}", {"role": "ADMINISTRATOR", "status": "ACTIVE"}
        )
        assert status == 403


def test_trader_may_write_only_display_preferences(admin, system) -> None:
    gate, _ = system
    trader, _ = _new_trader(admin, gate)
    for key, value in (
        ("operating_mode", "autonomous"),
        ("autonomous_execution_enabled", True),
        ("market_monitoring_enabled", False),
    ):
        status, payload, _ = trader.post("/api/preferences", {key: value})
        assert status == 403 and payload["error"] == "forbidden", (key, payload)
        # A permitted key does not carry a forbidden one through.
        status, payload, _ = trader.post("/api/preferences", {"theme": "dark", key: value})
        assert status == 403, (key, payload)
    preferences = admin.get("/api/dashboard")[1]["preferences"]
    assert preferences["operating_mode"] == "manual"
    assert preferences["autonomous_execution_enabled"] is False
    assert preferences["market_monitoring_enabled"] is True
    status, payload, _ = trader.post("/api/preferences", {"selected_chart_timeframe": "H4"})
    assert status == 200, payload
    assert payload["preferences"]["selected_chart_timeframe"] == "H4"
    status, payload, _ = admin.post("/api/preferences", {"market_monitoring_enabled": False})
    assert status == 200, payload


def test_client_supplied_roles_are_ignored(admin, system) -> None:
    gate, auth = system
    trader, trader_id = _new_trader(admin, gate)
    trader.post("/api/me/profile", {"display_name": "Me", "role": "ADMINISTRATOR"})
    status, _, _ = trader.get("/api/admin/users", headers={"HTTP_X_ROLE": "ADMINISTRATOR"})
    assert status == 403
    other = Client(gate)
    other.login("trader.one", TRADER_PASSWORD)
    status, payload, _ = other.post(
        "/auth/login",
        {"username": "trader.one", "password": TRADER_PASSWORD, "role": "ADMINISTRATOR"},
    )
    assert payload["user"]["role"] == "TRADER"
    assert auth.store.get_user(trader_id).role == "TRADER"


def test_temporary_password_must_be_changed_before_anything_else(admin, system) -> None:
    gate, _ = system
    status, created, _ = admin.post(
        "/api/admin/users", {"username": "new.trader", "role": "TRADER"}
    )
    assert status == 201 and created["user"]["must_change_password"] is True
    trader = Client(gate)
    assert trader.login("new.trader", created["temporary_password"])[0] == 200
    status, payload, _ = trader.get("/api/dashboard")
    assert status == 403 and payload["error"] == "password_change_required"
    status, _, _ = trader.post(
        "/api/me/password", {"current_password": "wrong", "new_password": TRADER_PASSWORD}
    )
    assert status == 403
    status, _, _ = trader.post(
        "/api/me/password",
        {"current_password": created["temporary_password"], "new_password": TRADER_PASSWORD},
    )
    assert status == 200
    assert trader.get("/api/dashboard")[0] == 200


def test_administrator_creates_users_and_changes_roles(admin, system) -> None:
    gate, auth = system
    trader, trader_id = _new_trader(admin, gate)
    status, payload, _ = admin.post(f"/api/admin/users/{trader_id}/role", {"role": "ADMINISTRATOR"})
    assert status == 200 and payload["user"]["role"] == "ADMINISTRATOR"
    assert trader.get("/api/me")[0] == 401  # a role change signs the account out
    status, payload, _ = admin.post(f"/api/admin/users/{trader_id}/role", {"role": "ROOT"})
    assert status == 400
    status, payload, _ = admin.post(
        "/api/admin/users", {"username": "trader.one", "role": "TRADER"}
    )
    assert status == 409 and payload["error"] == "username_taken"
    users = admin.get("/api/admin/users")[1]["users"]
    assert {u["username"] for u in users} == {ADMIN_USERNAME, "trader.one"}
    assert all("password_hash" not in u for u in users)


def test_last_active_administrator_cannot_be_demoted_or_suspended(admin, system) -> None:
    gate, auth = system
    me = admin.get("/api/me")[1]["user"]["id"]
    status, payload, _ = admin.post(f"/api/admin/users/{me}/role", {"role": "TRADER"})
    assert status == 409 and payload["error"] == "last_administrator"
    status, payload, _ = admin.post(f"/api/admin/users/{me}/status", {"status": "SUSPENDED"})
    assert status == 409 and payload["error"] == "last_administrator"
    _, second_id = _new_trader(admin, gate, "second.admin")
    admin.post(f"/api/admin/users/{second_id}/role", {"role": "ADMINISTRATOR"})
    status, _, _ = admin.post(f"/api/admin/users/{me}/role", {"role": "TRADER"})
    assert status == 200
    assert auth.store.count_admins() == 1


def test_suspension_revokes_sessions_and_reactivation_restores_access(admin, system) -> None:
    gate, _ = system
    trader, trader_id = _new_trader(admin, gate)
    status, payload, _ = admin.post(f"/api/admin/users/{trader_id}/status", {"status": "SUSPENDED"})
    assert status == 200 and payload["user"]["status"] == "SUSPENDED"
    assert trader.get("/api/dashboard")[0] == 401
    assert Client(gate).login("trader.one", TRADER_PASSWORD)[0] == 401
    admin.post(f"/api/admin/users/{trader_id}/status", {"status": "ACTIVE"})
    assert Client(gate).login("trader.one", TRADER_PASSWORD)[0] == 200


def test_password_reset_revokes_sessions_and_issues_a_one_time_password(admin, system) -> None:
    gate, _ = system
    trader, trader_id = _new_trader(admin, gate)
    status, payload, _ = admin.post(f"/api/admin/users/{trader_id}/reset-password")
    assert status == 200 and payload["user"]["must_change_password"] is True
    assert trader.get("/api/me")[0] == 401
    assert Client(gate).login("trader.one", TRADER_PASSWORD)[0] == 401
    fresh = Client(gate)
    assert fresh.login("trader.one", payload["temporary_password"])[0] == 200
    assert fresh.get("/api/dashboard")[1]["error"] == "password_change_required"


def test_administrator_can_revoke_sessions(admin, system) -> None:
    gate, _ = system
    trader, trader_id = _new_trader(admin, gate)
    status, payload, _ = admin.post(f"/api/admin/users/{trader_id}/revoke-sessions")
    assert status == 200 and payload["sessions_revoked"] >= 1
    assert trader.get("/api/me")[0] == 401


def test_users_cannot_reach_each_others_data(admin, system) -> None:
    gate, _ = system
    alice, _ = _new_trader(admin, gate, "alice")
    bob, bob_id = _new_trader(admin, gate, "bob")
    status, saved, _ = alice.post(
        "/api/me/preferences", {"preferences": {"theme": "alice"}, "expected_version": 0}
    )
    assert status == 200
    assert bob.get("/api/me/preferences")[1] == {"preferences": {}, "version": 0}
    assert alice.get("/api/me/preferences")[1]["preferences"] == {"theme": "alice"}
    # no identifier-bearing route is open to traders
    # GET is not a registered method for this route: default-deny answers 404 for everyone
    assert alice.get(f"/api/admin/users/{bob_id}/role")[0] == 404
    assert alice.post(f"/api/admin/users/{bob_id}/role", {"role": "ADMIN"})[0] == 403
    assert alice.post(f"/api/admin/users/{bob_id}/reset-password")[0] == 403
    assert alice.get("/api/me/preferences?user=" + bob_id)[1]["preferences"] == {"theme": "alice"}


# -- audit ---------------------------------------------------------------------------------


def test_security_events_are_audited_without_secrets(admin, system, tmp_path) -> None:
    gate, auth = system
    trader, trader_id = _new_trader(admin, gate)
    Client(gate).login("trader.one", "wrong-password-attempt")
    admin.post(f"/api/admin/users/{trader_id}/status", {"status": "SUSPENDED"})
    admin.post(f"/api/admin/users/{trader_id}/status", {"status": "ACTIVE"})
    status, reset, _ = admin.post(f"/api/admin/users/{trader_id}/reset-password")
    admin.post(f"/api/admin/users/{trader_id}/role", {"role": "ADMINISTRATOR"})
    admin.post(f"/api/admin/users/{trader_id}/revoke-sessions")
    status, audit, _ = admin.get("/api/admin/audit")
    assert status == 200 and audit["chain_intact"] is True
    actions = [r["action"] for r in reversed(audit["records"])]
    for expected in (
        "SETUP_ADMIN_CREATED",
        "LOGIN_SUCCEEDED",
        "USER_CREATED",
        "LOGIN_FAILED",
        "PASSWORD_CHANGED",
        "USER_SUSPENDED",
        "USER_REACTIVATED",
        "PASSWORD_RESET",
        "ROLE_CHANGED",
        "SESSIONS_REVOKED",
    ):
        assert expected in actions, expected
    created = next(r for r in audit["records"] if r["action"] == "USER_CREATED")
    assert created["actor_username"] == ADMIN_USERNAME and created["target_username"]
    assert created["at"]
    raw = auth.store.path.read_bytes()
    for secret in (
        ADMIN_PASSWORD,
        TRADER_PASSWORD,
        reset["temporary_password"],
        "wrong-password-attempt",
        admin.cookie,  # session tokens are stored only as SHA-256 digests
    ):
        assert secret.encode() not in raw
    for wal in auth.store.path.parent.glob("*-wal"):
        for secret in (ADMIN_PASSWORD, TRADER_PASSWORD, reset["temporary_password"]):
            assert secret.encode() not in wal.read_bytes()


def test_audit_log_is_append_only_and_tamper_evident(admin, system) -> None:
    _, auth = system
    conn = sqlite3.connect(auth.store.path)
    try:
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute("UPDATE audit SET action = 'NOTHING' WHERE seq = 1")
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute("DELETE FROM audit")
        # an edit made by bypassing the triggers is detected by the hash chain
        conn.execute("DROP TRIGGER audit_no_update")
        conn.execute("UPDATE audit SET actor_username = 'someone-else' WHERE seq = 1")
        conn.execute("UPDATE audit SET detail = '{\"x\":1}' WHERE seq = 1")
        conn.commit()
    finally:
        conn.close()
    assert auth.store.verify_audit_chain() == (False, 1)
    assert admin.get("/api/admin/audit")[1]["chain_intact"] is False


def test_service_rechecks_the_actor_even_without_the_gate(admin, system) -> None:
    gate, auth = system
    _, trader_id = _new_trader(admin, gate)
    trader_user = auth.store.get_user(trader_id)
    for call in (
        lambda: auth.list_users(trader_user),
        lambda: auth.create_user(
            trader_user, username="x.y.z", display_name=None, role="ADMINISTRATOR"
        ),
        lambda: auth.set_role(trader_user, trader_id, "ADMINISTRATOR"),
        lambda: auth.audit(trader_user),
    ):
        with pytest.raises(Exception) as info:
            call()
        assert getattr(info.value, "status", None) == 403


# -- production composition ------------------------------------------------------------------


def test_production_composition_always_includes_the_gate(tmp_path) -> None:
    app = _app(tmp_path)
    # The account store must be outside the data directory (production refuses it there, and
    # the workspace stores beside it are refused inside it too).
    auth_dir = tmp_path.parent / f"{tmp_path.name}-auth"
    wsgi = build_wsgi_app(app, make_auth(auth_dir))
    assert isinstance(wsgi, AuthGate) and isinstance(wsgi.inner, BackendAPI)
    assert isinstance(wsgi.workspace, WorkspaceAPI)
    main = (SRC / "__main__.py").read_text(encoding="utf-8")
    assert "build_wsgi_app(application, auth)" in main and "BackendAPI(" not in main
    constructors = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "BackendAPI":
                constructors.append(path.relative_to(SRC).as_posix())
    assert constructors == ["backend/server.py"]


def test_account_store_is_never_inside_the_data_directory(tmp_path) -> None:
    data = tmp_path / "data"
    config = AppConfig(auth=AuthConfig(store_path=data / "accounts.sqlite3"))
    config = AppConfig(storage=config.storage.__class__(data), auth=config.auth)
    with pytest.raises(ConfigurationError, match="must not be inside"):
        auth_store_path(config)
    repo_data = ROOT / "data" / "auth" / "accounts.sqlite3"
    with pytest.raises(ConfigurationError, match="must not be inside"):
        auth_store_path(
            AppConfig(
                storage=config.storage.__class__(tmp_path), auth=AuthConfig(store_path=repo_data)
            )
        )
    assert auth_store_path(
        AppConfig(
            storage=config.storage.__class__(data),
            auth=AuthConfig(store_path=tmp_path / "a.sqlite3"),
        )
    )


def test_production_hashing_parameters_are_memory_hard() -> None:
    from johanna.backend.auth.passwords import PRODUCTION, hash_password, verify_password

    assert PRODUCTION.log2_n >= 15 and PRODUCTION.r >= 8
    encoded = hash_password("a correct horse battery", FAST)
    assert encoded.startswith("scrypt$10$8$1$") and verify_password(
        "a correct horse battery", encoded
    )
    assert not verify_password("a wrong horse battery", encoded)


def test_no_credentials_or_client_side_auth_flags_in_frontend_assets() -> None:
    web = SRC / "web"
    for path in [*web.rglob("*.js"), *web.rglob("*.html")]:
        text = path.read_text(encoding="utf-8")
        assert "sessionStorage" not in text, path.name
        assert "johanna.demo.session" not in text, path.name
        assert "@admin.com" not in text, path.name


@pytest.mark.parametrize(
    ("username", "valid"),
    [
        ("@Thato_Nkosi26", True),  # handle style: one leading @ (owner report, 2026-12-09)
        ("thato.nkosi", True),
        ("johanna@admin.com", True),
        ("abc", True),
        ("@ab", True),
        ("a" * 64, True),
        ("Thato Nkosi", False),  # spaces are never allowed
        ("ab", False),
        ("a" * 65, False),
        ("@" + "a" * 64, False),  # the length limit includes the @
        ("@@abc", False),
        ("@.abc", False),
        (".thato", False),
        ("@", False),
        ("thato#1", False),
    ],
)
def test_username_rule(admin, system, username, valid) -> None:
    status, payload, _ = admin.post(
        "/api/admin/users", {"username": username, "display_name": None, "role": "TRADER"}
    )
    if valid:
        assert status == 201, (username, payload)
    else:
        assert status == 400 and payload["error"] == "invalid_username", (username, payload)
