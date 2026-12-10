"""Cost-evidence records: provenance, statuses, units and instrument specifications.

Every record is an immutable, validated dataclass. Numbers are ``Decimal`` (built from ``int``,
``str`` or ``Decimal`` only -- never from ``float``, so no binary rounding enters a cost).
Timestamps must be timezone-aware. Nothing is inferred from an omission: a missing value is
``None`` and only an ``UNKNOWN`` record may omit it.

Statuses (``Status``): a record *declares* ``VERIFIED``, ``OBSERVED``, ``ESTIMATED`` or
``UNKNOWN``; ``EXPIRED`` and ``INVALID`` are only ever *derived* by ``validation.assess``.
The declared status must fit the source type (``ALLOWED_STATUS``), so an estimate can never be
declared verified and a market observation can never be declared a broker guarantee.

Identity: ``broker_symbol`` is the exact broker symbol (``EURUSDc``); ``price_family`` is the
plain pair (``EURUSD``). They are separate fields and never interchangeable: evidence for
``EURUSD`` never serves ``EURUSDc``.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, fields
from datetime import datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

SCHEMA_VERSION = 1
_PAIR = re.compile(r"[A-Z]{6}")
_CURRENCY = re.compile(r"[A-Z]{3}")
# Free text is screened so credentials or account numbers cannot be stored by accident.
_SECRET = re.compile(
    r"(?i)(password|passwd|api[_ -]?key|secret|bearer\s|token\s*[:=]|"
    r"login\s*[:=]\s*\d|account\s*(no|number|#)\s*[:=]?\s*\d{4,})"
)


class Status(StrEnum):
    VERIFIED = "VERIFIED"  # directly supported by an authoritative source
    OBSERVED = "OBSERVED"  # measured from market or execution data (not a broker guarantee)
    ESTIMATED = "ESTIMATED"  # calculated with an explicitly documented estimation method
    UNKNOWN = "UNKNOWN"  # insufficient evidence (recorded so the gap is visible)
    EXPIRED = "EXPIRED"  # derived: outside its valid period
    INVALID = "INVALID"  # derived: failed validation or does not apply


DECLARABLE = (Status.VERIFIED, Status.OBSERVED, Status.ESTIMATED, Status.UNKNOWN)


class SourceType(StrEnum):
    BROKER_DOCUMENT = "BROKER_DOCUMENT"  # published broker terms (contract, fee schedule)
    BROKER_PLATFORM_SPEC = "BROKER_PLATFORM_SPEC"  # symbol specification shown by the platform
    ACCOUNT_STATEMENT = "ACCOUNT_STATEMENT"  # charges actually booked on an account
    EXECUTION_FILLS = "EXECUTION_FILLS"  # requested vs filled prices of real orders
    MARKET_QUOTES = "MARKET_QUOTES"  # captured bid/ask quotes
    HISTORICAL_BARS = "HISTORICAL_BARS"  # bar data (e.g. the MT5 bar SPREAD field)
    ESTIMATE = "ESTIMATE"  # an estimation method, documented in ``estimation_method``


ALLOWED_STATUS: dict[SourceType, tuple[Status, ...]] = {
    SourceType.BROKER_DOCUMENT: (Status.VERIFIED, Status.UNKNOWN),
    SourceType.BROKER_PLATFORM_SPEC: (Status.VERIFIED, Status.UNKNOWN),
    SourceType.ACCOUNT_STATEMENT: (Status.VERIFIED, Status.UNKNOWN),
    SourceType.EXECUTION_FILLS: (Status.OBSERVED,),
    SourceType.MARKET_QUOTES: (Status.OBSERVED,),
    SourceType.HISTORICAL_BARS: (Status.OBSERVED,),
    SourceType.ESTIMATE: (Status.ESTIMATED,),
}


class Category(StrEnum):
    INSTRUMENT = "INSTRUMENT"
    SPREAD = "SPREAD"
    COMMISSION = "COMMISSION"
    SWAP = "SWAP"
    SLIPPAGE = "SLIPPAGE"
    CONVERSION = "CONVERSION"


class TimestampBasis(StrEnum):
    UTC_VERIFIED = "UTC_VERIFIED"  # times are known to be UTC
    SERVER_CLOCK_UNVERIFIED = "SERVER_CLOCK_UNVERIFIED"  # broker server clock, zone unproven
    UNKNOWN = "UNKNOWN"


class CommissionConvention(StrEnum):
    PER_LOT_PER_SIDE = "PER_LOT_PER_SIDE"  # value per lot, charged on entry and on exit
    PER_LOT_ROUND_TRIP = "PER_LOT_ROUND_TRIP"  # value per lot for open + close together
    PER_MILLION_NOTIONAL_PER_SIDE = "PER_MILLION_NOTIONAL_PER_SIDE"
    PER_MILLION_NOTIONAL_ROUND_TRIP = "PER_MILLION_NOTIONAL_ROUND_TRIP"
    PER_TRANSACTION = "PER_TRANSACTION"  # fixed value per fill (each entry or exit fill)
    PERCENT_OF_NOTIONAL_PER_SIDE = "PERCENT_OF_NOTIONAL_PER_SIDE"  # value in percent


class NotionalBasis(StrEnum):
    BASE_UNITS = "BASE_UNITS"  # notional = lots x contract size (in base currency)
    PROFIT_CURRENCY = "PROFIT_CURRENCY"  # notional = lots x contract size x price


class SwapMode(StrEnum):
    POINTS = "POINTS"  # rate in points per lot per rollover (profit currency)
    CURRENCY_PER_LOT = "CURRENCY_PER_LOT"  # rate in ``currency`` per lot per rollover
    DISABLED = "DISABLED"  # no swap for this symbol (verified evidence required)


class SwapKind(StrEnum):
    PUBLISHED_RATES = "PUBLISHED_RATES"
    ESTIMATED_RATES = "ESTIMATED_RATES"


class Side(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class Leg(StrEnum):
    ENTRY = "ENTRY"
    EXIT = "EXIT"


class SpreadQuoteKind(StrEnum):
    BID_ASK = "BID_ASK"  # captured bid and ask
    MT5_BAR_SPREAD_POINTS = "MT5_BAR_SPREAD_POINTS"  # bar SPREAD field, in points (not a quote)


class SpreadScope(StrEnum):
    HISTORICAL = "HISTORICAL"  # observed in the past
    CURRENT = "CURRENT"  # current quotes (does not describe the past)


# ---------------------------------------------------------------------- helpers
def dec(
    value: Any, name: str, *, negative: bool = False, zero: bool = True, optional: bool = False
) -> Decimal | None:
    """A finite Decimal from ``int`` / ``str`` / ``Decimal`` (never ``float`` or ``bool``)."""
    if value is None:
        if optional:
            return None
        raise ValueError(f"{name} is required")
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError(f"{name} must be a Decimal, int or str, not {type(value).__name__}")
    try:
        number = value if isinstance(value, Decimal) else Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{name} is not a number: {value!r}") from None
    if not number.is_finite():
        raise ValueError(f"{name} must be finite")
    if not negative and number < 0:
        raise ValueError(f"{name} must not be negative")
    if not zero and number == 0:
        raise ValueError(f"{name} must not be zero")
    return number


def aware(value: Any, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be a timezone-aware datetime")
    return value


def text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required")
    if _SECRET.search(value):
        raise ValueError(f"{name} looks like it contains a credential or account number")
    return value


def currency(value: Any, name: str) -> str:
    """An upper-case 3-letter currency code. Non-ISO account units (e.g. USC) are accepted as
    given; nothing is assumed about them."""
    if not isinstance(value, str) or not _CURRENCY.fullmatch(value):
        raise ValueError(f"{name} must be a 3-letter upper-case currency code")
    return value


def _set(obj: Any, name: str, value: Any) -> None:
    object.__setattr__(obj, name, value)


def to_jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, tuple | list):
        return [to_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if hasattr(value, "__dataclass_fields__"):
        return {f.name: to_jsonable(getattr(value, f.name)) for f in fields(value)}
    return value


# ---------------------------------------------------------------------- provenance
@dataclass(frozen=True)
class Provenance:
    """Where a record comes from and when it applies. Shared by every evidence record."""

    category: Category
    status: Status  # declared: VERIFIED / OBSERVED / ESTIMATED / UNKNOWN
    source_type: SourceType
    source_reference: str  # URL, document name, file hash ...
    collection_method: str  # how it was obtained
    broker: str  # exact broker name as given by the source
    broker_symbol: str  # exact broker symbol, suffix preserved (EURUSDc)
    price_family: str  # plain pair (EURUSD)
    observed_at: datetime  # when the evidence was obtained / observed
    effective_from: datetime  # from when it applies
    effective_to: datetime | None = None  # until when (exclusive); None = open
    server: str | None = None  # broker server, when relevant and safe
    account_type: str | None = None  # as named by the broker; None = not stated
    account_currency: str | None = None  # None = not stated (never assumed)
    timestamp_basis: TimestampBasis = TimestampBasis.UNKNOWN
    estimation_method: str | None = None  # required for ESTIMATED
    notes: str = ""
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name, enum in (
            ("category", Category),
            ("status", Status),
            ("source_type", SourceType),
            ("timestamp_basis", TimestampBasis),
        ):
            _set(self, name, enum(getattr(self, name)))
        if self.status not in DECLARABLE:
            raise ValueError(f"status {self.status} is derived, not declarable")
        if self.status not in ALLOWED_STATUS[self.source_type]:
            raise ValueError(
                f"a {self.source_type} source cannot be {self.status} "
                f"(allowed: {', '.join(ALLOWED_STATUS[self.source_type])})"
            )
        for name in ("source_reference", "collection_method", "broker", "broker_symbol"):
            text(getattr(self, name), name)
        if not isinstance(self.price_family, str) or not _PAIR.fullmatch(self.price_family):
            raise ValueError("price_family must be a 6-letter pair such as EURUSD")
        if not self.broker_symbol.startswith(self.price_family):
            raise ValueError(
                f"broker symbol {self.broker_symbol!r} does not belong to {self.price_family}"
            )
        aware(self.observed_at, "observed_at")
        aware(self.effective_from, "effective_from")
        if self.effective_to is not None:
            aware(self.effective_to, "effective_to")
            if self.effective_to <= self.effective_from:
                raise ValueError("effective_to must be after effective_from")
        for name in ("server", "account_type"):
            if getattr(self, name) is not None:
                text(getattr(self, name), name)
        if self.account_currency is not None:
            currency(self.account_currency, "account_currency")
        if self.status == Status.ESTIMATED:
            text(self.estimation_method, "estimation_method (required for ESTIMATED)")
        elif self.estimation_method is not None:
            raise ValueError("estimation_method applies to ESTIMATED records only")
        if self.notes:
            text(self.notes, "notes")
        _set(self, "limitations", tuple(self.limitations))
        for item in self.limitations:
            text(item, "limitations")


class Evidence:
    """Mixin: identity and serialisation of an evidence record."""

    provenance: Provenance
    CATEGORY: Category

    def _check_provenance(self, *statuses: Status) -> None:
        if not isinstance(self.provenance, Provenance):
            raise ValueError("provenance is required")
        if self.provenance.category != self.CATEGORY:
            raise ValueError(f"provenance category must be {self.CATEGORY}")
        if statuses and self.provenance.status not in statuses:
            raise ValueError(
                f"{type(self).__name__} cannot be {self.provenance.status} "
                f"(allowed: {', '.join(statuses)})"
            )

    @property
    def status(self) -> Status:
        return self.provenance.status

    def to_dict(self) -> dict[str, Any]:
        return {"record_type": type(self).__name__, "record": to_jsonable(self)}

    @property
    def evidence_id(self) -> str:
        """Content address: ``ev-`` + 32 hex of SHA-256 over the canonical record."""
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return "ev-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]

    def value_key(self) -> Any:
        """What two records must agree on to not conflict (provenance excluded)."""
        data = to_jsonable(self)
        data.pop("provenance", None)
        return json.dumps(data, sort_keys=True)


def _require_value(record: Evidence, value: Any, name: str) -> None:
    if record.provenance.status == Status.UNKNOWN:
        if value is not None:
            raise ValueError(f"an UNKNOWN record must not carry a {name}")
    elif value is None:
        raise ValueError(f"{name} is required unless the record is UNKNOWN")


# ---------------------------------------------------------------------- instrument
@dataclass(frozen=True)
class InstrumentSpec(Evidence):
    """Contract specification of one exact broker symbol (never estimated, never substituted)."""

    CATEGORY = Category.INSTRUMENT
    provenance: Provenance
    base_currency: str
    quote_currency: str
    profit_currency: str
    contract_size: Decimal  # base units per 1.0 lot
    digits: int
    point: Decimal
    tick_size: Decimal
    volume_min: Decimal
    volume_step: Decimal
    volume_max: Decimal
    tick_value: Decimal | None = None  # value of one tick per lot, in tick_value_currency
    tick_value_currency: str | None = None

    def __post_init__(self) -> None:
        self._check_provenance(Status.VERIFIED)
        for name in ("base_currency", "quote_currency", "profit_currency"):
            currency(getattr(self, name), name)
        if self.base_currency + self.quote_currency != self.provenance.price_family:
            raise ValueError("base + quote currency must equal the price family")
        if (
            isinstance(self.digits, bool)
            or not isinstance(self.digits, int)
            or not (0 <= self.digits <= 10)
        ):
            raise ValueError("digits must be an integer 0..10")
        for name in ("contract_size", "point", "tick_size", "volume_min", "volume_step"):
            _set(self, name, dec(getattr(self, name), name, zero=False))
        _set(self, "volume_max", dec(self.volume_max, "volume_max", zero=False))
        if self.point != Decimal(1).scaleb(-self.digits):
            raise ValueError(f"point {self.point} does not match {self.digits} digits")
        if self.tick_size % self.point != 0:
            raise ValueError("tick_size must be a whole number of points")
        if self.volume_max < self.volume_min:
            raise ValueError("volume_max must not be below volume_min")
        _set(self, "tick_value", dec(self.tick_value, "tick_value", zero=False, optional=True))
        if (self.tick_value is None) != (self.tick_value_currency is None):
            raise ValueError("tick_value and tick_value_currency go together")
        if self.tick_value_currency is not None:
            currency(self.tick_value_currency, "tick_value_currency")
            if (
                self.tick_value_currency == self.profit_currency
                and self.tick_value != self.tick_size * self.contract_size
            ):
                raise ValueError(
                    "tick_value is inconsistent with tick_size x contract_size in the profit "
                    "currency"
                )

    @property
    def pip_size(self) -> Decimal | None:
        """10 points for 5- and 3-digit quotes; otherwise undefined (None)."""
        return self.point * 10 if self.digits in (3, 5) else None

    def check_volume(self, volume: Decimal, name: str = "volume") -> None:
        if volume < self.volume_min or volume > self.volume_max:
            raise ValueError(f"{name} {volume} is outside [{self.volume_min}, {self.volume_max}]")
        if volume % self.volume_step != 0:
            raise ValueError(f"{name} {volume} is not a multiple of the step {self.volume_step}")


# ---------------------------------------------------------------------- spread
@dataclass(frozen=True)
class SpreadObservation:
    """One bid/ask quote (``BID_ASK``) or one bar spread value in points
    (``MT5_BAR_SPREAD_POINTS``). ``at`` is as recorded by the source (see timestamp basis)."""

    at: datetime
    bid: Decimal | None = None
    ask: Decimal | None = None
    spread_points: Decimal | None = None
    session: str | None = None  # optional label supplied with the data

    def __post_init__(self) -> None:
        aware(self.at, "observation time")
        quote = self.bid is not None or self.ask is not None
        if quote and self.spread_points is not None:
            raise ValueError("an observation is either a bid/ask quote or a points value")
        if quote:
            if self.bid is None or self.ask is None:
                raise ValueError("a quote needs both bid and ask")
            _set(self, "bid", dec(self.bid, "bid", zero=False))
            _set(self, "ask", dec(self.ask, "ask", zero=False))
            if self.bid >= self.ask:
                raise ValueError(f"bid {self.bid} must be below ask {self.ask}")
        elif self.spread_points is not None:
            _set(self, "spread_points", dec(self.spread_points, "spread_points"))
        else:
            raise ValueError("an observation needs bid and ask, or spread_points")
        if self.session is not None:
            text(self.session, "session")


@dataclass(frozen=True)
class SpreadSample(Evidence):
    """Observed spreads of one exact symbol (historical or current), never a verified cost."""

    CATEGORY = Category.SPREAD
    provenance: Provenance
    quote_kind: SpreadQuoteKind
    scope: SpreadScope
    observations: tuple[SpreadObservation, ...]

    def __post_init__(self) -> None:
        self._check_provenance(Status.OBSERVED)
        _set(self, "quote_kind", SpreadQuoteKind(self.quote_kind))
        _set(self, "scope", SpreadScope(self.scope))
        _set(self, "observations", tuple(self.observations))
        if not self.observations:
            raise ValueError("a spread sample needs observations")
        quote = self.quote_kind == SpreadQuoteKind.BID_ASK
        for o in self.observations:
            if not isinstance(o, SpreadObservation) or (o.bid is not None) != quote:
                raise ValueError(f"every observation must be of kind {self.quote_kind}")
        source = self.provenance.source_type
        if quote and source != SourceType.MARKET_QUOTES:
            raise ValueError("bid/ask samples come from MARKET_QUOTES")
        if not quote and source != SourceType.HISTORICAL_BARS:
            raise ValueError("bar spread values come from HISTORICAL_BARS")


@dataclass(frozen=True)
class SpreadAssumption(Evidence):
    """An explicitly estimated spread in price units (labelled ESTIMATED, never verified)."""

    CATEGORY = Category.SPREAD
    provenance: Provenance
    spread_price: Decimal

    def __post_init__(self) -> None:
        self._check_provenance(Status.ESTIMATED)
        _set(self, "spread_price", dec(self.spread_price, "spread_price"))


# ---------------------------------------------------------------------- commission
@dataclass(frozen=True)
class CommissionTerms(Evidence):
    """Commission evidence with its unit and charging convention stated explicitly."""

    CATEGORY = Category.COMMISSION
    provenance: Provenance
    convention: CommissionConvention
    value: Decimal | None  # None only for UNKNOWN
    currency: str | None  # currency of the charge (None only for UNKNOWN)
    lot_units: Decimal | None = None  # base units per lot the value refers to (per-lot only)
    notional_basis: NotionalBasis | None = None  # per-million / percent conventions only

    def __post_init__(self) -> None:
        self._check_provenance(Status.VERIFIED, Status.ESTIMATED, Status.UNKNOWN)
        _set(self, "convention", CommissionConvention(self.convention))
        _require_value(self, self.value, "value")
        _set(self, "value", dec(self.value, "commission value", optional=True))
        if self.value is not None and self.value == 0 and self.status != Status.VERIFIED:
            raise ValueError("a zero commission needs VERIFIED evidence")
        if self.status != Status.UNKNOWN:
            currency(self.currency, "commission currency")
        elif self.currency is not None:
            currency(self.currency, "commission currency")
        per_lot = self.convention in (
            CommissionConvention.PER_LOT_PER_SIDE,
            CommissionConvention.PER_LOT_ROUND_TRIP,
        )
        notional = self.convention in (
            CommissionConvention.PER_MILLION_NOTIONAL_PER_SIDE,
            CommissionConvention.PER_MILLION_NOTIONAL_ROUND_TRIP,
            CommissionConvention.PERCENT_OF_NOTIONAL_PER_SIDE,
        )
        if per_lot and self.status != Status.UNKNOWN:
            _set(self, "lot_units", dec(self.lot_units, "lot_units", zero=False))
        elif self.lot_units is not None and not per_lot:
            raise ValueError("lot_units applies to per-lot conventions only")
        if notional and self.status != Status.UNKNOWN:
            if self.notional_basis is None:
                raise ValueError("a notional convention needs notional_basis")
            _set(self, "notional_basis", NotionalBasis(self.notional_basis))
        elif self.notional_basis is not None and not notional:
            raise ValueError("notional_basis applies to notional conventions only")
        if (
            self.convention == CommissionConvention.PERCENT_OF_NOTIONAL_PER_SIDE
            and self.value is not None
            and self.value > 100
        ):
            raise ValueError("a percentage above 100 is not a commission")


# ---------------------------------------------------------------------- swap
@dataclass(frozen=True)
class SwapTerms(Evidence):
    """Swap rates (MT5 sign convention: positive = credit to the trader, negative = charge)."""

    CATEGORY = Category.SWAP
    provenance: Provenance
    kind: SwapKind
    mode: SwapMode
    long_rate: Decimal | None  # None only for UNKNOWN / DISABLED
    short_rate: Decimal | None
    triple_weekday: int | None  # 0 = Monday .. 4 = Friday; evidence-backed, never assumed
    currency: str | None = None  # required for CURRENCY_PER_LOT
    rollover_convention: str = "ny_17_00_conservative"  # cost_evidence.rollover_charges

    def __post_init__(self) -> None:
        self._check_provenance(Status.VERIFIED, Status.ESTIMATED, Status.UNKNOWN)
        _set(self, "kind", SwapKind(self.kind))
        _set(self, "mode", SwapMode(self.mode))
        if (self.kind == SwapKind.ESTIMATED_RATES) != (self.status == Status.ESTIMATED):
            raise ValueError("estimated swap rates must be ESTIMATED and vice versa")
        if self.rollover_convention != "ny_17_00_conservative":
            raise ValueError("only the ny_17_00_conservative rollover convention is supported")
        if self.mode == SwapMode.DISABLED:
            if self.status != Status.VERIFIED:
                raise ValueError("a disabled swap needs VERIFIED evidence")
            if self.long_rate is not None or self.short_rate is not None:
                raise ValueError("a disabled swap has no rates")
            return
        _require_value(self, self.long_rate, "long_rate")
        _require_value(self, self.short_rate, "short_rate")
        _set(self, "long_rate", dec(self.long_rate, "long_rate", negative=True, optional=True))
        _set(self, "short_rate", dec(self.short_rate, "short_rate", negative=True, optional=True))
        if self.status != Status.UNKNOWN:
            if (
                isinstance(self.triple_weekday, bool)
                or not isinstance(self.triple_weekday, int)
                or self.triple_weekday not in range(5)
            ):
                raise ValueError("triple_weekday must be 0 (Monday) .. 4 (Friday)")
        if self.mode == SwapMode.CURRENCY_PER_LOT and self.status != Status.UNKNOWN:
            currency(self.currency, "swap currency")
        elif self.mode == SwapMode.POINTS and self.currency is not None:
            raise ValueError("points swap rates have no currency (profit currency applies)")


@dataclass(frozen=True)
class SwapCharge(Evidence):
    """Swap actually booked for one trade (account statement). Negative = charged."""

    CATEGORY = Category.SWAP
    provenance: Provenance
    trade_ref: str
    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        self._check_provenance(Status.VERIFIED)
        if self.provenance.source_type != SourceType.ACCOUNT_STATEMENT:
            raise ValueError("a swap charge comes from an ACCOUNT_STATEMENT")
        text(self.trade_ref, "trade_ref")
        _set(self, "amount", dec(self.amount, "swap amount", negative=True))
        currency(self.currency, "swap currency")


# ---------------------------------------------------------------------- slippage
@dataclass(frozen=True)
class FillObservation:
    """One real execution: requested vs filled price. Slippage sign convention: positive =
    adverse (BUY filled above, SELL filled below the requested price)."""

    at: datetime
    side: Side
    leg: Leg
    order_type: str
    requested_price: Decimal
    fill_price: Decimal
    volume: Decimal
    session: str | None = None

    def __post_init__(self) -> None:
        aware(self.at, "fill time")
        _set(self, "side", Side(self.side))
        _set(self, "leg", Leg(self.leg))
        text(self.order_type, "order_type")
        for name in ("requested_price", "fill_price", "volume"):
            _set(self, name, dec(getattr(self, name), name, zero=False))
        if self.session is not None:
            text(self.session, "session")

    @property
    def slippage(self) -> Decimal:
        diff = self.fill_price - self.requested_price
        return diff if self.side == Side.BUY else -diff


@dataclass(frozen=True)
class SlippageSample(Evidence):
    """Observed slippage from real fills only. Candles and quotes are refused as a source:
    slippage is never inferred from OHLC data."""

    CATEGORY = Category.SLIPPAGE
    provenance: Provenance
    fills: tuple[FillObservation, ...]

    def __post_init__(self) -> None:
        if self.provenance.source_type in (SourceType.HISTORICAL_BARS, SourceType.MARKET_QUOTES):
            raise ValueError(
                "slippage cannot be inferred from candles or quotes; real fills are required"
            )
        self._check_provenance(Status.OBSERVED)
        if self.provenance.source_type != SourceType.EXECUTION_FILLS:
            raise ValueError("a slippage sample comes from EXECUTION_FILLS")
        _set(self, "fills", tuple(self.fills))
        if not self.fills or not all(isinstance(f, FillObservation) for f in self.fills):
            raise ValueError("a slippage sample needs fills")


@dataclass(frozen=True)
class SlippageAssumption(Evidence):
    """An explicitly estimated adverse slippage per execution side, in price units."""

    CATEGORY = Category.SLIPPAGE
    provenance: Provenance
    per_side_price: Decimal

    def __post_init__(self) -> None:
        self._check_provenance(Status.ESTIMATED)
        _set(self, "per_side_price", dec(self.per_side_price, "per_side_price"))


# ---------------------------------------------------------------------- conversion
@dataclass(frozen=True)
class ConversionRate(Evidence):
    """A quote of ``base``/``quote``: 1 base = bid..ask quote, at ``provenance.observed_at``."""

    CATEGORY = Category.CONVERSION
    provenance: Provenance
    base: str
    quote: str
    bid: Decimal
    ask: Decimal

    def __post_init__(self) -> None:
        self._check_provenance(Status.VERIFIED, Status.OBSERVED)
        currency(self.base, "base")
        currency(self.quote, "quote")
        if self.base == self.quote:
            raise ValueError("a conversion rate needs two different currencies")
        if self.base + self.quote != self.provenance.price_family:
            raise ValueError("base + quote must equal the provenance price family")
        _set(self, "bid", dec(self.bid, "bid", zero=False))
        _set(self, "ask", dec(self.ask, "ask", zero=False))
        if self.bid > self.ask:
            raise ValueError("conversion bid must not exceed ask")


RECORD_TYPES: dict[str, type] = {
    cls.__name__: cls
    for cls in (
        InstrumentSpec,
        SpreadSample,
        SpreadAssumption,
        CommissionTerms,
        SwapTerms,
        SwapCharge,
        SlippageSample,
        SlippageAssumption,
        ConversionRate,
    )
}
