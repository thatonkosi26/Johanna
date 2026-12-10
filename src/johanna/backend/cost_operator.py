"""M-7 operator tool: record, inspect and approve trading-cost evidence (2026-12-10).

The operator-facing layer over the existing cost-policy registry (``risk/cost_policy.py``,
journal tables ``cost_policy_record`` / ``cost_policy_decision``; append-only, audited). It
adds nothing to the production cost pathway itself:

    owner records evidence here  --CostPolicyRegistry.record_evidence()-->  RECORDED
    owner approves (exact converted value typed back)  --decide()-->        APPROVED (30 days)
    ProductionCostGate.snapshot() --> CostTerms --> Risk Engine (re-checks everything)

Rules this service keeps:

- Recording is never approval. Evidence is stored PROVISIONAL (assumptions, documented claims)
  or UNVERIFIED; only the owner's explicit APPROVED decision, with the converted value typed
  back, lets a value reach the Risk Engine, and only for 30 days (renewal = a new approval).
- Every record carries its evidence class (broker document, raw observation, documented
  claim, assumption), its source and its capture/evidence date, shown before approval.
- Nothing is pre-approved, nothing is invented: the catalogue below lists the evidence already
  in the project with its real status and timestamps; "record this" templates only pre-fill the
  recording form for the owner.
- Spread, swap, instrument specifications and conversion are never recorded (the Risk Engine
  reads them live from MT5); they appear in the catalogue as reference evidence only.
- Missing costs are never zero: with no approved record the gate supplies no terms and every
  proposal stays UNVERIFIED.

This module does not import ``johanna.risk.costs`` (research package; see
``tests/test_costs_integration.py``).
"""

from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from johanna.risk.cost_evidence import (
    ACCOUNT_TYPE,
    MAX_EVIDENCE_AGE,
    SUPPORTED_INSTRUMENTS,
    CostComponent,
)
from johanna.risk.cost_policy import confirmation_value, live_broker_terms

# Evidence classes, in order of strength. Shown on every record and in every approval.
LOGGER = logging.getLogger("johanna.cost_operator")

EVIDENCE_CLASSES = {
    "broker_document": "Official broker document (verbatim and dated)",
    "raw_observation": "Raw observation from the broker platform",
    "documented_claim": "Documented claim (reported, not an official dated statement)",
    "assumption": "Assumption (a modelling choice, not an observation)",
}
_CLASS_TAG = {k: f"[{k.upper()}] " for k in EVIDENCE_CLASSES}
_TAG = re.compile(r"^\[(BROKER_DOCUMENT|RAW_OBSERVATION|DOCUMENTED_CLAIM|ASSUMPTION)\] ")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?(\.\d+)?(Z|[+-]\d{2}:\d{2})?)?$")
_RECORD_ID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")

