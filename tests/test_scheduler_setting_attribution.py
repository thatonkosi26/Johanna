"""B-2 (2026-12-09): shadow-scheduler setting attempts are attributed to the signed-in account.

The journal row keeps ``actor = 'user'`` (CHECK constraint; no journal migration). Each attempt
-- refused while the scheduler is locked (RD-12), invalid, or changed -- is mirrored into the
accounts security audit with the real account. Nothing here enables the scheduler.
"""

from __future__ import annotations

import pytest
from auth_fixtures import ADMIN_PASSWORD, ADMIN_USERNAME, Client, bootstrap_admin, make_auth
from test_decision_journal import _app

from johanna.backend.server import build_wsgi_app


@pytest.fixture
def served(tmp_path):
    app = _app(tmp_path / "data")
    app.start()
    auth = make_auth(tmp_path / "auth")
    gate = build_wsgi_app(app, auth)
    bootstrap_admin(auth)
    try:
        yield gate, auth, app
    finally:
        app.stop()


def _events(auth, prefix="SHADOW_SCHEDULER_SETTING"):
    return [r for r in auth.store.audit_records() if r["action"].startswith(prefix)]


def test_refused_enable_is_attributed_to_the_administrator(served) -> None:
    gate, auth, app = served
    client = Client(gate)
    assert client.login(ADMIN_USERNAME, ADMIN_PASSWORD)[0] == 200
    status, payload, _ = client.post("/api/shadow/scheduler", {"enabled": True})
    events = _events(auth)
    assert events, (status, payload)
    latest = events[0]
    assert latest["actor_username"] == ADMIN_USERNAME
    assert latest["detail"]["requested_enabled"] is True
    if status == 403:  # the scheduler is locked (RD-12): refused and recorded as refused
        assert latest["action"] == "SHADOW_SCHEDULER_SETTING_REFUSED"
        assert latest["detail"]["reason"] == payload["error"]
    # Whatever happened, the scheduler is not active.
    assert app.status()["autonomous_execution_active"] is False


def test_invalid_body_is_attributed_and_changes_nothing(served) -> None:
    gate, auth, _ = served
    client = Client(gate)
    client.login(ADMIN_USERNAME, ADMIN_PASSWORD)
    status, _, _ = client.post("/api/shadow/scheduler", {"enabled": "yes"})
    assert status == 400
    assert _events(auth)[0]["action"] == "SHADOW_SCHEDULER_SETTING_INVALID"
    assert _events(auth)[0]["actor_username"] == ADMIN_USERNAME


def test_audit_chain_stays_intact_after_attributed_events(served) -> None:
    gate, auth, _ = served
    client = Client(gate)
    client.login(ADMIN_USERNAME, ADMIN_PASSWORD)
    client.post("/api/shadow/scheduler", {"enabled": True})
    client.post("/api/shadow/scheduler", {"enabled": False})
    assert auth.store.verify_audit_chain() == (True, None)


def test_a_failing_audit_hook_never_changes_the_response(tmp_path) -> None:
    app = _app(tmp_path / "data")
    app.start()
    try:
        auth = make_auth(tmp_path / "auth")
        gate = build_wsgi_app(app, auth)
        bootstrap_admin(auth)

        def broken(*_args, **_kwargs):
            raise RuntimeError("audit store unavailable")

        auth.record_event = broken  # the hook was bound at build time; rebuild with it
        gate = build_wsgi_app(app, auth)
        client = Client(gate)
        client.login(ADMIN_USERNAME, ADMIN_PASSWORD)
        status, payload, _ = client.post("/api/shadow/scheduler", {"enabled": "bad"})
        assert status == 400 and payload["error"] == "invalid_body"
    finally:
        app.stop()


def test_event_codes_are_validated() -> None:
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as directory:
        auth = make_auth(Path(directory))
        with pytest.raises(ValueError):
            auth.record_event(None, "lower-case code", {})
