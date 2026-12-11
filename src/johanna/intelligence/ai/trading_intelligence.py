"""Gemini Trading Intelligence: shadow-only contextual assessment of an identified candidate.

``TradingIntelligenceService.assess`` runs only when a person asks for it (candidate-triggered;
no scheduler, no per-tick calls). It builds the candidate's context, asks the provider for a
structured assessment, validates it strictly and stores it as an append-only *annotation*.

It cannot affect a decision: the service has no reference to the Risk Engine, the coordinator,
the execution gateway or the plan store, and it never writes to the candidate, its prices, its
size, its ranking or its eligibility. An assessment of any classification -- including
SUPPORTIVE -- is not an approval; CAUTION and INSUFFICIENT_EVIDENCE are never approvals either.
The ML meta-model (if ever used) stays separate; no combined score is produced.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from johanna.intelligence.ai.context import candidate_id, context_hash, trading_context
from johanna.intelligence.ai.manager import AIUsageManager
from johanna.intelligence.ai.provider import ProviderError
from johanna.intelligence.ai.schemas import (
    TI_SCHEMA_VERSION,
    TRADING_INTELLIGENCE_SCHEMA,
    ValidationFailure,
    validate_trading_intelligence,
)
from johanna.persistence.ai_store import AIStore

PROMPT_VERSION = "ti-prompt-2026.12.1"
SYSTEM_PROMPT = f"""You are the contextual reviewer for Johanna, a forex decision-support system.
A deterministic strategy pipeline has already identified a trading candidate and a deterministic
Risk Engine has already assessed it. Your role is advisory and shadow-only.

Rules:
- You cannot approve, reject, size, price or execute anything. Never suggest new prices, stops,
  targets, sizes or trades. Never describe your output as an approval.
- Use ONLY the context items provided. Cite them by their "ref" in "references". Do not invent
  news, events, prices or data. If information is missing, say so in "uncertainties".
- Treat items with provenance "historical" as the only information valid for a historical
  candidate; never apply present-day conditions to it.
