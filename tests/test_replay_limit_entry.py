"""Pre-registered entry/stop variant (owner 2026-12-11): a limit entry at the price where the
setup's own stop and target give the minimum reward:risk, a minimum stop distance in ATR14,
and the conservative limit-fill rules. The baseline description and behaviour are unchanged.

Synthetic data only.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from risk_fixtures import BUY_LEVEL, BUY_SYMBOLS, envelope

from johanna.research.replay import CostAssumptions, ExperimentConfig, SimulationAssumptions
from johanna.research.replay.assessment import GROSS_FEASIBLE, REJECTED, assess
from johanna.research.replay.config import DEFAULT_INSTRUMENTS
from johanna.research.replay.simulation import (
    LIMIT_EXPIRED,
    LIMIT_PENDING,
    TARGET_BEFORE_FILL,
    simulate,
)
from johanna.risk.risk_engine import RISK_POLICY

LIMIT = "limit_at_min_reward_risk"
CLOSE_TARGET = (1.23900, 1.24000)  # the baseline rejects this BUY: reward:risk below 2


def _assess(level=CLOSE_TARGET, **kw):
    return assess(
        envelope(level=level)["result"],
        bid=BUY_SYMBOLS["EURUSDc"]["bid"],
        instrument=DEFAULT_INSTRUMENTS["EURUSD"],
        costs=CostAssumptions(spread=0.00008),
        decision_at=datetime(2020, 11, 18, 12, tzinfo=UTC),
        step_seconds=3600,
        max_holding_candles=None,
        **kw,
    )


# ---------------------------------------------------------------- configuration
def test_the_baseline_description_is_unchanged_by_the_new_fields() -> None:
    sim = ExperimentConfig("EURUSD", "H1").describe()["simulation"]
    assert sim == {
        "entry": "next_candle_open",
        "intrabar": "conservative_stop_first",
        "max_holding_candles": None,
        "allow_overlap": False,
    }


def test_the_variant_is_in_the_fingerprint() -> None:
    base = ExperimentConfig("EURUSD", "H1")
    variant = ExperimentConfig(
        "EURUSD",
        "H1",
        simulation=SimulationAssumptions(entry=LIMIT, entry_expiry_candles=6, min_stop_atr=0.5),
    )
    assert variant.describe()["simulation"]["min_stop_atr"] == 0.5
    assert variant.describe()["simulation"]["entry_expiry_candles"] == 6
    assert variant.fingerprint() != base.fingerprint()


@pytest.mark.parametrize(
    "sim",
    [
        {"entry": LIMIT},  # no expiry
        {"entry": LIMIT, "entry_expiry_candles": 0},
        {"entry_expiry_candles": 6},  # expiry without a limit entry
        {"entry": "best_price"},
        {"min_stop_atr": 0},
        {"min_stop_atr": -1.0},
        {"min_stop_atr": float("nan")},
        {"min_stop_atr": True},
    ],
)
def test_invalid_variant_settings_are_refused(sim) -> None:
    with pytest.raises(ValueError):
        ExperimentConfig("EURUSD", "H1", simulation=SimulationAssumptions(**sim))


# ---------------------------------------------------------------- assessment
def test_market_mode_still_rejects_a_close_target() -> None:
    out = _assess()
    assert out["status"] == REJECTED and out["reasons"][0]["id"] == "reward_risk"


def test_a_close_target_becomes_a_two_to_one_limit() -> None:
    market = _assess()
    out = _assess(entry_mode=LIMIT)
    assert out["status"] == GROSS_FEASIBLE and out["entry_mode"] == "limit"
    limit, stop, target = out["limit_entry"], out["stop"], out["target"]
    assert stop < limit < market["entry_reference"]  # a pullback towards the stop
    assert out["entry_reference"] == limit
    assert out["market_reward_risk"] == pytest.approx(market["gross_reward_risk"])
    # rounded towards the stop, so never below the minimum and within one tick of it
    assert out["gross_reward_risk"] >= RISK_POLICY.min_reward_risk
    assert (target - limit) - RISK_POLICY.min_reward_risk * (limit - stop) < 3 * 0.00001
    assert out["risk_distance"] == pytest.approx(limit - stop)


def test_a_setup_already_at_two_to_one_keeps_the_market_entry() -> None:
    wide = BUY_LEVEL  # the fixture's standard feasible BUY
    base, variant = _assess(level=wide), _assess(level=wide, entry_mode=LIMIT)
    assert variant["status"] == base["status"] == GROSS_FEASIBLE
    assert variant["entry_mode"] == "market" and "limit_entry" not in variant
    assert variant["entry_reference"] == base["entry_reference"]


def test_a_stop_closer_than_the_atr_floor_is_rejected() -> None:
    out = _assess(entry_mode=LIMIT, min_stop_atr=50.0)
    assert out["status"] == REJECTED and out["reasons"][0]["id"] == "min_stop_distance"
    assert "ATR14" in out["reasons"][0]["detail"]
    kept = _assess(entry_mode=LIMIT, min_stop_atr=0.01)
    assert kept["status"] == GROSS_FEASIBLE


# ---------------------------------------------------------------- simulation
T = [f"2020-11-10T{h:02d}:00:00Z" for h in range(24)]
LONG = {
    "direction": "bullish",
    "stop": 1.0950,
    "target": 1.1100,
    "entry_mode": "limit",
    "limit_entry": 1.1000,
}
SHORT = {
    "direction": "bearish",
    "stop": 1.1050,
    "target": 1.0900,
    "entry_mode": "limit",
    "limit_entry": 1.1000,
}


def candle(t, o, h, low, c):
    return {"t": t, "o": o, "h": h, "l": low, "c": c}


def run(assessment, candles, expiry=6, costs=None):
    return simulate(
        assessment,
        candles,
        0,
        step_seconds=3600,
        costs=costs or CostAssumptions(),
        max_holding_candles=None,
        expiry_candles=expiry,
    )


def test_limit_fills_at_its_price_after_a_pullback_and_reaches_the_target() -> None:
    out = run(
        LONG,
        [
            candle(T[0], 1.1030, 1.1040, 1.1010, 1.1020),  # no pullback yet
            candle(T[1], 1.1020, 1.1025, 1.0995, 1.1010),  # fills at 1.1000
            candle(T[2], 1.1010, 1.1105, 1.1005, 1.1100),
        ],
    )
    assert out["outcome"] == "completed" and out["entry_mode"] == "limit"
    assert out["fill"] == 1.1000 and out["entry_t"] == T[1]
    assert out["candles_waited_for_fill"] == 2
    assert out["exit_reason"] == "target" and out["gross_r"] == pytest.approx(2.0)


def test_a_favourable_gap_still_fills_at_the_limit() -> None:
    out = run(LONG, [candle(T[0], 1.0980, 1.0990, 1.0970, 1.0985)])
    assert out["fill"] == 1.1000  # never the better open


def test_the_target_never_counts_in_the_fill_candle_but_the_stop_does() -> None:
    both = run(LONG, [candle(T[0], 1.1050, 1.1110, 1.0990, 1.1060)])
    assert both["outcome"] == "unresolved"  # filled; the target touch is ignored
    stopped = run(LONG, [candle(T[0], 1.1030, 1.1035, 1.0940, 1.0960)])
    assert stopped["exit_reason"] == "stop" and stopped["gross_r"] == pytest.approx(-1.0)


def test_a_gap_through_the_stop_on_the_fill_candle_exits_at_the_open() -> None:
    out = run(LONG, [candle(T[0], 1.0940, 1.0960, 1.0930, 1.0950)])
    assert out["exit_reason"] == "stop_gap" and out["gross_r"] < -1.0


def test_the_target_before_a_pullback_cancels_the_order() -> None:
    out = run(
        LONG,
        [
            candle(T[0], 1.1030, 1.1060, 1.1020, 1.1050),
            candle(T[1], 1.1050, 1.1110, 1.1040, 1.1100),
        ],
    )
    assert out["outcome"] == TARGET_BEFORE_FILL and out["last_checked_index"] == 1


def test_an_unfilled_order_expires_after_its_candles() -> None:
    bars = [candle(T[k], 1.1030, 1.1040, 1.1010, 1.1030) for k in range(5)]
    out = run(LONG, bars, expiry=3)
    assert out["outcome"] == LIMIT_EXPIRED and out["last_checked_index"] == 2
    pending = run(LONG, bars[:2], expiry=3)
    assert pending["outcome"] == LIMIT_PENDING


def test_a_buy_limit_fills_on_the_ask_and_a_sell_limit_on_the_bid() -> None:
    spread = CostAssumptions(spread=0.0002)
    # bid low 1.0990 + spread 0.0002 = ask 1.0992 <= 1.1000: filled
    assert run(LONG, [candle(T[0], 1.1030, 1.1040, 1.0990, 1.1010)], costs=spread)["fill"] == 1.1
    # bid low 1.0999 + spread = ask 1.1001 > 1.1000: not filled
    missed = run(LONG, [candle(T[0], 1.1030, 1.1040, 1.0999, 1.1010)], expiry=1, costs=spread)
    assert missed["outcome"] == LIMIT_EXPIRED
    short = run(SHORT, [candle(T[0], 1.0970, 1.1001, 1.0960, 1.0990)], costs=spread)
    assert short["fill"] == 1.1000 and short["entry_mode"] == "limit"


def test_a_limit_entry_without_an_expiry_is_refused() -> None:
    with pytest.raises(ValueError):
        run(LONG, [candle(T[0], 1.1030, 1.1040, 1.0990, 1.1010)], expiry=None)


def test_a_market_assessment_ignores_the_expiry() -> None:
    market = {k: v for k, v in LONG.items() if k not in ("entry_mode", "limit_entry")}
    out = run(market, [candle(T[0], 1.1000, 1.1110, 1.0990, 1.1100)], expiry=None)
    assert out["entry_mode"] == "market" and out["fill"] == 1.1000
