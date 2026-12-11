"""Slippage from real fills (never from candles or quotes).

Sign convention: slippage = fill - requested for BUY and requested - fill for SELL, in price
units, so **positive = adverse** and negative = favourable, for both directions and both legs
(a long position enters with a BUY and exits with a SELL; a short the reverse).

A conservative per-side estimate is ``max(0, p-th percentile of the signed slippages)`` of the
leg's fills, and needs ``min_samples`` fills; otherwise it is insufficient (unknown). An
explicit ``SlippageAssumption`` (ESTIMATED) may stand in, always labelled as an estimate.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from johanna.risk.costs.models import (
    FillObservation,
    Leg,
    SlippageAssumption,
    SlippageSample,
    Status,
)
from johanna.risk.costs.spread import InsufficientEvidence, percentile


def statistics(fills: Sequence[FillObservation], p: Decimal | int | str = 95) -> dict:
    values = [f.slippage for f in fills]
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "mean": sum(values, Decimal(0)) / len(values),
        "median": percentile(values, 50),
        f"p{p}_adverse": percentile(values, p),
        "adverse_count": sum(1 for v in values if v > 0),
        "favourable_count": sum(1 for v in values if v < 0),
        "zero_count": sum(1 for v in values if v == 0),
        "max_adverse": max(values),
        "max_favourable": min(values),
        "unit": "price (positive = adverse)",
    }


def by_session(fills: Sequence[FillObservation], p: Decimal | int | str = 95) -> dict:
    groups: dict[str, list[FillObservation]] = {}
    for f in fills:
        groups.setdefault(f.session or "unlabelled", []).append(f)
    return {k: statistics(v, p) for k, v in sorted(groups.items())}


@dataclass(frozen=True)
class SlippageEstimate:
    per_side_price: Decimal
    status: Status
    method: str
    evidence_ids: tuple[str, ...]
    sample_size: int | None
    warnings: tuple[str, ...]


def estimate(
    chosen: Sequence[SlippageSample | SlippageAssumption],
    leg: Leg,
    p: Decimal | int | str,
    min_samples: int,
) -> SlippageEstimate:
    if len(chosen) == 1 and isinstance(chosen[0], SlippageAssumption):
        a = chosen[0]
        return SlippageEstimate(
            a.per_side_price,
            Status.ESTIMATED,
            f"assumption: {a.provenance.estimation_method}",
            (a.evidence_id,),
            None,
            ("estimated slippage (no fills observed)",),
        )
    samples = [s for s in chosen if isinstance(s, SlippageSample)]
    if len(samples) != len(chosen):
        raise InsufficientEvidence("slippage samples and assumptions cannot be mixed")
    fills = [f for s in samples for f in s.fills if f.leg == leg]
    if len(fills) < min_samples:
        raise InsufficientEvidence(
            f"{len(fills)} {leg.value.lower()} fills observed; {min_samples} required"
        )
    value = max(Decimal(0), percentile([f.slippage for f in fills], p))
    return SlippageEstimate(
        value,
        Status.OBSERVED,
        f"max(0, p{p} nearest-rank of {len(fills)} {leg.value.lower()} fills)",
        tuple(s.evidence_id for s in samples),
        len(fills),
        (),
    )


def combinable(record) -> object:
    return "fills" if isinstance(record, SlippageSample) else ("assumption", record.evidence_id)
