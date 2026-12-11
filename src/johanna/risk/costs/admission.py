"""D16 admission: ``costs/`` research evidence -> production cost-evidence records.

Research side of the single production pathway (see ``johanna.cost_gate``)::

    collector capture --records_from_capture()--> costs/ InstrumentSpec + SpreadSample
                                                  (research evidence, never approved)
    costs/ CommissionTerms / SlippageAssumption --admit()--> cost_evidence.CostComponent
        (PROVISIONAL, never VERIFIED) --> CostPolicyRegistry.record_evidence() --> user decision

Nothing here writes anywhere, approves anything or is imported by the risk engine, the
application or the API (``tests/test_costs_integration.py`` enforces this). What is
deliberately **not** admitted into the production record format, and why:

- spread: the Risk Engine reads the live executable quote and puts the spread inside the
  price distances exactly once; a recorded spread would count it twice;
- swap: the live MT5 symbol rate is authoritative on every evaluation; a recorded rate would
  compete with it (holding periods are separate user-approved registry records);
- conversion rates and instrument specifications: the engine uses the live verified symbol
  specification and the cent-account rule (1 USD = 100 USC), pinned per instrument by the
  broker-terms fingerprint;
- commission from an account statement (past trades, not a rate), commission in notional or
  percentage conventions, estimated commission and observed slippage samples: the production
  contract has no faithful representation;
- records with an end date: the production record cannot represent ``effective_to``.

Synthetic evidence (a source naming it synthetic, a fixture or test data) is refused by
default; where a test opts in it is labelled ``synthetic:`` so every downstream view reports
``evidence_class: synthetic``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from johanna.risk.cost_evidence import (
    ACCOUNT_TYPE,
    MAX_EVIDENCE_AGE,
    SUPPORTED_INSTRUMENTS,
    CostComponent,
)
from johanna.risk.costs.models import (
    Category,
    CommissionConvention,
    CommissionTerms,
    Evidence,
    InstrumentSpec,
    Provenance,
    SlippageAssumption,
    SourceType,
    SpreadObservation,
    SpreadQuoteKind,
    SpreadSample,
    SpreadScope,
    Status,
    TimestampBasis,
)

SYNTHETIC_PREFIX = "synthetic: "
_SYNTHETIC = re.compile(r"(?i)\b(synthetic|fixture|test[ _-]?only|test data|dummy)\b")
_BROKER = re.compile(r"(?i)\bexness\b")
# The broker names its account type in prose; the production contract has one account type.
_ACCOUNT_NAMES = {"standard cent", "standard_cent", "standardcent", "exness standard cent"}
_PER_LOT = {
    CommissionConvention.PER_LOT_PER_SIDE: "per_side",
    CommissionConvention.PER_LOT_ROUND_TRIP: "round_trip",
}
_AUTHORITATIVE = (SourceType.BROKER_DOCUMENT, SourceType.BROKER_PLATFORM_SPEC)
_NOT_ADMITTED = {
    Category.SPREAD: (
        "SPREAD_LIVE_ONLY",
        "spread is read from the live executable quote and already inside the price "
        "distances; a recorded spread would count it twice",
    ),
    Category.SWAP: (
        "SWAP_LIVE_ONLY",
        "the live MT5 swap rate is authoritative on every evaluation; a recorded rate would "
        "compete with it",
    ),
    Category.CONVERSION: (
        "CONVERSION_FIXED_RULE",
        "account-currency conversion is the cent-account rule (1 USD = 100 USC) and the live "
        "verified symbol specification, pinned by broker-terms fingerprint",
    ),
    Category.INSTRUMENT: (
        "INSTRUMENT_LIVE_ONLY",
        "instrument specifications are read live and verified on every evaluation",
    ),
}


def is_synthetic(*texts: Any) -> bool:
    """True when any source text names the evidence synthetic, a fixture or test data."""
    return any(isinstance(t, str) and _SYNTHETIC.search(t) for t in texts)


@dataclass(frozen=True)
class Admission:
    """Result of admitting one ``costs/`` record: a component, or the reason it was refused."""

    evidence_id: str
    component: CostComponent | None
    code: str | None
    reason: str | None
    evidence_class: str  # "production" | "synthetic"

    @property
    def admitted(self) -> bool:
        return self.component is not None

    def describe(self) -> dict[str, Any]:
        c = self.component
        return {
            "evidence_id": self.evidence_id,
            "admitted": self.admitted,
            "code": self.code,
            "reason": self.reason,
            "evidence_class": self.evidence_class,
            "component": None
            if c is None
            else {
                "component": c.component,
                "value": c.value,
                "currency": c.currency,
                "unit": c.unit,
                "basis": c.basis,
                "instruments": list(c.instruments),
                "status": c.status,
                "source_reference": c.source_reference,
                "broker_terms_recorded": c.broker_terms is not None,
            },
        }


def _refuse(record: Evidence, code: str, reason: str, klass: str) -> Admission:
    return Admission(record.evidence_id, None, code, reason, klass)


def admit(
    record: Evidence,
    *,
    at: datetime,
    live_terms: Mapping[str, str | None] | None = None,
    point: Decimal | None = None,
    allow_synthetic: bool = False,
) -> Admission:
    """Translate one ``costs/`` record into a production ``CostComponent``.

    The component is ``PROVISIONAL`` (an authoritative commission source or an explicitly
    documented slippage assumption) and **never** ``VERIFIED``: only the user's registry
    decision approves it. ``live_terms`` (``cost_policy.live_broker_terms``) supplies the
    instrument's own broker-terms fingerprint; without one the record can be recorded but the
    registry refuses to approve it. ``point`` (price units per point, from the verified symbol
    specification) is required to express a slippage assumption in points.
    """
    p = record.provenance
    texts = (p.source_reference, p.collection_method, p.notes, *p.limitations)
    synthetic = is_synthetic(*texts)
    klass = "synthetic" if synthetic else "production"
    if synthetic and not allow_synthetic:
        return _refuse(
            record,
            "SYNTHETIC_EVIDENCE",
            "the source is labelled synthetic / fixture / test data: never production evidence",
            klass,
        )
    if p.category in _NOT_ADMITTED:
        return _refuse(record, *_NOT_ADMITTED[p.category], klass)
    if p.broker_symbol not in SUPPORTED_INSTRUMENTS:
        return _refuse(
            record,
            "INSTRUMENT_NOT_APPLICABLE",
            f"{p.broker_symbol} is not a supported broker symbol {SUPPORTED_INSTRUMENTS} "
            "(evidence for another symbol or server never serves these)",
            klass,
        )
    if not _BROKER.search(p.broker):
        return _refuse(
            record,
            "BROKER_NOT_APPLICABLE",
            f"broker {p.broker!r} is not Exness; the production account is {ACCOUNT_TYPE}",
            klass,
        )
    if p.account_type is None or p.account_type.strip().lower() not in _ACCOUNT_NAMES:
        return _refuse(
            record,
            "ACCOUNT_TYPE_NOT_APPLICABLE",
            f"account type {p.account_type!r} is not stated as Standard Cent "
            "(specifications are never assumed identical across account types)",
            klass,
        )
    if p.account_currency is not None and p.account_currency != "USC":
        return _refuse(
            record,
            "ACCOUNT_CURRENCY_MISMATCH",
            f"account currency {p.account_currency} is not USC (Standard Cent)",
            klass,
        )
    if p.status == Status.UNKNOWN:
        return _refuse(record, "EVIDENCE_UNKNOWN", "the record declares the value unknown", klass)
    if p.effective_to is not None:
        return _refuse(
            record,
            "END_DATE_NOT_REPRESENTABLE",
            "the production gate cannot represent effective_to; record it without an end "
            f"date (expiry is the {MAX_EVIDENCE_AGE.days}-day approval age) or re-record",
            klass,
        )
    if p.observed_at > at:
        return _refuse(record, "EVIDENCE_FROM_FUTURE", "observed after the admission time", klass)
    terms = (live_terms or {}).get(p.broker_symbol)
    broker_terms = {p.broker_symbol: terms} if terms else None
    prefix = SYNTHETIC_PREFIX if synthetic else ""
    common = {
        "instruments": (p.broker_symbol,),
        "account_type": ACCOUNT_TYPE,
        "source_reference": prefix + p.source_reference,
        "evidence_date": p.observed_at,
        "effective_utc": p.effective_from,
        "status": "PROVISIONAL",
        "broker_terms": broker_terms,
    }
    if isinstance(record, CommissionTerms):
        if p.source_type == SourceType.ACCOUNT_STATEMENT:
            return _refuse(
                record,
                "COMMISSION_STATEMENT_NOT_A_RATE",
                "booked charges on a statement describe past trades, not a rate",
                klass,
            )
        if p.status != Status.VERIFIED or p.source_type not in _AUTHORITATIVE:
            return _refuse(
                record,
                "COMMISSION_NOT_AUTHORITATIVE",
                "commission must be VERIFIED from a broker document or platform specification",
                klass,
            )
        basis = _PER_LOT.get(record.convention)
        if basis is None:
            return _refuse(
                record,
                "COMMISSION_CONVENTION_UNSUPPORTED",
                f"{record.convention} cannot be expressed per lot without a price assumption",
                klass,
            )
        if record.currency not in ("USD", "USC"):
            return _refuse(
                record,
                "COMMISSION_CURRENCY_UNSUPPORTED",
                f"commission in {record.currency} has no recorded conversion to USC",
                klass,
            )
        component = CostComponent(
            component="commission",
            value=float(record.value),
            currency=record.currency,
            unit="amount_per_lot",
            basis=basis,
            source_description=(
                f"{prefix}BROKER-PUBLISHED ({p.source_type}): {record.value} {record.currency} "
                f"per lot of {record.lot_units} units, {basis}; collected: {p.collection_method}"
            ),
            lot_units=float(record.lot_units),
            **common,
        )
        return Admission(record.evidence_id, component, None, None, klass)
    if isinstance(record, SlippageAssumption):
        if point is None or not isinstance(point, Decimal) or not point.is_finite() or point <= 0:
            return _refuse(
                record,
                "SLIPPAGE_POINT_UNKNOWN",
                "the verified point size is needed to express the assumption in points",
                klass,
            )
        points = record.per_side_price / point
        component = CostComponent(
            component="slippage",
            value=float(points),
            currency=None,
            unit="points",
            basis="per_side",
            source_description=(
                f"{prefix}MODELLING ASSUMPTION (not observed, not broker-published): "
                f"{record.per_side_price} price per side = {points} points at point {point}; "
                f"method: {p.estimation_method}"
            ),
            lot_units=None,
            **common,
        )
        return Admission(record.evidence_id, component, None, None, klass)
    return _refuse(
        record,
        "RECORD_TYPE_NOT_ADMITTED",
        f"{type(record).__name__} has no faithful production representation (observed fill "
        "samples need a separately approved bound method)",
        klass,
    )


# ====================================================================== collector captures
CAPTURE_SCHEMA = "johanna.mt5_cost_capture"


def _capture_provenance(
    capture: Mapping[str, Any], symbol: str, category: Category, source: SourceType, status
) -> Provenance:
    verification = capture.get("account_type") or {}
    observed = datetime.fromisoformat(capture["collected_at_utc"])
    limitations = [
        "account type indicated, not conclusive (MT5 exposes no account-type field)"
        if not verification.get("conclusive")
        else "account type confirmed by the user",
    ]
    if category == Category.SPREAD:
        limitations.append("spread sample from a short capture; not a typical-cost claim")
    return Provenance(
        category=category,
        status=status,
        source_type=source,
        source_reference=f"{CAPTURE_SCHEMA} v{capture.get('schema_version')} "
        f"{capture['collected_at_utc']}",
        collection_method=(capture.get("provenance") or {}).get("collection_method")
        or "MetaTrader5 Python integration (read-only)",
        broker="Exness",
        broker_symbol=symbol,
        price_family=symbol[:6],
        observed_at=observed,
        effective_from=observed,
        # account type stays unstated until conclusively verified -- never assumed
        account_type="Standard Cent" if verification.get("conclusive") else None,
        account_currency=(capture.get("account") or {}).get("currency"),
        timestamp_basis=TimestampBasis.UTC_VERIFIED,
        limitations=tuple(limitations),
    )


def records_from_capture(capture: Mapping[str, Any]) -> dict[str, Any]:
    """Map a collector capture onto ``costs/`` research records for the supported instruments.

    Instrument specifications come from the production-validated fields (``VALIDATED``
    applicability only); spread samples from the non-stale bid/ask observations. Anything
    missing, stale or invalid is listed under ``skipped`` with its reason -- never filled in.
    Commission and slippage are not in a capture (MT5 publishes neither) and stay outstanding.
    """
    if capture.get("schema") != CAPTURE_SCHEMA:
        raise ValueError("not a johanna.mt5_cost_capture document")
    if (capture.get("account") or {}).get("currency") != "USC":
        raise ValueError("capture is not from a USC (Standard Cent) account")
    records: list[Evidence] = []
    skipped: list[dict[str, str]] = []
    applicability = capture.get("production_applicability") or {}
    instruments = {i["symbol"]: i for i in capture.get("instruments") or []}
    for symbol in SUPPORTED_INSTRUMENTS:
        item = applicability.get(symbol) or {}
        if item.get("status") != "VALIDATED":
            skipped.append(
                {"symbol": symbol, "record": "InstrumentSpec", "reason": "not validated"}
            )
        else:
            f = {k: v.get("value") for k, v in item["fields"].items()}
            try:
                records.append(
                    InstrumentSpec(
                        provenance=_capture_provenance(
                            capture,
                            symbol,
                            Category.INSTRUMENT,
                            SourceType.BROKER_PLATFORM_SPEC,
                            Status.VERIFIED,
                        ),
                        base_currency=f["currency_base"],
                        quote_currency=symbol[3:6],
                        profit_currency=f["currency_profit"],
                        contract_size=Decimal(str(f["contract_size"])),
                        digits=f["digits"],
                        point=Decimal(str(f["point"])).quantize(Decimal(1).scaleb(-f["digits"])),
                        tick_size=Decimal(str(f["tick_size"])),
                        volume_min=Decimal(str(f["volume_min"])),
                        volume_step=Decimal(str(f["volume_step"])),
                        volume_max=Decimal(str(f["volume_max"])),
                    )
                )
            except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
                skipped.append({"symbol": symbol, "record": "InstrumentSpec", "reason": str(exc)})
        quotes = [
            q
            for q in (instruments.get(symbol) or {}).get("quotes") or []
            if q.get("status") == "OBSERVED" and q.get("bid") and q.get("ask")
        ]
        if not quotes:
            skipped.append(
                {
                    "symbol": symbol,
                    "record": "SpreadSample",
                    "reason": "no current (non-stale) bid/ask observation",
                }
            )
            continue
        records.append(
            SpreadSample(
                provenance=_capture_provenance(
                    capture, symbol, Category.SPREAD, SourceType.MARKET_QUOTES, Status.OBSERVED
                ),
                quote_kind=SpreadQuoteKind.BID_ASK,
                scope=SpreadScope.HISTORICAL,
                observations=tuple(
                    SpreadObservation(
                        at=datetime.fromisoformat(q["quote_at_utc"]),
                        bid=Decimal(q["bid"]),
                        ask=Decimal(q["ask"]),
                    )
                    for q in quotes
                ),
            )
        )
    return {
        "records": records,
        "skipped": skipped,
        "outstanding": [
            item
            for item in (
                "commission: Standard Cent terms not verified (MT5 publishes no rate)",
                "slippage: no execution observations (no trades, history not read)",
                None
                if (capture.get("account_type") or {}).get("conclusive")
                else "account type: not conclusively verified",
            )
            if item
        ],
    }
