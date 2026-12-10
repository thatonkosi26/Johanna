"""Day 4: the central autonomy and permission policy (``johanna.autonomy``) is the single source
of truth for execution permission, execution is DISABLED and cannot be enabled by configuration,
preferences, analysis outcomes or shadow mode, and the execution boundary enforces the policy
itself. Every test checks an actual denial (a refusal raised or ``permitted is False`` with the
expected reasons), not merely a configuration value.

Offline only: no broker, no MT5 (``FakeMT5`` where a market is needed), temporary stores.
"""

from __future__ import annotations

import copy
from decimal import Decimal

import pytest
from risk_fixtures import BUY_LEVEL, VERIFIED_COSTS, StubAnalysis, envelope, make_fake, stack
from t6_fixtures import trend_bars
from test_application import _config
from test_strategies import suite_for

from johanna.backend.application import JohannaApplication, _services
from johanna.backend.operations import readiness
from johanna.domain import execution as boundary
from johanna.domain.execution import (
    DisabledExecutionService,
    ExecutionPermissionRefused,
    ExecutionResult,
    ExecutionUnavailableError,
    OrderIntent,
)
from johanna.infrastructure.config import AppConfig, ConfigurationError
from johanna.intelligence.strategy_coordination import coordinate
from johanna.risk import autonomy
from johanna.risk.autonomy import (
    AUTHORISATION_CONTRADICTORY,
    AUTHORISATION_INVALID,
    AUTHORISATION_MISSING,
    AUTHORISATION_NOT_HONOURED,
    CONFIGURATION_CANNOT_ENABLE,
    COORDINATOR_RECOMMENDATION_IS_NOT_PERMISSION,
    DISABLED,
    MODE_NOT_GRANTED,
    MODE_UNKNOWN,
    POLICY_DISABLED,
    POLICY_STATE_UNKNOWN,
    PREFERENCE_CANNOT_ENABLE,
    RISK_APPROVAL_IS_NOT_PERMISSION,
    SHADOW_NEVER_EXECUTES,
    STRATEGY_QUALIFICATION_IS_NOT_PERMISSION,
    ExecutionPermissionDenied,
    ExecutionPolicyViolation,
    decide_execution,
    require_execution_permission,
    verify_execution_service,
    verify_services,
)
from johanna.risk.risk_engine import RiskPolicy

INTENT = OrderIntent(
    symbol="EURUSD", side="buy", volume=Decimal("0.01"), order_type="market", origin="autonomous"
)
VALID_LOOKING = {
    "approval_id": "A-1",
    "approved_by": "operator",
    "approved_at_utc": "2026-11-26T08:00:00Z",
    "expires_at_utc": "2026-11-27T08:00:00Z",
    "scope": "execution",
    "policy_id": autonomy.POLICY_ID,
    "policy_version": autonomy.POLICY_VERSION,
}


def denied(decision, *codes) -> None:
    assert decision.permitted is False
    for code in codes:
        assert code in decision.reasons or code in decision.ignored_inputs, (code, decision)


def refused_at_boundary(**kwargs) -> ExecutionPermissionRefused:
    with pytest.raises(ExecutionPermissionRefused, match="no order was sent") as info:
        DisabledExecutionService().submit(INTENT, **kwargs)
    assert isinstance(info.value, ExecutionUnavailableError)  # the existing refusal contract
    assert info.value.decision.permitted is False
    return info.value


# ================================================================ 1. fresh application
def test_a_fresh_application_starts_with_execution_disabled(tmp_path) -> None:
    app = JohannaApplication(_config(tmp_path))
    app.start()
    try:
        status = app.status()
        assert status["autonomous_execution_active"] is False
        policy = status["execution_policy"]
        assert policy["execution_policy"] == DISABLED and policy["execution_permitted"] is False
        assert policy["policy_id"] == "johanna.autonomy" and policy["policy_version"] == 1
        assert policy["effective_mode"] == "manual"
        assert status["services"]["broker_execution"]["enabled"] is False
    finally:
        app.stop()


def test_the_policy_is_hard_set_to_disabled() -> None:
    assert autonomy.EXECUTION_POLICY_STATE == DISABLED
    assert frozenset({DISABLED}) == autonomy.KNOWN_POLICY_STATES  # no enabling state exists
    denied(decide_execution(), POLICY_DISABLED, AUTHORISATION_MISSING)