# The evidence already held by the project (docs/plans/2026-12-10_M6_M7_EVIDENCE_REPORT.md).
# Timestamps are the original capture times; nothing here is a production record.
CATALOGUE: tuple[dict[str, Any], ...] = (
    {
        "id": "account-type",
        "topic": "Account type (M-6)",
        "class": "documented_claim",
        "value": "Exness Standard Cent, account currency USC",
        "observed": "Owner statement, 2026-12-10; MT5 indicators in both captures",
        "source": "Owner; artifacts/mt5-cost-evidence (2026-12-05, 2026-12-07)",
        "status": "Owner-stated and consistent with all three MT5 indicators (USC, cent unit "
        "from tick values, c-suffix symbols). MT5 has no account-type field, so the captures "
        "record INDICATED_NOT_CONCLUSIVE. No Exness-issued document is stored.",
        "production": "The owner confirms M-6 on the Manual Order Risk Policy page.",
    },
    {
        "id": "commission",
        "topic": "Commission (Standard Cent)",
        "class": "documented_claim",
        "value": "Reported: no commission",
        "observed": "Project record 2026-12-09 (autonomous baseline plan)",
        "source": "docs/plans/2026-12-09_AUTONOMOUS_LIVE_TRADING_BASELINE_PLAN.md",
        "status": "Reported, not an official dated Exness statement. Both captures record "
        "commission UNVERIFIED (the Exness Help Centre refuses automated retrieval; MT5 "
        "publishes no rate). No Standard-account terms were borrowed.",
        "production": "Recordable as a documented claim (0 USC per lot). It reaches the Risk "
        "Engine only if the owner approves it knowing it is not an official statement.",
        "template": {
            "kind": "commission",
            "evidence_class": "documented_claim",
            "value": 0,
            "currency": "USC",
            "unit": "amount_per_lot",
            "basis": "round_trip",
            "lot_units": 1000,
            "instruments": list(SUPPORTED_INSTRUMENTS),
            "evidence_date": "2026-12-09",
            "source_reference": "docs/plans/2026-12-09_AUTONOMOUS_LIVE_TRADING_BASELINE_PLAN.md",
            "source_description": "Standard Cent is understood to charge no commission "
            "(project record; no official dated Exness statement is held).",
        },
    },
    {
        "id": "slippage",
        "topic": "Slippage",
        "class": "assumption",
        "value": "1.5 pips adverse per execution (3.0 pips round trip)",
        "observed": "Owner-approved as a provisional research assumption (handover 2026-12-07)",
        "source": "docs/CLAUDE_HANDOVER_2026-12-07.md §4; ledger L9",
        "status": "Provisional research assumption. Not an observed fill statistic and not "
        "a production cost.",
        "production": "Recordable as an assumption (1.5 pips per side). Stays provisional "
        "until the owner approves it explicitly.",
        "template": {
            "kind": "slippage",
            "evidence_class": "assumption",
            "value": 1.5,
            "currency": None,
            "unit": "pips",
            "basis": "per_side",
            "instruments": list(SUPPORTED_INSTRUMENTS),
            "evidence_date": "2026-12-07",
            "source_reference": "docs/CLAUDE_HANDOVER_2026-12-07.md section 4",
            "source_description": "1.5 pips adverse per execution (3.0 pips round trip): "
            "provisional research assumption approved by the owner for research; not an "
            "observed fill statistic.",
        },
    },
    {
        "id": "spread-snapshot",
        "topic": "Spread: individual quotes (5 Dec capture)",
        "class": "raw_observation",
        "value": "EURUSDc 0.6 · GBPUSDc 3.1 · USDJPYc 1.8 pips",
        "observed": "Ticks 2026-12-04 21:58:56–58 UTC (Friday close), captured "
        "2026-12-05 11:15:20 UTC, 13.3 h old",
        "source": "artifacts/mt5-cost-evidence/mt5-cost-evidence-20261205T111520Z.json",
        "status": "STALE single ticks: neither session evidence nor a typical cost.",
        "production": "Not recorded: spread is read live from MT5 on every evaluation.",
    },
    {
        "id": "spread-session-1",
        "topic": "Spread: session evidence (session-1)",
        "class": "raw_observation",
        "value": "EURUSDc 0.6 · GBPUSDc 0.8 · USDJPYc 1.0 pip (constant)",
        "observed": "2026-12-07 00:47–04:47 UTC, 17 passes at 900 s, all OBSERVED",
        "source": "artifacts/mt5-cost-evidence/session-1/mt5-cost-evidence-20261207T004733Z.json",
        "status": "One market-hours session (Asian hours); typical_cost_claim false.",
        "production": "Not recorded: spread is read live from MT5 on every evaluation.",
    },
    {
        "id": "spread-owner",
        "topic": "Spread: owner-reported observations",
        "class": "documented_claim",
        "value": "EURUSDc 0.6 · GBPUSDc 0.8 · USDJPYc 1.1 pips",
        "observed": "Time of observation not recorded in the repository",
        "source": "Owner, 2026-12-10",
        "status": "Separate observations. USDJPYc 1.1 pips is a different moment from "
        "session-1's 1.0 pip; neither corrects the other.",
        "production": "Not recorded: spread is read live from MT5 on every evaluation.",
    },
    {
        "id": "swap",
        "topic": "Swap rates (points per lot per rollover)",
        "class": "raw_observation",
        "value": "EURUSDc −5.8 / 0.0 · GBPUSDc −1.6 / −1.0 · USDJPYc 0.0 / −14.7 "
        "(long / short); triple on Wednesday",
        "observed": "Identical in the 2026-12-05 and 2026-12-07 captures",
        "source": "artifacts/mt5-cost-evidence (both captures); "
        "tests/test_d15_exness_cent_swap.py (22 verified calculations)",
        "status": "Substantiated. The live MT5 rate is authoritative on every evaluation.",
        "production": "Not recorded. Swap-paying directions also need a holding treatment "
        "for M15, which is an open owner decision (no holding-period rule is introduced).",
    },
)


class CostOperatorError(Exception):
    def __init__(self, code: str, status: int, message: str) -> None:
        super().__init__(message)
        self.code, self.status, self.message = code, status, message


def _admin(user: Any) -> None:
    if getattr(user, "role", None) != "ADMINISTRATOR":
        raise CostOperatorError("forbidden", 403, "Only the owner can record or approve costs.")


def _when(text: Any, field: str, now: datetime) -> datetime:
    if not isinstance(text, str) or not _DATE.match(text.strip()):
        raise CostOperatorError("invalid_evidence", 400, f"{field} must be a date (YYYY-MM-DD)")
    value = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    if value > now:
        raise CostOperatorError("invalid_evidence", 400, f"{field} cannot be in the future")
    return value


