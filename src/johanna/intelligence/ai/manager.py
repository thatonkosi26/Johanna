"""AI settings (administrator switches) and the ``AIUsageManager`` that gates every provider call.

Effective state of a capability, in order (the first that applies wins):

1. master switch off              -> DISABLED (master)      -- overrides both capability switches
2. capability switch off          -> DISABLED (capability)
3. provider gated/not configured  -> UNAVAILABLE            -- deployment gate or no API key
4. otherwise                      -> ENABLED

A call is made only when the capability is ENABLED and within the per-minute, per-day and
per-user limits; every attempt (sent, blocked, failed) is recorded in ``ai_usage`` with latency,
tokens and an estimated cost when the administrator has entered prices (no price is assumed).
Settings are independent of the operating mode in both directions.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from johanna.intelligence.ai.provider import AIProvider, ProviderError, ProviderResult
from johanna.persistence.ai_store import DEFAULT_SETTINGS, AIStore

CAPABILITIES = ("trading_intelligence", "assistant")
_SWITCH = {"trading_intelligence": "trading_intelligence_enabled", "assistant": "assistant_enabled"}
_MODEL = re.compile(r"[a-z0-9][a-z0-9.\-]{2,63}")
_BOUNDS = {
    "timeout_seconds": (5, 60),
    "max_retries": (0, 2),
    "requests_per_minute": (1, 60),
    "requests_per_day": (1, 5000),
    "assistant_requests_per_user_per_hour": (1, 200),
    "conversation_retention_days": (1, 365),
}


class AISettingsError(Exception):
    def __init__(self, code: str, status: int, message: str) -> None:
        super().__init__(message)
        self.code, self.status, self.message = code, status, message


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


class AIUsageManager:
    def __init__(
        self, store: AIStore, provider: AIProvider, auth: Any, clock: Callable[[], datetime]
    ) -> None:
        self.store, self.provider, self.auth, self._clock = store, provider, auth, clock
        self._lock = threading.Lock()
        self._in_flight = {c: 0 for c in CAPABILITIES}

    # ------------------------------------------------------------ state
    def capability_state(self, capability: str, settings: dict | None = None) -> dict[str, Any]:
        s = settings or self.store.settings()["settings"]
        if not s["master_enabled"]:
            return {
                "state": "DISABLED",
                "reason": "Gemini integration is disabled by an administrator (master switch).",
            }
        if not s[_SWITCH[capability]]:
            name = (
                "Trading Intelligence"
                if capability == "trading_intelligence"
                else ("Johanna Assistant")
            )
            return {"state": "DISABLED", "reason": f"{name} is disabled by an administrator."}
        provider = self.provider.status()
        if provider["state"] != "CONFIGURED":
            return {"state": "UNAVAILABLE", "reason": provider["reason"]}
        return {"state": "ENABLED", "reason": "enabled"}

    def view(self, *, admin: bool) -> dict[str, Any]:
        record = self.store.settings()
        s = record["settings"]
        out: dict[str, Any] = {
            "master": {"enabled": s["master_enabled"]},
            "trading_intelligence": {
                "switch": s["trading_intelligence_enabled"],
                **self.capability_state("trading_intelligence", s),
            },
            "assistant": {
                "switch": s["assistant_enabled"],
                **self.capability_state("assistant", s),
            },
            "shadow_only": True,
            "paid_calls_note": "Provider requests are made only when every switch, the deployment "
            "gate and an API key allow it.",
        }
        if admin:
            since = _iso(self._clock() - timedelta(days=30))
            out.update(
                {
                    "settings": s,
                    "version": record["version"],
                    "updated_at": record["updated_at"],
                    "updated_by": record["updated_by"],
                    "provider": self.provider.status(),
                    "usage_30d": self.store.usage_summary(since),
                    "history": self.store.settings_events(20),
                    "in_flight": dict(self._in_flight),
                    "connection": "not verified (a connection test would be a provider request)",
                }
            )
        return out

    # ------------------------------------------------------------ settings writes
    def update(self, actor: Any, body: dict[str, Any]) -> dict[str, Any]:
        if getattr(actor, "role", None) != "ADMINISTRATOR":
            raise AISettingsError("forbidden", 403, "Only an administrator may change AI settings.")
        expected = body.get("expected_version")
        if isinstance(expected, bool) or not isinstance(expected, int):
            raise AISettingsError("invalid_body", 400, "expected_version (integer) is required")
        changes = body.get("settings")
        if not isinstance(changes, dict) or not changes:
            raise AISettingsError("invalid_body", 400, "settings (object) is required")
        unknown = set(changes) - set(DEFAULT_SETTINGS)
        if unknown:
            raise AISettingsError("invalid_field", 400, f"unknown settings: {sorted(unknown)}")
        clean: dict[str, Any] = {}
        for key, value in changes.items():
            if key.endswith("_enabled"):
                if not isinstance(value, bool):
                    raise AISettingsError("invalid_field", 400, f"{key} must be true or false")
            elif key == "model":
                if not isinstance(value, str) or not _MODEL.fullmatch(value):
                    raise AISettingsError("invalid_field", 400, "model: a provider model id")
            elif key in _BOUNDS:
                low, high = _BOUNDS[key]
                if (
                    isinstance(value, bool)
                    or not isinstance(value, int)
                    or not low <= value <= high
                ):
                    raise AISettingsError("invalid_field", 400, f"{key}: {low} to {high}")
            elif key in ("price_input_per_million", "price_output_per_million"):
                if value is not None and (
                    isinstance(value, bool) or not isinstance(value, int | float) or value < 0
                ):
                    raise AISettingsError("invalid_field", 400, f"{key}: a price >= 0 or null")
            elif key == "price_currency":
                if not isinstance(value, str) or not re.fullmatch(r"[A-Z]{3}", value):
                    raise AISettingsError("invalid_field", 400, "price_currency: ISO code")
            clean[key] = value
        now = _iso(self._clock())
        with self.store.transaction() as conn:
            current = self.store.settings(conn)
            previous = current["settings"]
            merged = {**previous, **clean}
            # Disabling a capability while a request is running needs explicit confirmation.
            busy = [
                c
                for c in CAPABILITIES
                if self._in_flight[c]
                and (
                    (previous["master_enabled"] and not merged["master_enabled"])
                    or (previous[_SWITCH[c]] and not merged[_SWITCH[c]])
                )
            ]
            if busy and body.get("confirm") is not True:
                raise AISettingsError(
                    "operation_in_progress",
                    409,
                    "A request is in progress for: "
                    + ", ".join(busy)
                    + ". Confirm to disable anyway (it completes, nothing new "
                    "starts).",
                )
            if not self.store.put_settings(
                conn, merged, expected_version=expected, at=now, by=actor.username
            ):
                raise AISettingsError(
                    "version_conflict", 409, "The AI settings changed meanwhile; reload and retry."
                )
            diff_prev = {k: previous.get(k) for k in clean if previous.get(k) != clean[k]}
            diff_new = {k: clean[k] for k in diff_prev}
            self.store.append_settings_event(
                conn, at=now, actor=actor.username, previous=diff_prev, current=diff_new
            )
        if diff_prev:
            try:
                with self.auth.store.transaction() as conn:
                    self.auth.store.append_audit(
                        conn,
                        at=now,
                        actor=actor,
                        action="AI_SETTINGS_CHANGED",
                        detail={"previous": diff_prev, "current": diff_new},
                    )
            except Exception:  # noqa: BLE001 - the AI settings history holds the record
                pass
        return self.view(admin=True)

    # ------------------------------------------------------------ calls
    def call(
        self, capability: str, *, user_id: str | None, system: str, user: str, schema: dict | None
    ) -> ProviderResult:
        settings = self.store.settings()["settings"]
        state = self.capability_state(capability, settings)
        now = self._clock()
        base = {
            "at": _iso(now),
            "capability": capability,
            "user_id": user_id,
            "provider": self.provider.name,
            "model": settings["model"],
        }
        if state["state"] != "ENABLED":
            self.store.add_usage(**base, status="BLOCKED", error=state["reason"])
            raise ProviderError("UNAVAILABLE", state["reason"])
        limits = [
            (
                self.store.usage_since(_iso(now - timedelta(minutes=1))),
                settings["requests_per_minute"],
                "per-minute",
            ),
            (
                self.store.usage_since(_iso(now - timedelta(days=1))),
                settings["requests_per_day"],
                "daily",
            ),
        ]
        if capability == "assistant" and user_id:
            limits.append(
                (
                    self.store.usage_since(
                        _iso(now - timedelta(hours=1)), capability="assistant", user_id=user_id
                    ),
                    settings["assistant_requests_per_user_per_hour"],
                    "per-user hourly",
                )
            )
        for used, limit, name in limits:
            if used >= limit:
                message = f"The {name} AI request limit ({limit}) is reached."
                self.store.add_usage(**base, status="RATE_LIMITED", error=message)
                raise ProviderError("RATE_LIMITED", message)
        with self._lock:
            self._in_flight[capability] += 1
        try:
            result = self.provider.generate(
                model=settings["model"],
                system=system,
                user=user,
                response_schema=schema,
                timeout=settings["timeout_seconds"],
                max_retries=settings["max_retries"],
            )
        except ProviderError as exc:
            self.store.add_usage(**base, status=exc.status, error=exc.message[:300])
            raise
        finally:
            with self._lock:
                self._in_flight[capability] -= 1
        cost = None
        p_in, p_out = settings["price_input_per_million"], settings["price_output_per_million"]
        if (
            p_in is not None
            and p_out is not None
            and result.input_tokens is not None
            and result.output_tokens is not None
        ):
            cost = round((result.input_tokens * p_in + result.output_tokens * p_out) / 1e6, 6)
        self.store.add_usage(
            **{**base, "model": result.model},
            status="OK",
            latency_ms=result.latency_ms,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            estimated_cost=cost,
            cost_currency=settings["price_currency"] if cost is not None else None,
        )
        return result
