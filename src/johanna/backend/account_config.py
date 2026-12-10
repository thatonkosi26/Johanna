"""Account configuration: the active account profile, reconciled with verified broker data.

The user supplies what the broker does not expose (and may state what they expect for the rest);
MT5 is authoritative wherever it reports a verified value (``johanna.risk.account_profile``).
Calculations never read this profile for broker facts: the Risk Engine sizes from the verified
live account and instrument specifications. The profile adds (a) the user's statement of which
account Johanna should be connected to -- a mismatch is a visible, blocking discrepancy -- and
(b) the values only the user can supply.

Material changes (currency, leverage, account type, broker, server, instruments, ...) are
refused while AUTONOMOUS is active, invalidate every readiness check, force a fresh broker read
and are recorded with the actor in the append-only profile history and the security audit log.
Historical trades and decisions are never rewritten: they keep the account and currency they
were recorded under. The account identifier is stored only as a keyed digest and masked hint.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from johanna.persistence.accounts import ROLE_ADMIN, User
from johanna.persistence.workspace_store import WorkspaceStore, WorkspaceStoreError
from johanna.risk.account_profile import (
    SPEC,
    ProfileError,
    fingerprint,
    identifier_digest,
    material_changes,
    reconcile,
    validate_manual,
)
from johanna.risk.operating_modes import AUTONOMOUS

LOGGER = logging.getLogger("johanna.account_config")

# What a material change requires before the agent may act autonomously again.
RECALIBRATION_STEPS = (
    "Fresh broker read of the account and instrument specifications",
    "Verify the account currency and any currency conversions it needs",
    "Recalculate position sizing, margin and monetary risk from the new specifications",
    "Verify transaction-cost evidence for this account (cost terms are account-specific)",
    "Review account-specific limits; previous monetary thresholds do not carry over",
    "Run a new readiness check (and model validation, if a model is ever used)",
)


class AccountConfigError(Exception):
    def __init__(self, code: str, status: int, message: str, detail: Any = None) -> None:
        super().__init__(message)
        self.code, self.status, self.message, self.detail = code, status, message, detail


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


class AccountConfigService:
    def __init__(
        self,
        store: WorkspaceStore,
        application: Any,
        auth: Any,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store
        self.application = application
        self.auth = auth
        self._clock = clock or (lambda: datetime.now(UTC))

    # ------------------------------------------------------------ reads
    def _broker(self) -> tuple[dict | None, dict | None]:
        account = getattr(self.application, "account", None)
        if account is None:
            return None, None
        try:
            return account.summary(), account.instruments()
        except Exception as exc:  # noqa: BLE001 - unavailable is a state, not an error
            LOGGER.info("account read failed (%s)", type(exc).__name__)
            return {"status": "UNAVAILABLE", "reason": type(exc).__name__}, None

    def effective(self) -> dict[str, Any]:
        profile = self.store.active_profile()
        summary, instruments = self._broker()
        if profile is None:
            return {
                "profile": None,
                "setup_required": True,
                "status": "not_verified",
                "blocking": ["no account profile has been set up"],
                "fields": {},
                "discrepancies": [],
                "broker_read": {"status": (summary or {}).get("status", "UNAVAILABLE")},
                "broker_detected": self._detected(summary),
            }
        result = reconcile(profile["fields"], summary, instruments, now=self._clock())
        result["profile"] = profile
        result["setup_required"] = False
        result["broker_detected"] = self._detected(summary)
        result["balances"] = self._balances(summary)
        return result

    @staticmethod
    def _detected(summary: dict | None) -> dict[str, Any]:
        """Broker-reported values offered to the user during setup (never identifiers)."""
        if not summary or summary.get("status") == "UNAVAILABLE":
            return {}
        fields = summary.get("account") or {}
        provenance = summary.get("provenance") or {}

        def value(name: str) -> Any:
            item = fields.get(name) or {}
            return item.get("value") if item.get("status") == "verified" else None

        return {
            "broker": provenance.get("company"),
            "server": provenance.get("server"),
            "account_currency": value("currency"),
            "leverage": value("leverage"),
            "trade_mode": value("trade_mode"),
            "margin_mode": value("margin_mode"),
        }

    @staticmethod
    def _balances(summary: dict | None) -> dict[str, Any]:
        """Balance, equity and margin in the account's own currency, with status and age."""
        if not summary or summary.get("status") == "UNAVAILABLE":
            return {"status": (summary or {}).get("status", "UNAVAILABLE")}
        fields = summary.get("account") or {}
        out = {
            "status": summary.get("status"),
            "retrieved_at_utc": summary.get("retrieved_at_utc"),
            "age_seconds": summary.get("age_seconds"),
        }
        for name in ("balance", "equity", "margin", "margin_free", "margin_level", "profit"):
            item = fields.get(name) or {}
            out[name] = {
                "value": item.get("value"),
                "status": item.get("status"),
                "unit": item.get("unit"),
            }
        return out

    def fingerprint(self) -> str | None:
        effective = self.effective()
        return None if effective.get("profile") is None else fingerprint(effective)

    def history(self, limit: int = 100) -> list[dict[str, Any]]:
        return self.store.profile_events(limit)

    def profiles(self) -> list[dict[str, Any]]:
        return self.store.profiles()

    def refresh(self) -> dict[str, Any]:
        account = getattr(self.application, "account", None)
        if account is not None and hasattr(account, "invalidate"):
            account.invalidate()
        return self.effective()

    # ------------------------------------------------------------ writes
    def _require_admin(self, actor: User) -> None:
        if actor.role != ROLE_ADMIN:
            raise AccountConfigError(
                "forbidden", 403, "Only an administrator may change the account configuration."
            )

    def _guard_autonomy(self, conn, changes: list[str]) -> dict[str, Any]:
        control = self.store.control(conn)
        if changes and control["mode"] == AUTONOMOUS:
            raise AccountConfigError(
                "autonomy_active",
                409,
                "Disable AUTONOMOUS mode before changing material account details "
                f"({', '.join(changes)}).",
            )
        return control

    def _audit(self, actor: User, action: str, detail: dict[str, Any]) -> None:
        try:
            with self.auth.store.transaction() as conn:
                self.auth.store.append_audit(
                    conn, at=_iso(self._clock()), actor=actor, action=action, detail=detail
                )
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("security audit mirror failed for %s (%s)", action, type(exc).__name__)

    @staticmethod
    def _label(value: Any) -> str:
        text = str(value or "").strip()
        if not 1 <= len(text) <= 80:
            raise AccountConfigError("invalid_label", 400, "label: 1-80 characters")
        return text

    def _identifier(self, value: Any) -> dict[str, str] | None:
        if value in (None, ""):
            return None
        if not isinstance(value, str):
            raise AccountConfigError("invalid_identifier", 400, "account_identifier: text")
        try:
            return identifier_digest(self.store.identifier_secret(), value)
        except ProfileError as exc:
            raise AccountConfigError("invalid_identifier", 400, str(exc)) from None

    def _validate(self, fields: Any) -> dict[str, Any]:
        if not isinstance(fields, dict):
            raise AccountConfigError("invalid_body", 400, "fields must be an object")
        try:
            return validate_manual(fields)
        except ProfileError as exc:
            raise AccountConfigError("invalid_field", 400, str(exc)) from None

    def create(self, actor: User, body: dict[str, Any]) -> dict[str, Any]:
        self._require_admin(actor)
        fields = self._validate(body.get("fields"))
        label = self._label(body.get("label"))
        identifier = self._identifier(body.get("account_identifier"))
        now = _iso(self._clock())
        with self.store.transaction() as conn:
            first = self.store.active_profile(conn) is None
            activate = first or body.get("activate") is True
            if activate and not first:
                self._guard_autonomy(conn, ["active account"])
            profile = self.store.create_profile(
                conn,
                label=label,
                fields=fields,
                at=now,
                by=actor.username,
                identifier=identifier,
                activate=activate,
            )
            self.store.append_profile_event(
                conn,
                at=now,
                profile_id=profile["id"],
                actor_username=actor.username,
                action="PROFILE_CREATED",
                changes={
                    "fields": sorted(k for k, v in fields.items() if v is not None),
                    "identifier": "set" if identifier else "not set",
                    "activated": activate,
                },
            )
            if activate:
                self._invalidate(conn, now, actor, "account profile created and activated")
        self._audit(actor, "ACCOUNT_PROFILE_CREATED", {"profile": profile["id"], "label": label})
        return self._after_change(["active account"] if activate else [])

    def update(self, actor: User, profile_id: str, body: dict[str, Any]) -> dict[str, Any]:
        self._require_admin(actor)
        updates = self._validate(body.get("fields") or {})
        expected = body.get("expected_version")
        if not isinstance(expected, int):
            raise AccountConfigError("invalid_body", 400, "expected_version (integer) is required")
        identifier = self._identifier(body.get("account_identifier"))
        now = _iso(self._clock())
        with self.store.transaction() as conn:
            current = self.store.profile(profile_id, conn)
            if current is None:
                raise AccountConfigError("not_found", 404, "No such account profile.")
            merged = {**current["fields"], **updates}
            changes = material_changes(current["fields"], merged)
            if identifier:
                changes.append("account_identifier")
            if current["active"]:
                self._guard_autonomy(conn, changes)
            try:
                profile = self.store.update_profile(
                    conn,
                    profile_id,
                    expected_version=expected,
                    at=now,
                    label=self._label(body["label"]) if "label" in body else None,
                    fields=merged,
                    identifier=identifier,
                )
            except WorkspaceStoreError as exc:
                raise AccountConfigError("version_conflict", 409, str(exc)) from None
            diff = {
                k: {"from": current["fields"].get(k), "to": merged.get(k)}
                for k in merged
                if current["fields"].get(k) != merged.get(k)
            }
            if identifier:
                diff["account_identifier"] = {"from": "•••", "to": profile.get("identifier_hint")}
            self.store.append_profile_event(
                conn,
                at=now,
                profile_id=profile_id,
                actor_username=actor.username,
                action="PROFILE_UPDATED",
                changes={"diff": diff, "material": changes},
            )
            if current["active"] and changes:
                self._invalidate(conn, now, actor, "material account change: " + ", ".join(changes))
        self._audit(
            actor,
            "ACCOUNT_PROFILE_UPDATED",
            {
                "profile": profile_id,
                "material": changes,
                "fields": sorted(k for k in diff if k != "account_identifier"),
            },
        )
        return self._after_change(changes if current["active"] else [])

    def activate(self, actor: User, profile_id: str) -> dict[str, Any]:
        self._require_admin(actor)
        now = _iso(self._clock())
        with self.store.transaction() as conn:
            self._guard_autonomy(conn, ["active account"])
            try:
                self.store.activate_profile(conn, profile_id, at=now)
            except WorkspaceStoreError as exc:
                raise AccountConfigError("not_found", 404, str(exc)) from None
            self.store.append_profile_event(
                conn,
                at=now,
                profile_id=profile_id,
                actor_username=actor.username,
                action="PROFILE_ACTIVATED",
                changes={},
            )
            self._invalidate(conn, now, actor, "active account profile changed")
        self._audit(actor, "ACCOUNT_PROFILE_ACTIVATED", {"profile": profile_id})
        return self._after_change(["active account"])

    def _invalidate(self, conn, now: str, actor: User, reason: str) -> None:
        """Every readiness check made before now stops counting (fresh checks required)."""
        control = self.store.control(conn)
        self.store.update_control(
            conn, control["version"], at=now, by=actor.username, invalidated_at=now
        )
        self.store.append_control_event(
            conn,
            at=now,
            actor_id=actor.id,
            actor_username=actor.username,
            kind="READINESS_INVALIDATED",
            detail={"reason": reason},
        )

    def _after_change(self, changes: list[str]) -> dict[str, Any]:
        result = self.refresh() if changes else self.effective()
        result["recalibration_required"] = list(RECALIBRATION_STEPS) if changes else []
        result["material_changes"] = changes
        return result

    @staticmethod
    def field_specs() -> list[dict[str, Any]]:
        return [
            {
                "key": s.key,
                "label": s.label,
                "critical": s.critical,
                "material": s.material,
                "editable": s.editable,
                "unit": s.unit,
                "choices": list(s.choices or []),
                "broker_reported": s.broker_field is not None,
            }
            for s in SPEC.values()
        ]