def evidence_class(record: Mapping[str, Any]) -> str:
    match = _TAG.match(str(record.get("source_description") or ""))
    return match.group(1).lower() if match else "unclassified"


class CostOperatorService:
    """The owner's cost-evidence workflow over the production registry."""

    def __init__(
        self,
        application: Any,
        *,
        audit: Callable[[Any, str, dict], None] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.application = application
        self._audit = audit
        self._clock = clock or (lambda: datetime.now(UTC))

    # ------------------------------------------------------------ helpers
    @property
    def registry(self) -> Any:
        return getattr(self.application, "cost_registry", None)

    def _ready(self) -> bool:
        store = getattr(self.application, "journal_store", None)
        return bool(self.registry is not None and store is not None and store.ready
                    and self.registry.installed())  # fmt: skip

    def _live_terms(self) -> dict[str, str | None]:
        account = getattr(self.application, "account", None)
        try:
            payload = account.instruments() if account is not None else {}
        except Exception:  # noqa: BLE001 - no live terms: recording keeps none
            return {}
        return live_broker_terms(payload) if payload.get("instruments") else {}

    def _record_audit(self, user: Any, action: str, detail: dict) -> None:
        """Required audit: any failure refuses the operation (503) before it takes effect."""
        if self._audit is None:
            raise CostOperatorError("audit_unavailable", 503, "The audit trail is unavailable.")
        try:
            self._audit(user, action, detail)
        except CostOperatorError:
            raise
        except Exception:  # noqa: BLE001 - nothing is written without an audit trail
            raise CostOperatorError(
                "audit_unavailable", 503, "The audit trail could not be written: nothing changed."
            ) from None

    def _outcome_audit(self, user: Any, action: str, detail: dict) -> None:
        """The outcome after the write (the request was already audited, so best effort)."""
        try:
            self._record_audit(user, action, detail)
        except CostOperatorError:
            LOGGER.exception("cost evidence outcome audit failed (%s)", action)

    # ------------------------------------------------------------ read
    def approval_states(self) -> dict[str, Any]:
        """Record kinds and their effective states, without any MT5 read (the setup gate is
        checked on every page). Approval state depends on the decisions only."""
        if not self._ready():
            return {"registry_status": "unavailable", "records": []}
        registry = self.registry.history({})
        return {
            "registry_status": registry.get("status"),
            "records": [
                {"kind": item.get("kind"), "effective_state": item.get("effective_state")}
                for item in registry.get("records", [])
                if item.get("kind") != "holding"
            ],
        }

    def view(self) -> dict[str, Any]:
        now = self._clock()
        live = self._live_terms()
        if not self._ready():
            registry = {"status": "unavailable", "records": []}
        else:
            registry = self.registry.history(live)
        records = []
        for item in registry.get("records", []):
            if item.get("kind") == "holding":
                continue  # holding periods: the M15 decision (not recorded here)
            record = item.get("record") or {}
            approvals = [d for d in item.get("decisions", []) if d["decision"] == "APPROVED"]
            approved = approvals[-1]["decided_utc"] if approvals else None
            expires = None
            if approved:
                at = datetime.fromisoformat(approved.replace("Z", "+00:00"))
                expires = (at + MAX_EVIDENCE_AGE).isoformat().replace("+00:00", "Z")
            try:
                confirm = confirmation_value(item["kind"], record)
            except Exception:  # noqa: BLE001 - not convertible: approval is refused
                confirm = None
            missing_terms = sorted(
                s
                for s in record.get("instruments") or []
                if not (record.get("broker_terms") or {}).get(s)
            )
            records.append(
                {
                    **item,
                    "evidence_class": evidence_class(record),
                    "approved_utc": approved,
                    "expires_utc": expires,
                    "confirm_value": confirm,
                    "missing_broker_terms": missing_terms,
                }
            )
        live_ok = sorted(s for s, v in live.items() if v and s in SUPPORTED_INSTRUMENTS)
        return {
            "registry_status": registry.get("status"),
            "catalogue": list(CATALOGUE),
            "classes": EVIDENCE_CLASSES,
            "records": records,
            "live_terms": live_ok,
            "max_age_days": MAX_EVIDENCE_AGE.days,
            "now_utc": now.isoformat().replace("+00:00", "Z"),
        }

    # ------------------------------------------------------------ record
    def record(self, user: Any, body: Any) -> dict[str, Any]:
        _admin(user)
        if not isinstance(body, Mapping):
            raise CostOperatorError("invalid_evidence", 400, "send the evidence as an object")
        if not self._ready():
            raise CostOperatorError(
                "registry_unavailable", 503, "The cost registry is unavailable (journal)."
            )
        now = self._clock()
        kind = body.get("kind")
        klass = body.get("evidence_class")
        if kind not in ("commission", "slippage"):
            raise CostOperatorError(
                "invalid_evidence",
                400,
                "only commission and slippage are recorded; spread, swap and instrument terms "
                "are read live from MT5",
            )
        if klass not in EVIDENCE_CLASSES:
            raise CostOperatorError(
                "invalid_evidence", 400, f"evidence_class must be one of {list(EVIDENCE_CLASSES)}"
            )
        description = str(body.get("source_description") or "").strip()
        reference = str(body.get("source_reference") or "").strip()
        if len(description) < 10 or not reference:
            raise CostOperatorError(
                "invalid_evidence", 400, "the source and what it states are both required"
            )
        instruments = body.get("instruments")
        if not isinstance(instruments, list) or not instruments:
            raise CostOperatorError("invalid_evidence", 400, "name the instruments it covers")
        evidence_date = _when(body.get("evidence_date"), "evidence_date", now)
        live = self._live_terms()
        terms = {s: live.get(s) for s in instruments}
        try:
            component = CostComponent(
                component=kind,
                value=body.get("value"),
                currency=body.get("currency"),
                unit=body.get("unit"),
                basis=body.get("basis"),
                instruments=tuple(instruments),
                account_type=ACCOUNT_TYPE,
                source_reference=reference,
                source_description=_CLASS_TAG[klass] + description,
                evidence_date=evidence_date,
                effective_utc=now,
                # an assumption or a claim is provisional; raw/broker evidence unverified
                status="PROVISIONAL"
                if klass in ("assumption", "documented_claim")
                else "UNVERIFIED",
                lot_units=body.get("lot_units"),
                broker_terms=terms if all(terms.values()) else None,
            )
        except (TypeError, ValueError) as exc:
            raise CostOperatorError("invalid_evidence", 400, str(exc)) from None
        # 2026-12-10 review: the request is audited BEFORE the registry write, so nothing is
        # recorded without an audit trail; the outcome (with its id) is audited afterwards.
        self._record_audit(
            user,
            "COST_EVIDENCE_RECORD_REQUESTED",
            {"kind": kind, "evidence_class": klass, "value": component.value,
             "unit": component.unit},
        )  # fmt: skip
        record_id = self.registry.record_evidence(
            component, supersedes=body.get("supersedes") or None, actor="user"
        )
        self._outcome_audit(
            user,
            "COST_EVIDENCE_RECORDED",
            {
                "record_id": record_id,
                "kind": kind,
                "evidence_class": klass,
                "value": component.value,
                "unit": component.unit,
            },  # fmt: skip
        )
        return {"recorded": record_id, "broker_terms_attached": component.broker_terms is not None}

    # ------------------------------------------------------------ decide
    def decide(self, user: Any, record_id: str, body: Any) -> dict[str, Any]:
        _admin(user)
        if not isinstance(record_id, str) or not _RECORD_ID.match(record_id):
            raise CostOperatorError("invalid_record", 400, "invalid record id")
        if not isinstance(body, Mapping):
            raise CostOperatorError("invalid_decision", 400, "send the decision as an object")
        if not self._ready():
            raise CostOperatorError(
                "registry_unavailable", 503, "The cost registry is unavailable (journal)."
            )
        decision = body.get("decision")
        reason = str(body.get("reason") or "").strip()
        if decision not in ("APPROVED", "REJECTED", "INVALIDATED"):
            raise CostOperatorError("invalid_decision", 400, "decision must be APPROVED, "
                                    "REJECTED or INVALIDATED")  # fmt: skip
        if len(reason) < 10:
            raise CostOperatorError(
                "invalid_decision", 400, "write a reason of at least 10 characters"
            )
        if decision == "APPROVED" and body.get("acknowledge_provenance") is not True:
            raise CostOperatorError(
                "provenance_not_acknowledged",
                400,
                "confirm that you have reviewed the evidence class, source and date",
            )
        # Audited before it can take effect (an approval is never in force unaudited).
        self._record_audit(
            user,
            "COST_EVIDENCE_DECISION_REQUESTED",
            {"record_id": record_id, "decision": decision},
        )
        try:
            decision_id = self.registry.decide(
                record_id,
                decision,
                reason,
                actor="user",
                confirmed_value=body.get("confirmed_value"),
            )
        except ValueError as exc:
            raise CostOperatorError("decision_refused", 400, str(exc)) from None
        except sqlite3.IntegrityError as exc:  # the journal's append-only rules refused it
            raise CostOperatorError("decision_refused", 409, str(exc)) from None
        self._outcome_audit(
            user,
            "COST_EVIDENCE_DECISION",
            {"record_id": record_id, "decision": decision, "decision_id": decision_id},
        )
        return {"decision": decision_id}
