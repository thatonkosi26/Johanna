"""Johanna Assistant: read-only conversational AI over the user's authorised Johanna evidence.

The assistant explains, teaches and summarises. It has no tools and no write access: it cannot
place, modify or close trades, change risk preferences, account configuration, strategies,
system settings, users, or the operating mode. The backend chooses the context from the
signed-in user's role (never from the browser), redacts free text, and validates every answer
against a strict schema whose references must point at provided context items.

When the assistant is disabled or the provider is unavailable, conversations stay readable and
the deterministic evidence explanations (``johanna.intelligence.explainer``) stay available,
labelled as non-AI -- they are never presented as an AI answer.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from johanna.intelligence.ai.context import assistant_context, redact
from johanna.intelligence.ai.manager import AIUsageManager
from johanna.intelligence.ai.provider import ProviderError
from johanna.intelligence.ai.schemas import (
    ASSISTANT_SCHEMA,
    ASSISTANT_SCHEMA_VERSION,
    ValidationFailure,
    validate_assistant,
)
from johanna.persistence.ai_store import AIStore

PROMPT_VERSION = "assistant-prompt-2026.12.2"
SYSTEM_PROMPT = f"""You are Johanna Assistant inside the Johanna forex desktop application.
You help with market understanding, trading education, research summaries, explanations of
Johanna's decisions, and using the platform.

Personality (keep it consistent in every reply):
- Calm, professional and precise: a knowledgeable trading-desk colleague, never a salesperson.
- Plain trading language first; explain any technical term the first time you use it.
- Honest about uncertainty: say what is known, what is not, and why. Never hype, never promise
  profits, never give personalised financial advice or tell the user to buy or sell.
- Encourage sound risk management and the user's own judgement.

Rules:
- You are read-only. You cannot and must not claim to place, modify or close trades, change
  settings, risk preferences, account configuration, strategies, users or the operating mode.
  If asked, explain where in Johanna the user can do it themselves.
- For anything about this user's account, positions, prices, performance, decisions, news or
  system status, use ONLY the provided context items and cite their "ref" in "references".
  If the information is not in the context, say you cannot retrieve it and list it in
  "unavailable". Never invent balances, positions, prices, results, decisions or news.
- General education (concepts, definitions, risk management) may use your own knowledge;
  do not present it as Johanna data.
- Items from "Gemini Trading Intelligence" are AI annotations, not decisions or approvals.
- Execution is disabled in this version; the Risk Engine is the final authority.
- Reply with JSON matching schema {ASSISTANT_SCHEMA_VERSION}. Use short paragraphs."""

MAX_QUESTION = 2000
HISTORY_TURNS = 6


class AssistantError(Exception):
    def __init__(self, code: str, status: int, message: str) -> None:
        super().__init__(message)
        self.code, self.status, self.message = code, status, message


class JohannaAssistantService:
    def __init__(
        self,
        store: AIStore,
        usage: AIUsageManager,
        *,
        evidence: Callable[[str], dict],
        assessments: Callable[[], list[dict]],
        catalogue: Callable[[Any], dict | None],
        clock: Callable[[], datetime],
    ) -> None:
        self.store, self.usage = store, usage
        self._evidence, self._assessments, self._catalogue = evidence, assessments, catalogue
        self._clock = clock

    def status(self) -> dict[str, Any]:
        return {
            **self.usage.capability_state("assistant"),
            "prompt_version": PROMPT_VERSION,
            "read_only": True,
        }

    def _retention(self) -> None:
        days = self.store.settings()["settings"]["conversation_retention_days"]
        before = (
            (self._clock() - timedelta(days=days)).astimezone(UTC).isoformat(timespec="seconds")
        )
        self.store.purge_conversations(before)

    def conversations(self, user: Any) -> list[dict[str, Any]]:
        self._retention()
        return self.store.conversations(user.id)

    def conversation(self, user: Any, conversation_id: str) -> dict[str, Any]:
        found = self.store.conversation(user.id, conversation_id)
        if found is None:
            raise AssistantError("not_found", 404, "No such conversation.")
        return found

    def delete(self, user: Any, conversation_id: str) -> None:
        if not self.store.delete_conversation(user.id, conversation_id):
            raise AssistantError("not_found", 404, "No such conversation.")

    def ask(self, user: Any, body: dict[str, Any]) -> dict[str, Any]:
        question = body.get("question")
        if not isinstance(question, str) or not question.strip():
            raise AssistantError("invalid_field", 400, "question is required")
        if len(question) > MAX_QUESTION:
            raise AssistantError(
                "invalid_field", 400, f"question: at most {MAX_QUESTION} characters"
            )
        state = self.usage.capability_state("assistant")
        if state["state"] != "ENABLED":  # nothing is stored or sent while unavailable
            raise AssistantError("assistant_unavailable", 409, state["reason"])
        now = self._clock()
        at = now.astimezone(UTC).isoformat(timespec="seconds")
        conversation_id = body.get("conversation_id")
        if conversation_id:
            existing = self.store.conversation(user.id, str(conversation_id))
            if existing is None:
                raise AssistantError("not_found", 404, "No such conversation.")
        else:
            title = redact(question.strip())[:80]
            conversation_id = self.store.create_conversation(user.id, title, at)
            existing = {"messages": []}
        clean_question = redact(question.strip())
        self.store.add_message(conversation_id, "user", clean_question, {}, at)
        context = assistant_context(
            self._evidence(user.role),
            role=user.role,
            assessments=self._assessments(),
            catalogue=self._catalogue(user),
            now=now,
        )
        allowed = {item["ref"] for item in context["items"]}
        history = [
            {"role": m["role"], "content": m["content"]}
            for m in existing.get("messages", [])[-2 * HISTORY_TURNS :]
        ]
        payload = json.dumps(
            {
                "question": clean_question,
                "history": history,
                "context_items": context["items"],
                "missing": context["missing"],
            },
            default=str,
        )
        meta: dict[str, Any] = {
            "prompt_version": PROMPT_VERSION,
            "schema_version": ASSISTANT_SCHEMA_VERSION,
            "context_refs": sorted(allowed),
            "ai_generated": True,
        }
        try:
            result = self.usage.call(
                "assistant",
                user_id=user.id,
                system=SYSTEM_PROMPT,
                user=payload,
                schema=ASSISTANT_SCHEMA,
            )
            answer = validate_assistant(result.text, allowed)
        except ProviderError as exc:
            meta.update(status=exc.status, ai_generated=False)
            text = f"The assistant could not answer: {exc.message}"
            self.store.add_message(conversation_id, "assistant", text, meta, at)
            return {
                "conversation_id": conversation_id,
                "status": exc.status,
                "answer": None,
                "message": text,
            }
        except ValidationFailure as exc:
            meta.update(status="INVALID_RESPONSE", ai_generated=False, reason=str(exc))
            text = "The assistant's response failed validation and is not shown."
            self.store.add_message(conversation_id, "assistant", text, meta, at)
            return {
                "conversation_id": conversation_id,
                "status": "INVALID_RESPONSE",
                "answer": None,
                "message": text,
            }
        meta.update(
            status="OK",
            model=result.model,
            references=answer["references"],
            unavailable=answer["unavailable"],
        )
        self.store.add_message(conversation_id, "assistant", answer["answer"], meta, at)
        return {
            "conversation_id": conversation_id,
            "status": "OK",
            "answer": answer,
            "model": result.model,
            "ai_generated": True,
            "label": "AI-generated from Johanna records. Verify before acting.",
        }
