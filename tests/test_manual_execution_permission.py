"""Manual execution permission (manual real-account trading, pre-copy review, 2026-12-10).

Manual real-account execution needs an explicit backend permission, granted by an
administrator to a named account. It is not a role and is never automatic:

- it defaults to absent for every account, administrators included;
- creating an account or changing its role never grants it;
- only an administrator can grant or revoke it, with a reason, and each change is audited;
- it is read fresh and checked at confirmation and again on EVERY submission, before anything
  else; every refusal and every submission is written to the security audit, and a
  submission whose audit record cannot be written is refused before the gateway;
- a suspended account, a broken audit chain or an unavailable permission check deny it;
- the gateway itself refuses an authorisation that carries no grant;
- the Trader/Administrator role structure is unchanged.

Simulated brokers only; no MT5, no network.
"""

from __future__ import annotations

import sqlite3

import pytest
from test_manual_execution import (
    API,
    BODY,
    ORDER,
    SimBroker,
    _confirm,
    _env,
    _submit,
)

from johanna.backend.auth.service import (
    MANUAL_EXECUTION_GRANTED,
    MANUAL_EXECUTION_REVOKED,
    AuthError,
)
from johanna.execution.broker_gateway import issue_authorisation
from johanna.persistence.accounts import ROLES


def _actions(env) -> list[str]:
    return [r["action"] for r in reversed(env.auth.store.audit_records(limit=500))]


def _grant(env, user, granted=True, reason="owner approved for manual trading"):
    return env.auth.set_manual_execution(env.admin_user, user.id, granted, reason)


def test_no_account_has_the_permission_by_default(tmp_path) -> None:
    env = _env(tmp_path, broker=SimBroker(), granted=False)
    admin, trader = env.client(), env.client(trader=True)
    for user in (env.admin_user, env.trader_user):
        state = env.auth.manual_execution_permission(user)
        assert state["permitted"] is False and state["code"] == "NOT_GRANTED"
    users = {u["username"]: u for u in env.auth.list_users(env.admin_user)}
    assert {u["manual_execution"] for u in users.values()} == {False}
    for client in (admin, trader):
        status, payload, _ = client.get(f"{API}/status")
        assert status == 200 and payload["manual_execution"]["permitted"] is False


def test_creating_an_account_or_changing_its_role_never_grants_it(tmp_path) -> None:
    env = _env(tmp_path, granted=False)
    env.client(trader=True)
    trader = env.trader_user
    env.auth.set_role(env.admin_user, trader.id, "ADMINISTRATOR")
    assert env.auth.manual_execution_permission(trader)["permitted"] is False
    env.auth.set_role(env.admin_user, trader.id, "TRADER")
    assert env.auth.manual_execution_permission(trader)["permitted"] is False
    assert MANUAL_EXECUTION_GRANTED not in _actions(env)


def test_the_role_structure_is_unchanged() -> None:
    assert tuple(ROLES) == ("ADMINISTRATOR", "TRADER")


def test_an_ungranted_trader_cannot_confirm_or_submit_and_each_refusal_is_audited(
    tmp_path,
) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker, granted=False)
    trader = env.client(trader=True)
    # Validation (a Risk Engine check) stays open; it sends nothing.
    status, _, _ = trader.post(f"{API}/validate", BODY)
    assert status == 200
    status, refused, _ = trader.post(f"{API}/confirm", BODY)
    assert status == 403 and refused["error"] == "MANUAL_EXECUTION_NOT_PERMITTED"
    assert refused["detail"]["code"] == "NOT_GRANTED"
    status, refused, _ = trader.post(f"{API}/submit", {"token": "x" * 43, "confirm": True})
    assert status == 403 and refused["error"] == "MANUAL_EXECUTION_NOT_PERMITTED"
    refusals = [
        r for r in env.auth.store.audit_records() if r["action"] == "MANUAL_EXECUTION_REFUSED"
    ]
    assert sorted(r["detail"]["stage"] for r in refusals) == ["confirm", "submit"]
    assert {r["actor_username"] for r in refusals} == {"desk.trader"}
    assert broker.calls == [] and not env.workspace.manual.gateway.ledger.opened


def test_only_an_administrator_can_grant_and_a_reason_is_required(tmp_path) -> None:
    env = _env(tmp_path, granted=False)
    trader_client = env.client(trader=True)
    trader = env.trader_user
    path = f"/api/admin/users/{trader.id}/manual-execution"
    status, _, _ = trader_client.post(path, {"granted": True, "reason": "self grant"})
    assert status == 403
    with pytest.raises(AuthError):
        env.auth.set_manual_execution(trader, trader.id, True, "self grant")
    admin = env.client()
    for body in ({"granted": "yes", "reason": "valid reason"}, {"granted": True},
                 {"granted": True, "reason": "  "}, {"granted": 1, "reason": "valid"}):  # fmt: skip
        status, _, _ = admin.post(path, body)
        assert status == 400, body
    assert env.auth.manual_execution_permission(trader)["permitted"] is False
    status, payload, _ = admin.post(path, {"granted": True, "reason": "owner approved"})
    assert status == 200 and payload["manual_execution"]["permitted"] is True
    record = next(
        r for r in env.auth.store.audit_records() if r["action"] == MANUAL_EXECUTION_GRANTED
    )
    assert record["target_username"] == "desk.trader"
    assert record["actor_username"] == env.admin_user.username
    assert record["detail"] == {"reason": "owner approved"}
    assert env.auth.store.verify_audit_chain() == (True, None)


