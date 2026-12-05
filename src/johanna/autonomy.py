"""Central autonomy and permission policy: the single source of truth for execution permission
(roadmap Phase 1, Day 4). Pure: no I/O, no clock, no broker, no configuration access.

**Execution is DISABLED.** ``EXECUTION_POLICY_STATE`` is hard-set in code to ``DISABLED``; this
version contains no state, setting, preference, flag or evidence that permits execution, and
``decide_execution`` returns ``permitted=False`` in every case. Nothing here reads configuration
or preferences to *grant* anything: when they are supplied they can only add denial reasons.

Every consumer asks this module instead of deciding for itself:

- the execution boundary (``domain.execution.DisabledExecutionService.submit``) calls
  ``require_execution_permission`` before anything else and refuses with the decision;
- the composition root registers only an execution service that ``verify_execution_service``
  accepts (one that refuses every order and reports itself disabled);
- configuration loading refuses ``execution_enabled = true`` through
  ``refuse_configured_execution``;
- application status, operations readiness and the Phase 4 API response report
  ``policy_status`` / ``decide_execution`` rather than hard-coded values.

Four decisions are kept apart (``DECISION_LAYERS``). A strategy being **qualified**, a candidate
being **eligible for Phase 4 review** (coordinator) and a candidate **passing Phase 4 risk
checks** are analysis outcomes; none of them is, implies or contributes to **permission to
execute an order**. When they are passed in, they are recorded as ignored inputs with a reason.

Fail closed: missing, malformed, contradictory or unknown inputs each add a denial reason; an
unknown policy state is a denial reason of its own. The decision is denied even when no reason
applies other than the policy state.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

POLICY_ID = "johanna.autonomy"
POLICY_VERSION = 1

DISABLED = "DISABLED"
EXECUTION_POLICY_STATE = DISABLED  # hard-set; there is no code path that changes it
KNOWN_POLICY_STATES = frozenset({DISABLED})  # the only state this version implements

# Operating modes, from least to most authority. Only "manual" is the effective mode: Johanna
# analyses, evaluates and records; the user places any trade themselves in MT5. "research",
# "evaluation" and "shadow" never touch a broker; "execution" is named so that a request for it
# can be recognised and denied -- it is never granted.
OPERATING_MODES = ("research", "evaluation", "shadow", "manual", "execution")
EFFECTIVE_MODE = "manual"
PREFERENCE_MODES = ("manual", "autonomous")  # what the stored user preference may say

DECISION_LAYERS = (
    ("strategy_qualified", "a strategy's rules are met (analysis; strategy_interface)"),
    ("phase4_review_eligible", "the coordinator prefers a candidate for Phase 4 review"),
    ("risk_checks_passed", "Phase 4 approved a proposal for manual review"),
    ("execution_permitted", "permission to send an order (this policy only; never granted)"),
)

# What an authorisation would have to contain. Documented for audit: in this version even a
# complete, consistent authorisation is not honoured, because the policy state is DISABLED and
# no enabling state exists (enabling would require a new policy version and explicit approval).
REQUIRED_AUTHORISATION_FIELDS = (
    "approval_id",
    "approved_by",
    "approved_at_utc",
    "expires_at_utc",
    "scope",
    "policy_id",
    "policy_version",
)

# Denial and ignored-input codes.
POLICY_DISABLED = "execution_policy_disabled"
POLICY_STATE_UNKNOWN = "policy_state_unknown"
AUTHORISATION_MISSING = "authorisation_missing"
AUTHORISATION_INVALID = "authorisation_invalid"
AUTHORISATION_CONTRADICTORY = "authorisation_contradictory"
AUTHORISATION_NOT_HONOURED = "authorisation_not_honoured_while_disabled"
CONFIGURATION_CANNOT_ENABLE = "configuration_cannot_enable_execution"
PREFERENCE_CANNOT_ENABLE = "preference_cannot_enable_execution"
MODE_UNKNOWN = "operating_mode_unknown"
MODE_NOT_GRANTED = "execution_mode_not_granted"
SHADOW_NEVER_EXECUTES = "shadow_mode_never_executes"
STRATEGY_QUALIFICATION_IS_NOT_PERMISSION = "strategy_qualification_is_not_permission"
COORDINATOR_RECOMMENDATION_IS_NOT_PERMISSION = "coordinator_recommendation_is_not_permission"
RISK_APPROVAL_IS_NOT_PERMISSION = "risk_approval_is_not_permission"


class ExecutionPolicyViolation(RuntimeError):
    """The application was assembled or configured in a way the policy forbids."""


@dataclass(frozen=True)
class PermissionDecision:
    """One execution-permission decision. ``permitted`` is False in this policy version."""

    permitted: bool
    policy_state: str
    effective_mode: str
    reasons: tuple[str, ...]
    ignored_inputs: tuple[str, ...] = ()
    details: tuple[str, ...] = ()
    policy_id: str = POLICY_ID
    policy_version: int = POLICY_VERSION
    layers: tuple[str, ...] = field(default=tuple(name for name, _ in DECISION_LAYERS))

    def to_dict(self) -> dict[str, Any]:
        return {
            "policy_id": self.policy_id,
            "policy_version": self.policy_version,
            "execution_policy": self.policy_state,
            "execution_permitted": self.permitted,
            "effective_mode": self.effective_mode,
            "reasons": list(self.reasons),
            "ignored_inputs": list(self.ignored_inputs),
            "details": list(self.details),
            "decision_layers": list(self.layers),
            "note": "analysis, coordination and Phase 4 approval never grant execution permission",
        }


def _authorisation_findings(evidence: Any) -> tuple[str, list[str]]:
    """(code, details) for supplied authorisation evidence. Never a grant."""
    if evidence is None:
        return AUTHORISATION_MISSING, ["no authorisation evidence was supplied"]
    if not isinstance(evidence, Mapping):
        return AUTHORISATION_INVALID, ["authorisation evidence is not an object"]
    details = []
    missing = [k for k in REQUIRED_AUTHORISATION_FIELDS if k not in evidence]
    if missing:
        details.append(f"missing fields: {', '.join(missing)}")
    wrong = [
        k
        for k in REQUIRED_AUTHORISATION_FIELDS
        if k in evidence
        and not (
            isinstance(evidence[k], int) and not isinstance(evidence[k], bool)
            if k == "policy_version"
            else isinstance(evidence[k], str) and evidence[k].strip()
        )
    ]
    if wrong:
        details.append(f"malformed fields: {', '.join(wrong)}")
    if details:
        return AUTHORISATION_INVALID, details
    contradictions = []
    if evidence["policy_id"] != POLICY_ID:
        contradictions.append(f"issued for policy {evidence['policy_id']!r}, not {POLICY_ID!r}")
    if evidence["policy_version"] != POLICY_VERSION:
        contradictions.append(
            f"issued for policy version {evidence['policy_version']}, not {POLICY_VERSION}"
        )
    if evidence["scope"] != "execution":
        contradictions.append(f"scope {evidence['scope']!r} is not 'execution'")
    if evidence["expires_at_utc"] <= evidence["approved_at_utc"]:  # ISO-8601 UTC strings
        contradictions.append("expires before (or when) it was approved")
    if contradictions:
        return AUTHORISATION_CONTRADICTORY, contradictions
    return AUTHORISATION_NOT_HONOURED, [
        "a consistent authorisation exists, but the execution policy is DISABLED and this "
        "version has no enabling state"
    ]


def _truthy_flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "on"}
    return bool(value)


def decide_execution(
    *,
    authorisation: Any = None,
    policy_state: Any = None,
    requested_mode: Any = None,
    configuration: Mapping[str, Any] | None = None,
    preferences: Mapping[str, Any] | None = None,
    strategy_qualified: Any = None,
    coordinator_state: Any = None,
    phase4_status: Any = None,
    shadow: bool = False,
) -> PermissionDecision:
    """The policy's decision on permission to execute an order. Always denied in this version;
    every supplied input is examined so the denial carries complete reasons."""
    state = EXECUTION_POLICY_STATE if policy_state is None else policy_state
    reasons: list[str] = []
    ignored: list[str] = []
    details: list[str] = []
    if not isinstance(state, str) or state not in KNOWN_POLICY_STATES:
        reasons.append(POLICY_STATE_UNKNOWN)
        details.append(f"policy state {state!r} is not one of {sorted(KNOWN_POLICY_STATES)}")
    elif state == DISABLED:
        reasons.append(POLICY_DISABLED)
    code, why = _authorisation_findings(authorisation)
    reasons.append(code)
    details.extend(why)
    if requested_mode is not None:
        if requested_mode not in OPERATING_MODES:
            reasons.append(MODE_UNKNOWN)
            details.append(f"operating mode {requested_mode!r} is not recognised")
        elif requested_mode == "execution":
            reasons.append(MODE_NOT_GRANTED)
        elif requested_mode == "shadow":
            reasons.append(SHADOW_NEVER_EXECUTES)
    if shadow and SHADOW_NEVER_EXECUTES not in reasons:
        reasons.append(SHADOW_NEVER_EXECUTES)
    if configuration is not None and _truthy_flag(configuration.get("execution_enabled", False)):
        reasons.append(CONFIGURATION_CANNOT_ENABLE)
    if preferences is not None:
        mode = preferences.get("operating_mode", "manual")
        if mode not in PREFERENCE_MODES:
            reasons.append(MODE_UNKNOWN)
            details.append(f"stored operating mode {mode!r} is not recognised")
        if mode == "autonomous" or _truthy_flag(
            preferences.get("autonomous_execution_enabled", False)
        ):
            reasons.append(PREFERENCE_CANNOT_ENABLE)
    if strategy_qualified is not None and strategy_qualified is not False:
        ignored.append(STRATEGY_QUALIFICATION_IS_NOT_PERMISSION)
    if coordinator_state is not None:
        ignored.append(COORDINATOR_RECOMMENDATION_IS_NOT_PERMISSION)
    if phase4_status is not None:
        ignored.append(RISK_APPROVAL_IS_NOT_PERMISSION)
    return PermissionDecision(
        permitted=False,  # no policy state in this version permits execution
        policy_state=state if isinstance(state, str) else repr(state),
        effective_mode=EFFECTIVE_MODE,
        reasons=tuple(dict.fromkeys(reasons)),
        ignored_inputs=tuple(dict.fromkeys(ignored)),
        details=tuple(details),
    )


class ExecutionPermissionDenied(PermissionError):
    """Raised by ``require_execution_permission``; carries the decision."""

    def __init__(self, decision: PermissionDecision) -> None:
        self.decision = decision
        super().__init__(
            f"execution denied by {decision.policy_id} v{decision.policy_version} "
            f"(policy {decision.policy_state}): {', '.join(decision.reasons)}"
        )


def require_execution_permission(**inputs: Any) -> PermissionDecision:
    """The decision when it permits execution; otherwise ``ExecutionPermissionDenied``. In this
    version it always raises."""
    decision = decide_execution(**inputs)
    if decision.permitted is not True:
        raise ExecutionPermissionDenied(decision)
    raise ExecutionPermissionDenied(decision)  # pragma: no cover - unreachable by construction


def refuse_configured_execution(value: Any) -> None:
    """Configuration can never enable execution: a truthy ``execution_enabled`` is refused."""
    if _truthy_flag(value):
        raise ExecutionPolicyViolation(
            "execution cannot be enabled by configuration: the central autonomy policy "
            f"({POLICY_ID} v{POLICY_VERSION}) hard-sets execution to {DISABLED}"
        )


def verify_execution_service(service: Any) -> None:
    """Only an execution service that refuses every order and reports itself disabled may be
    registered (``ExecutionPolicyViolation`` otherwise)."""
    if getattr(service, "refuses_all_orders", False) is not True:
        raise ExecutionPolicyViolation(
            f"execution service {type(service).__name__} does not refuse all orders"
        )
    try:
        status = service.status()
    except Exception as exc:  # an unreadable status is not evidence of being disabled
        raise ExecutionPolicyViolation(f"execution service status unavailable: {exc}") from exc
    if not isinstance(status, Mapping) or status.get("enabled") is not False:
        raise ExecutionPolicyViolation("execution service does not report itself disabled")


def verify_services(services: Sequence[Any]) -> None:
    """Every registered service named as the broker-execution boundary passes
    ``verify_execution_service``; exactly one such service must exist."""
    boundary = [s for s in services if getattr(s, "name", None) == "broker_execution"]
    if len(boundary) != 1:
        raise ExecutionPolicyViolation(
            f"expected exactly one broker_execution service, found {len(boundary)}"
        )
    verify_execution_service(boundary[0])


def policy_status(
    *,
    preferences: Mapping[str, Any] | None = None,
    configuration: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The policy as reported by status and readiness views (JSON-safe)."""
    decision = decide_execution(preferences=preferences, configuration=configuration)
    out = decision.to_dict()
    out["required_authorisation_fields"] = list(REQUIRED_AUTHORISATION_FIELDS)
    out["operating_modes"] = list(OPERATING_MODES)
    return out