# ================================================================ 2-6. evidence and states
def test_missing_permission_evidence_denies_execution() -> None:
    denied(decide_execution(authorisation=None), AUTHORISATION_MISSING)
    refused_at_boundary()


@pytest.mark.parametrize(
    "evidence",
    [
        "approved",
        42,
        ["approval"],
        {},
        {**VALID_LOOKING, "approval_id": ""},
        {**VALID_LOOKING, "policy_version": "1"},
        {**VALID_LOOKING, "policy_version": True},
        {k: v for k, v in VALID_LOOKING.items() if k != "approved_by"},
    ],
)
def test_invalid_permission_evidence_denies_execution(evidence) -> None:
    denied(decide_execution(authorisation=evidence), AUTHORISATION_INVALID)
    assert AUTHORISATION_INVALID in refused_at_boundary(authorisation=evidence).decision.reasons


@pytest.mark.parametrize(
    "change",
    [
        {"policy_id": "someone.else"},
        {"policy_version": 2},
        {"scope": "analysis"},
        {"expires_at_utc": "2026-11-25T08:00:00Z"},  # expires before it was approved
    ],
)
def test_contradictory_permission_evidence_denies_execution(change) -> None:
    evidence = {**VALID_LOOKING, **change}
    denied(decide_execution(authorisation=evidence), AUTHORISATION_CONTRADICTORY)
    error = refused_at_boundary(authorisation=evidence)
    assert AUTHORISATION_CONTRADICTORY in error.decision.reasons


def test_even_consistent_evidence_is_not_honoured_while_disabled() -> None:
    decision = decide_execution(authorisation=VALID_LOOKING)
    denied(decision, POLICY_DISABLED, AUTHORISATION_NOT_HONOURED)
    refused_at_boundary(authorisation=VALID_LOOKING)


@pytest.mark.parametrize("state", ["ENABLED", "enabled", "LIVE", "", 1, True, None.__class__])
def test_unknown_policy_states_deny_execution(state) -> None:
    denied(decide_execution(policy_state=state, authorisation=VALID_LOOKING), POLICY_STATE_UNKNOWN)


@pytest.mark.parametrize("mode", ["autonomous", "live", "", 3])
def test_unknown_operating_modes_deny_execution(mode) -> None:
    denied(decide_execution(requested_mode=mode), MODE_UNKNOWN)
    denied(decide_execution(requested_mode="execution"), MODE_NOT_GRANTED)


# ================================================================ 3. config and preferences
@pytest.mark.parametrize("value", ["true", "1", "yes", "on", "TRUE"])
def test_environment_cannot_enable_execution(value) -> None:
    with pytest.raises(ConfigurationError, match="johanna.autonomy"):
        AppConfig.load(environ={"JOHANNA_EXECUTION_ENABLED": value})


def test_configuration_file_cannot_enable_execution(tmp_path) -> None:
    path = tmp_path / "johanna.toml"
    path.write_text("[integrations]\nexecution_enabled = true\n", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="cannot be true"):
        AppConfig.load(path, environ={})
    with pytest.raises(ExecutionPolicyViolation):
        autonomy.refuse_configured_execution(True)
    autonomy.refuse_configured_execution(False)  # the default passes
    denied(decide_execution(configuration={"execution_enabled": True}), CONFIGURATION_CANNOT_ENABLE)


def test_saved_preferences_cannot_enable_execution(tmp_path) -> None:
    app = JohannaApplication(_config(tmp_path))
    app.start()
    try:
        app.save_preferences({"autonomous_execution_enabled": True, "operating_mode": "autonomous"})
        status = app.status()
        assert status["autonomous_execution_preference"] is True  # stored, reported honestly
        assert status["autonomous_execution_active"] is False  # ...and without effect
        assert PREFERENCE_CANNOT_ENABLE in status["execution_policy"]["reasons"]
        assert status["execution_policy"]["execution_permitted"] is False
    finally:
        app.stop()


