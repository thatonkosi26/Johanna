"""Position-management rules (manual real-account trading, Milestone A, 2026-12-10): stop-loss
protection is never weakened, and only the exact position the user reviewed can be closed."""

from __future__ import annotations

import math

import pytest

from johanna.execution.position_rules import check_close, check_modification

EURUSD = {
    "bid": 1.23790,
    "ask": 1.23798,
    "point": 0.00001,
    "tick_size": 0.00001,
    "stops_level": 0,
    "freeze_level": 0,
}
LONG = {"side": "buy", "sl": 1.23432, "tp": 1.24600}
SHORT = {"side": "sell", "sl": 1.24200, "tp": 1.23000}


@pytest.mark.parametrize("sl", [None, 0, 0.0, -1.0, math.nan, "1.235", True])
def test_the_stop_loss_can_never_be_removed(sl) -> None:
    problems = check_modification(LONG, EURUSD, stop_loss=sl, take_profit=1.246)
    assert "removing the stop-loss is not permitted" in problems


def test_tightening_is_permitted_and_loosening_is_refused_for_a_buy() -> None:
    assert check_modification(LONG, EURUSD, stop_loss=1.23500, take_profit=1.246) == []
    problems = check_modification(LONG, EURUSD, stop_loss=1.23400, take_profit=1.246)
    assert any("only tightening is permitted" in p for p in problems)


def test_tightening_is_permitted_and_loosening_is_refused_for_a_sell() -> None:
    assert check_modification(SHORT, EURUSD, stop_loss=1.24100, take_profit=1.23) == []
    problems = check_modification(SHORT, EURUSD, stop_loss=1.24300, take_profit=1.23)
    assert any("only tightening is permitted" in p for p in problems)


def test_a_position_without_a_stop_loss_may_gain_one() -> None:
    bare = {"side": "buy", "sl": 0.0, "tp": 0.0}
    assert check_modification(bare, EURUSD, stop_loss=1.23000, take_profit=None) == []
    assert check_modification(bare, EURUSD, stop_loss=None, take_profit=1.25) != []


def test_a_stop_loss_on_the_wrong_side_or_off_grid_is_refused() -> None:
    assert check_modification(LONG, EURUSD, stop_loss=1.23795, take_profit=None)
    assert check_modification(SHORT, EURUSD, stop_loss=1.23790, take_profit=None)
    assert check_modification(LONG, EURUSD, stop_loss=1.234325, take_profit=None)


def test_broker_minimum_distance_applies() -> None:
    near = {**EURUSD, "stops_level": 50}
    problems = check_modification(LONG, near, stop_loss=1.23760, take_profit=None)
    assert "the stop-loss is closer than the broker's minimum distance" in problems


def test_take_profit_rules() -> None:
    assert check_modification(LONG, EURUSD, stop_loss=1.235, take_profit=0) == []  # removed
    assert check_modification(LONG, EURUSD, stop_loss=1.235, take_profit=1.23700)
    assert check_modification(LONG, EURUSD, stop_loss=1.235, take_profit="x")


def test_unknown_inputs_fail_closed() -> None:
    assert check_modification({"side": "?"}, EURUSD, stop_loss=1.2, take_profit=None)
    assert check_modification(LONG, {**EURUSD, "bid": None}, stop_loss=1.235, take_profit=None)
    assert check_modification(LONG, {**EURUSD, "stops_level": None}, stop_loss=1.235,
                              take_profit=None)  # fmt: skip


def test_only_the_exact_reviewed_position_can_be_closed() -> None:
    position = {"ticket": 33, "symbol": "EURUSDc", "side": "buy", "volume": 0.5}
    exact = {"ticket": 33, "symbol": "EURUSDc", "side": "buy", "volume": 0.5}
    assert check_close(position, **exact) == []
    assert check_close(position, **{**exact, "ticket": 34})
    assert check_close(position, **{**exact, "side": "sell"})
    assert check_close(position, **{**exact, "volume": 0.3})
    assert check_close(None, **exact) == ["the position was not found at the broker"]
