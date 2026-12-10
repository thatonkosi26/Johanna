"""Per-instrument cost-evidence report (research; explicit evaluation time, no clock).

Status rules (``instrument_report``):

- ``COST_EVIDENCE_INVALID``: the evidence contradicts itself for a required category (a
  conflict), or the instrument specification is present but not usable;
- ``COST_EVIDENCE_COMPLETE``: specification, spread, commission, swap and slippage are all
  usable and none is estimated (conversion is reported separately: it is needed only when a
  cost currency differs from the account currency);
- ``COST_EVIDENCE_PARTIAL``: some of them are usable, or all are but some are estimated;
- ``COST_EVIDENCE_INCOMPLETE``: none is usable.

A calculator returning a number never makes the evidence complete by itself.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from johanna.risk.costs import commission as commission_mod
from johanna.risk.costs import slippage as slippage_mod
from johanna.risk.costs import spread as spread_mod
from johanna.risk.costs.calculator import CostEstimate
from johanna.risk.costs.models import (
    Category,
    CommissionTerms,
    ConversionRate,
    Evidence,
    InstrumentSpec,
    SlippageAssumption,
    SlippageSample,
    SpreadAssumption,
    SpreadSample,
    Status,
    SwapTerms,
    to_jsonable,
)
from johanna.risk.costs.validation import SelectionState, ValidityPolicy, select

REQUIRED = (
    Category.INSTRUMENT,
    Category.SPREAD,
    Category.COMMISSION,
    Category.SWAP,
    Category.SLIPPAGE,
)


def instrument_report(
    broker_symbol: str,
    evidence: Sequence[Evidence],
    *,
    at: datetime,
    policy: ValidityPolicy,
    account_type: str | None = None,
    spread_percentile: Decimal | int | str = 95,
    estimates: Sequence[CostEstimate] = (),
) -> dict[str, Any]:
    mine = [e for e in evidence if e.provenance.broker_symbol == broker_symbol]
    rates = [e for e in evidence if isinstance(e, ConversionRate)]
    spec_sel = select(
        [e for e in mine if isinstance(e, InstrumentSpec)],
        at=at,
        policy=policy,
        account_type=account_type,
    )
    spec = spec_sel.chosen[0] if spec_sel.state == SelectionState.SELECTED else None
    categories = {
        Category.INSTRUMENT: spec_sel,
        Category.SPREAD: select(
            [e for e in mine if isinstance(e, SpreadSample | SpreadAssumption)],
            at=at,
            policy=policy,
            account_type=account_type,
            combinable=spread_mod.combinable,
        ),
        Category.COMMISSION: select(
            [e for e in mine if isinstance(e, CommissionTerms)],
            at=at,
            policy=policy,
            account_type=account_type,
            spec=spec,
            check=commission_mod.check,
        ),
        Category.SWAP: select(
            [e for e in mine if isinstance(e, SwapTerms)],
            at=at,
            policy=policy,
            account_type=account_type,
        ),
        Category.SLIPPAGE: select(
            [e for e in mine if isinstance(e, SlippageSample | SlippageAssumption)],
            at=at,
            policy=policy,
            account_type=account_type,
            combinable=slippage_mod.combinable,
        ),
    }
    sections: dict[str, Any] = {}
    usable, estimated, conflicts = [], [], []
    for category, sel in categories.items():
        entry = {
            "state": sel.state.value,
            "status": sel.status.value if sel.status else None,
            "evidence_ids": [r.evidence_id for r in sel.chosen],
            "reasons": list(sel.reasons),
            "assessments": [a.describe() for a in sel.assessments],
        }
        if sel.state == SelectionState.SELECTED:
            usable.append(category)
            if sel.status == Status.ESTIMATED:
                estimated.append(category)
        elif sel.state == SelectionState.CONFLICT:
            conflicts.append(category)
        sections[category.value] = entry
    _details(sections, categories, spec, spread_percentile)
    spec_invalid = bool(spec_sel.assessments) and spec_sel.state == SelectionState.NOT_USABLE
    if conflicts or any(a.effective == Status.INVALID for a in spec_sel.assessments):
        status = "COST_EVIDENCE_INVALID"
    elif len(usable) == len(REQUIRED) and not estimated:
        status = "COST_EVIDENCE_COMPLETE"
    elif usable:
        status = "COST_EVIDENCE_PARTIAL"
    else:
        status = "COST_EVIDENCE_INCOMPLETE"
    dates = [e.provenance.observed_at for e in mine]
    return {
        "broker_symbol": broker_symbol,
        "price_family": mine[0].provenance.price_family if mine else None,
        "evaluated_at": at.isoformat(),
        "status": status,
        "context": sorted(
            {
                (e.provenance.broker, e.provenance.server or "-", e.provenance.account_type or "-")
                for e in mine
            }
        ),
        "usable_categories": [c.value for c in usable],
        "estimated_categories": [c.value for c in estimated],
        "missing_or_unusable": [c.value for c in REQUIRED if c not in usable],
        "conflicts": [c.value for c in conflicts],
        "specification_present_but_unusable": spec_invalid,
        "conversion_rates": [
            {
                "evidence_id": r.evidence_id,
                "pair": f"{r.base}/{r.quote}",
                "observed_at": r.provenance.observed_at.isoformat(),
                "status": r.provenance.status.value,
            }
            for r in rates
        ],
        "sections": sections,
        "estimated_round_trips": [e.describe() for e in estimates],
        "last_evidence_update": max(dates).isoformat() if dates else None,
        "limitations": [
            "values are only as good as the supplied evidence; nothing here is broker-verified "
            "unless a VERIFIED record says so",
            "holiday rollover rescheduling is not modelled",
            "slippage is measured from supplied fills only, never inferred from candles",
        ],
    }


def _details(sections, categories, spec, p) -> None:
    sel = categories[Category.SPREAD]
    samples = [r for r in sel.chosen if isinstance(r, SpreadSample)]
    if samples:
        try:
            sections["SPREAD"]["distribution"] = to_jsonable(spread_mod.distribution(samples, spec))
            sections["SPREAD"]["by_hour"] = to_jsonable(spread_mod.by_group(samples, spec, "hour"))
            sections["SPREAD"]["by_session"] = to_jsonable(
                spread_mod.by_group(samples, spec, "session")
            )
        except spread_mod.InsufficientEvidence as exc:
            sections["SPREAD"]["distribution_unavailable"] = str(exc)
    sel = categories[Category.SLIPPAGE]
    fills = [f for r in sel.chosen if isinstance(r, SlippageSample) for f in r.fills]
    if fills:
        sections["SLIPPAGE"]["statistics"] = to_jsonable(slippage_mod.statistics(fills, p))
        sections["SLIPPAGE"]["by_session"] = to_jsonable(slippage_mod.by_session(fills, p))
    sel = categories[Category.COMMISSION]
    if sel.chosen:
        sections["COMMISSION"]["convention"] = commission_mod.describe(sel.chosen[0])
    sel = categories[Category.SWAP]
    if sel.chosen:
        t = sel.chosen[0]
        sections["SWAP"]["terms"] = to_jsonable(
            {
                "mode": t.mode,
                "long_rate": t.long_rate,
                "short_rate": t.short_rate,
                "triple_weekday": t.triple_weekday,
                "kind": t.kind,
            }
        )
    spec_sel = categories[Category.INSTRUMENT]
    if spec_sel.chosen:
        s = spec_sel.chosen[0]
        sections["INSTRUMENT"]["specification"] = to_jsonable(
            {k: getattr(s, k) for k in ("contract_size", "digits", "point", "tick_size",
                                         "volume_min", "volume_step", "volume_max",
                                         "base_currency", "quote_currency", "profit_currency")}
        )  # fmt: skip


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# Cost evidence: {report['broker_symbol']}",
        "",
        f"**Status:** `{report['status']}` · evaluated at {report['evaluated_at']} · "
        f"last evidence update {report['last_evidence_update']}",
        "",
        "| Category | State | Status | Evidence | Reasons |",
        "|---|---|---|---|---|",
    ]
    for name, s in report["sections"].items():
        lines.append(
            f"| {name} | {s['state']} | {s['status'] or '-'} | "
            f"{', '.join(s['evidence_ids']) or '-'} | {'; '.join(s['reasons']) or '-'} |"
        )
    lines += [
        "",
        f"Missing or unusable: {', '.join(report['missing_or_unusable']) or 'none'}. "
        f"Estimated: {', '.join(report['estimated_categories']) or 'none'}. "
        f"Conflicts: {', '.join(report['conflicts']) or 'none'}.",
        "",
        "Limitations: " + " ".join(report["limitations"]),
    ]
    return "\n".join(lines) + "\n"