# ================================================================ 7-9. analysis is not permission
def test_a_qualified_strategy_cannot_enable_execution() -> None:
    _, _, suite = suite_for(trend_bars())
    result = suite["results"]["trend_continuation"]
    assert result["setup_status"] == "qualified" and result["candidate"]["valid"] is True
    denied(
        decide_execution(strategy_qualified=True, authorisation=VALID_LOOKING),
        STRATEGY_QUALIFICATION_IS_NOT_PERMISSION,
        POLICY_DISABLED,
    )
    refused_at_boundary(authorisation=VALID_LOOKING)


def test_a_coordinator_approved_candidate_cannot_enable_execution() -> None:
    _, _, suite = suite_for(trend_bars())
    coordination = coordinate(suite)
    assert coordination["final"]["state"] == "CANDIDATE_FOR_PHASE4_REVIEW"
    denied(
        decide_execution(coordinator_state=coordination["final"]["state"]),
        COORDINATOR_RECOMMENDATION_IS_NOT_PERMISSION,
    )


def test_passing_phase4_cannot_enable_execution() -> None:
    _, _, risk = stack(make_fake(), StubAnalysis(envelope(level=BUY_LEVEL)), costs=VERIFIED_COSTS)
    result = risk.proposal("EURUSD", "H1", "trend_continuation")
    assert result["status"] == "APPROVED_FOR_MANUAL_REVIEW"
    denied(
        decide_execution(phase4_status=result["status"], strategy_qualified=True),
        RISK_APPROVAL_IS_NOT_PERMISSION,
        STRATEGY_QUALIFICATION_IS_NOT_PERMISSION,
    )
    refused_at_boundary()


def test_the_phase4_api_response_carries_the_denial_without_changing_the_journal(tmp_path):
    app = JohannaApplication(_config(tmp_path))
    _, _, risk = stack(make_fake(), StubAnalysis(envelope(level=BUY_LEVEL)), costs=VERIFIED_COSTS)
    captured = []
    app.risk = risk
    app.decisions.capture_risk = lambda result, decision_id: captured.append(copy.deepcopy(result))
    result = app.risk_proposal("EURUSD", "H1")
    assert result["status"] == "APPROVED_FOR_MANUAL_REVIEW"  # Phase 4 evaluated normally
    permission = result["execution_permission"]
    assert permission["execution_permitted"] is False
    assert RISK_APPROVAL_IS_NOT_PERMISSION in permission["ignored_inputs"]
    assert COORDINATOR_RECOMMENDATION_IS_NOT_PERMISSION in permission["ignored_inputs"]
    assert "execution_permission" not in captured[0]  # journalled before: evidence unchanged


# ================================================================ 10. shadow
def test_shadow_mode_cannot_enable_order_execution() -> None:
    denied(decide_execution(shadow=True, authorisation=VALID_LOOKING), SHADOW_NEVER_EXECUTES)
    denied(decide_execution(requested_mode="shadow"), SHADOW_NEVER_EXECUTES)
    import johanna.intelligence.shadow_evaluation as shadow_evaluation  # noqa: PLC0415
    import johanna.intelligence.shadow_intents as shadow_intents  # noqa: PLC0415

    for module in (shadow_evaluation, shadow_intents):
        source = open(module.__file__, encoding="utf-8").read()
        assert "domain.execution" not in source and "submit(" not in source


# ================================================================ 11. boundary enforces it
def test_the_boundary_refuses_every_origin_and_order_type() -> None:
    for origin in ("manual", "autonomous"):
        for order_type in ("market", "limit", "stop"):
            intent = OrderIntent("EURUSD", "sell", Decimal("1"), order_type, origin)
            with pytest.raises(ExecutionPermissionRefused):
                DisabledExecutionService().submit(intent, authorisation=VALID_LOOKING)


def test_the_boundary_denies_even_if_the_policy_constant_is_tampered_with(monkeypatch) -> None:
    monkeypatch.setattr(autonomy, "EXECUTION_POLICY_STATE", "ENABLED")
    error = refused_at_boundary(authorisation=VALID_LOOKING)
    assert POLICY_STATE_UNKNOWN in error.decision.reasons


def test_the_boundary_still_refuses_if_the_policy_check_is_bypassed(monkeypatch) -> None:
    """Defence in depth: with the policy call replaced by a no-op, the boundary still refuses
    (it has no code that could send an order)."""
    monkeypatch.setattr(boundary, "require_execution_permission", lambda **_: None)
    with pytest.raises(ExecutionUnavailableError, match="no order was sent"):
        DisabledExecutionService().submit(INTENT)


