"""Versioned response schemas and the strict ``AIResponseValidator``.

Every model response is parsed as JSON and checked against the schema exactly: required keys,
no unknown keys, types, lengths, enumerations, and references -- a response may only cite the
context items it was given (``allowed_refs``), so news or records it invents are rejected.
A response that fails any check is stored as ``INVALID_RESPONSE`` and never shown as an answer.
"""

from __future__ import annotations

import json
from typing import Any

CLASSIFICATIONS = ("SUPPORTIVE", "NEUTRAL", "CAUTION", "INSUFFICIENT_EVIDENCE")
CONFIDENCE_LABELS = ("low", "medium", "high")
TI_SCHEMA_VERSION = "johanna.ti.v1"
ASSISTANT_SCHEMA_VERSION = "johanna.assistant.v1"

_LIST = {"type": "ARRAY", "items": {"type": "STRING"}}

# Gemini responseSchema form (OpenAPI subset).
TRADING_INTELLIGENCE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "schema_version": {"type": "STRING", "enum": [TI_SCHEMA_VERSION]},
        "classification": {"type": "STRING", "enum": list(CLASSIFICATIONS)},
        "explanation": {"type": "STRING"},
        "supporting_evidence": _LIST,
        "contradicting_evidence": _LIST,
        "uncertainties": _LIST,
        "references": _LIST,
        "confidence": {
            "type": "OBJECT",
            "properties": {
                "label": {"type": "STRING", "enum": list(CONFIDENCE_LABELS)},
                "note": {"type": "STRING"},
            },
            "required": ["label"],
        },
    },
    "required": [
        "schema_version",
        "classification",
        "explanation",
        "supporting_evidence",
        "contradicting_evidence",
        "uncertainties",
        "references",
    ],
}

ASSISTANT_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "schema_version": {"type": "STRING", "enum": [ASSISTANT_SCHEMA_VERSION]},
        "answer": {"type": "STRING"},
        "references": _LIST,
        "unavailable": _LIST,
    },
    "required": ["schema_version", "answer", "references", "unavailable"],
}


class ValidationFailure(ValueError):
    pass


def _parse(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        raise ValidationFailure("the response is not valid JSON") from None
    if not isinstance(value, dict):
        raise ValidationFailure("the response is not a JSON object")
    return value


def _keys(value: dict, required: set[str], optional: set[str]) -> None:
    missing = required - set(value)
    unknown = set(value) - required - optional
    if missing:
        raise ValidationFailure(f"missing fields: {', '.join(sorted(missing))}")
    if unknown:
        raise ValidationFailure(f"unknown fields: {', '.join(sorted(unknown))}")


def _text(value: Any, name: str, limit: int, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise ValidationFailure(f"{name} must be text")
    if not allow_empty and not value.strip():
        raise ValidationFailure(f"{name} is empty")
    if len(value) > limit:
        raise ValidationFailure(f"{name} is longer than {limit} characters")
    return value.strip()


def _texts(value: Any, name: str, *, items: int, limit: int) -> list[str]:
    if not isinstance(value, list):
        raise ValidationFailure(f"{name} must be a list")
    if len(value) > items:
        raise ValidationFailure(f"{name} has more than {items} items")
    return [_text(v, f"{name} item", limit) for v in value]


def _refs(values: list[str], allowed: set[str], name: str) -> list[str]:
    unknown = [v for v in values if v not in allowed]
    if unknown:
        raise ValidationFailure(
            f"{name} cites items that were not provided: {', '.join(unknown[:5])}"
        )
    return values


def validate_trading_intelligence(text: str, allowed_refs: set[str]) -> dict[str, Any]:
    value = _parse(text)
    _keys(
        value,
        {
            "schema_version",
            "classification",
            "explanation",
            "supporting_evidence",
            "contradicting_evidence",
            "uncertainties",
            "references",
        },
        {"confidence"},
    )
    if value["schema_version"] != TI_SCHEMA_VERSION:
        raise ValidationFailure("unexpected schema_version")
    if value["classification"] not in CLASSIFICATIONS:
        raise ValidationFailure(f"unknown classification {value['classification']!r}")
    out = {
        "schema_version": TI_SCHEMA_VERSION,
        "classification": value["classification"],
        "explanation": _text(value["explanation"], "explanation", 1200),
        "supporting_evidence": _texts(
            value["supporting_evidence"], "supporting_evidence", items=8, limit=400
        ),
        "contradicting_evidence": _texts(
            value["contradicting_evidence"], "contradicting_evidence", items=8, limit=400
        ),
        "uncertainties": _texts(value["uncertainties"], "uncertainties", items=8, limit=400),
        "references": _refs(
            _texts(value["references"], "references", items=20, limit=80),
            allowed_refs,
            "references",
        ),
        "confidence": None,
    }
    confidence = value.get("confidence")
    if confidence is not None:
        if not isinstance(confidence, dict):
            raise ValidationFailure("confidence must be an object")
        _keys(confidence, {"label"}, {"note"})
        if confidence["label"] not in CONFIDENCE_LABELS:
            raise ValidationFailure("unknown confidence label")
        out["confidence"] = {
            "label": confidence["label"],
            "note": _text(confidence.get("note", ""), "confidence.note", 300, allow_empty=True),
            "calibrated": False,  # self-reported by the model; not a probability
        }
    return out


def validate_assistant(text: str, allowed_refs: set[str]) -> dict[str, Any]:
    value = _parse(text)
    _keys(value, {"schema_version", "answer", "references", "unavailable"}, set())
    if value["schema_version"] != ASSISTANT_SCHEMA_VERSION:
        raise ValidationFailure("unexpected schema_version")
    return {
        "schema_version": ASSISTANT_SCHEMA_VERSION,
        "answer": _text(value["answer"], "answer", 6000),
        "references": _refs(
            _texts(value["references"], "references", items=20, limit=80),
            allowed_refs,
            "references",
        ),
        "unavailable": _texts(value["unavailable"], "unavailable", items=10, limit=300),
    }