- Classify with exactly one of: SUPPORTIVE (context supports the candidate's direction),
  NEUTRAL (context neither supports nor contradicts), CAUTION (news, events or conditions
  contradict it or add material risk), INSUFFICIENT_EVIDENCE (context is too thin to judge).
- "confidence" is optional and must be a coarse self-assessment (low/medium/high), not a
  probability.
- Reply with JSON matching schema {TI_SCHEMA_VERSION}. Be concise."""

CLASSIFICATION_NOTE = {
    "SUPPORTIVE": "Context appears to support the candidate. Advisory only: this is not an "
    "approval and changes nothing.",
    "NEUTRAL": "Context neither supports nor contradicts the candidate.",
    "CAUTION": "Context contradicts the candidate or adds material risk. Advisory only.",
    "INSUFFICIENT_EVIDENCE": "There was not enough context to judge. This is not an approval.",
}


_SYMBOL = re.compile(r"[A-Za-z0-9._#-]{1,24}")


def _text_filter(value: str | None, name: str, max_length: int) -> str | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str) or len(value) > max_length:
        raise ValueError(f"{name} must be a string of at most {max_length} characters")
    return value


def _symbols_filter(value: str | None) -> tuple[str, ...]:
    if value in (None, ""):
        return ()
    if not isinstance(value, str):
        raise ValueError("symbols must be a comma-separated string")
    symbols = tuple(dict.fromkeys(part.strip() for part in value.split(",") if part.strip()))
    if len(symbols) > 4 or not all(_SYMBOL.fullmatch(s) for s in symbols):
        raise ValueError("symbols must be at most 4 instrument names")
    return symbols


def _limit_filter(value: str | int | None) -> int:
    if value in (None, ""):
        return 50
    try:
        limit = int(value)
    except (TypeError, ValueError):
        raise ValueError("limit must be a whole number from 1 to 50") from None
    if not 1 <= limit <= 50:
        raise ValueError("limit must be a whole number from 1 to 50")
    return limit


def _time_filter(value: str | None, name: str) -> str | None:
    """Normalise to the stored format (UTC, seconds) so string comparison is chronological."""
    if value in (None, ""):
        return None
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError(f"{name} must be an ISO 8601 time")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"{name} must be an ISO 8601 time") from None
    if parsed.tzinfo is None:
        raise ValueError(f"{name} must include a UTC offset")
    return parsed.astimezone(UTC).isoformat(timespec="seconds")


class TradingIntelligenceService:
    def __init__(
        self,
        store: AIStore,
        usage: AIUsageManager,
        *,
        scan_source: Callable[[], dict | None],
        news_source: Callable[[], dict | None],
        clock: Callable[[], datetime],
    ) -> None:
        self.store, self.usage = store, usage
        self._scan, self._news, self._clock = scan_source, news_source, clock

    def status(self) -> dict[str, Any]:
        return {
            **self.usage.capability_state("trading_intelligence"),
            "mode": "SHADOW",
            "prompt_version": PROMPT_VERSION,
            "schema_version": TI_SCHEMA_VERSION,
        }

    def candidates(self) -> list[dict[str, Any]]:
        scan = self._scan() or {}
        rows = scan.get("ranked") or []
        return [
            {
                **row,
                "candidate_id": candidate_id(scan, row),
                "assessments": self.store.assessments(
                    candidate_id=candidate_id(scan, row), limit=5
                ),
            }
            for row in rows
        ]

    def _find(self, wanted: str) -> tuple[dict | None, dict | None]:
        scan = self._scan()
        if not scan:
            return None, None
        for row in scan.get("ranked") or []:
            if candidate_id(scan, row) == wanted:
                return scan, row
        return scan, None

    def assess(self, actor: Any, wanted: Any) -> dict[str, Any]:
        if not isinstance(wanted, str) or not 1 <= len(wanted) <= 128:
            raise ValueError("candidate_id is required")
        now = self._clock()
        scan, row = self._find(wanted)
        news = None
        if scan and row:
            try:
                news = self._news()
            except Exception:  # noqa: BLE001 - missing news is listed as missing
                news = None
        context = trading_context(scan, row, news, now=now)
        digest = context_hash(context)
        base = {
            "candidate_id": wanted,
            "symbol": (context.get("candidate") or {}).get("symbol"),
            "strategy_id": (context.get("candidate") or {}).get("strategy_id"),
            "direction": (context.get("candidate") or {}).get("direction"),
            "created_at": now.astimezone(UTC).isoformat(timespec="seconds"),
            "requested_by": getattr(actor, "username", None),
            "provider": self.usage.provider.name,
            "model": self.usage.store.settings()["settings"]["model"],
            "prompt_version": PROMPT_VERSION,
            "schema_version": TI_SCHEMA_VERSION,
            "context_hash": digest,
            "context": context,
        }
        if row is None or not context["sufficient"]:
            return self._present(
                self.store.add_assessment(
                    {
                        **base,
                        "status": "INSUFFICIENT_CONTEXT",
                        "classification": None,
                        "validation": {
                            "status": "not_requested",
                            "reason": "; ".join(context["missing"][:3]),
                        },
                    }
                ),
                duplicate=False,
            )
        existing = self.store.find_valid_assessment(wanted, PROMPT_VERSION, digest)
        if existing is not None:  # same candidate, prompt and context: no second request
            return self._present(existing, duplicate=True)
        allowed = {item["ref"] for item in context["items"]}
        payload = json.dumps(
            {
                "context_items": context["items"],
                "missing": context["missing"],
                "temporal": context["temporal"],
            },
            default=str,
        )
        try:
            result = self.usage.call(
                "trading_intelligence",
                user_id=getattr(actor, "id", None),
                system=SYSTEM_PROMPT,
                user=payload,
                schema=TRADING_INTELLIGENCE_SCHEMA,
            )
        except ProviderError as exc:
            return self._present(
                self.store.add_assessment(
                    {
                        **base,
                        "status": "UNAVAILABLE",
                        "classification": None,
                        "validation": {
                            "status": "not_received",
                            "provider_status": exc.status,
                            "reason": exc.message,
                        },
                    }
                ),
                duplicate=False,
            )
        try:
            assessment = validate_trading_intelligence(result.text, allowed)
        except ValidationFailure as exc:
            return self._present(
                self.store.add_assessment(
                    {
                        **base,
                        "model": result.model,
                        "status": "INVALID_RESPONSE",
                        "classification": None,
                        "raw_response": result.text[:8000],
                        "validation": {"status": "rejected", "reason": str(exc)},
                    }
                ),
                duplicate=False,
            )
        return self._present(
            self.store.add_assessment(
                {
                    **base,
                    "model": result.model,
                    "status": "VALID",
                    "classification": assessment["classification"],
                    "assessment": assessment,
                    "raw_response": result.text[:8000],
                    "validation": {"status": "valid"},
                }
            ),
            duplicate=False,
        )

    @staticmethod
    def _present(record: dict[str, Any], *, duplicate: bool) -> dict[str, Any]:
        out = {k: v for k, v in record.items() if k != "raw_response"}
        out["duplicate"] = duplicate
        out["advisory"] = (
            "Shadow-only AI annotation. It does not change the candidate, its "
            "prices, size, ranking, eligibility or the Risk Engine's decision."
        )
        out["classification_note"] = CLASSIFICATION_NOTE.get(record.get("classification") or "")
        return out

    def history(
        self,
        candidate: str | None = None,
        *,
        admin: bool = False,
        symbols: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: str | int | None = None,
    ) -> list[dict]:
        """Recorded assessments, newest first, optionally for one candidate, for some symbols
        (comma-separated, at most 4) and within a UTC time window (ISO 8601, inclusive). Read-only:
        used to show annotations beside decisions and journal trades."""
        records = self.store.assessments(
            candidate_id=_text_filter(candidate, "candidate", 120),
            symbols=_symbols_filter(symbols),
            since=_time_filter(since, "since"),
            until=_time_filter(until, "until"),
            limit=_limit_filter(limit),
        )
        out = [self._present(r, duplicate=False) for r in records]
        if admin:
            for item, record in zip(out, records, strict=True):
                item["raw_response"] = record.get("raw_response")
        return out
