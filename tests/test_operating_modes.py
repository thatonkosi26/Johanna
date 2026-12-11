"""Operating modes, persistent autonomy control and the single execution gateway.

MANUAL / ASSISTED / AUTONOMOUS govern only the agent; user access is identical in every mode.
Lowering is immediate for any user and withdraws plans; raising needs an administrator, and
AUTONOMOUS a fresh passing readiness check for the current account. Every submission passes the
gateway, which re-runs the Risk Engine and then reaches the execution boundary -- which refuses
every order in this version. Fake application, temporary stores; no MT5, no network.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from workspace_fixtures import Env, proposal

from johanna.backend.control import ControlError
from johanna.risk.operating_modes import (
    ACTIVITIES,
    AUTONOMOUS,
    MANUAL,
    MODES,
    agent_permissions,
    decide_mode_change,
    user_access,
)

SRC = Path(__file__).resolve().parents[1] / "src" / "johanna"


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def _ready(env: Env) -> dict:
    env.setup_profile()
    env.clock.advance(seconds=5)
    record = env.workspace.control.run_readiness(env.admin_user)
    assert record["passed"], record["checks"]
    return record


def _set(env: Env, user, mode: str):
    return env.workspace.control.set_mode(user, mode)


# ------------------------------------------------------------------ policy
def test_user_access_is_identical_in_every_mode() -> None:
    assert len({user_access(m) for m in MODES}) == 1
    assert {
        "journal",
        "news",
        "notebook",
        "intelligence",
        "sanctuary",
        "academy",
        "performance",
        "trading_workflows",
    } <= set(user_access(MANUAL))


def test_agent_permissions_per_mode_and_emergency_stop() -> None:
    assert not any(agent_permissions(MANUAL, False).values())
    assisted = agent_permissions("ASSISTED", False)
    assert assisted["prepare_trade_plans"] and not assisted["submit_own_plans"]
    assert all(agent_permissions(AUTONOMOUS, False).values())
    stopped = agent_permissions(AUTONOMOUS, True)
    assert not stopped["submit_own_plans"] and not stopped["manage_positions"]
    assert agent_permissions("BOGUS", False) == dict.fromkeys(ACTIVITIES, False)


def test_mode_change_rules() -> None:
    assert decide_mode_change(
        current=AUTONOMOUS, requested=MANUAL, actor_role="TRADER", emergency_stop=True
    ).allowed  # lowering: anyone, always
    refused = decide_mode_change(
        current=MANUAL, requested="ASSISTED", actor_role="TRADER", emergency_stop=False
    )
    assert not refused.allowed and "administrator" in refused.reasons[0]
    assert not decide_mode_change(
        current=MANUAL,
        requested=AUTONOMOUS,
        actor_role="ADMINISTRATOR",
        emergency_stop=False,
        readiness_problems=None,
    ).allowed
    assert not decide_mode_change(
        current=MANUAL, requested="SUPER", actor_role="ADMINISTRATOR", emergency_stop=False
    ).allowed


# ------------------------------------------------------------------ manual
def test_manual_mode_agent_does_nothing_but_user_can_scan(env) -> None:
    env.setup_profile()
    assert env.workspace.control.state()["mode"] == MANUAL
    with pytest.raises(ControlError):  # the agent itself may not monitor in MANUAL
        env.workspace.control.scan(None)
    result = env.workspace.control.scan(env.admin_user)  # a person may evaluate in any mode
    assert result["final_decision"]["state"] == "REVIEW_MANUAL"
    assert result["plans_created"] == [] and env.workspace.control.plans() == []
    assert env.execution.submitted == []


# ------------------------------------------------------------------ assisted
def test_assisted_prepares_plans_and_needs_explicit_approval(env) -> None:
    env.setup_profile()
    _set(env, env.admin_user, "ASSISTED")
    result = env.workspace.control.scan(env.admin_user)
    [plan] = result["plans_created"]
    assert plan["status"] == "PENDING_APPROVAL" and env.execution.submitted == []
    # a second scan never duplicates the open plan for the same opportunity
    assert env.workspace.control.scan(env.admin_user)["plans_created"] == []
    with pytest.raises(ControlError) as denied:  # traders cannot approve
        env.workspace.control.decide_plan(_trader(env), plan["id"], "approve")
    assert denied.value.status == 403
    decided = env.workspace.control.decide_plan(env.admin_user, plan["id"], "approve")
    # approval -> gateway -> Risk Engine re-run -> execution boundary refuses (DISABLED)
    assert decided["status"] == "EXECUTION_REFUSED"
    assert decided["submission"]["outcome"] == "REFUSED_BY_EXECUTION_POLICY"
    assert len(env.execution.submitted) == 1
    assert env.execution.submitted[0].stop_loss is not None  # protective stop always present
    with pytest.raises(ControlError):  # an approval is used once
        env.workspace.control.decide_plan(env.admin_user, plan["id"], "approve")


def test_rejected_plan_is_never_submitted(env) -> None:
    env.setup_profile()
    _set(env, env.admin_user, "ASSISTED")
    [plan] = env.workspace.control.scan(env.admin_user)["plans_created"]
    assert (
        env.workspace.control.decide_plan(env.admin_user, plan["id"], "reject")["status"]
        == "REJECTED"
    )
    assert env.execution.submitted == []


def test_risk_engine_revalidation_blocks_a_changed_setup(env) -> None:
    env.setup_profile()
    _set(env, env.admin_user, "ASSISTED")
    env.app.proposals = [proposal(clock=env.clock), proposal(status="REJECTED", clock=env.clock)]
    [plan] = env.workspace.control.scan(env.admin_user)["plans_created"]
    decided = env.workspace.control.decide_plan(env.admin_user, plan["id"], "approve")
    assert decided["status"] == "BLOCKED"
    assert decided["submission"]["stage"] == "risk_engine"
    assert env.execution.submitted == []


def test_missing_volume_blocks_submission(env) -> None:
    env.setup_profile()
    _set(env, env.admin_user, "ASSISTED")
    env.app.proposals = [proposal(clock=env.clock), proposal(volume=None, clock=env.clock)]
    [plan] = env.workspace.control.scan(env.admin_user)["plans_created"]
    decided = env.workspace.control.decide_plan(env.admin_user, plan["id"], "approve")
    assert decided["status"] == "BLOCKED" and env.execution.submitted == []


def test_risk_engine_rejection_creates_no_plan(env) -> None:
    env.setup_profile()
    _set(env, env.admin_user, "ASSISTED")
    env.app.proposals = [proposal(status="REJECTED", clock=env.clock)]
    assert env.workspace.control.scan(env.admin_user)["plans_created"] == []


def test_no_trade_cycle_creates_no_plan(env) -> None:
    from workspace_fixtures import cycle

    env.setup_profile()
    _set(env, env.admin_user, "ASSISTED")
    env.app.decision_cycles.next = cycle(state="NO_TRADE", opportunities=[])
    result = env.workspace.control.scan(env.admin_user)
    assert result["final_decision"]["state"] == "NO_TRADE" and result["plans_created"] == []


def test_expired_plans_cannot_be_approved(env) -> None:
    env.setup_profile()
    _set(env, env.admin_user, "ASSISTED")
    env.app.proposals = [proposal(valid_minutes=10, clock=env.clock)]
    [plan] = env.workspace.control.scan(env.admin_user)["plans_created"]
    env.clock.advance(minutes=11)
    assert env.workspace.control.plans()[0]["status"] == "EXPIRED"
    with pytest.raises(ControlError):
        env.workspace.control.decide_plan(env.admin_user, plan["id"], "approve")


# ------------------------------------------------------------------ autonomous
def test_autonomous_requires_fresh_readiness_for_the_current_account(env) -> None:
    env.setup_profile()
    with pytest.raises(ControlError) as refused:
        _set(env, env.admin_user, AUTONOMOUS)
    assert "no readiness check" in refused.value.message
    env.clock.advance(seconds=5)
    env.workspace.control.run_readiness(env.admin_user)
    env.clock.advance(minutes=16)  # stale
    with pytest.raises(ControlError, match="older than 15"):
        _set(env, env.admin_user, AUTONOMOUS)
    env.workspace.control.run_readiness(env.admin_user)
    with pytest.raises(ControlError):  # traders cannot raise
        _set(env, _trader(env), AUTONOMOUS)
    assert _set(env, env.admin_user, AUTONOMOUS)["mode"] == AUTONOMOUS


def test_failed_readiness_blocks_autonomous(env) -> None:
    env.setup_profile()
    env.app.costs_configured = False
    env.clock.advance(seconds=5)
    record = env.workspace.control.run_readiness(env.admin_user)
    assert not record["passed"]
    assert any(
        c["check"] == "transaction_costs" and c["status"] == "fail" for c in record["checks"]
    )
    with pytest.raises(ControlError):
        _set(env, env.admin_user, AUTONOMOUS)


def test_autonomous_submits_through_the_gateway_and_is_refused(env) -> None:
    _ready(env)
    _set(env, env.admin_user, AUTONOMOUS)
    [plan] = env.workspace.control.scan(env.admin_user)["plans_created"]
    stored = env.workspace.control.plans()[0]
    assert stored["id"] == plan["id"] and stored["status"] == "EXECUTION_REFUSED"
    assert stored["submission"]["origin"] == "agent"
    assert len(env.execution.submitted) == 1
    assert env.execution.submitted[0].origin == "autonomous"


def test_disabling_autonomy_withdraws_plans_blocks_entries_and_reports_positions(env) -> None:
    _ready(env)
    _set(env, env.admin_user, "ASSISTED")
    [plan] = env.workspace.control.scan(env.admin_user)["plans_created"]
    result = _set(env, _trader(env), MANUAL)  # any user may turn the agent off
    assert result["mode"] == MANUAL
    assert env.workspace.control.plans()[0]["status"] == "WITHDRAWN"
    attention = result["attention"]
    assert attention["positions"][0]["sl"] == 1.095  # reported, untouched
    assert attention["orders"][0]["symbol"] == "GBPUSDc"
    assert "Nothing was closed" in attention["note"]
    with pytest.raises(ControlError):  # the withdrawn plan cannot be approved later
        env.workspace.control.decide_plan(env.admin_user, plan["id"], "approve")
    assert env.workspace.control.scan(env.admin_user)["plans_created"] == []  # no new entries
    assert env.execution.submitted == []


def test_reenabling_autonomous_needs_readiness_after_the_lowering(env) -> None:
    _ready(env)
    _set(env, env.admin_user, AUTONOMOUS)
    env.clock.advance(seconds=5)
    _set(env, env.admin_user, MANUAL)
    env.clock.advance(seconds=5)
    with pytest.raises(ControlError, match="predates"):
        _set(env, env.admin_user, AUTONOMOUS)
    env.workspace.control.run_readiness(env.admin_user)
    assert _set(env, env.admin_user, AUTONOMOUS)["mode"] == AUTONOMOUS


def test_emergency_stop_any_user_engages_admin_releases_to_manual(env) -> None:
    _ready(env)
    _set(env, env.admin_user, AUTONOMOUS)
    stopped = env.workspace.control.engage_emergency_stop(_trader(env), "news spike")
    assert stopped["emergency_stop"]["engaged"]
    assert not stopped["agent_permissions"]["submit_own_plans"]
    assert stopped["attention"]["positions"]
    _set(env, env.admin_user, MANUAL)  # lowering stays possible while stopped
    with pytest.raises(ControlError, match="emergency stop"):
        _set(env, env.admin_user, "ASSISTED")  # no raising while stopped
    with pytest.raises(ControlError) as denied:
        env.workspace.control.release_emergency_stop(_trader(env))
    assert denied.value.status == 403
    released = env.workspace.control.release_emergency_stop(env.admin_user)
    assert released["mode"] == MANUAL and not released["emergency_stop"]["engaged"]


def test_mode_changes_are_persisted_and_audited(env, tmp_path) -> None:
    env.setup_profile()
    _set(env, env.admin_user, "ASSISTED")
    kinds = [e["kind"] for e in env.workspace.control.events()]
    assert "MODE_CHANGED" in kinds
    event = next(e for e in env.workspace.control.events() if e["kind"] == "MODE_CHANGED")
    assert event["actor_username"] == env.admin_user.username and event["at"]
    audit = env.auth.audit(env.admin_user)["records"]
    assert any(e["action"] == "MODE_CHANGED" for e in audit)
    # persisted: a new service over the same store sees the mode
    from johanna.persistence.workspace_store import WorkspaceStore

    again = WorkspaceStore(env.workspace.store.path, now="2026-12-09T10:00:00+00:00")
    assert again.control()["mode"] == "ASSISTED"


def test_mode_change_conflict_is_refused(env) -> None:
    version = env.workspace.control.state()["version"]
    env.workspace.control.set_mode(env.admin_user, "ASSISTED", version)
    with pytest.raises(ControlError) as conflict:
        env.workspace.control.set_mode(env.admin_user, MANUAL, version)
    assert conflict.value.code == "version_conflict"


def test_control_events_cannot_be_rewritten(env) -> None:
    import sqlite3

    env.workspace.control.set_mode(env.admin_user, "ASSISTED")
    with env.workspace.store.transaction() as conn, pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM control_events")


# ------------------------------------------------------------------ HTTP permissions
def test_http_trader_may_lower_and_stop_but_not_raise_or_approve(env) -> None:
    trader = env.client(trader=True)
    admin = env.client()
    assert admin.post("/api/workspace/control/mode", {"mode": "ASSISTED"})[0] == 200
    status, payload, _ = trader.post("/api/workspace/control/mode", {"mode": AUTONOMOUS})
    assert status == 409 and payload["error"] == "mode_change_refused"
    assert trader.post("/api/workspace/control/mode", {"mode": MANUAL})[0] == 200
    assert trader.post("/api/workspace/control/readiness", {})[0] == 403
    assert trader.post("/api/workspace/control/scan", {})[0] == 403
    assert trader.post("/api/workspace/control/emergency-release", {})[0] == 403
    assert trader.post("/api/workspace/control/emergency-stop", {"reason": "x"})[0] == 200
    assert trader.get("/api/workspace/control")[1]["emergency_stop"]["engaged"]
    assert admin.post("/api/workspace/control/emergency-release", {})[0] == 200


def test_http_requires_csrf_for_mode_changes(env) -> None:
    admin = env.client()
    status, _, _ = admin.post("/api/workspace/control/mode", {"mode": "ASSISTED"}, csrf=False)
    assert status == 403
    assert env.workspace.control.state()["mode"] == MANUAL


# ------------------------------------------------------------------ static guarantees
def test_only_the_gateway_calls_the_execution_service() -> None:
    offenders = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "submit"
                and isinstance(node.func.value, ast.Attribute)
                and node.func.value.attr == "execution_service"
            ):
                offenders.append(path.relative_to(SRC).as_posix())
    assert offenders == ["backend/control.py"]


def test_order_send_is_absent_from_the_source() -> None:
    # Unchanged guarantee (2026-12-10): the manual-trading Milestone A copy contains the
    # gateway contract and simulators only; the real MT5 submission adapter is held back pending
    # the separate execution-path approval (tests/test_execution_boundary.py).
    for path in SRC.rglob("*.py"):
        assert "order_send" not in path.read_text(encoding="utf-8"), path


def _trader(env: Env):
    if env.trader_user is None:
        env.auth.create_user(
            env.admin_user, username="desk.trader", display_name="Desk", role="TRADER"
        )
    return env.trader_user


def _real_universe(monkeypatch, control) -> None:
    """Use the production supported-pair rule (EURUSD, GBPUSD, USDJPY and broker forms)."""
    from types import SimpleNamespace

    from johanna.risk.account_intelligence import SUPPORTED_PAIRS, AccountIntelligenceService

    rule = SimpleNamespace(pairs=SUPPORTED_PAIRS)
    monkeypatch.setattr(
        control.application.account,
        "supported_pair",
        lambda symbol: AccountIntelligenceService.supported_pair(rule, symbol),
    )


# ------------------------------------------------------------------ RD-11 universe reporting
def test_excluded_instruments_are_reported_with_reasons_never_silently_dropped(
    env, monkeypatch
) -> None:
    """RD-11: the supported universe and the accepted four-member limit are unchanged, but every
    configured instrument that is not scanned is reported with its reason."""
    control = env.workspace.control
    _real_universe(monkeypatch, control)
    configured = ["EURUSDc", "GBPUSDc", "XAUUSDc", "EURUSD", "USDJPYc"]
    monkeypatch.setattr(
        control.account_config,
        "effective",
        lambda: {
            "fields": {"instruments": {"instrument_status": [{"symbol": s} for s in configured]}}
        },
    )
    members, excluded = control._universe()
    assert [m["symbol"] for m in members] == ["EURUSD", "GBPUSD", "USDJPY"]
    assert {m["timeframe"] for m in members} == {"M15"}
    assert [(e["symbol"], e["reason"]) for e in excluded] == [
        ("XAUUSDc", "unsupported"),
        ("EURUSD", "duplicate"),
    ]
    reported = {m["symbol"] for m in members} | {e["symbol"] for e in excluded}
    assert len(members) + len(excluded) == len(configured) and "XAUUSDc" in reported


def test_instruments_past_the_cycle_limit_are_reported_not_truncated(env, monkeypatch) -> None:
    import johanna.backend.control as control_module

    control = env.workspace.control
    _real_universe(monkeypatch, control)
    monkeypatch.setattr(control_module, "MAX_MEMBERS", 2)  # simulate a universe past the limit
    monkeypatch.setattr(
        control.account_config,
        "effective",
        lambda: {
            "fields": {
                "instruments": {
                    "instrument_status": [{"symbol": s} for s in ("EURUSD", "GBPUSD", "USDJPY")]
                }
            }
        },
    )
    members, excluded = control._universe()
    assert [m["symbol"] for m in members] == ["EURUSD", "GBPUSD"]
    assert excluded == [
        {
            "symbol": "USDJPY",
            "reason": "cycle_limit",
            "detail": "the accepted cycle limit is 2 instruments",
        }
    ]


def test_scan_result_carries_the_excluded_instruments(env) -> None:
    env.setup_profile()
    result = env.workspace.control.scan(env.admin_user)
    assert "excluded_instruments" in result and isinstance(result["excluded_instruments"], list)
