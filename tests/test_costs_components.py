"""Transaction-cost evidence: models, spread, commission, swap, slippage, conversion.

Synthetic data only (``tests/cost_fixtures.py``); nothing here is a broker fact.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from cost_fixtures import (
    ENTRY,
    POLICY,
    T0,
    commission,
    eurusd_rate,
    fills,
    prov,
    quotes,
    spec,
    swap,
)

from johanna.risk.costs import commission as cm
from johanna.risk.costs import slippage as sl
from johanna.risk.costs import spread as sp
from johanna.risk.costs import swap as sw
from johanna.risk.costs.conversion import ConversionUnavailable, Converter, round_money
from johanna.risk.costs.models import (
    Category,
    CommissionConvention,
    CommissionTerms,
    FillObservation,
    Leg,
    NotionalBasis,
    Provenance,
    Side,
    SlippageAssumption,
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
from johanna.risk.costs.spread import InsufficientEvidence
from johanna.risk.costs.validation import ValidityPolicy, assess

D = Decimal


# ================================================================ models and provenance
def test_estimated_evidence_cannot_be_declared_verified() -> None:
    with pytest.raises(ValueError, match="cannot be VERIFIED"):
        prov(Category.COMMISSION, Status.VERIFIED, SourceType.ESTIMATE)
    with pytest.raises(ValueError, match="estimation_method"):
        prov(Category.COMMISSION, Status.ESTIMATED, SourceType.ESTIMATE)
    with pytest.raises(ValueError, match="cannot be VERIFIED"):
        prov(Category.SPREAD, Status.VERIFIED, SourceType.MARKET_QUOTES)
    for derived in (Status.EXPIRED, Status.INVALID):
        with pytest.raises(ValueError, match="derived"):
            prov(Category.SPREAD, derived)


def test_exact_symbol_identity_is_preserved() -> None:
    p = prov(Category.INSTRUMENT, symbol="EURUSDc", source=SourceType.BROKER_PLATFORM_SPEC)
    assert (p.broker_symbol, p.price_family) == ("EURUSDc", "EURUSD")
    with pytest.raises(ValueError, match="does not belong"):
        prov(Category.INSTRUMENT, symbol="GBPUSDc")
    with pytest.raises(ValueError, match="6-letter"):
        prov(Category.INSTRUMENT, family="EURUSDc")


@pytest.mark.parametrize(
    "notes",
    ["password: hunter2", "api key ABC", "account number 12345678", "token=abc", "login: 123"],
)
def test_credentials_and_account_numbers_are_refused(notes) -> None:
    with pytest.raises(ValueError, match="credential"):
        prov(Category.SPREAD, Status.OBSERVED, SourceType.MARKET_QUOTES, notes=notes)


def test_floats_and_naive_times_are_refused() -> None:
    with pytest.raises(ValueError, match="not float"):
        CommissionTerms(
            provenance=prov(Category.COMMISSION),
            convention=CommissionConvention.PER_LOT_PER_SIDE,
            value=7.0,
            currency="USD",
            lot_units=D(100000),
        )
    with pytest.raises(ValueError, match="timezone-aware"):
        prov(Category.SPREAD, observed=datetime(2026, 1, 1))


def test_instrument_specification_is_validated() -> None:
    assert spec().pip_size == D("0.0001")
    with pytest.raises(ValueError, match="does not match"):
        spec(point=D("0.0001"))
    with pytest.raises(ValueError, match="price family"):
        spec(base_currency="GBP")
    with pytest.raises(ValueError, match="inconsistent"):
        spec(tick_value=D(10))
    with pytest.raises(ValueError, match="not be zero"):
        spec(contract_size=D(0))
    estimated = prov(
        Category.INSTRUMENT, Status.ESTIMATED, SourceType.ESTIMATE, estimation_method="guess"
    )
    with pytest.raises(ValueError, match="cannot be ESTIMATED"):
        spec(provenance=estimated)
    assert spec(digits=2, point=D("0.01"), tick_size=D("0.01"), tick_value=D(1000)).pip_size is None


# ================================================================ spread
def test_normal_spread_points_and_pips() -> None:
    s, i = quotes(), spec()
    dist = sp.distribution([s], i)
    assert dist["n"] == 40 and dist["p50"] == D("0.00010") and dist["p95"] == D("0.00020")
    assert dist["p95_points"] == D(20) and dist["p95_pips"] == D(2)
    assert sp.leg_cost(D("0.00020"), D(1), i) == D(10)


@pytest.mark.parametrize(("bid", "ask"), [("1.1", "1.1"), ("1.2", "1.1")])
def test_bid_at_or_above_ask_is_invalid(bid, ask) -> None:
    with pytest.raises(ValueError, match="below ask"):
        SpreadObservation(at=T0, bid=D(bid), ask=D(ask))


def test_missing_bid_or_ask_is_invalid() -> None:
    with pytest.raises(ValueError, match="both bid and ask"):
        SpreadObservation(at=T0, bid=D("1.1"))
    with pytest.raises(ValueError, match="needs bid and ask"):
        SpreadObservation(at=T0)


def test_percentiles_are_nearest_rank() -> None:
    values = [D(v) for v in range(1, 11)]
    assert sp.percentile(values, 50) == D(5)
    assert sp.percentile(values, 95) == D(10)
    assert sp.percentile(values, 10) == D(1)
    with pytest.raises(ValueError):
        sp.percentile(values, 0)


def test_spread_widening_is_measured() -> None:
    s = quotes(spreads=("0.00010", "0.00050"), each=20)
    late = (T0 + timedelta(hours=10), T0 + timedelta(days=2))
    result = sp.widening([s], spec(), {"before_close": late}, 50)
    assert result["windows"]["before_close"]["ratio_to_outside"] == D(5)


def test_timezone_uncertainty_is_reported_never_converted() -> None:
    s = quotes(basis=TimestampBasis.SERVER_CLOCK_UNVERIFIED)
    grouped = sp.by_group([s], spec(), "hour")
    assert grouped["timestamp_basis"] == "SERVER_CLOCK_UNVERIFIED"
    assert "not verified" in grouped["warning"]
    assert set(grouped["groups"]) <= {f"{h:02d}" for h in range(24)}  # recorded hours, as is
    est = sp.estimate([s], spec(), 95, 30)
    assert any("not verified UTC" in w for w in est.warnings)


def test_mt5_bar_spread_points_need_a_verified_point_and_stay_low_quality() -> None:
    sample = SpreadSample(
        provenance=prov(Category.SPREAD, Status.OBSERVED, SourceType.HISTORICAL_BARS, end=None),
        quote_kind=SpreadQuoteKind.MT5_BAR_SPREAD_POINTS,
        scope=SpreadScope.HISTORICAL,
        observations=tuple(SpreadObservation(at=T0, spread_points=D(12)) for _ in range(30)),
    )
    with pytest.raises(InsufficientEvidence, match="point size"):
        sp.distribution([sample], None)
    est = sp.estimate([sample], spec(), 95, 30)
    assert est.spread_price == D("0.00012") and "bar minimum" in est.warnings[0]
    grade = assess(sample, ENTRY, policy=POLICY).quality.grade
    assert grade.value == "LOW"
    with pytest.raises(ValueError, match="HISTORICAL_BARS"):
        replace(sample, provenance=prov(Category.SPREAD, Status.OBSERVED, SourceType.MARKET_QUOTES))


def test_too_few_spread_observations_are_insufficient() -> None:
    with pytest.raises(InsufficientEvidence, match="40 spread observations; 41"):
        sp.estimate([quotes()], spec(), 95, 41)


# ================================================================ commission
def leg(terms, lots="1", price="1.1"):
    return cm.leg_charge(terms, spec(), D(lots), D(price))


def test_per_lot_per_side_and_round_trip() -> None:
    assert leg(commission("3.5", CommissionConvention.PER_LOT_PER_SIDE)) == D("3.5")
    assert leg(commission("7", CommissionConvention.PER_LOT_ROUND_TRIP)) == D("3.5")


def test_round_trip_is_never_double_counted_across_partial_closes() -> None:
    rt = commission("7", CommissionConvention.PER_LOT_ROUND_TRIP)
    entry = leg(rt, "1")
    exits = leg(rt, "0.3") + leg(rt, "0.7")
    assert entry + exits == D(7)  # exactly one round trip for one lot


def test_volume_scaling_and_notional_conventions() -> None:
    assert leg(commission("3.5", CommissionConvention.PER_LOT_PER_SIDE), "0.25") == D("0.875")
    per_million = commission(
        "30",
        CommissionConvention.PER_MILLION_NOTIONAL_PER_SIDE,
        notional_basis=NotionalBasis.PROFIT_CURRENCY,
    )
    assert leg(per_million, "2", "1.1") == D("6.6")  # 2 x 100000 x 1.1 = 220000 -> 6.6
    pct = commission(
        "0.002", CommissionConvention.PERCENT_OF_NOTIONAL_PER_SIDE,
        notional_basis=NotionalBasis.BASE_UNITS,
    )  # fmt: skip
    assert leg(pct, "1") == D(2)
    per_fill = commission("1.5", CommissionConvention.PER_TRANSACTION)
    assert leg(per_fill, "0.01") == leg(per_fill, "5") == D("1.5")


def test_unknown_commission_is_not_zero_and_zero_needs_verified_evidence() -> None:
    unknown = CommissionTerms(
        provenance=prov(Category.COMMISSION, Status.UNKNOWN),
        convention=CommissionConvention.PER_LOT_PER_SIDE,
        value=None,
        currency=None,
    )
    with pytest.raises(ValueError, match="unknown"):
        leg(unknown)
    assert assess(unknown, ENTRY, policy=POLICY).usable is False
    estimated = prov(
        Category.COMMISSION, Status.ESTIMATED, SourceType.ESTIMATE, estimation_method="assumed"
    )
    with pytest.raises(ValueError, match="zero commission needs VERIFIED"):
        commission("0", provenance=estimated)
    assert leg(commission("0")) == D(0)  # verified zero is allowed


def test_invalid_or_conflicting_commission_units() -> None:
    with pytest.raises(ValueError, match="lot_units"):
        CommissionTerms(
            provenance=prov(Category.COMMISSION),
            convention=CommissionConvention.PER_TRANSACTION,
            value=D(1),
            currency="USD",
            lot_units=D(100000),
        )
    with pytest.raises(ValueError, match="notional_basis"):
        commission("30", CommissionConvention.PER_MILLION_NOTIONAL_PER_SIDE)
    mismatch = commission("7", lot_units=D(1000))
    assert "per 1000 units" in cm.check(mismatch, spec())
    with pytest.raises(ValueError, match="1000 units"):
        leg(mismatch)


# ================================================================ swap
def test_long_short_positive_negative_swap_per_lot() -> None:
    long_amount, cur = sw.per_rollover_per_lot(swap("-5", "1"), spec(), long=True)
    short_amount, _ = sw.per_rollover_per_lot(swap("-5", "1"), spec(), long=False)
    assert (long_amount, short_amount, cur) == (D(-5), D(1), "USD")
    per_lot = SwapTerms(
        provenance=prov(Category.SWAP), kind=SwapKind.PUBLISHED_RATES,
        mode=SwapMode.CURRENCY_PER_LOT, long_rate=D("-2.5"), short_rate=D("0.4"),
        triple_weekday=4, currency="EUR",
    )  # fmt: skip
    assert sw.per_rollover_per_lot(per_lot, spec(), long=True) == (D("-2.5"), "EUR")


def test_overnight_weekend_and_configurable_triple_day() -> None:
    tue = datetime(2026, 3, 3, 10, tzinfo=UTC)
    assert sw.rollover_units(tue, tue + timedelta(days=1), 2)["units"] == 1  # one night
    # Wednesday triple vs Friday triple over Tue -> Thu
    assert sw.rollover_units(tue, tue + timedelta(days=2), 2)["units"] == 4
    assert sw.rollover_units(tue, tue + timedelta(days=2), 4)["units"] == 2
    fri = datetime(2026, 3, 6, 10, tzinfo=UTC)
    mon = datetime(2026, 3, 9, 10, tzinfo=UTC)
    # Friday rollover only (none on Saturday or Sunday); triple on Friday -> 3, else 1
    assert sw.rollover_units(fri, mon, 4)["units"] == 3
    assert sw.rollover_units(fri, mon, 2)["units"] == 1
    assert sw.has_rollover(tue, tue + timedelta(hours=2)) is False


def test_swap_triple_day_must_come_from_evidence() -> None:
    tue = datetime(2026, 3, 3, 10, tzinfo=UTC)
    with pytest.raises(ValueError, match="triple-swap day is unknown"):
        sw.rollover_units(tue, tue + timedelta(days=2), None)
    with pytest.raises(ValueError, match="triple_weekday"):
        swap(triple=5)
    with pytest.raises(ValueError, match="triple_weekday"):
        swap(triple=None)


def test_missing_swap_evidence_and_disabled_swap() -> None:
    unknown = SwapTerms(
        provenance=prov(Category.SWAP, Status.UNKNOWN), kind=SwapKind.PUBLISHED_RATES,
        mode=SwapMode.POINTS, long_rate=None, short_rate=None, triple_weekday=None,
    )  # fmt: skip
    with pytest.raises(ValueError, match="unknown"):
        sw.per_rollover_per_lot(unknown, spec(), long=True)
    estimated = prov(Category.SWAP, Status.ESTIMATED, SourceType.ESTIMATE, estimation_method="x")
    with pytest.raises(ValueError, match="disabled swap needs VERIFIED"):
        SwapTerms(estimated, SwapKind.ESTIMATED_RATES, SwapMode.DISABLED, None, None, None)
    with pytest.raises(ValueError, match="estimated swap rates"):
        swap(provenance=estimated)


def test_swap_with_invalid_contract_specification_cannot_be_built() -> None:
    with pytest.raises(ValueError):
        spec(contract_size=D(-1))


# ================================================================ slippage
def test_adverse_and_favourable_slippage_for_both_directions() -> None:
    buy_entry = FillObservation(T0, Side.BUY, Leg.ENTRY, "market", D("1.1"), D("1.10002"), D(1))
    sell_exit = FillObservation(T0, Side.SELL, Leg.EXIT, "market", D("1.1"), D("1.09997"), D(1))
    sell_entry = FillObservation(T0, Side.SELL, Leg.ENTRY, "market", D("1.1"), D("1.10001"), D(1))
    buy_exit = FillObservation(T0, Side.BUY, Leg.EXIT, "stop", D("1.1"), D("1.09999"), D(1))
    assert buy_entry.slippage == D("0.00002")  # long entry, adverse
    assert sell_exit.slippage == D("0.00003")  # long exit, adverse
    assert sell_entry.slippage == D("-0.00001")  # short entry, favourable
    assert buy_exit.slippage == D("-0.00001")  # short exit, favourable
    stats = sl.statistics([buy_entry, sell_exit, sell_entry, buy_exit])
    assert (stats["adverse_count"], stats["favourable_count"]) == (2, 2)


def test_slippage_percentiles_and_insufficient_sample() -> None:
    sample = fills()
    assert sl.estimate([sample], Leg.ENTRY, 95, 30).per_side_price == D("0.00003")
    assert sl.estimate([sample], Leg.EXIT, 95, 30).per_side_price == D("0.00002")
    assert sl.estimate([sample], Leg.ENTRY, 50, 30).per_side_price == D(0)  # max(0, median)
    with pytest.raises(InsufficientEvidence, match="31 required"):
        sl.estimate([sample], Leg.ENTRY, 95, 31)


@pytest.mark.parametrize("source", [SourceType.HISTORICAL_BARS, SourceType.MARKET_QUOTES])
def test_slippage_is_never_inferred_from_candles_or_quotes(source) -> None:
    with pytest.raises(ValueError, match="cannot be inferred from candles"):
        SlippageSample(
            provenance=prov(Category.SLIPPAGE, Status.OBSERVED, source),
            fills=fills().fills,
        )


def test_slippage_assumption_is_labelled_estimated() -> None:
    p = prov(Category.SLIPPAGE, Status.ESTIMATED, SourceType.ESTIMATE, estimation_method="0.1 pip")
    est = sl.estimate([SlippageAssumption(p, D("0.00001"))], Leg.ENTRY, 95, 30)
    assert est.status == Status.ESTIMATED and "estimated" in est.warnings[0]
    with pytest.raises(ValueError, match="cannot be VERIFIED"):
        SlippageAssumption(prov(Category.SLIPPAGE), D("0.00001"))


# ================================================================ conversion
def test_direct_and_inverse_conversion_use_the_conservative_side() -> None:
    conv = Converter([eurusd_rate()], POLICY)
    direct = conv.convert(D(100), "EUR", "USD", ENTRY)  # pay EUR: buy EUR at the ask
    assert (direct.amount, direct.side, direct.direction) == (D("108.0200"), "ask", "direct")
    inverse = conv.convert(D("108"), "USD", "EUR", ENTRY)  # pay USD from EUR: sell EUR at bid
    assert (inverse.amount, inverse.side) == (D(100), "bid")
    credit = conv.convert(D(-100), "EUR", "USD", ENTRY)  # a credit is converted smaller
    assert credit.amount == D("-108.0000")
    mid = Converter([eurusd_rate()], POLICY, side="mid").convert(D(100), "EUR", "USD", ENTRY)
    assert (mid.amount, mid.side) == (D("108.0100"), "mid")
    assert conv.convert(D(5), "USD", "USD", ENTRY).direction == "identity"


def test_unavailable_stale_and_historical_mismatched_rates_fail_closed() -> None:
    conv = Converter([eurusd_rate()], POLICY)
    with pytest.raises(ConversionUnavailable):
        conv.convert(D(1), "GBP", "USD", ENTRY)  # no rate, no cross inference
    with pytest.raises(ConversionUnavailable, match="stale"):
        conv.convert(D(1), "EUR", "USD", ENTRY + timedelta(hours=2))  # beyond the 1 h max age
    with pytest.raises(ConversionUnavailable):
        conv.convert(D(1), "EUR", "USD", ENTRY - timedelta(days=30))  # a current rate, old cost
    unbounded = Converter([eurusd_rate()], ValidityPolicy({}))
    with pytest.raises(ConversionUnavailable, match="validity bound"):
        unbounded.convert(D(1), "EUR", "USD", ENTRY)


def test_nearest_rate_is_used_and_equally_near_conflicts_are_refused() -> None:
    near = eurusd_rate("1.1000", "1.1002", observed=ENTRY + timedelta(minutes=5))
    far = eurusd_rate("1.2000", "1.2002", observed=ENTRY + timedelta(minutes=30))
    assert Converter([far, near], POLICY).convert(D(1), "EUR", "USD", ENTRY).rate == D("1.1002")
    other = eurusd_rate("1.1500", "1.1502", observed=ENTRY - timedelta(minutes=5))
    with pytest.raises(ConversionUnavailable, match="conflicting"):
        Converter([near, other], POLICY).convert(D(1), "EUR", "USD", ENTRY)


def test_rounding_is_upwards_and_needs_known_minor_units() -> None:
    assert round_money(D("1.001"), "USD") == D("1.01")
    assert round_money(D("-1.009"), "USD") == D("-1.00")
    assert round_money(D("100.2"), "JPY") == D(101)
    with pytest.raises(ValueError, match="minor units of USC"):
        round_money(D(1), "USC")
    assert round_money(D("1.001"), "USC", {"USC": 2}) == D("1.01")


def test_provenance_rejects_inverted_effective_period() -> None:
    with pytest.raises(ValueError, match="after effective_from"):
        Provenance(
            category=Category.SPREAD, status=Status.OBSERVED, source_type=SourceType.MARKET_QUOTES,
            source_reference="x", collection_method="y", broker="B", broker_symbol="EURUSDz",
            price_family="EURUSD", observed_at=T0, effective_from=T0, effective_to=T0,
        )  # fmt: skip
