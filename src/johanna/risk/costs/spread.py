"""Spread evidence: distributions, session comparisons, widening and conservative estimates.

Conventions:
- spread in **price units** = ask - bid (``BID_ASK``) or points x point (``MT5_BAR_SPREAD_POINTS``;
  the MT5 bar ``SPREAD`` field is the *minimum* spread of the bar in points: it is used only as
  labelled, low-quality evidence and only with a verified point size, never as a verified cost);
- points = price / point; pips = price / pip size (only for 5- and 3-digit quotes);
- cost of one leg relative to the mid price = half the spread x contract size x lots, in the
  profit currency. A round trip at one constant spread therefore costs one full spread.
- percentiles use the nearest-rank method on exact Decimals (deterministic, no interpolation).

Timestamps are never converted: when the timestamp basis is not ``UTC_VERIFIED`` the hour
grouping is labelled as the source's (unverified) clock hour.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from johanna.risk.costs.models import (
    InstrumentSpec,
    SpreadAssumption,
    SpreadObservation,
    SpreadQuoteKind,
    SpreadSample,
    Status,
    TimestampBasis,
)


class InsufficientEvidence(ValueError):
    """The evidence exists but cannot support the requested estimate."""


def percentile(values: Sequence[Decimal], p: Decimal | int | str) -> Decimal:
    """Nearest-rank percentile (0 < p <= 100) of exact values."""
    p = Decimal(p)
    if not values:
        raise InsufficientEvidence("no values")
    if not 0 < p <= 100:
        raise ValueError("percentile must be in (0, 100]")
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]


def observation_spread(o: SpreadObservation, spec: InstrumentSpec | None) -> Decimal:
    if o.bid is not None:
        return o.ask - o.bid
    if spec is None:
        raise InsufficientEvidence("a points spread needs a verified instrument point size")
    return o.spread_points * spec.point


def to_points(price: Decimal, spec: InstrumentSpec) -> Decimal:
    return price / spec.point


def to_pips(price: Decimal, spec: InstrumentSpec) -> Decimal | None:
    pip = spec.pip_size
    return None if pip is None else price / pip


def _spreads(samples: Iterable[SpreadSample], spec: InstrumentSpec | None) -> list[tuple]:
    return [(o, observation_spread(o, spec)) for s in samples for o in s.observations]


def summarise(values: Sequence[Decimal], spec: InstrumentSpec | None) -> dict:
    if not values:
        return {"n": 0}
    out = {
        "n": len(values),
        "min": min(values),
        "p50": percentile(values, 50),
        "p75": percentile(values, 75),
        "p90": percentile(values, 90),
        "p95": percentile(values, 95),
        "max": max(values),
        "mean": sum(values, Decimal(0)) / len(values),
        "unit": "price",
    }
    if spec is not None:
        out["p50_points"] = to_points(out["p50"], spec)
        out["p95_points"] = to_points(out["p95"], spec)
        pips = to_pips(out["p95"], spec)
        out["p95_pips"] = pips
    return out


def distribution(samples: Sequence[SpreadSample], spec: InstrumentSpec | None) -> dict:
    """Overall distribution of the spreads in ``samples`` (price units)."""
    pairs = _spreads(samples, spec)
    return summarise([v for _, v in pairs], spec)


def _basis(samples: Sequence[SpreadSample]) -> TimestampBasis:
    bases = {s.provenance.timestamp_basis for s in samples}
    return bases.pop() if len(bases) == 1 else TimestampBasis.UNKNOWN


def by_group(samples: Sequence[SpreadSample], spec: InstrumentSpec | None, key: str) -> dict:
    """Distribution per ``key``: ``hour`` (hour of the recorded timestamp) or ``session``
    (label supplied with the data). Hours are labelled with the timestamp basis."""
    if key not in ("hour", "session"):
        raise ValueError("group key must be 'hour' or 'session'")
    groups: dict[str, list[Decimal]] = {}
    for o, value in _spreads(samples, spec):
        label = f"{o.at.hour:02d}" if key == "hour" else (o.session or "unlabelled")
        groups.setdefault(label, []).append(value)
    basis = _basis(samples)
    return {
        "key": key,
        "timestamp_basis": basis.value,
        "warning": None
        if key == "session" or basis == TimestampBasis.UTC_VERIFIED
        else "hours are the source's recorded clock hours; the time zone is not verified "
        "and nothing was converted",
        "groups": {k: summarise(v, spec) for k, v in sorted(groups.items())},
    }


def widening(
    samples: Sequence[SpreadSample],
    spec: InstrumentSpec | None,
    windows: Mapping[str, tuple[datetime, datetime]],
    p: Decimal | int | str = 50,
) -> dict:
    """Compare the ``p`` percentile inside each window (e.g. around a market closure) with the
    observations outside every window. Ratio > 1 = wider spreads inside the window."""
    pairs = _spreads(samples, spec)
    inside_any = set()
    result = {}
    for label, (start, end) in windows.items():
        inside = [i for i, (o, _) in enumerate(pairs) if start <= o.at < end]
        inside_any.update(inside)
        result[label] = [pairs[i][1] for i in inside]
    outside = [v for i, (_, v) in enumerate(pairs) if i not in inside_any]
    if not outside:
        raise InsufficientEvidence("no observations outside the windows to compare with")
    base = percentile(outside, p)
    return {
        "percentile": str(p),
        "outside": {"n": len(outside), "value": base},
        "windows": {
            label: {
                "n": len(values),
                "value": percentile(values, p) if values else None,
                "ratio_to_outside": (percentile(values, p) / base) if values and base else None,
            }
            for label, values in result.items()
        },
    }


@dataclass(frozen=True)
class SpreadEstimate:
    spread_price: Decimal  # full spread, price units
    status: Status  # OBSERVED (samples) or ESTIMATED (assumption)
    method: str
    evidence_ids: tuple[str, ...]
    sample_size: int | None
    warnings: tuple[str, ...]


def estimate(
    chosen: Sequence[SpreadSample | SpreadAssumption],
    spec: InstrumentSpec | None,
    p: Decimal | int | str,
    min_samples: int,
) -> SpreadEstimate:
    """A conservative spread from the selected evidence: the ``p`` percentile of the observed
    spreads (needs ``min_samples``), or an explicit ESTIMATED assumption."""
    if len(chosen) == 1 and isinstance(chosen[0], SpreadAssumption):
        a = chosen[0]
        return SpreadEstimate(
            a.spread_price,
            Status.ESTIMATED,
            f"assumption: {a.provenance.estimation_method}",
            (a.evidence_id,),
            None,
            ("estimated spread (not observed)",),
        )
    samples = [s for s in chosen if isinstance(s, SpreadSample)]
    if len(samples) != len(chosen):
        raise InsufficientEvidence("spread samples and assumptions cannot be mixed")
    values = [v for _, v in _spreads(samples, spec)]
    if len(values) < min_samples:
        raise InsufficientEvidence(f"{len(values)} spread observations; {min_samples} required")
    warnings = []
    if any(s.quote_kind == SpreadQuoteKind.MT5_BAR_SPREAD_POINTS for s in samples):
        warnings.append("includes MT5 bar spread values (bar minimum, not executable quotes)")
    if any(s.scope.value == "CURRENT" for s in samples):
        warnings.append("current quotes: they do not describe historical spreads")
    if _basis(samples) != TimestampBasis.UTC_VERIFIED:
        warnings.append("observation timestamps are not verified UTC")
    return SpreadEstimate(
        percentile(values, p),
        Status.OBSERVED,
        f"p{p} (nearest rank) of {len(values)} observed spreads",
        tuple(s.evidence_id for s in samples),
        len(values),
        tuple(warnings),
    )


def leg_cost(spread_price: Decimal, volume: Decimal, spec: InstrumentSpec) -> Decimal:
    """Cost of one execution leg relative to mid: spread / 2 x contract size x lots (profit
    currency)."""
    return spread_price / 2 * spec.contract_size * volume


def combinable(record) -> object:
    """Samples combine only with samples of the same kind, scope and timestamp basis."""
    if isinstance(record, SpreadSample):
        return (record.quote_kind, record.scope, record.provenance.timestamp_basis)
    return ("assumption", record.evidence_id)