def test_an_administrator_also_needs_an_explicit_grant(tmp_path) -> None:
    env = _env(tmp_path, granted=False)
    admin = env.client()
    status, refused, _ = admin.post(f"{API}/confirm", BODY)
    assert status == 403 and refused["error"] == "MANUAL_EXECUTION_NOT_PERMITTED"
    _grant(env, env.admin_user)
    assert _confirm(admin)["token"]


def test_a_granted_submission_is_audited_before_the_gateway_and_after(tmp_path) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    trader = env.client(trader=True)
    grant_seq = env.auth.manual_execution_permission(env.trader_user)["grant_seq"]
    token = _confirm(trader)["token"]
    status, outcome, _ = trader.post(f"{API}/submit", {"token": token, "confirm": True})
    assert status == 200 and outcome["outcome"] == "FILLED"
    records = {r["action"]: r for r in env.auth.store.audit_records()}
    submission = records["MANUAL_ORDER_SUBMISSION"]
    assert submission["detail"]["grant_seq"] == grant_seq
    assert submission["detail"]["request_id"] == outcome["request_id"]
    assert submission["detail"]["permission"] == "GRANTED"
    assert records["MANUAL_ORDER_OUTCOME"]["detail"]["outcome"] == "FILLED"
    order = _actions(env)
    assert order.index("MANUAL_ORDER_SUBMISSION") < order.index("MANUAL_ORDER_OUTCOME")
    assert env.auth.store.verify_audit_chain() == (True, None)


def test_a_revocation_after_confirmation_stops_the_submission(tmp_path) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    trader = env.client(trader=True)
    token = _confirm(trader)["token"]
    _grant(env, env.trader_user, granted=False, reason="owner withdrew the permission")
    status, refused, _ = trader.post(f"{API}/submit", {"token": token, "confirm": True})
    assert status == 403 and refused["detail"]["code"] == "REVOKED"
    assert broker.calls == [] and not env.workspace.manual.gateway.ledger.opened
    assert MANUAL_EXECUTION_REVOKED in _actions(env)


def test_a_suspended_account_loses_the_permission(tmp_path) -> None:
    env = _env(tmp_path)
    env.client(trader=True)
    trader = env.trader_user
    assert env.auth.manual_execution_permission(trader)["permitted"] is True
    env.auth.set_status(env.admin_user, trader.id, "SUSPENDED")
    state = env.auth.manual_execution_permission(trader)
    assert state["permitted"] is False and state["code"] == "ACCOUNT_NOT_ACTIVE"
    with pytest.raises(AuthError):
        _grant(env, trader)


def test_a_broken_audit_chain_denies_the_permission(tmp_path) -> None:
    env = _env(tmp_path)
    env.client(trader=True)
    trader = env.trader_user
    assert env.auth.manual_execution_permission(trader)["permitted"] is True
    with sqlite3.connect(env.auth.store.path) as conn:  # simulate tampering (test only)
        conn.execute("DROP TRIGGER audit_no_update")
        conn.execute('UPDATE audit SET detail = \'{"reason":"forged"}\' WHERE seq = 1')
    state = env.auth.manual_execution_permission(trader)
    assert state["permitted"] is False and state["code"] == "AUDIT_CHAIN_BROKEN"


def test_an_unrecordable_submission_is_refused_before_the_gateway(tmp_path) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    trader = env.client(trader=True)
    token = _confirm(trader)["token"]
    record = env.workspace.manual._audit

    def failing(user, action, detail):
        if action == "MANUAL_ORDER_SUBMISSION":
            raise OSError("audit store unavailable")
        record(user, action, detail)

    env.workspace.manual._audit = failing
    status, refused, _ = trader.post(f"{API}/submit", {"token": token, "confirm": True})
    assert status == 503 and refused["error"] == "AUDIT_UNAVAILABLE"
    assert broker.calls == [] and not env.workspace.manual.gateway.ledger.opened


@pytest.mark.parametrize("permission", [None, "raises", "truthy-not-true"])
def test_an_unavailable_or_malformed_permission_check_denies(tmp_path, permission) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    trader = env.client(trader=True)
    service = env.workspace.manual
    if permission is None:
        service._permission = None
    elif permission == "raises":
        service._permission = lambda user: (_ for _ in ()).throw(RuntimeError("down"))
    else:
        service._permission = lambda user: {"permitted": "yes", "code": "GRANTED"}
    status, refused, _ = trader.post(f"{API}/confirm", BODY)
    assert status == 403 and refused["error"] == "MANUAL_EXECUTION_NOT_PERMITTED"
    assert broker.calls == []


@pytest.mark.parametrize("grant_seq", [None, 0, -1, "1", 1.0, True])
def test_the_gateway_refuses_an_authorisation_without_a_grant(tmp_path, grant_seq) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    gateway = env.workspace.manual.gateway
    authorisation = issue_authorisation(
        user_id="u1",
        order=ORDER,
        fingerprint="sha256:x",
        risk_status="APPROVED_FOR_MANUAL_REVIEW",
        permission_grant_seq=grant_seq,
    )
    outcome = _submit(gateway, authorisation)
    assert outcome["outcome"] == "NOT_SENT" and outcome["sent_to_broker"] is False
    assert broker.calls == [] and not gateway.ledger.opened


def test_the_production_workspace_checks_the_real_permission_and_audit(tmp_path) -> None:
    env = _env(tmp_path, granted=False)
    service = env.workspace.manual
    assert service._permission == env.auth.manual_execution_permission
    assert service._audit == env.auth.record_event
