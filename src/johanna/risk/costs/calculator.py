"""Trade cost calculator: every component separately, totals only when they are complete.

Components (all in the account currency when converted):

    entry_spread, exit_spread, entry_commission, exit_commission, swap,
    entry_slippage, exit_slippage

Each component result says how it was obtained (evidence status VERIFIED / OBSERVED /
ESTIMATED), from which evidence, by what method, and in which currency; or why it is
unavailable (no evidence, unknown, expired, invalid, conflicting, insufficient sample, missing
instrument specification, missing conversion rate).

Fail-closed rules:
- an unavailable component is ``None``, never zero; the total is ``None`` unless every
  component is available in the account currency;
- ``known_subtotal`` (the sum of the available components) is always labelled partial;
- ``completeness``: ``COMPLETE`` (all available, none estimated), ``COMPLETE_WITH_ESTIMATES``
  (all available, some estimated), ``PARTIAL`` (some available), ``UNAVAILABLE``;
- ``net_evaluable`` is true only for ``COMPLETE`` and ``COMPLETE_WITH_ESTIMATES``; a result
  with estimates says so in ``includes_estimates`` and in its components;
- no instrument specification -> nothing that depends on it is calculated;
- the calculation time is an explicit argument (no clock is read).

Swap credits are not counted in the trade's favour unless ``count_swap_credits`` is set; an
excluded credit is reported. Cost in pips and in R needs the total converted to the profit
currency (with rate evidence when currencies differ) and, for R, the stop distance.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from johanna.risk.costs import commission as commission_mod
from johanna.risk.costs import slippage as slippage_mod
from johanna.risk.costs import spread as spread_mod
from johanna.risk.costs import swap as swap_mod
from johanna.risk.costs.conversion import ConversionUnavailable, Converter
from johanna.risk.costs.models import (
    Category,
    CommissionTerms,
    ConversionRate,
    Evidence,
    InstrumentSpec,
    Leg,
    SlippageAssumption,
    SlippageSample,
    SpreadAssumption,
    SpreadSample,
    Status,
    SwapCharge,
    SwapTerms,
    aware,
    currency,
    dec,
    text,
    to_jsonable,
)
from johanna.risk.costs.spread import InsufficientEvidence
from johanna.risk.costs.validation import Selection, SelectionState, ValidityPolicy, select

COMPONENTS = (
    "entry_spread",
    "exit_spread",
    "entry_commission",
    "exit_commission",
    "swap",
    "entry_slippage",
    "exit_slippage",
)


class Direction(StrEnum):
    LONG = "LONG"
    SHORT = "SHORT"


class Completeness(StrEnum):
    COMPLETE = "COMPLETE"
    COMPLETE_WITH_ESTIMATES = "COMPLETE_WITH_ESTIMATES"
    PARTIAL = "PARTIAL"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True)
class ExitLeg:
    at: datetime
    volume: Decimal
    price: Decimal

    def __post_init__(self) -> None:
        aware(self.at, "exit time")
        object.__setattr__(self, "volume", dec(self.volume, "exit volume", zero=False))
        object.__setattr__(self, "price", dec(self.price, "exit price", zero=False))


@dataclass(frozen=True)
class TradeCostRequest:
    broker_symbol: str
    account_currency: str
    direction: Direction
    volume: Decimal  # lots
    entry_at: datetime
    entry_price: Decimal
    exits: tuple[ExitLeg, ...]
    account_type: str | None = None
    stop_distance: Decimal | None = None  # price units, for cost in R
    trade_ref: str | None = None  # links actual swap charges (account statement)

    def __post_init__(self) -> None:
        text(self.broker_symbol, "broker_symbol")
        currency(self.account_currency, "account_currency")
        object.__setattr__(self, "direction", Direction(self.direction))
        object.__setattr__(self, "volume", dec(self.volume, "volume", zero=False))
        aware(self.entry_at, "entry time")
        object.__setattr__(self, "entry_price", dec(self.entry_price, "entry price", zero=False))
        object.__setattr__(self, "exits", tuple(self.exits))
        if not self.exits:
            raise ValueError("a trade needs at least one exit leg")
        if sum((e.volume for e in self.exits), Decimal(0)) != self.volume:
            raise ValueError("exit volumes must add up to the entry volume")
        if any(e.at < self.entry_at for e in self.exits):
            raise ValueError("an exit cannot precede the entry")
        object.__setattr__(
            self,
            "stop_distance",
            dec(self.stop_distance, "stop distance", zero=False, optional=True),
        )
        if self.trade_ref is not None:
            text(self.trade_ref, "trade_ref")


@dataclass(frozen=True)
class CostConfig:
    """Research choices, all explicit (no hidden defaults for percentiles or sample sizes)."""

    validity: ValidityPolicy
    spread_percentile: Decimal
    slippage_percentile: Decimal
    min_spread_samples: int
    min_slippage_samples: int
    count_swap_credits: bool = False
    conversion_side: str = "conservative"

    def __post_init__(self) -> None:
        for name in ("spread_percentile", "slippage_percentile"):
            value = dec(getattr(self, name), name, zero=False)
            if value > 100:
                raise ValueError(f"{name} must be in (0, 100]")
            object.__setattr__(self, name, value)
        for name in ("min_spread_samples", "min_slippage_samples"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")


@dataclass(frozen=True)
class ComponentResult:
    name: str
    available: bool
    amount: Decimal | None  # account currency; None when unavailable
    native_amount: Decimal | None
    native_currency: str | None
    evidence_status: Status | None  # VERIFIED / OBSERVED / ESTIMATED of the inputs used
    evidence_ids: tuple[str, ...]
    method: str
    reasons: tuple[str, ...] = ()  # why unavailable
    warnings: tuple[str, ...] = ()
    conversion: dict[str, Any] | None = None


@dataclass(frozen=True)
class CostEstimate:
    request: TradeCostRequest
    calculated_at: datetime
    currency: str
    components: Mapping[str, ComponentResult]
    total: Decimal | None
    known_subtotal: Decimal
    completeness: Completeness
    net_evaluable: bool
    includes_estimates: bool
    missing: tuple[str, ...]
    estimated: tuple[str, ...]
    total_per_lot: Decimal | None
    total_pips: Decimal | None
    total_r: Decimal | None
    warnings: tuple[str, ...] = field(default_factory=tuple)
    selections: Mapping[str, Any] = field(default_factory=dict)
    instrument_evidence_id: str | None = None  # the specification the calculation used

    @property
    def evidence_ids(self) -> tuple[str, ...]:
        ids = {i for c in self.components.values() for i in c.evidence_ids}
        if self.instrument_evidence_id:
            ids.add(self.instrument_evidence_id)
        return tuple(sorted(ids))

    @property
    def confidence(self) -> str:
        """Lowest evidence status among the components (``NONE`` when incomplete)."""
        if self.completeness in (Completeness.PARTIAL, Completeness.UNAVAILABLE):
            return "NONE (incomplete)"
        statuses = {c.evidence_status for c in self.components.values() if c.evidence_status}
        for status in (Status.ESTIMATED, Status.OBSERVED, Status.VERIFIED):
            if status in statuses:
                return status.value
        return "VERIFIED"  # every component established without evidence (e.g. no rollover)

    def describe(self) -> dict[str, Any]:
        return {
            "broker_symbol": self.request.broker_symbol,
            "calculated_at": self.calculated_at.isoformat(),
            "currency": self.currency,
            "completeness": self.completeness.value,
            "net_evaluable": self.net_evaluable,
            "includes_estimates": self.includes_estimates,
            "confidence": self.confidence,
            "total": to_jsonable(self.total),
            "known_subtotal_partial": to_jsonable(self.known_subtotal),
            "total_per_lot": to_jsonable(self.total_per_lot),
            "total_pips": to_jsonable(self.total_pips),
            "total_r": to_jsonable(self.total_r),
            "missing": list(self.missing),
            "estimated": list(self.estimated),
            "evidence_ids": list(self.evidence_ids),
            "warnings": list(self.warnings),
            "components": {k: to_jsonable(v) for k, v in self.components.items()},
            "selections": self.selections,
        }


def _unavailable(name: str, reasons: Iterable[str], method: str = "") -> ComponentResult:
    return ComponentResult(name, False, None, None, None, None, (), method, tuple(reasons))


def _selection_reasons(sel: Selection, what: str) -> tuple[str, ...]:
    if sel.state == SelectionState.NO_EVIDENCE:
        return (f"no {what} evidence",)
    if sel.state == SelectionState.CONFLICT:
        return tuple(f"{what}: {r}" for r in sel.reasons)
    return tuple(f"{what} evidence not usable: {r}" for r in sel.reasons)


def _describe_selection(sel: Selection) -> dict[str, Any]:
    return {
        "state": sel.state.value,
        "chosen": [r.evidence_id for r in sel.chosen],
        "reasons": list(sel.reasons),
        "assessments": [a.describe() for a in sel.assessments],
    }


def calculate(
    request: TradeCostRequest,
    evidence: Sequence[Evidence],
    config: CostConfig,
    *,
    calculated_at: datetime,
) -> CostEstimate:
    """Estimate the transaction costs of ``request`` from ``evidence`` (see module docstring)."""
    aware(calculated_at, "calculated_at")
    symbol = request.broker_symbol
    mine = [
        e for e in evidence if e.provenance.broker_symbol == symbol or isinstance(e, ConversionRate)
    ]
    converter = Converter(
        [e for e in evidence if isinstance(e, ConversionRate)],
        config.validity,
        config.conversion_side,
    )
    at = request.entry_at
    last_exit = max(e.at for e in request.exits)
    selections: dict[str, Any] = {}
    warnings: list[str] = []

    def pick(category: Category, types: tuple, when: datetime, where=None, **kw) -> Selection:
        pool = [
            e
            for e in mine
            if e.provenance.category == category
            and isinstance(e, types)
            and (where is None or where(e))
        ]
        sel = select(
            pool,
            at=when,
            policy=config.validity,
            account_type=request.account_type,
            account_currency=request.account_currency,
            spec=spec,
            **kw,
        )
        kinds = "/".join(t.__name__ for t in types)
        selections[f"{category.value}:{kinds}@{when.isoformat()}"] = _describe_selection(sel)
        return sel

    spec = None
    spec_sel = pick(Category.INSTRUMENT, (InstrumentSpec,), at)
    spec_reasons: tuple[str, ...] = ()
    if spec_sel.state == SelectionState.SELECTED:
        spec = spec_sel.chosen[0]
        try:
            spec.check_volume(request.volume)
            for i, leg in enumerate(request.exits):
                spec.check_volume(leg.volume, f"exit {i + 1} volume")
        except ValueError as exc:
            spec, spec_reasons = None, (f"instrument specification: {exc}",)
    else:
        spec_reasons = _selection_reasons(spec_sel, "instrument specification")

    def finish(
        name: str,
        parts: Sequence[tuple[Decimal, datetime]],
        cur: str,
        status: Status | None,
        ids: Sequence[str],
        method: str,
        warns: Sequence[str] = (),
    ) -> ComponentResult:
        """Convert each part at its own time into the account currency and sum."""
        native = sum((amount for amount, _ in parts), Decimal(0))
        converted, conversions, rate_ids = Decimal(0), [], []
        for amount, when in parts:
            try:
                conv = converter.convert(amount, cur, request.account_currency, when)
            except ConversionUnavailable as exc:
                return ComponentResult(
                    name,
                    False,
                    None,
                    native,
                    cur,
                    status,
                    tuple(ids),
                    method,
                    (f"conversion {cur}->{request.account_currency}: {exc}",),
                    tuple(warns),
                )
            converted += conv.amount
            conversions.append(to_jsonable(conv.__dict__))
            if conv.evidence_id:
                rate_ids.append(conv.evidence_id)
        return ComponentResult(
            name,
            True,
            converted,
            native,
            cur,
            status,
            tuple(dict.fromkeys([*ids, *rate_ids])),
            method,
            (),
            tuple(warns),
            {"parts": conversions},
        )

    results: dict[str, ComponentResult] = {}

    # ---- spread (entry at entry time, exits at their own times)
    def spread_leg(name: str, legs: Sequence[tuple[datetime, Decimal]]) -> ComponentResult:
        if spec is None:
            return _unavailable(name, spec_reasons)
        parts, ids, warns, status, methods = [], [], [], None, set()
        for when, volume in legs:
            sel = pick(
                Category.SPREAD,
                (SpreadSample, SpreadAssumption),
                when,
                combinable=spread_mod.combinable,
            )
            if sel.state != SelectionState.SELECTED:
                return _unavailable(name, _selection_reasons(sel, "spread"))
            try:
                est = spread_mod.estimate(
                    sel.chosen, spec, config.spread_percentile, config.min_spread_samples
                )
            except InsufficientEvidence as exc:
                return _unavailable(name, (f"spread: {exc}",))
            parts.append((spread_mod.leg_cost(est.spread_price, volume, spec), when))
            ids += list(est.evidence_ids)
            warns += list(est.warnings)
            methods.add(f"half of {est.method} x contract size x lots")
            status = _worst(status, est.status)
        method = "; ".join(sorted(methods))
        ids = list(dict.fromkeys(ids))
        return finish(name, parts, spec.profit_currency, status, ids, method, warns)

    results["entry_spread"] = spread_leg("entry_spread", [(at, request.volume)])
    results["exit_spread"] = spread_leg("exit_spread", [(e.at, e.volume) for e in request.exits])

    # ---- commission
    def commission_leg(
        name: str, legs: Sequence[tuple[datetime, Decimal, Decimal]]
    ) -> ComponentResult:
        if spec is None:
            return _unavailable(name, spec_reasons)
        parts, ids, cur, status, desc = [], [], None, None, ""
        for when, volume, price in legs:
            sel = pick(Category.COMMISSION, (CommissionTerms,), when, check=commission_mod.check)
            if sel.state != SelectionState.SELECTED:
                return _unavailable(name, _selection_reasons(sel, "commission"))
            terms = sel.chosen[0]
            if cur is not None and terms.currency != cur:
                return _unavailable(name, ("commission currency changes between legs",))
            cur = terms.currency
            parts.append((commission_mod.leg_charge(terms, spec, volume, price), when))
            ids.append(terms.evidence_id)
            status = _worst(status, terms.status)
            desc = commission_mod.describe(terms)
        return finish(name, parts, cur, status, list(dict.fromkeys(ids)), desc)

    results["entry_commission"] = commission_leg(
        "entry_commission", [(at, request.volume, request.entry_price)]
    )
    results["exit_commission"] = commission_leg(
        "exit_commission", [(e.at, e.volume, e.price) for e in request.exits]
    )

    # ---- swap
    results["swap"] = _swap(request, spec, spec_reasons, pick, finish, config, warnings)

    # ---- slippage
    def slippage_leg(
        name: str, leg: Leg, legs: Sequence[tuple[datetime, Decimal]]
    ) -> ComponentResult:
        if spec is None:
            return _unavailable(name, spec_reasons)
        parts, ids, status, warns, method = [], [], None, [], ""
        for when, volume in legs:
            sel = pick(
                Category.SLIPPAGE,
                (SlippageSample, SlippageAssumption),
                when,
                combinable=slippage_mod.combinable,
            )
            if sel.state != SelectionState.SELECTED:
                return _unavailable(name, _selection_reasons(sel, "slippage"))
            try:
                est = slippage_mod.estimate(
                    sel.chosen, leg, config.slippage_percentile, config.min_slippage_samples
                )
            except InsufficientEvidence as exc:
                return _unavailable(name, (f"slippage: {exc}",))
            parts.append((est.per_side_price * spec.contract_size * volume, when))
            ids += list(est.evidence_ids)
            warns += list(est.warnings)
            status = _worst(status, est.status)
            method = f"{est.method} x contract size x lots"
        ids = list(dict.fromkeys(ids))
        return finish(name, parts, spec.profit_currency, status, ids, method, warns)

    results["entry_slippage"] = slippage_leg("entry_slippage", Leg.ENTRY, [(at, request.volume)])
    results["exit_slippage"] = slippage_leg(
        "exit_slippage", Leg.EXIT, [(e.at, e.volume) for e in request.exits]
    )

    # ---- totals
    available = [c for c in results.values() if c.available]
    missing = tuple(n for n, c in results.items() if not c.available)
    estimated = tuple(
        n for n, c in results.items() if c.available and c.evidence_status == Status.ESTIMATED
    )
    known = sum((c.amount for c in available), Decimal(0))
    if missing:
        completeness = Completeness.PARTIAL if available else Completeness.UNAVAILABLE
    else:
        completeness = Completeness.COMPLETE_WITH_ESTIMATES if estimated else Completeness.COMPLETE
    complete = not missing
    total = known if complete else None
    per_lot = total / request.volume if total is not None else None
    pips = r_multiple = None
    if total is not None and spec is not None:
        try:
            profit = converter.convert(
                total, request.account_currency, spec.profit_currency, last_exit
            )
            price_equivalent = profit.amount / (spec.contract_size * request.volume)
            pips = spread_mod.to_pips(price_equivalent, spec)
            if pips is None:
                warnings.append(f"pips undefined for {spec.digits}-digit quotes")
            if request.stop_distance is not None:
                r_multiple = price_equivalent / request.stop_distance
        except ConversionUnavailable as exc:
            warnings.append(f"cost in pips/R unavailable: {exc}")
    if not complete:
        warnings.append(
            "costs incomplete: no total; known_subtotal covers only "
            + ", ".join(c.name for c in available)
            if available
            else "costs incomplete: no component available"
        )
    for c in results.values():
        warnings.extend(f"{c.name}: {w}" for w in c.warnings)
    return CostEstimate(
        request=request,
        calculated_at=calculated_at,
        currency=request.account_currency,
        components=results,
        total=total,
        known_subtotal=known,
        completeness=completeness,
        net_evaluable=complete,
        includes_estimates=bool(estimated),
        missing=missing,
        estimated=estimated,
        total_per_lot=per_lot,
        total_pips=pips,
        total_r=r_multiple,
        warnings=tuple(warnings),
        selections=selections,
        instrument_evidence_id=spec.evidence_id if spec is not None else None,
    )


def _worst(current: Status | None, new: Status) -> Status:
    rank = {Status.VERIFIED: 3, Status.OBSERVED: 2, Status.ESTIMATED: 1}
    return new if current is None or rank[new] < rank[current] else current


def _swap(request, spec, spec_reasons, pick, finish, config, warnings) -> ComponentResult:
    name = "swap"
    long = request.direction == Direction.LONG
    last_exit = max(e.at for e in request.exits)
    # actual charge booked for this trade (account statement) takes precedence
    if request.trade_ref is not None:
        sel = pick(
            Category.SWAP,
            (SwapCharge,),
            last_exit,
            where=lambda e: e.trade_ref == request.trade_ref,
        )
        if sel.state == SelectionState.CONFLICT:
            return _unavailable(name, _selection_reasons(sel, "booked swap"))
        if sel.state == SelectionState.SELECTED:
            c = sel.chosen[0]
            cost = -c.amount
            if cost < 0 and not config.count_swap_credits:
                warnings.append(f"swap credit {c.amount} {c.currency} not counted in favour")
                cost = Decimal(0)
            return finish(
                name, [(cost, last_exit)], c.currency, c.status, [c.evidence_id],
                "actual swap booked on the account statement",
            )  # fmt: skip
    # schedule: rollovers per exit leg
    try:
        any_rollover = any(swap_mod.has_rollover(request.entry_at, leg.at) for leg in request.exits)
    except ValueError as exc:
        return _unavailable(name, (f"rollover schedule: {exc}",))
    if not any_rollover:
        return ComponentResult(
            name, True, Decimal(0), Decimal(0), request.account_currency, None, (),
            "no broker rollover in the holding period (holiday rescheduling not modelled)",
            warnings=("zero by the rollover schedule, not by assumption",),
        )  # fmt: skip
    if spec is None:
        return _unavailable(name, spec_reasons)
    sel = pick(Category.SWAP, (SwapTerms,), request.entry_at)
    if sel.state != SelectionState.SELECTED:
        return _unavailable(name, _selection_reasons(sel, "swap"))
    terms = sel.chosen[0]
    try:
        per_lot, cur = swap_mod.per_rollover_per_lot(terms, spec, long)
        signed = Decimal(0)
        charge_units = 0
        parts = []
        for leg in request.exits:
            n = swap_mod.rollover_units(request.entry_at, leg.at, terms.triple_weekday)["units"]
            charge_units += n
            leg_signed = per_lot * leg.volume * n
            signed += leg_signed
            parts.append((-leg_signed, leg.at))  # cost = -signed amount, realised at the exit
    except ValueError as exc:
        return _unavailable(name, (f"swap: {exc}",))
    warns = ["holiday rollover rescheduling not modelled"]
    if signed > 0 and not config.count_swap_credits:
        warns.append(f"swap credit {signed} {cur} not counted in favour")
        parts = [(Decimal(0), leg.at) for leg in request.exits]
    return finish(
        name, parts, cur, terms.status, [terms.evidence_id],
        f"{terms.mode.value} rate {per_lot} {cur} per lot per rollover x lots x "
        f"{charge_units} charge unit(s) (triple day {terms.triple_weekday})",
        warns,
    )  # fmt: skip
