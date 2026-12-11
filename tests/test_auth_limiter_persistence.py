"""B-3 (2026-12-09): the sign-in rate limiter survives a backend restart.

The limiter is rebuilt at start-up from the existing, append-only sign-in audit (no new table,
no migration). A "restart" here is a new ``AuthService`` over the same account store.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from auth_fixtures import ADMIN_PASSWORD, ADMIN_USERNAME, bootstrap_admin, make_auth

from johanna.backend.auth.service import AuthError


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


def _fail(auth, username=ADMIN_USERNAME, remote="127.0.0.1", times=1) -> None:
    for _ in range(times):
        with pytest.raises(AuthError) as err:
            auth.authenticate(username, "wrong-password", remote=remote)
        assert err.value.code in ("invalid_credentials", "rate_limited")


def _code(auth, username=ADMIN_USERNAME, password=ADMIN_PASSWORD, remote="127.0.0.1"):
    try:
        auth.authenticate(username, password, remote=remote)
    except AuthError as exc:
        return exc.code
    return "ok"


def test_lockout_survives_a_restart(tmp_path, clock) -> None:
    auth = make_auth(tmp_path, clock=clock)
    bootstrap_admin(auth)
    _fail(auth, times=5)
    assert _code(auth) == "rate_limited"
    restarted = make_auth(tmp_path, clock=clock)
    assert restarted.seeded_events >= 5
    assert _code(restarted) == "rate_limited"  # a restart grants no fresh attempts


def test_failures_older_than_the_window_are_ignored_after_a_restart(tmp_path, clock) -> None:
    auth = make_auth(tmp_path, clock=clock)
    bootstrap_admin(auth)
    _fail(auth, times=5)
    clock.advance(minutes=16)
    assert _code(make_auth(tmp_path, clock=clock)) == "ok"


def test_a_restart_never_lengthens_a_lockout(tmp_path, clock) -> None:
    auth = make_auth(tmp_path, clock=clock)
    bootstrap_admin(auth)
    _fail(auth, times=5)
    clock.advance(minutes=10)
    restarted = make_auth(tmp_path, clock=clock)
    assert _code(restarted) == "rate_limited"
    clock.advance(minutes=5, seconds=1)  # 15 minutes after the first failure
    assert _code(restarted) == "ok"


def test_a_success_after_failures_resets_across_a_restart(tmp_path, clock) -> None:
    auth = make_auth(tmp_path, clock=clock)
    bootstrap_admin(auth)
    _fail(auth, times=4)
    assert _code(auth) == "ok"  # resets both keys
    restarted = make_auth(tmp_path, clock=clock)
    _fail(restarted, times=4)
    assert _code(restarted) == "ok"  # still below the limit: the reset was replayed


def test_unknown_username_failures_restore_only_the_address_key(tmp_path, clock) -> None:
    auth = make_auth(tmp_path, clock=clock)
    bootstrap_admin(auth)
    _fail(auth, username="nobody.here", remote="10.0.0.7", times=5)
    restarted = make_auth(tmp_path, clock=clock)
    # The address is still locked ...
    assert _code(restarted, remote="10.0.0.7") == "rate_limited"
    # ... but no user key was invented: the real account signs in from another address.
    assert _code(restarted, remote="10.0.0.8") == "ok"


def test_malformed_audit_rows_are_skipped(tmp_path, clock) -> None:
    auth = make_auth(tmp_path, clock=clock)
    bootstrap_admin(auth)
    _fail(auth, times=5)
    rows = [
        ("not-a-time", "{}"),
        (clock.now.isoformat(), "not json"),
        (clock.now.isoformat(), json.dumps({"reason": "bad_credentials"})),  # no remote
    ]
    with sqlite3.connect(tmp_path / "accounts.sqlite3") as conn:
        for at, detail in rows:
            conn.execute(
                "INSERT INTO audit(at, actor_id, actor_username, action, target_id,"
                " target_username, detail, prev_digest, digest)"
                " VALUES (?, NULL, NULL, 'LOGIN_FAILED', NULL, NULL, ?, 'x', 'y')",
                (at, detail),
            )
    restarted = make_auth(tmp_path, clock=clock)
    assert restarted.seed_skipped == 3  # unparsable time, bad JSON, no remote
    assert _code(restarted) == "rate_limited"


def test_an_unreadable_audit_never_blocks_start_up_or_sign_in(tmp_path, clock, monkeypatch) -> None:
    auth = make_auth(tmp_path, clock=clock)
    bootstrap_admin(auth)
    from johanna.persistence.accounts import AccountStore

    def broken(self, since_iso):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(AccountStore, "login_events_since", broken)
    restarted = make_auth(tmp_path, clock=clock)
    assert (restarted.seeded_events, restarted.seed_skipped) == (0, 0)
    assert _code(restarted) == "ok"


def test_future_dated_rows_cannot_extend_a_lockout(tmp_path, clock) -> None:
    auth = make_auth(tmp_path, clock=clock)
    bootstrap_admin(auth)
    future = (clock.now + timedelta(hours=1)).isoformat()
    with sqlite3.connect(tmp_path / "accounts.sqlite3") as conn:
        for _ in range(5):
            conn.execute(
                "INSERT INTO audit(at, actor_id, actor_username, action, target_id,"
                " target_username, detail, prev_digest, digest)"
                " VALUES (?, NULL, NULL, 'LOGIN_FAILED', NULL, ?, ?, 'x', 'y')",
                (future, ADMIN_USERNAME, json.dumps({"remote": "127.0.0.1"})),
            )
    assert _code(make_auth(tmp_path, clock=clock)) == "ok"
