"""AI provider abstraction and the Gemini provider (standard library only).

``AIProvider.generate`` takes a system instruction, a user payload and an optional response
schema, and returns text plus usage metadata, or raises ``ProviderError`` with an explicit
status. Providers are replaceable: trading logic never imports a concrete provider.

Safety of ``GeminiProvider``:

- the API key is read from the environment (``JOHANNA_GEMINI_API_KEY``) at call time; it is
  never stored, logged, returned by any endpoint or sent to the browser;
- it refuses to send anything unless the deployment gate (``integrations.gemini_enabled`` in the
  configuration file) is on -- the shipped configuration keeps it off, so no request can leave
  the machine until that is deliberately changed;
- bounded timeout and retries (only for transient failures: timeouts, 429, 5xx); no silent
  fallback to another model or provider -- the configured model is used or the call fails.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

API_KEY_ENV = "JOHANNA_GEMINI_API_KEY"
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class ProviderError(Exception):
    """``status``: UNAVAILABLE (not configured / gated), TIMEOUT, RATE_LIMITED, ERROR."""

    def __init__(self, status: str, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


@dataclass(frozen=True)
class ProviderResult:
    text: str
    model: str
    latency_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class AIProvider(Protocol):
    name: str

    def status(self) -> dict[str, Any]: ...

    def generate(
        self,
        *,
        model: str,
        system: str,
        user: str,
        response_schema: dict | None,
        timeout: float,
        max_retries: int,
    ) -> ProviderResult: ...


_REASON_LIMIT = 240


def _google_reason(exc: urllib.error.HTTPError, key: str) -> str:
    """Google's own explanation of a refused request (``error.status`` and ``error.message``
    from the JSON error body), e.g. ``": NOT_FOUND - models/x is not found ..."``. The API key
    is removed if it ever appears, control characters are dropped and the text is capped, so
    it is safe to show and record. Empty when the body is missing or not Google's format."""
    try:
        body = exc.read(16_384)
        error = json.loads(body.decode("utf-8", "replace")).get("error") or {}
    except Exception:  # noqa: BLE001 - no readable reason: say nothing more
        return ""
    if not isinstance(error, dict):
        return ""
    parts = [str(error.get(name) or "").strip() for name in ("status", "message")]
    text = " - ".join(part for part in parts if part)
    if key:
        text = text.replace(key, "[redacted]")
    text = "".join(ch if ch.isprintable() else " " for ch in text).strip()
    if len(text) > _REASON_LIMIT:
        text = text[: _REASON_LIMIT - 1].rstrip() + "…"
    return f": {text}" if text else ""


class GeminiProvider:
    name = "gemini"

    def __init__(
        self,
        *,
        deployment_enabled: bool,
        environ: dict[str, str] | None = None,
        opener: Callable[..., Any] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.deployment_enabled = deployment_enabled
        self._environ = environ if environ is not None else os.environ
        self._open = opener or urllib.request.urlopen
        self._sleep = sleep

    def _key(self) -> str | None:
        key = (self._environ.get(API_KEY_ENV) or "").strip()
        return key or None

    def status(self) -> dict[str, Any]:
        key = self._key() is not None
        if not self.deployment_enabled:
            state, reason = (
                "DISABLED_BY_DEPLOYMENT",
                (
                    "integrations.gemini_enabled is false in the configuration file; no request "
                    "can be sent"
                ),
            )
        elif not key:
            state, reason = "NOT_CONFIGURED", f"the {API_KEY_ENV} environment variable is not set"
        else:
            state, reason = "CONFIGURED", "configured; connection not verified by Johanna"
        return {
            "provider": self.name,
            "state": state,
            "reason": reason,
            "api_key_present": key,
            "deployment_enabled": self.deployment_enabled,
        }

    def generate(self, *, model, system, user, response_schema, timeout, max_retries):
        if not self.deployment_enabled:
            raise ProviderError(
                "UNAVAILABLE", "Gemini is disabled in the deployment configuration."
            )
        key = self._key()
        if key is None:
            raise ProviderError("UNAVAILABLE", "No Gemini API key is configured.")
        config: dict[str, Any] = {"temperature": 0.2, "responseMimeType": "application/json"}
        if response_schema is not None:
            config["responseSchema"] = response_schema
        body = json.dumps(
            {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": config,
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            GEMINI_ENDPOINT.format(model=model),
            data=body,
            method="POST",
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
        )
        attempts = 1 + max(0, min(int(max_retries), 2))
        last: ProviderError | None = None
        for attempt in range(attempts):
            started = time.monotonic()
            try:
                with self._open(request, timeout=timeout) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                latency = int((time.monotonic() - started) * 1000)
                return self._result(payload, model, latency)
            except urllib.error.HTTPError as exc:
                status = "RATE_LIMITED" if exc.code == 429 else "ERROR"
                last = ProviderError(
                    status, f"Gemini returned HTTP {exc.code}{_google_reason(exc, key)}"
                )
                if exc.code != 429 and exc.code < 500:
                    raise last from None
            except TimeoutError:
                last = ProviderError("TIMEOUT", f"Gemini did not answer within {timeout} s")
            except urllib.error.URLError as exc:
                last = ProviderError("UNAVAILABLE", f"Gemini could not be reached ({exc.reason})")
            except (ValueError, UnicodeDecodeError):
                raise ProviderError(
                    "ERROR", "Gemini returned a response that is not JSON"
                ) from None
            if attempt + 1 < attempts:
                self._sleep(min(2.0, 0.5 * (attempt + 1)))
        assert last is not None
        raise last

    @staticmethod
    def _result(payload: dict[str, Any], model: str, latency: int) -> ProviderResult:
        try:
            candidate = payload["candidates"][0]
            text = "".join(part.get("text", "") for part in candidate["content"]["parts"])
        except (KeyError, IndexError, TypeError):
            reason = (payload.get("promptFeedback") or {}).get("blockReason")
            raise ProviderError(
                "ERROR", "Gemini returned no content" + (f" (blocked: {reason})" if reason else "")
            ) from None
        usage = payload.get("usageMetadata") or {}
        return ProviderResult(
            text=text,
            model=payload.get("modelVersion") or model,
            latency_ms=latency,
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=usage.get("candidatesTokenCount"),
        )


class MockProvider:
    """Test and demonstration provider: returns scripted responses; makes no network request."""

    name = "mock"

    def __init__(self, responses: list[Any] | None = None) -> None:
        self.responses = list(responses or [])
        self.calls: list[dict[str, Any]] = []

    def status(self) -> dict[str, Any]:
        return {
            "provider": self.name,
            "state": "CONFIGURED",
            "reason": "mock provider (tests)",
            "api_key_present": False,
            "deployment_enabled": True,
        }

    def generate(self, *, model, system, user, response_schema, timeout, max_retries):
        self.calls.append(
            {"model": model, "system": system, "user": user, "schema": response_schema}
        )
        if not self.responses:
            raise ProviderError("UNAVAILABLE", "mock provider has no scripted response")
        item = self.responses.pop(0)
        if isinstance(item, ProviderError):
            raise item
        text = item if isinstance(item, str) else json.dumps(item)
        return ProviderResult(
            text=text, model=model, latency_ms=5, input_tokens=100, output_tokens=50
        )
