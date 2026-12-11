"""Risk Engine sizing on a ZAR account (fixture; generalisation beyond USC, never production).

The engine reads the account currency from MT5 and must confirm the currency *unit* from the
broker's tick values before any money figure is trusted. For a ZAR account trading USD-quoted
pairs that confirmation needs a verified USD/ZAR conversion, which this version does not have:
the proposal therefore fails closed (no sizing, no volume) instead of assuming a multiplier.
Cost evidence is also USC-scoped. ZAR support must be validated separately before use.
"""

from __future__ import annotations

import pytest
from risk_fixtures import make_fake, propose

ZAR_PER_USD = 18.25


@pytest.fixture
def zar_fake():
    fake = make_fake()
    fake.account["currency"] = "ZAR"
    fake._conversion = lambda symbol, *, loss: ZAR_PER_USD  # ZAR per USD (profit currency)
    tick, contract = 0.00001, 1000.0
    value = tick * contract * ZAR_PER_USD
    fake.symbols["EURUSDc"]["info"] = {
        "trade_tick_value": value,
        "trade_tick_value_profit": value,
        "trade_tick_value_loss": value,
    }
    return fake


def test_zar_account_fails_closed_without_a_verified_unit_confirmation(zar_fake) -> None:
    result = propose(zar_fake)
    assert result["sizing"] is None
    assert result["status"] != "APPROVED_FOR_MANUAL_REVIEW"
    reasons = {item["id"]: item["reason"] for item in result["unverified"]}
    assert "account_currency_unit" in reasons and "ZAR" in reasons["account_currency_unit"]


def test_usc_regression_still_sizes(zar_fake) -> None:
    result = propose(make_fake())
    assert result["sizing"]["currency"] == "USC"
    assert result["status"] == "APPROVED_FOR_MANUAL_REVIEW"
    assert result["sizing"]["volume"]
