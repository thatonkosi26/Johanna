"""D16: the single production cost-gate pathway between verified evidence and the Risk Engine.

There is exactly **one** source of cost terms for the Risk Engine, and it already existed:

    research evidence (``costs/``, collector captures)
        --costs.admission.admit()-->  cost_evidence.CostComponent (PROVISIONAL, never VERIFIED)
        --CostPolicyRegistry.record_evidence()-->  journal (append-only v5/v6 tables)
        --the user's APPROVED decision (converted value typed back)-->
        --ProductionCostGate.snapshot()-->  CostTerms  -->  RiskInputs.costs  -->  Risk Engine

This module is the last step only. It approves nothing and is not a second gate: the Risk
Engine's own ``cost_evidence`` checks (status, instrument scope, broker-terms fingerprint, lot
size, effective date, 30-day expiry, unit conversion) still decide every proposal. A missing,
uninstalled or unreadable registry, conflicting approvals or synthetic evidence give *no* terms
for the affected costs -- never zero -- so those proposals stay UNVERIFIED.

Spread and swap are never recorded: the engine reads both live (spread inside the price
distances exactly once; the live MT5 swap rate with an approved holding period).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any

from johanna.risk.cost_evidence import CostComponent, CostTerms

LOGGER = logging.getLogger("johanna.cost_gate")

GATE_VERSION = 1
SOURCE = "cost_policy_registry"
# Same rule as ``costs.admission.is_synthetic`` (kept here so production never imports costs/).
_SYNTHETIC = re.compile(r"(?i)\b(synthetic|fixture|test[ _-]?only|test data|dummy)\b")


def is_synthetic(*texts: Any) -> bool:
    return any(isinstance(t, str) and _SYNTHETIC.search(t) for t in texts)


def evidence_class(component: CostComponent) -> str:
    return (
        "synthetic"
        if is_synthetic(component.source_reference, component.source_description)
        else "production"
    )


# ====================================================================== the gate
def _component_view(c: CostComponent) -> dict[str, Any]:
    return {
        "component": c.component,
        "instruments": list(c.instruments),
        "value": c.value,
        "currency": c.currency,
        "unit": c.unit,
        "basis": c.basis,
        "lot_units": c.lot_units,
        "source_reference": c.source_reference,
        "source_description": c.source_description,
        "evidence_date": c.evidence_date.isoformat(),
        "approved_at_utc": c.approved_at_utc.isoformat() if c.approved_at_utc else None,
        "expires_utc": c.expires_utc.isoformat() if c.expires_utc else None,
        "evidence_class": evidence_class(c),
    }


def _empty(status: str, reason: str) -> tuple[CostTerms, dict[str, Any]]:
    return CostTerms(), {
        "gate_version": GATE_VERSION,
        "source": SOURCE,
        "status": status,
        "reason": reason,
        "evidence_class": "none",
        "components": [],
        "holding": [],
        "excluded": [],
    }


class ProductionCostGate:
    """Supplies the Risk Engine with the user-approved registry terms (fail-closed).

    ``snapshot()`` returns ``(CostTerms, view)``. Only registry records whose latest decision
    is a current user APPROVED (not rejected, invalidated, superseded or expired) are used;
    the engine then re-checks every one of them. Synthetic evidence is excluded unless the gate
    was built with ``allow_synthetic=True`` (tests only); two approved records for the same cost
    and instrument are a conflict and **both** are excluded."""

    def __init__(
        self,
        registry: Any,
        *,
        ready: Callable[[], bool] | None = None,
        allow_synthetic: bool = False,
    ) -> None:
        self.registry = registry
        self._ready = ready or (lambda: True)
        self.allow_synthetic = allow_synthetic

    def snapshot(self) -> tuple[CostTerms, dict[str, Any]]:
        try:
            if not self._ready():
                return _empty("journal_unavailable", "the journal is not available")
            if not self.registry.installed():
                return _empty("not_installed", "the cost-policy registry is not installed")
            approved, holding = self.registry.approved_records()
        except Exception as exc:  # unreadable registry: no terms, never zero
            LOGGER.warning("cost gate: registry unreadable (%s)", type(exc).__name__)
            return _empty("registry_error", f"registry unreadable: {type(exc).__name__}")
        excluded: list[dict[str, Any]] = []
        kept: list[CostComponent] = []
        for c in approved:
            if evidence_class(c) == "synthetic" and not self.allow_synthetic:
                excluded.append(
                    {
                        **_component_view(c),
                        "code": "SYNTHETIC_EVIDENCE",
                        "reason": "synthetic evidence is never production evidence",
                    }
                )
            else:
                kept.append(c)
        cover: dict[tuple[str, str], list[CostComponent]] = {}
        for c in kept:
            for symbol in c.instruments:
                cover.setdefault((c.component, symbol), []).append(c)
        conflicted = {id(c) for group in cover.values() if len(group) > 1 for c in group}
        for c in kept:
            if id(c) in conflicted:
                excluded.append(
                    {
                        **_component_view(c),
                        "code": "CONFLICTING_APPROVALS",
                        "reason": f"more than one approved {c.component} record covers the "
                        "same instrument: neither is used",
                    }
                )
        components = tuple(c for c in kept if id(c) not in conflicted)
        by_timeframe: dict[str, list[Any]] = {}
        for h in holding:
            by_timeframe.setdefault(h.timeframe, []).append(h)
        for timeframe, group in by_timeframe.items():
            if len(group) > 1:  # never pick one silently: neither is used
                excluded.extend(
                    {
                        "component": "holding",
                        "instruments": [],
                        "timeframe": timeframe,
                        "max_hours": h.max_hours,
                        "code": "CONFLICTING_APPROVALS",
                        "reason": f"more than one approved {timeframe} holding period: "
                        "neither is used",
                    }
                    for h in group
                )
        terms = CostTerms(
            components=components,
            holding={tf: group[0] for tf, group in by_timeframe.items() if len(group) == 1},
        )
        classes = {evidence_class(c) for c in components}
        klass = (
            "none"
            if not components and not terms.holding
            else "synthetic"
            if "synthetic" in classes
            else "production"
        )
        return terms, {
            "gate_version": GATE_VERSION,
            "source": SOURCE,
            "status": "configured" if terms.configured else "no_approved_terms",
            "reason": None
            if terms.configured
            else "no current user-approved commission, slippage or holding record",
            "evidence_class": klass,
            "components": [_component_view(c) for c in components],
            "holding": [
                {
                    "timeframe": h.timeframe,
                    "max_hours": h.max_hours,
                    "policy_version": h.policy_version,
                    "approved_at_utc": h.approved_at_utc.isoformat() if h.approved_at_utc else None,
                }
                for h in terms.holding.values()
            ],
            "excluded": excluded,
        }


def static_view(terms: CostTerms) -> dict[str, Any]:
    """The source view for terms passed in directly (tests and the empty default)."""
    classes = {evidence_class(c) for c in terms.components}
    return {
        "gate_version": GATE_VERSION,
        "source": "static",
        "status": "configured" if terms.configured else "no_approved_terms",
        "reason": None if terms.configured else "no cost terms supplied",
        "evidence_class": "none"
        if not terms.configured
        else "synthetic"
        if "synthetic" in classes
        else "unclassified"
        if not terms.components
        else "production",
        "components": [_component_view(c) for c in terms.components],
        "holding": [
            {"timeframe": h.timeframe, "max_hours": h.max_hours} for h in terms.holding.values()
        ],
        "excluded": [],
    }
