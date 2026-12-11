"""Operating modes and the agent's independent authority (pure; no I/O, no clock of its own).

Three modes of the same, complete application:

- ``MANUAL``: the user analyses, decides and trades. The agent does nothing on its own.
- ``ASSISTED``: the agent may monitor, rank opportunities and prepare trade plans, and may ask
  for approval. A plan reaches the execution boundary only after a person approves it.
- ``AUTONOMOUS``: the agent may also submit plans it prepared itself to the execution
  boundary and manage authorised positions.

The mode governs **only what the agent may do independently**. It never restricts what a person
may do in the application (analysis, charts, journal, notebook, education, analytics, manual
workflows): ``user_access`` is identical in every mode, by construction.

The mode is **never permission to execute**. Every submission, in every mode, goes through the
execution boundary, which asks ``johanna.risk.autonomy`` (execution policy ``DISABLED`` in this
version: every order is refused) and re-validates the Risk Engine result. Activation of real
execution is a separate, explicitly authorised change (Gate B), not a mode.

The emergency stop is separate from the mode: while engaged, nothing may be submitted and no
mode above ``MANUAL`` may be entered; releasing it returns the mode to ``MANUAL``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

MANUAL, ASSISTED, AUTONOMOUS = "MANUAL", "ASSISTED", "AUTONOMOUS"
MODES = (MANUAL, ASSISTED, AUTONOMOUS)
RANK = {MANUAL: 0, ASSISTED: 1, AUTONOMOUS: 2}

# What the agent may do on its own, per mode.
ACTIVITIES = (
    "monitor_markets",
    "rank_opportunities",
    "prepare_trade_plans",
    "request_approval",
    "submit_approved_plans",  # a person approved this plan (ASSISTED and AUTONOMOUS)
    "submit_own_plans",  # no per-plan approval (AUTONOMOUS only)
    "manage_positions",
)
_GRANTS = {
    MANUAL: frozenset(),
    ASSISTED: frozenset(ACTIVITIES[:5]),
    AUTONOMOUS: frozenset(ACTIVITIES),
}
_SUBMISSIONS = frozenset({"submit_approved_plans", "submit_own_plans", "manage_positions"})

# What a person may do: the same in every mode (stated so tests can prove it).
USER_ACCESS = (
    "dashboard",
    "markets",
    "charts",
    "trading_workflows",
    "guardrails",
    "edge",
    "journal",
    "news",
    "notebook",
    "intelligence",
    "sanctuary",
    "academy",
    "performance",
    "account_information",
    "settings",
)

READINESS_MAX_AGE = timedelta(minutes=15)
ROLE_ADMIN = "ADMINISTRATOR"


def user_access(mode: str) -> tuple[str, ...]:  # noqa: ARG001 - deliberately mode-independent
    return USER_ACCESS


def agent_permissions(mode: str, emergency_stop: bool) -> dict[str, bool]:
    """Activity -> allowed. Unknown modes grant nothing; the emergency stop removes every
    submission and position-management activity whatever the mode."""
    grants = _GRANTS.get(mode, frozenset())
    return {
        activity: activity in grants and not (emergency_stop and activity in _SUBMISSIONS)
        for activity in ACTIVITIES
    }


@dataclass(frozen=True)
class ModeDecision:
    allowed: bool
    current: str
    requested: str
    reasons: tuple[str, ...] = ()
    effects: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "current": self.current,
            "requested": self.requested,
            "reasons": list(self.reasons),
            "effects": list(self.effects),
        }


def readiness_valid(
    readiness: Mapping[str, Any] | None,
    *,
    now: datetime,
    account_fingerprint: str | None,
    invalidated_after: datetime | None,
) -> list[str]:
    """Why a readiness record cannot authorise AUTONOMOUS now (empty list: it can)."""
    if not readiness:
        return ["no readiness check has been run"]
    problems = []
    if readiness.get("passed") is not True:
        problems.append("the latest readiness check did not pass")
    at = readiness.get("checked_at")
    if not isinstance(at, datetime):
        problems.append("the readiness check has no valid time")
    else:
        if not timedelta(0) <= now - at <= READINESS_MAX_AGE:
            problems.append(
                f"the readiness check is older than {int(READINESS_MAX_AGE.total_seconds() // 60)} "
                "minutes; run it again"
            )
        if invalidated_after is not None and at <= invalidated_after:
            problems.append(
                "the readiness check predates a later mode change, emergency stop or account "
                "change; run it again"
            )
    if not account_fingerprint or readiness.get("account_fingerprint") != account_fingerprint:
        problems.append("the readiness check was made for a different account configuration")
    return problems


def decide_mode_change(
    *,
    current: str,
    requested: str,
    actor_role: str | None,
    emergency_stop: bool,
    readiness_problems: list[str] | None = None,
) -> ModeDecision:
    """May ``actor_role`` change the mode from ``current`` to ``requested``?

    Lowering the mode (towards MANUAL) is always allowed to any signed-in user: it only removes
    the agent's authority. Raising it needs an administrator and no emergency stop; AUTONOMOUS
    also needs a passing, fresh readiness check for the current account (``readiness_problems``
    empty)."""
    reasons: list[str] = []
    if requested not in MODES:
        return ModeDecision(False, current, str(requested), ("unknown operating mode",))
    if current not in MODES:  # an unknown stored state is treated as the safest mode
        current = MANUAL
    if requested == current:
        return ModeDecision(True, current, requested, (), ("no change",))
    lowering = RANK[requested] < RANK[current]
    if actor_role is None:
        reasons.append("a signed-in user is required")
    if not lowering:
        if actor_role != ROLE_ADMIN:
            reasons.append("only an administrator may give the agent more authority")
        if emergency_stop:
            reasons.append("the emergency stop is engaged; release it first")
        if requested == AUTONOMOUS:
            if readiness_problems is None:
                reasons.append("no readiness evidence was supplied")
            else:
                reasons.extend(readiness_problems)
    effects: list[str] = []
    if lowering:
        effects.append("pending approvals and agent plans are withdrawn")
        effects.append("no new agent entries are made from now on")
        effects.append("open positions and broker-side orders are left unchanged and listed")
        if current == AUTONOMOUS:
            effects.append("a fresh readiness check is required before AUTONOMOUS resumes")
    else:
        effects.append(
            "submissions still pass the Risk Engine and the execution boundary, "
            "which refuses every order in this version (execution DISABLED)"
        )
    return ModeDecision(not reasons, current, requested, tuple(reasons), tuple(effects))


def may_submit(
    *,
    mode: str,
    emergency_stop: bool,
    origin: str,
    approved_by: str | None,
    readiness_problems: list[str] | None,
) -> list[str]:
    """Why the agent may not pass a plan to the execution boundary now (empty: it may; the
    boundary and the Risk Engine still decide). ``origin`` is ``approved`` (a person approved
    it) or ``agent`` (AUTONOMOUS, no per-plan approval)."""
    reasons: list[str] = []
    if emergency_stop:
        reasons.append("emergency stop engaged")
    permissions = agent_permissions(mode, emergency_stop)
    if origin == "approved":
        if not approved_by:
            reasons.append("no person approved this plan")
        if not permissions["submit_approved_plans"]:
            reasons.append(f"mode {mode} does not allow the agent to submit approved plans")
    elif origin == "agent":
        if not permissions["submit_own_plans"]:
            reasons.append(f"mode {mode} does not allow the agent to submit its own plans")
        if readiness_problems:
            reasons.extend(readiness_problems)
    else:
        reasons.append("unknown submission origin")
    return reasons