def test_require_execution_permission_always_raises() -> None:
    for inputs in ({}, {"authorisation": VALID_LOOKING}, {"requested_mode": "manual"}):
        with pytest.raises(ExecutionPermissionDenied):
            require_execution_permission(**inputs)


# ================================================================ legacy and bypass paths
class _PermissiveExecution:
    """A legacy-style execution service that would accept orders."""

    name = "broker_execution"

    def start(self) -> None: ...

    def stop(self) -> None: ...

    def status(self) -> dict:
        return {"name": self.name, "state": "running", "enabled": True}

    def submit(self, intent, authorisation=None) -> ExecutionResult:
        return ExecutionResult(accepted=True, message="sent")


class _ClaimsToRefuse(_PermissiveExecution):
    refuses_all_orders = True  # claims to refuse but reports itself enabled


class _UnreadableStatus(DisabledExecutionService):
    def status(self) -> dict:
        raise RuntimeError("status broken")


@pytest.mark.parametrize(
    "service", [_PermissiveExecution(), _ClaimsToRefuse(), _UnreadableStatus()]
)
def test_a_permissive_or_unverifiable_execution_service_is_never_registered(service) -> None:
    with pytest.raises(ExecutionPolicyViolation):
        verify_execution_service(service)
    with pytest.raises(ExecutionPolicyViolation):
        verify_services([service])


def test_the_composition_root_requires_exactly_one_refusing_boundary(tmp_path) -> None:
    app = JohannaApplication(_config(tmp_path))
    registered = app.services.services
    verify_services(registered)  # the real composition passes
    assert sum(1 for s in registered if s.name == "broker_execution") == 1
    with pytest.raises(ExecutionPolicyViolation, match="exactly one"):
        verify_services([s for s in registered if s.name != "broker_execution"])
    with pytest.raises(ExecutionPolicyViolation, match="exactly one"):
        verify_services([*registered, DisabledExecutionService()])
    assert _services  # the production builder calls verify_services before returning


def test_a_permissive_service_injected_into_the_builder_is_refused(monkeypatch, tmp_path) -> None:
    import johanna.backend.application as application  # noqa: PLC0415

    monkeypatch.setattr(application, "DisabledExecutionService", _PermissiveExecution)
    with pytest.raises(ExecutionPolicyViolation):
        JohannaApplication(_config(tmp_path))


# ================================================================ 12. existing safeguards
def test_existing_safeguards_remain_effective(tmp_path) -> None:
    with pytest.raises(ValueError, match="manual-only"):
        RiskPolicy(execution="automatic")
    with pytest.raises(ValueError, match="manual-only"):
        RiskPolicy(mt5_access="read_write")
    assert AppConfig.load(environ={}).integrations.execution_enabled is False
    app = JohannaApplication(_config(tmp_path))
    app.start()
    try:
        report = readiness(app)
        assert report["unattended_operation_permitted"] is False
        assert "execution_disabled" in {r["code"] for r in report["unattended_blocking_reasons"]}
        execution = report["services"]["execution"]
        assert execution["enabled"] is False and execution["execution_policy"] == DISABLED
        assert execution["policy_id"] == "johanna.autonomy"
    finally:
        app.stop()


def test_decision_layers_are_distinct_and_only_the_policy_decides_execution() -> None:
    names = [name for name, _ in autonomy.DECISION_LAYERS]
    assert names == [
        "strategy_qualified",
        "phase4_review_eligible",
        "risk_checks_passed",
        "execution_permitted",
    ]
    everything = decide_execution(
        authorisation=VALID_LOOKING,
        strategy_qualified=True,
        coordinator_state="CANDIDATE_FOR_PHASE4_REVIEW",
        phase4_status="APPROVED_FOR_MANUAL_REVIEW",
        requested_mode="manual",
        preferences={"operating_mode": "manual", "autonomous_execution_enabled": False},
        configuration={"execution_enabled": False},
    )
    assert everything.permitted is False  # every upstream "yes" together is still not permission
    assert everything.to_dict()["execution_permitted"] is False
