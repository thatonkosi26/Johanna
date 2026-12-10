"""D15 swap-calculator verification against transcribed Exness Standard Cent specifications.

The rates and quotes below were transcribed by the user from the MT5 Specification windows of
a Real Standard Cent account on 2026-12-09. **They are a synthetic test fixture, not production
evidence**: nothing here configures ``COST_TERMS``, approves a cost or a holding period, or
reaches a journal or registry. The holding periods used are synthetic test terms
(``risk_fixtures.synthetic_terms``); production has none, so a negative swap stays UNVERIFIED.

Point size comes from the digits, the swap rate is in points, and the engine converts it with
the MT5 tick value per lot in USC. That is exact for the USD-profit symbols (independent of the
price) and goes through the bid for USDJPYc (profit currency JPY).
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta

import pytest
from risk_fixtures import (
    BUY_LEVEL,
    BUY_SYMBOLS,
    PINNED_AT,
    PRODUCTION_COSTS,
    SELL_LEVEL,
    SELL_SYMBOLS,
    envelope,
    evidence_time,
    pinned_fake,
    propose,
    synthetic_terms,
)

from johanna.risk.cost_evidence import rollover_charges
from johanna.risk.risk_engine import APPROVED, COST_TERMS, UNVERIFIED

# Transcribed broker specification (2026-12-09). Swap type "Points" is MT5 swap_mode 1; the
# triple-swap day is MT5 swap_rollover3days 3 (Wednesday; MT5 counts from Sunday = 0).
TRANSCRIBED_SPEC = {
    "EURUSDc": {"swap_long": -5.9, "swap_short": 0.0, "swap_mode": 1, "swap_rollover3days": 3},
    "GBPUSDc": {"swap_long": -1.8, "swap_short": -0.8, "swap_mode": 1, "swap_rollover3days": 3},
    "USDJPYc": {"swap_long": 0.0, "swap_short": -14.8, "swap_mode": 1, "swap_rollover3days": 3},
}
TRANSCRIBED_USDJPY_QUOTE = {"bid": 161.272, "ask": 161.283, "digits": 3, "point": 0.001}

WED = 2  # rollover_charges counts Monday = 0
HOLDING_24H = 24.0
HOLDING_WEEK = 7 * 24.0


def transcribed_fake(symbols: dict, at: datetime = PINNED_AT):
    """A fake broker whose swap fields are the transcribed specification (labelled synthetic)."""
    fake = pinned_fake(copy.deepcopy(symbols), at=at)
    for name, info in TRANSCRIBED_SPEC.items():
        fake.symbols[name]["info"] = {**fake.symbols[name].get("info", {}), **info}
    return fake


def terms(holding_hours: float | None):
    return synthetic_terms(holding_hours=holding_hours, when=evidence_time(PINNED_AT))


def usdjpy_symbols() -> dict:
    return {**copy.deepcopy(BUY_SYMBOLS), "USDJPYc": dict(TRANSCRIBED_USDJPY_QUOTE)}


def usdjpy_sell_env():
    # bid 161.272: the target below the price, the swing high above it (gross > 1:2)
    return envelope(
        "bearish",
        level=(158.400, 158.500),
        pivot=161.900,
        atr=0.32,
        symbol="USDJPY",
        evaluated_at=PINNED_AT,
    )


def usdjpy_buy_env():
    # ask 161.283: the target above the price, the swing low below it (gross > 1:2). The stop
    # (161.000 - 0.25 x ATR = 160.920) keeps the price risk (~225 USC per lot) inside the fixture
    # account's 5 USC budget at 0.01 lot: a wider stop is (correctly) refused below the minimum.
    return envelope(
        level=(162.300, 162.400), pivot=161.000, atr=0.32, symbol="USDJPY", evaluated_at=PINNED_AT
    )


def eurusd_buy(holding_hours: float | None):
    return propose(
        transcribed_fake(BUY_SYMBOLS),
        envelope(level=BUY_LEVEL, evaluated_at=PINNED_AT),
        costs=terms(holding_hours),
        at=PINNED_AT,
    )


def sell(symbol: str, holding_hours: float | None):
    pair = symbol[:6]
    return propose(
        transcribed_fake(SELL_SYMBOLS),
        envelope("bearish", level=SELL_LEVEL, symbol=pair, evaluated_at=PINNED_AT),
        symbol=pair,
        costs=terms(holding_hours),
        at=PINNED_AT,
    )


def gbpusd_buy(holding_hours: float | None):
    # GBPUSDc quoted at the EURUSDc fixture prices so the fixture envelope applies; a USD-profit
    # swap does not depend on the price (tick value = tick size x contract size x 100)
    symbols = copy.deepcopy(BUY_SYMBOLS)
    symbols["GBPUSDc"] = dict(symbols["EURUSDc"])
    return propose(
        transcribed_fake(symbols),
        envelope(level=BUY_LEVEL, symbol="GBPUSD", evaluated_at=PINNED_AT),
        symbol="GBPUSD",
        costs=terms(holding_hours),
        at=PINNED_AT,
    )


def usdjpy_short_point_value() -> float:
    """USC per point per lot for USDJPYc at the transcribed bid: 0.001 x 1000 JPY / bid x 100."""
    return 0.001 * 1000 / TRANSCRIBED_USDJPY_QUOTE["bid"] * 100


def test_the_fixture_is_not_production_evidence() -> None:
    assert COST_TERMS.configured is False  # nothing here configures production costs
    assert PRODUCTION_COSTS is COST_TERMS


# ====================================================================== 1. EURUSDc / GBPUSDc
@pytest.mark.parametrize(
    ("run", "expected"),
    [
        (lambda: eurusd_buy(HOLDING_WEEK), -5.9),  # -5.9 x 0.00001 x 1000 = -0.059 USD
        (lambda: gbpusd_buy(HOLDING_WEEK), -1.8),  # -0.018 USD
        (lambda: sell("GBPUSDc", HOLDING_WEEK), -0.8),  # -0.008 USD
    ],
    ids=["EURUSDc-long", "GBPUSDc-long", "GBPUSDc-short"],
)
def test_usd_profit_swap_per_rollover_is_exact_in_usc(run, expected) -> None:
    swap = run()["costs"]["swap"]
    assert swap["mode"] == "points" and swap["status"] == "established"
    assert swap["per_rollover_per_lot"] == pytest.approx(expected, abs=1e-9)  # USC, not USD
    # PINNED_AT (mid-session Wednesday) + one week: Wed x3, Thu, Fri, Mon, Tue = 7 charges
    assert swap["charge_units"] == 7
    assert swap["cost_per_lot"] == pytest.approx(-expected * 7, abs=1e-9)


def test_each_direction_uses_its_own_rate() -> None:
    long_, short = gbpusd_buy(HOLDING_WEEK), sell("GBPUSDc", HOLDING_WEEK)
    assert long_["costs"]["swap"]["direction_rate"] == -1.8
    assert short["costs"]["swap"]["direction_rate"] == -0.8
    for result in (long_, short):
        assert result["costs"]["swap"]["long_rate"] == -1.8
        assert result["costs"]["swap"]["short_rate"] == -0.8


# ====================================================================== 2. USDJPYc short
def test_usdjpy_short_swap_converts_jpy_to_usc_at_the_bid() -> None:
    result = propose(
        transcribed_fake(usdjpy_symbols()),
        usdjpy_sell_env(),
        symbol="USDJPY",
        costs=terms(HOLDING_WEEK),
        at=PINNED_AT,
    )
    swap = result["costs"]["swap"]
    assert swap["status"] == "established", swap
    # -14.8 points x 0.001 x 1000 = -14.8 JPY; / 161.272 = -0.091770 USD = -9.177043 USC
    per_rollover = -14.8 * usdjpy_short_point_value()
    assert per_rollover == pytest.approx(-9.177043, abs=1e-6)
    assert swap["per_rollover_per_lot"] == pytest.approx(per_rollover, abs=1e-6)
    assert round(swap["per_rollover_per_lot"], 2) == -9.18
    # the bid (the lower price) gives the larger cost than the ask: conservative
    at_ask = -14.8 * 0.001 * 1000 / TRANSCRIBED_USDJPY_QUOTE["ask"] * 100
    assert swap["per_rollover_per_lot"] < at_ask
    # never the JPY amount and never the USD amount
    assert swap["per_rollover_per_lot"] not in (pytest.approx(-14.8), pytest.approx(-0.09177))
    assert swap["charge_units"] == 7
    assert swap["cost_per_lot"] == pytest.approx(-per_rollover * 7, abs=1e-5)


# ====================================================================== 3. zero-rate directions
@pytest.mark.parametrize(
    "run",
    [
        lambda: sell("EURUSDc", None),  # EURUSDc short: 0
        lambda: propose(  # USDJPYc long: 0
            transcribed_fake(usdjpy_symbols()),
            usdjpy_buy_env(),
            symbol="USDJPY",
            costs=terms(None),
            at=PINNED_AT,
        ),
    ],
    ids=["EURUSDc-short", "USDJPYc-long"],
)
def test_a_zero_rate_direction_needs_no_holding_period(run) -> None:
    result = run()
    swap = result["costs"]["swap"]
    assert swap["direction_rate"] == 0.0
    assert swap["status"] == "established" and swap["cost_per_lot"] == 0.0
    assert swap["holding"]["status"] == "MISSING"  # no holding period was supplied ...
    assert "COST_SWAP_HOLDING_NOT_APPROVED" not in result["costs"]["reason_codes"]  # ... or needed
    assert result["status"] == APPROVED, result.get("unverified")


@pytest.mark.parametrize(
    "run",
    [
        lambda: eurusd_buy(None),  # EURUSDc long: -5.9
        lambda: gbpusd_buy(None),  # GBPUSDc long: -1.8
        lambda: sell("GBPUSDc", None),  # GBPUSDc short: -0.8
        lambda: propose(  # USDJPYc short: -14.8
            transcribed_fake(usdjpy_symbols()),
            usdjpy_sell_env(),
            symbol="USDJPY",
            costs=terms(None),
            at=PINNED_AT,
        ),
    ],
    ids=["EURUSDc-long", "GBPUSDc-long", "GBPUSDc-short", "USDJPYc-short"],
)
def test_a_negative_rate_direction_without_a_holding_period_stays_unverified(run) -> None:
    result = run()
    swap = result["costs"]["swap"]
    assert swap["status"] == "unverified" and swap["cost_per_lot"] is None
    assert swap["reason_code"] == "COST_SWAP_HOLDING_NOT_APPROVED"
    assert "COST_SWAP_HOLDING_NOT_APPROVED" in result["costs"]["reason_codes"]
    assert result["net_reward_risk"]["status"] == "unverified"
    assert result["net_reward_risk"]["value"] is None
    assert result["status"] == UNVERIFIED


def test_production_costs_leave_every_negative_swap_unverified() -> None:
    result = propose(
        transcribed_fake(BUY_SYMBOLS),
        envelope(level=BUY_LEVEL, evaluated_at=PINNED_AT),
        costs=PRODUCTION_COSTS,
        at=PINNED_AT,
    )
    assert result["costs"]["swap"]["reason_code"] == "COST_SWAP_HOLDING_NOT_APPROVED"
    assert result["status"] == UNVERIFIED and result["sizing"]["volume"] is None


# ====================================================================== 4. 0.01 lots
def test_swap_scales_with_the_volume_at_the_minimum_lot() -> None:
    # equity 1,000 USC: 0.5% = 5 USC; ~366 USC price risk + 41.3 USC swap per lot -> 0.01 lot
    result = eurusd_buy(HOLDING_WEEK)
    sizing = result["sizing"]
    assert sizing["volume"] == 0.01
    assert sizing["loss_per_lot"]["swap"] == pytest.approx(41.3, abs=1e-9)  # 7 x 5.9
    assert sizing["loss_per_lot"]["commission"] == 0.0  # synthetic zero commission and
    assert sizing["loss_per_lot"]["slippage"] == 0.0  # slippage: the cost is the swap alone
    # at 0.01 lot: 0.059 USC per rollover, 0.413 USC for the week, reported to the cent
    assert 0.01 * result["costs"]["swap"]["per_rollover_per_lot"] == pytest.approx(-0.059)
    assert sizing["estimated_costs"] == round(0.01 * 41.3, 2) == 0.41
    price = sizing["loss_per_lot"]["price_component"]
    assert sizing["estimated_loss"] == round(0.01 * (price + 41.3), 2)


@pytest.mark.parametrize(
    ("per_rollover", "daily_001", "triple_001"),
    [
        (-5.9, -0.059, -0.177),  # EURUSDc long
        (-1.8, -0.018, -0.054),  # GBPUSDc long
        (-0.8, -0.008, -0.024),  # GBPUSDc short
        (-14.8 * 0.001 * 1000 / 161.272 * 100, -0.0917704, -0.2753113),  # USDJPYc short
    ],
)
def test_independent_reference_values_for_001_lot(per_rollover, daily_001, triple_001) -> None:
    # swap points x point x contract x lots, converted to USC (100 USC = 1 USD)
    assert 0.01 * per_rollover == pytest.approx(daily_001, abs=1e-7)
    assert 0.01 * per_rollover * 3 == pytest.approx(triple_001, abs=1e-7)


# ====================================================================== 5. Wednesday triple, DST
def utc(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def test_the_wednesday_triple_is_charged_in_the_engine() -> None:
    # PINNED_AT is Wednesday 2026-11-18 12:00 UTC (US and UK standard time): a 24 h holding
    # covers that evening's 22:00 UTC rollover only, which is the triple
    result = eurusd_buy(HOLDING_24H)
    swap = result["costs"]["swap"]
    assert swap["triple_swap_day"] == "wednesday"
    assert [e["at_utc"] for e in swap["rollovers"]["events"]] == ["2026-11-18T22:00:00Z"]
    assert swap["charge_units"] == 3
    assert swap["cost_per_lot"] == pytest.approx(3 * 5.9, abs=1e-9)  # 17.70 USC per lot

    jpy = propose(
        transcribed_fake(usdjpy_symbols()),
        usdjpy_sell_env(),
        symbol="USDJPY",
        costs=terms(HOLDING_24H),
        at=PINNED_AT,
    )["costs"]["swap"]
    assert jpy["charge_units"] == 3
    assert jpy["cost_per_lot"] == pytest.approx(3 * 14.8 * usdjpy_short_point_value(), abs=1e-5)
    assert round(jpy["cost_per_lot"], 2) == 27.53


def test_the_triple_is_counted_in_the_uk_us_daylight_saving_gap() -> None:
    # 25 Oct - 1 Nov 2026: London is on GMT, New York still on EDT. 17:00 New York is 21:00
    # UTC; the alternative 22:00 London reading is 22:00 UTC. Wednesday 28 October, 21:30 UTC
    # to Thursday 21:30 UTC: the primary reading charges Thursday once, the alternative charges
    # Wednesday's triple. The larger count is used.
    result = rollover_charges(utc(2026, 10, 28, 21, 30), utc(2026, 10, 29, 21, 30), WED)
    assert result["units_primary"] == 1 and result["units_alternative"] == 3
    assert result["units"] == 3 and result["seasonal_ambiguity"] is True


def test_the_triple_follows_the_us_daylight_saving_change() -> None:
    # Monday 26 October to Friday 6 November 2026, across the US change on 1 November:
    # Wednesday 28 October is charged at 21:00 UTC (EDT), Wednesday 4 November at 22:00 UTC (EST)
    result = rollover_charges(utc(2026, 10, 26, 12), utc(2026, 11, 6, 12), WED)
    events = result["events"]
    triples = [(e["at_utc"], e["units"]) for e in events if e["weekday"] == "wednesday"]
    assert triples == [("2026-10-28T21:00:00Z", 3), ("2026-11-04T22:00:00Z", 3)]
    assert [e["local_date"] for e in events] == [
        "2026-10-26",
        "2026-10-27",
        "2026-10-28",
        "2026-10-29",
        "2026-10-30",
        "2026-11-02",
        "2026-11-03",
        "2026-11-04",
        "2026-11-05",
    ]  # no Saturday or Sunday rollover
    assert result["units_primary"] == 1 + 1 + 3 + 1 + 1 + 1 + 1 + 3 + 1 == 13
    assert result["units"] == 13
    # GBPUSDc short, 1 lot: 13 x 0.8 = 10.40 USC; EURUSDc long: 13 x 5.9 = 76.70 USC
    assert result["units"] * 0.8 == pytest.approx(10.4)
    assert result["units"] * 5.9 == pytest.approx(76.7)


def test_the_triple_follows_the_spring_daylight_saving_change() -> None:
    # US change 8 March 2026, UK 29 March: Wednesday 4 March is 22:00 UTC (EST),
    # Wednesday 11 March is 21:00 UTC (EDT), with the London reading at 22:00 UTC (GMT)
    before = rollover_charges(utc(2026, 3, 4, 12), utc(2026, 3, 4, 12) + timedelta(hours=12), WED)
    assert [(e["at_utc"], e["units"]) for e in before["events"]] == [("2026-03-04T22:00:00Z", 3)]
    after = rollover_charges(utc(2026, 3, 11, 12), utc(2026, 3, 11, 12) + timedelta(hours=12), WED)
    assert [(e["at_utc"], e["units"]) for e in after["events"]] == [("2026-03-11T21:00:00Z", 3)]
    assert after["units_alternative"] == 3 and after["units"] == 3
