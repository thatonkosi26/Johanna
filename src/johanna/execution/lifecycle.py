"""The manual-order decision and execution status model (Risk Engine programme, 2026-12-10).

One vocabulary from the Risk Engine's verdict to the reconciled broker position. Each status
has one meaning, and the valid transitions are listed. The Risk Engine's own statuses
(``APPROVED_FOR_MANUAL_REVIEW``, ``REJECTED``, ``UNVERIFIED``) and the ledger states keep their
meanings; this module only *maps* them (no existing status is redefined).

Key distinctions (each step is a separate fact, never inferred from the previous one):
risk approval is not user confirmation; confirmation is not broker acceptance; an
acknowledgement is not execution; execution is not reconciliation.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

STATUSES: dict[str, str] = {
    "REJECTED": "The Risk Engine rejected the order: a rule failed. It cannot be confirmed.",
    "BLOCKED": "A required condition could not be verified (missing data, an open owner "
    "decision, unverified costs, a guardrail or event window). It cannot be confirmed.",
    "REQUIRES_REVIEW": "The requested volume is above the permitted maximum. The lower "
    "permitted volume is offered as a separate order that must itself be validated.",
    "APPROVED_FOR_MANUAL_REVIEW": "The Risk Engine approved the exact order for a human to "
    "review. This does not mean it can be submitted.",
    "APPROVED_FOR_CONFIRMATION": "Approved, the user holds the permission, and a single-use "
    "confirmation bound to this exact order, account and market state was issued.",
    "SUBMISSION_PENDING": "Confirmed and re-validated; recorded in the ledger before any broker "
    "contact. Nothing has been sent yet.",
    "SUBMITTED": "Sent to the broker; no answer recorded yet.",
    "PARTIALLY_FILLED": "The broker reported a fill of less than the requested volume.",
    "FILLED": "The broker reported the full requested volume filled.",
    "REJECTED_BY_BROKER": "The broker answered and refused the order (nothing was executed).",
    "UNCERTAIN": "The broker's answer is unknown (timeout, error or unrecognised answer). It is "
    "never resent; only reconciliation can resolve it.",
    "RECONCILIATION_REQUIRED": "Local and broker state disagree (for example the position is "
    "no longer at the broker). No further action until reconciled.",
    "CLOSED": "The position was confirmed closed at the broker.",
    "NOT_SENT": "Stopped before reaching the broker (gateway blocker or failed preflight).",
    "NOT_EXECUTED": "An uncertain order the broker confirmed does not exist, resolved by the "
    "owner with that evidence.",
}

# Ledger state -> lifecycle status (the ledger keeps its historical state names).
LEDGER_STATUS = {
    "PENDING": "SUBMISSION_PENDING",
    "SENT": "SUBMITTED",
    "UNCERTAIN": "UNCERTAIN",
    "FILLED": "FILLED",
    "PARTIALLY_FILLED": "PARTIALLY_FILLED",
    "REJECTED_BY_BROKER": "REJECTED_BY_BROKER",
    "NOT_SENT": "NOT_SENT",
    "RECONCILIATION_REQUIRED": "RECONCILIATION_REQUIRED",
    "CLOSED": "CLOSED",
    "NOT_EXECUTED": "NOT_EXECUTED",
}

# Valid ledger transitions (enforced by ``ManualOrderLedger.transition``).
LEDGER_TRANSITIONS: dict[str, frozenset[str]] = {
    "PENDING": frozenset({"SENT", "NOT_SENT"}),
    "SENT": frozenset({"FILLED", "PARTIALLY_FILLED", "REJECTED_BY_BROKER", "UNCERTAIN"}),
    "UNCERTAIN": frozenset({"FILLED", "PARTIALLY_FILLED", "NOT_EXECUTED"}),
    "FILLED": frozenset({"CLOSED", "RECONCILIATION_REQUIRED"}),
    "PARTIALLY_FILLED": frozenset({"CLOSED", "RECONCILIATION_REQUIRED"}),
    "RECONCILIATION_REQUIRED": frozenset({"FILLED", "PARTIALLY_FILLED", "CLOSED"}),
    "REJECTED_BY_BROKER": frozenset(),
    "NOT_SENT": frozenset(),
    "CLOSED": frozenset(),
    "NOT_EXECUTED": frozenset(),
}
# States whose true broker exposure is not established: new submissions are blocked.
UNRESOLVED = frozenset({"PENDING", "SENT", "UNCERTAIN", "RECONCILIATION_REQUIRED"})


def risk_status(result: Mapping[str, Any] | None) -> str:
    """The lifecycle status of a Risk Engine verdict (before any confirmation)."""
    status = (result or {}).get("status")
    if status == "APPROVED_FOR_MANUAL_REVIEW":
        return "APPROVED_FOR_MANUAL_REVIEW"
    if status == "REJECTED":
        reasons = (result or {}).get("rejection_reasons") or []
        ids = {(r.get("area"), r.get("id")) for r in reasons}
        if ids == {("manual", "permitted_volume")} and not (result or {}).get("unverified"):
            return "REQUIRES_REVIEW"
        return "REJECTED"
    return "BLOCKED"  # UNVERIFIED, malformed or missing: never approved


def ledger_status(record: Mapping[str, Any] | None) -> str | None:
    if not record:
        return None
    return LEDGER_STATUS.get(str(record.get("state")))


def describe() -> list[dict[str, Any]]:
    """The status model for the UI and the documentation."""
    return [
        {
            "status": name,
            "meaning": meaning,
            "next": sorted(
                {
                    LEDGER_STATUS[t]
                    for s, ts in LEDGER_TRANSITIONS.items()
                    if LEDGER_STATUS[s] == name
                    for t in ts
                }
            ),
        }  # fmt: skip
        for name, meaning in STATUSES.items()
    ]
