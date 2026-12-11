"""Synthetic cost evidence for tests (NOT broker facts).

Broker "SyntheticTestBroker", symbol ``EURUSDz`` (a made-up suffix). Every value below is an
invented test number chosen to make the worked example easy to check by hand:

- contract 100,000 EUR per lot, 5 digits, point 0.00001, profit currency USD;
- spreads: 20 quotes of 0.00010 and 20 of 0.00020 (p95 = 0.00020);
- commission: 7 USD per lot round trip (per 100,000 units);
- swap: points, long -5, short +1, triple day Wednesday (2) -- as *evidence*, not an assumption;
- slippage: 30 entry BUY fills (10 x +0.00003, 10 x 0, 10 x -0.00001), 30 exit SELL fills at
  +0.00002 adverse;
- EUR/USD conversion quote 1.0800 / 1.0802.

Worked example (1 lot long, Tue 2026-03-03 10:00Z -> Thu 2026-03-05 10:00Z, account USD):
spread 10 + 10, commission 3.5 + 3.5, swap 4 units x 5 = 20, slippage 3 + 2 -> 52 USD;
0.00052 price = 5.2 pips; stop 0.0020 -> 0.26 R.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from johanna.risk.costs.calculator import CostConfig, Direction, ExitLeg, TradeCostRequest
from johanna.risk.costs.models import (
    Category,
    CommissionConvention,
    CommissionTerms,
    ConversionRate,
    FillObservation,
    InstrumentSpec,
    Leg,
    Provenance,
    Side,
    SlippageSample,
    SourceType,
    SpreadObservation,
    SpreadQuoteKind,
    SpreadSample,
    SpreadScope,
    Status,
    SwapKind,
    SwapMode,
    SwapTerms,
    TimestampBasis,
)
from johanna.risk.costs.validation import ValidityPolicy

BROKER = "SyntheticTestBroker"
SYMBOL = "EURUSDz"
T0 = datetime(2026, 3, 1, tzinfo=UTC)
ENTRY = datetime(2026, 3, 3, 10, tzinfo=UTC)  # Tuesday
EXIT = datetime(2026, 3, 5, 10, tzinfo=UTC)  # Thursday
POLICY = ValidityPolicy(
    {
        Category.SPREAD: timedelta(days=30),
        Category.SLIPPAGE: timedelta(days=90),
        Category.CONVERSION: timedelta(hours=1),
    }
)
CONFIG = CostConfig(
    validity=POLICY,
    spread_percentile=Decimal(95),
    slippage_percentile=Decimal(95),
    min_spread_samples=30,
    min_slippage_samples=30,
)


def prov(
    category: Category,
    status: Status = Status.VERIFIED,
    source: SourceType = SourceType.BROKER_DOCUMENT,
    *,
    symbol: str = SYMBOL,
    family: str = "EURUSD",
    observed: datetime = T0,
    start: datetime = T0 - timedelta(days=1),
    end: datetime | None = T0 + timedelta(days=60),
    **kw,
) -> Provenance:
    return Provenance(
        category=category,
        status=status,
        source_type=source,
        source_reference="synthetic test fixture (not broker evidence)",
        collection_method="constructed in tests",
        broker=BROKER,
        broker_symbol=symbol,
        price_family=family,
        observed_at=observed,
        effective_from=start,
        effective_to=end,
        timestamp_basis=kw.pop("basis", TimestampBasis.UTC_VERIFIED),
        **kw,
    )


def spec(**kw) -> InstrumentSpec:
    values = dict(
        provenance=prov(Category.INSTRUMENT, source=SourceType.BROKER_PLATFORM_SPEC),
        base_currency="EUR",
        quote_currency="USD",
        profit_currency="USD",
        contract_size=Decimal(100000),
        digits=5,
        point=Decimal("0.00001"),
        tick_size=Decimal("0.00001"),
        volume_min=Decimal("0.01"),
        volume_step=Decimal("0.01"),
        volume_max=Decimal(100),
        tick_value=Decimal(1),
        tick_value_currency="USD",
    )
    values.update(kw)
    return InstrumentSpec(**values)


def quotes(spreads=("0.00010", "0.00020"), each=20, start=T0, basis=TimestampBasis.UTC_VERIFIED):
    obs = []
    t = start
    for s in spreads:
        for _ in range(each):
            obs.append(
                SpreadObservation(at=t, bid=Decimal("1.08000"), ask=Decimal("1.08") + Decimal(s))
            )
            t += timedelta(minutes=30)
    return SpreadSample(
        provenance=prov(
            Category.SPREAD, Status.OBSERVED, SourceType.MARKET_QUOTES, end=None, basis=basis
        ),
        quote_kind=SpreadQuoteKind.BID_ASK,
        scope=SpreadScope.HISTORICAL,
        observations=tuple(obs),
    )


def commission(value="7", convention=CommissionConvention.PER_LOT_ROUND_TRIP, **kw):
    per_lot = convention in (
        CommissionConvention.PER_LOT_PER_SIDE,
        CommissionConvention.PER_LOT_ROUND_TRIP,
    )
    return CommissionTerms(
        provenance=kw.pop("provenance", prov(Category.COMMISSION)),
        convention=convention,
        value=Decimal(value),
        currency=kw.pop("currency", "USD"),
        lot_units=kw.pop("lot_units", Decimal(100000) if per_lot else None),
        **kw,
    )


def swap(long="-5", short="1", triple=2, **kw):
    return SwapTerms(
        provenance=kw.pop("provenance", prov(Category.SWAP)),
        kind=SwapKind.PUBLISHED_RATES,
        mode=kw.pop("mode", SwapMode.POINTS),
        long_rate=Decimal(long),
        short_rate=Decimal(short),
        triple_weekday=triple,
        **kw,
    )


def fills():
    out = []
    t = T0
    for slip in ["0.00003"] * 10 + ["0"] * 10 + ["-0.00001"] * 10:
        out.append(
            FillObservation(
                t,
                Side.BUY,
                Leg.ENTRY,
                "market",
                Decimal("1.1"),
                Decimal("1.1") + Decimal(slip),
                Decimal(1),
            )
        )
        t += timedelta(hours=1)
    for _ in range(30):
        out.append(
            FillObservation(
                t, Side.SELL, Leg.EXIT, "market", Decimal("1.1"), Decimal("1.09998"), Decimal(1)
            )
        )
        t += timedelta(hours=1)
    return SlippageSample(
        provenance=prov(Category.SLIPPAGE, Status.OBSERVED, SourceType.EXECUTION_FILLS, end=None),
        fills=tuple(out),
    )


def eurusd_rate(bid="1.0800", ask="1.0802", observed=ENTRY):
    return ConversionRate(
        provenance=prov(
            Category.CONVERSION,
            Status.OBSERVED,
            SourceType.MARKET_QUOTES,
            symbol="EURUSDz",
            observed=observed,
            end=None,
        ),
        base="EUR",
        quote="USD",
        bid=Decimal(bid),
        ask=Decimal(ask),
    )


def full_evidence():
    return [spec(), quotes(), commission(), swap(), fills()]


def request(**kw) -> TradeCostRequest:
    values = dict(
        broker_symbol=SYMBOL,
        account_currency="USD",
        direction=Direction.LONG,
        volume=Decimal(1),
        entry_at=ENTRY,
        entry_price=Decimal("1.1"),
        exits=(ExitLeg(EXIT, Decimal(1), Decimal("1.102")),),
        stop_distance=Decimal("0.0020"),
    )
    values.update(kw)
    return TradeCostRequest(**values)
