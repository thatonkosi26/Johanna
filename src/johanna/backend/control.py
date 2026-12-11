"""Operating-mode control, readiness, agent plans and the single execution gateway.

Backend enforcement (the browser decides nothing):

- the mode, the emergency stop and the readiness evidence live in the workspace store and are
  re-read inside the same ``BEGIN IMMEDIATE`` transaction as every change (no lost updates);
- every mode change and emergency action is written to the control event log and to the
  security audit log (actor, time, from/to, reasons) -- both append-only;
- ``ExecutionGateway.submit`` is the only code path from an agent plan to the execution
  boundary. It re-checks the mode, the emergency stop, the approval and (AUTONOMOUS) fresh
  readiness, then re-runs the Risk Engine and requires the same setup to be approved again,
  then calls the registered execution service -- which refuses every order in this version
  (``johanna.risk.autonomy``: execution DISABLED). No other module calls the execution service.

Lowering the mode withdraws pending plans and reports open positions and broker-side orders
(read-only); nothing is closed or modified. Raising to AUTONOMOUS needs a passing readiness
check made for the current account configuration within the last 15 minutes and after the last
lowering, emergency stop or account change.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from johanna.domain.execution import (
    ExecutionPermissionRefused,
    ExecutionUnavailableError,
    OrderIntent,
)
from johanna.persistence.accounts import ROLE_ADMIN, User
from johanna.persistence.workspace_store import WorkspaceStore, WorkspaceStoreError
from johanna.risk.autonomy import policy_status
from johanna.risk.operating_modes import (
    ASSISTED,
    AUTONOMOUS,
    MANUAL,
    MODES,
    READINESS_MAX_AGE,
    agent_permissions,
    decide_mode_change,
    may_submit,
    readiness_valid,
    user_access,
)

LOGGER = logging.getLogger("johanna.control")
PLAN_STATES = (
    "PENDING_APPROVAL",
    "APPROVED",
    "REJECTED",
    "WITHDRAWN",
    "EXPIRED",
    "BLOCKED",
    "EXECUTION_REFUSED",
)
DECISION_TIMEFRAME = "M15"
MAX_MEMBERS = 4


class ControlError(Exception):
    def __init__(self, code: str, status: int, message: str, detail: Any = None) -> None:
        super().__init__(message)
        self.code, self.status, self.message, self.detail = code, status, message, detail


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class ExecutionGateway:
    """The only route from a plan to the execution boundary (see module docstring)."""

    def __init__(self, application: Any, execution_service: Any) -> None:
        self.application = application
        self.execution_service = execution_service

    def submit(
        self,
        plan: dict[str, Any],
        *,
        origin: str,
        approved_by: str | None,
        mode: str,
        emergency_stop: bool,
        readiness_problems: list[str] | None,
    ) -> dict[str, Any]:
        blocked = may_submit(
            mode=mode,
            emergency_stop=emergency_stop,
            origin=origin,
            approved_by=approved_by,
            readiness_problems=readiness_problems,
        )
        if blocked:
            return {"outcome": "BLOCKED", "stage": "operating_mode", "reasons": blocked}
        # The Risk Engine is the final authority: re-evaluate now and require the same setup.
        try:
            fresh = self.application.risk_proposal(
                plan["symbol"], plan["timeframe"], plan.get("strategy_id") or "trend_continuation"
            )
        except Exception as exc:  # noqa: BLE001 - any failure is a refusal, never a pass
            return {
                "outcome": "BLOCKED",
                "stage": "risk_engine",
                "reasons": [f"the Risk Engine could not re-evaluate ({type(exc).__name__})"],
            }
        reasons = []
        if fresh.get("status") != "APPROVED_FOR_MANUAL_REVIEW":
            reasons.append(f"the Risk Engine no longer approves it ({fresh.get('status')})")
        setup = (fresh.get("setup") or {}).get("setup_id")
        if plan.get("setup_id") and setup != plan.get("setup_id"):
            reasons.append("the setup changed since the plan was prepared")
        volume = (fresh.get("sizing") or {}).get("volume")
        if volume is None:
            reasons.append("no verified volume (costs or account data not established)")
        if reasons:
            return {"outcome": "BLOCKED", "stage": "risk_engine", "reasons": reasons}
        proposal = fresh.get("proposal") or {}
        try:
            intent = OrderIntent(
                symbol=str(fresh.get("broker_symbol") or plan["symbol"]),
                side="buy" if plan.get("direction") in ("bullish", "buy") else "sell",
                volume=Decimal(str(volume)),
                order_type="market",
                origin="autonomous" if origin == "agent" else "manual",
                stop_loss=Decimal(str(proposal.get("stop_loss"))),
                take_profit=Decimal(str(proposal.get("take_profit"))),
            )
        except (InvalidOperation, TypeError, ValueError):
            return {
                "outcome": "BLOCKED",
                "stage": "risk_engine",
                "reasons": ["the Risk Engine result is incomplete (stop, target or volume)"],
            }
        try:
            result = self.execution_service.submit(intent, authorisation=None)
        except ExecutionPermissionRefused as refused:
            return {
                "outcome": "REFUSED_BY_EXECUTION_POLICY",
                "stage": "execution_boundary",
                "reasons": list(refused.decision.reasons),
                "policy_state": refused.decision.policy_state,
                "message": "No order was sent: execution is disabled in this version.",
            }
        except ExecutionUnavailableError as exc:
            return {
                "outcome": "REFUSED_BY_EXECUTION_POLICY",
                "stage": "execution_boundary",
                "reasons": [str(exc)],
            }
        # Unreachable while the policy is DISABLED; recorded truthfully if it ever happens.
        return {
            "outcome": "SUBMITTED" if result.accepted else "REJECTED_BY_BROKER",
            "stage": "broker",
            "reasons": [result.message],
        }


class ControlService:
    def __init__(
        self,
        store: WorkspaceStore,
        application: Any,
        auth: Any,
        gateway: ExecutionGateway,
        account_config: Any,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store
        self.application = application
        self.auth = auth
        self.gateway = gateway
        self.account_config = account_config
        self._clock = clock or (lambda: datetime.now(UTC))
        self._scan_lock = threading.Lock()
        self.last_scan: dict[str, Any] | None = None  # latest scan result (in memory)

    # ------------------------------------------------------------ helpers
    def now(self) -> datetime:
        return self._clock()

    def _audit(self, actor: User | None, action: str, detail: dict[str, Any]) -> None:
        """Mirror into the security audit log (append-only, hash-chained)."""
        try:
            with self.auth.store.transaction() as conn:
                self.auth.store.append_audit(
                    conn,
                    at=_iso(self.now()),
                    actor=actor,
                    action=action,
                    detail=detail,
                    actor_label=None if actor else "agent",
                )
        except Exception as exc:  # noqa: BLE001 - the control log already holds the record
            LOGGER.warning("security audit mirror failed for %s (%s)", action, type(exc).__name__)

    def _readiness_problems(self, control: dict[str, Any]) -> list[str]:
        latest = self.store.latest_readiness()
        if latest is None:
            # Nothing to compare: no broker read is needed (the fingerprint reads the account).
            return readiness_valid(
                None, now=self.now(), account_fingerprint=None, invalidated_after=None
            )
        latest = {**latest, "checked_at": _parse(latest["checked_at"])}
        return readiness_valid(
            latest,
            now=self.now(),
            account_fingerprint=self.account_config.fingerprint(),
            invalidated_after=_parse(control.get("invalidated_at")),
        )

    @staticmethod
    def _actor(user: User | None) -> tuple[str | None, str | None, str | None]:
        if user is None:
            return None, "agent", None
        return user.id, user.username, user.role

    # ------------------------------------------------------------ state
    def state(self) -> dict[str, Any]:
        control = self.store.control()
        latest = self.store.latest_readiness()
        problems = self._readiness_problems(control)
        return {
            "mode": control["mode"],
            "modes": list(MODES),
            "emergency_stop": {
                "engaged": control["emergency_stop"],
                "reason": control["emergency_reason"],
                "at": control["emergency_at"],
                "by": control["emergency_by"],
            },
            "updated_at": control["updated_at"],
            "updated_by": control["updated_by"],
            "version": control["version"],
            "agent_permissions": agent_permissions(control["mode"], control["emergency_stop"]),
            "user_access": list(user_access(control["mode"])),
            "readiness": {
                "latest": latest,
                "valid_for_autonomous": not problems,
                "problems": problems,
                "max_age_minutes": int(READINESS_MAX_AGE.total_seconds() // 60),
            },
            "execution": {
                **policy_status(),
                "note": "Every submission is refused at the execution boundary in this version; "
                "activating real execution is a separate, authorised change (Gate B).",
            },
            "pending_plans": len(self.store.proposals(status="PENDING_APPROVAL")),
            "background_monitoring": "not running (activation requires separate authorisation)",
        }

    def events(self, limit: int = 100) -> list[dict[str, Any]]:
        return self.store.control_events(limit)

    # ------------------------------------------------------------ mode
    def set_mode(self, actor: User, requested: Any, expected_version: Any = None) -> dict[str, Any]:
        actor_id, username, role = self._actor(actor)
        now = self.now()
        with self.store.transaction() as conn:
            control = self.store.control(conn)
            if expected_version is not None and expected_version != control["version"]:
                raise ControlError(
                    "version_conflict",
                    409,
                    "The operating mode changed meanwhile; review it and retry.",
                )
            problems = None
            if requested == AUTONOMOUS:
                problems = self._readiness_problems(control)
            decision = decide_mode_change(
                current=control["mode"],
                requested=requested,
                actor_role=role,
                emergency_stop=control["emergency_stop"],
                readiness_problems=problems,
            )
            detail = {"from": control["mode"], "to": requested, **decision.to_dict()}
            if not decision.allowed:
                self.store.append_control_event(
                    conn,
                    at=_iso(now),
                    actor_id=actor_id,
                    actor_username=username,
                    kind="MODE_CHANGE_REFUSED",
                    detail=detail,
                )
                refused = decision
            else:
                refused = None
                lowering = MODES.index(requested) < MODES.index(control["mode"])
                values: dict[str, Any] = {"mode": requested}
                withdrawn = 0
                if lowering:
                    values["invalidated_at"] = _iso(now)
                    withdrawn = self.store.withdraw_open_proposals(
                        conn,
                        at=_iso(now),
                        note=f"withdrawn: mode lowered to {requested} by {username}",
                    )
                if requested != control["mode"]:
                    self.store.update_control(
                        conn, control["version"], at=_iso(now), by=username, **values
                    )
                    detail["plans_withdrawn"] = withdrawn
                    self.store.append_control_event(
                        conn,
                        at=_iso(now),
                        actor_id=actor_id,
                        actor_username=username,
                        kind="MODE_CHANGED",
                        detail=detail,
                    )
        if refused is not None:
            self._audit(
                actor,
                "MODE_CHANGE_REFUSED",
                {
                    "from": refused.current,
                    "to": refused.requested,
                    "reasons": list(refused.reasons),
                },
            )
            raise ControlError(
                "mode_change_refused",
                409,
                "The operating mode was not changed: " + "; ".join(refused.reasons),
                refused.to_dict(),
            )
        result = self.state()
        if requested != detail["from"]:
            self._audit(actor, "MODE_CHANGED", {"from": detail["from"], "to": requested})
            if MODES.index(requested) < MODES.index(detail["from"]):
                result["attention"] = self.positions_attention()
        result["decision"] = decision.to_dict()
        return result

    def positions_attention(self) -> dict[str, Any]:
        """Open positions and pending broker orders that need the user's attention after the
        agent's authority was reduced. It takes one broker observation (the same read the
        monitoring page makes, recorded like any observation); nothing is closed or modified."""
        monitoring = getattr(self.application, "monitoring", None)
        if monitoring is None:
            return {
                "status": "UNAVAILABLE",
                "reason": "broker monitoring is not configured",
                "positions": [],
                "orders": [],
            }
        try:
            summary = monitoring.observe()
        except Exception as exc:  # noqa: BLE001
            return {
                "status": "UNAVAILABLE",
                "reason": type(exc).__name__,
                "positions": [],
                "orders": [],
            }
        observation = getattr(monitoring, "_observation", None) or {}
        return {
            "status": summary.get("status") if isinstance(summary, dict) else "UNKNOWN",
            "reason": (summary or {}).get("reason") if isinstance(summary, dict) else None,
            "positions": [
                {k: p.get(k) for k in ("symbol", "type", "volume", "price_open", "sl", "tp")}
                for p in observation.get("positions") or []
            ],
            "orders": [
                {
                    k: o.get(k)
                    for k in ("symbol", "type", "volume_current", "price_open", "sl", "tp")
                }
                for o in observation.get("orders") or []
            ],
            "note": "Nothing was closed or modified. Broker-side stop-loss and take-profit orders "
            "remain in place. Review these positions in MT5.",
        }

    # ------------------------------------------------------------ emergency stop
    def engage_emergency_stop(self, actor: User, reason: Any) -> dict[str, Any]:
        text = str(reason or "").strip()[:300] or "no reason given"
        actor_id, username, _ = self._actor(actor)
        now = _iso(self.now())
        with self.store.transaction() as conn:
            control = self.store.control(conn)
            if control["emergency_stop"]:
                raise ControlError("already_engaged", 409, "The emergency stop is already engaged.")
            self.store.update_control(
                conn,
                control["version"],
                at=now,
                by=username,
                emergency_stop=True,
                emergency_reason=text,
                emergency_at=now,
                emergency_by=username,
                invalidated_at=now,
            )
            withdrawn = self.store.withdraw_open_proposals(
                conn, at=now, note=f"withdrawn: emergency stop engaged by {username}"
            )
            self.store.append_control_event(
                conn,
                at=now,
                actor_id=actor_id,
                actor_username=username,
                kind="EMERGENCY_STOP",
                detail={"reason": text, "mode": control["mode"], "plans_withdrawn": withdrawn},
            )
        self._audit(actor, "EMERGENCY_STOP", {"reason": text})
        result = self.state()
        result["attention"] = self.positions_attention()
        return result

    def release_emergency_stop(self, actor: User) -> dict[str, Any]:
        actor_id, username, role = self._actor(actor)
        if role != ROLE_ADMIN:
            raise ControlError(
                "forbidden", 403, "Only an administrator may release the emergency stop."
            )
        now = _iso(self.now())
        with self.store.transaction() as conn:
            control = self.store.control(conn)
            if not control["emergency_stop"]:
                raise ControlError("not_engaged", 409, "The emergency stop is not engaged.")
            self.store.update_control(
                conn,
                control["version"],
                at=now,
                by=username,
                emergency_stop=False,
                emergency_reason=None,
                emergency_at=None,
                emergency_by=None,
                mode=MANUAL,
                invalidated_at=now,
            )
            self.store.append_control_event(
                conn,
                at=now,
                actor_id=actor_id,
                actor_username=username,
                kind="EMERGENCY_STOP_RELEASED",
                detail={"mode_after": MANUAL},
            )
        self._audit(actor, "EMERGENCY_STOP_RELEASED", {"mode_after": MANUAL})
        return self.state()

    # ------------------------------------------------------------ readiness
    def run_readiness(self, actor: User | None) -> dict[str, Any]:
        """Fresh readiness for AUTONOMOUS: every blocking check must pass now. Reads only."""
        checks: list[dict[str, Any]] = []

        def check(name: str, ok: bool, detail: str, blocking: bool = True) -> None:
            checks.append(
                {
                    "check": name,
                    "status": "pass" if ok else "fail",
                    "blocking": blocking,
                    "detail": detail,
                }
            )

        app = self.application
        try:
            status = app.status()
        except Exception as exc:  # noqa: BLE001
            status = {"state": "error", "error": type(exc).__name__}
        check(
            "application",
            status.get("state") == "running",
            f"application state: {status.get('state')}",
        )
        control = self.store.control()
        check(
            "emergency_stop",
            not control["emergency_stop"],
            "engaged" if control["emergency_stop"] else "clear",
        )
        try:
            summary = app.account.summary()
        except Exception as exc:  # noqa: BLE001
            summary = {"status": "UNAVAILABLE", "reason": type(exc).__name__}
        check(
            "market_and_account_data",
            summary.get("status") == "LIVE",
            f"MT5 account read: {summary.get('status')} ({summary.get('reason') or 'ok'})",
        )
        check(
            "account_verified",
            summary.get("validation") == "verified",
            f"account validation: {summary.get('validation')}",
        )
        profile = self.account_config.effective()
        check(
            "account_profile",
            profile.get("status") == "verified",
            "verified against the broker"
            if profile.get("status") == "verified"
            else "; ".join(profile.get("blocking") or ["no active account profile"]),
        )
        critical = [
            d for d in profile.get("discrepancies") or [] if d.get("severity") == "critical"
        ]
        check(
            "no_critical_discrepancies",
            not critical,
            "none" if not critical else ", ".join(d["label"] for d in critical),
        )
        try:
            cost = app.cost_readiness()
            configured = bool(cost.get("production_terms_configured"))
        except Exception as exc:  # noqa: BLE001
            configured = False
            cost = {"error": type(exc).__name__}
        check(
            "transaction_costs",
            configured,
            "production cost terms configured"
            if configured
            else "production cost terms are not configured: no actionable volume",
        )
        try:
            journal = app.decision_cycles.status().get("journal") or {}
        except Exception:  # noqa: BLE001
            journal = {}
        check(
            "decision_journal",
            journal.get("state") == "installed",
            f"decision journal: {journal.get('state', 'unknown')}",
            blocking=False,
        )
        execution = policy_status()
        check(
            "execution_boundary",
            False,
            f"execution policy {execution.get('policy_state')}: every order is refused until "
            "real execution is separately authorised (Gate B)",
            blocking=False,
        )
        passed = all(c["status"] == "pass" for c in checks if c["blocking"])
        _, username, _ = self._actor(actor)
        record = self.store.add_readiness(
            checked_at=_iso(self.now()),
            actor_username=username,
            passed=passed,
            checks=checks,
            account_fingerprint=self.account_config.fingerprint(),
        )
        with self.store.transaction() as conn:
            self.store.append_control_event(
                conn,
                at=record["checked_at"],
                actor_id=actor.id if actor else None,
                actor_username=username,
                kind="READINESS_CHECK",
                detail={
                    "passed": passed,
                    "failed": [
                        c["check"] for c in checks if c["status"] == "fail" and c["blocking"]
                    ],
                },
            )
        return record

    # ------------------------------------------------------------ agent scan and plans
    def _members(self) -> list[dict[str, str]]:
        return self._universe()[0]

    def _universe(self) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
        """The scan members and every configured instrument that is not scanned, each with its
        reason (RD-11: nothing is truncated or dropped silently). The supported universe and
        the accepted four-member cycle limit are unchanged."""
        profile = self.account_config.effective()
        symbols = [
            r["symbol"]
            for r in (
                profile.get("fields", {}).get("instruments", {}).get("instrument_status") or []
            )
        ]
        if not symbols:
            prefs = getattr(self.application, "preferences", {}) or {}
            symbols = list(prefs.get("currency_pair_watchlist") or [])
        supported: list[str] = []
        excluded: list[dict[str, str]] = []
        for symbol in symbols:
            pair = self.application.account.supported_pair(symbol)
            if pair is None:
                excluded.append(
                    {
                        "symbol": str(symbol),
                        "reason": "unsupported",
                        "detail": "not in the supported universe (EURUSD, GBPUSD, USDJPY)",
                    }
                )
            elif pair in supported:
                excluded.append(
                    {"symbol": str(symbol), "reason": "duplicate", "detail": f"same pair as {pair}"}
                )
            else:
                supported.append(pair)
        for pair in supported[MAX_MEMBERS:]:
            excluded.append(
                {
                    "symbol": pair,
                    "reason": "cycle_limit",
                    "detail": f"the accepted cycle limit is {MAX_MEMBERS} instruments",
                }
            )
        members = [{"symbol": s, "timeframe": DECISION_TIMEFRAME} for s in supported[:MAX_MEMBERS]]
        return members, excluded

    def scan(self, actor: User | None) -> dict[str, Any]:
        """One evaluation of the configured instruments (decision timeframe). A person may scan
        in any mode (results only); the agent prepares plans only in ASSISTED/AUTONOMOUS and
        submits its own only in AUTONOMOUS."""
        control = self.store.control()
        permissions = agent_permissions(control["mode"], control["emergency_stop"])
        if actor is None and not permissions["monitor_markets"]:
            raise ControlError(
                "not_permitted", 409, f"mode {control['mode']} does not allow the agent to monitor"
            )
        members, excluded = self._universe()
        if not members:
            raise ControlError(
                "no_instruments",
                409,
                "No supported instruments are configured in the account profile or watchlist."
                + (
                    " Excluded: " + "; ".join(f"{e['symbol']} ({e['detail']})" for e in excluded)
                    if excluded
                    else ""
                ),
            )
        if not self._scan_lock.acquire(blocking=False):
            raise ControlError("busy", 409, "A scan is already running.")
        try:
            cycle = self.application.decision_cycles.run(members)
        finally:
            self._scan_lock.release()
        decision = cycle.get("final_decision") or {}
        ranked = self._ranked(cycle)
        created: list[dict[str, Any]] = []
        if permissions["prepare_trade_plans"] and decision.get("state") == "REVIEW_MANUAL":
            created = self._prepare_plans(cycle, ranked, control)
        self.last_scan = {
            "scanned_at": _iso(self.now()),
            "scanned_by": actor.username if actor else "agent",
            "mode": control["mode"],
            "cycle_id": cycle.get("cycle_id"),
            "members": members,
            "excluded_instruments": excluded,
            "final_decision": {k: decision.get(k) for k in ("state", "reasons", "explanation")},
            "ranked": ranked,
            "plans_created": created,
            "execution": "DISABLED",
        }
        return self.last_scan

    @staticmethod
    def _ranked(cycle: dict[str, Any]) -> list[dict[str, Any]]:
        oset = cycle.get("opportunity_set") or {}
        decision = cycle.get("final_decision") or {}
        states = {o.get("opportunity_id"): o for o in decision.get("opportunities") or []}
        order = [i for g in oset.get("ranking") or [] for i in g.get("opportunity_ids") or []]
        by_id = {o.get("opportunity_id"): o for o in oset.get("opportunities") or []}
        rows = []
        for rank, oid in enumerate(order + [i for i in by_id if i not in order], start=1):
            o = by_id.get(oid)
            if not o:
                continue
            re_view = o.get("re") or {}
            rows.append(
                {
                    "rank": rank,
                    "opportunity_id": oid,
                    "symbol": o.get("symbol"),
                    "timeframe": o.get("timeframe"),
                    "strategy_id": o.get("strategy_id"),
                    "direction": o.get("direction"),
                    "classification": o.get("classification"),
                    "state": (states.get(oid) or {}).get("state"),
                    "re_status": re_view.get("status"),
                    "net_reward_risk": re_view.get("net_reward_risk"),
                    "risk_amount": re_view.get("risk_amount"),
                    "reasons": o.get("classification_reasons") or [],
                    "calendar": o.get("calendar"),
                }
            )
        return rows

    def _prepare_plans(self, cycle, ranked, control) -> list[dict[str, Any]]:
        presented = [r for r in ranked if r.get("state") == "REVIEW_MANUAL"]
        created = []
        now = _iso(self.now())
        for row in presented:
            try:
                fresh = self.application.risk_proposal(
                    row["symbol"], row["timeframe"], row["strategy_id"] or "trend_continuation"
                )
            except Exception:  # noqa: BLE001
                continue
            if fresh.get("status") != "APPROVED_FOR_MANUAL_REVIEW":
                continue
            proposal = fresh.get("proposal") or {}
            sizing = fresh.get("sizing") or {}
            plan = {
                "setup_id": (fresh.get("setup") or {}).get("setup_id"),
                "entry_price": proposal.get("entry_price"),
                "entry_condition": proposal.get("entry_condition"),
                "stop_loss": proposal.get("stop_loss"),
                "take_profit": proposal.get("take_profit"),
                "valid_until_utc": proposal.get("valid_until_utc"),
                "volume": sizing.get("volume"),
                "risk_amount": sizing.get("final_loss"),
                "account_currency": sizing.get("currency"),
                "net_reward_risk": row.get("net_reward_risk"),
            }
            evidence = {
                "cycle_id": cycle.get("cycle_id"),
                "classification": row.get("classification"),
                "calendar": row.get("calendar"),
                "re_status": fresh.get("status"),
                "rejection_reasons": fresh.get("rejection_reasons") or [],
                "explanation": (cycle.get("final_decision") or {}).get("explanation"),
            }
            with self.store.transaction() as conn:
                if self.store.open_proposal_for(conn, row["opportunity_id"]):
                    continue
                record = self.store.add_proposal(
                    conn,
                    created_at=now,
                    origin_mode=control["mode"],
                    cycle_id=cycle.get("cycle_id"),
                    opportunity_id=row["opportunity_id"],
                    symbol=row["symbol"],
                    timeframe=row["timeframe"],
                    direction=row["direction"],
                    strategy_id=row["strategy_id"],
                    plan=plan,
                    evidence=evidence,
                    status="PENDING_APPROVAL",
                )
                self.store.append_control_event(
                    conn,
                    at=now,
                    actor_id=None,
                    actor_username="agent",
                    kind="PLAN_PREPARED",
                    detail={"plan_id": record["id"], "symbol": row["symbol"]},
                )
            created.append(record)
            if control["mode"] == AUTONOMOUS:
                self._submit(record, origin="agent", approved_by=None, actor=None)
        return created

    def plans(self, status: str | None = None) -> list[dict[str, Any]]:
        self._expire_plans()
        return self.store.proposals(status=status)

    def _expire_plans(self) -> None:
        now = self.now()
        for plan in self.store.proposals(status="PENDING_APPROVAL"):
            until = _parse((plan.get("plan") or {}).get("valid_until_utc"))
            if until is not None and until <= now:
                try:
                    with self.store.transaction() as conn:
                        self.store.update_proposal(
                            conn,
                            plan["id"],
                            expected_status=("PENDING_APPROVAL",),
                            at=_iso(now),
                            status="EXPIRED",
                            decision_note="expired: the setup's validity window passed",
                        )
                except WorkspaceStoreError:
                    continue

    def decide_plan(self, actor: User, plan_id: str, decision: Any, note: Any = None):
        if decision not in ("approve", "reject"):
            raise ControlError("invalid_decision", 400, "decision must be approve or reject")
        if actor.role != ROLE_ADMIN:
            raise ControlError(
                "forbidden", 403, "Only an administrator may approve or reject plans."
            )
        self._expire_plans()
        now = _iso(self.now())
        text = str(note or "").strip()[:500] or None
        try:
            with self.store.transaction() as conn:
                plan = self.store.update_proposal(
                    conn,
                    plan_id,
                    expected_status=("PENDING_APPROVAL",),
                    at=now,
                    status="APPROVED" if decision == "approve" else "REJECTED",
                    decided_by=actor.username,
                    decided_at=now,
                    decision_note=text,
                )
                self.store.append_control_event(
                    conn,
                    at=now,
                    actor_id=actor.id,
                    actor_username=actor.username,
                    kind="PLAN_APPROVED" if decision == "approve" else "PLAN_REJECTED",
                    detail={"plan_id": plan_id, "symbol": plan["symbol"]},
                )
        except WorkspaceStoreError as exc:
            raise ControlError("plan_not_pending", 409, str(exc)) from None
        self._audit(
            actor,
            "PLAN_APPROVED" if decision == "approve" else "PLAN_REJECTED",
            {"plan_id": plan_id, "symbol": plan["symbol"]},
        )
        if decision == "approve":
            plan = self._submit(plan, origin="approved", approved_by=actor.username, actor=actor)
        return plan

    def _submit(self, plan, *, origin: str, approved_by: str | None, actor: User | None):
        control = self.store.control()
        problems = self._readiness_problems(control) if origin == "agent" else None
        result = self.gateway.submit(
            plan,
            origin=origin,
            approved_by=approved_by,
            mode=control["mode"],
            emergency_stop=control["emergency_stop"],
            readiness_problems=problems,
        )
        status = "BLOCKED" if result["outcome"] == "BLOCKED" else "EXECUTION_REFUSED"
        now = _iso(self.now())
        with self.store.transaction() as conn:
            updated = self.store.update_proposal(
                conn,
                plan["id"],
                expected_status=("APPROVED", "PENDING_APPROVAL"),
                at=now,
                status=status,
                submission={**result, "at": now, "origin": origin},
            )
            self.store.append_control_event(
                conn,
                at=now,
                actor_id=actor.id if actor else None,
                actor_username=actor.username if actor else "agent",
                kind="PLAN_SUBMISSION",
                detail={
                    "plan_id": plan["id"],
                    "outcome": result["outcome"],
                    "reasons": result.get("reasons"),
                },
            )
        return updated


__all__ = [
    "ASSISTED",
    "AUTONOMOUS",
    "MANUAL",
    "ControlError",
    "ControlService",
    "ExecutionGateway",
    "PLAN_STATES",
]
