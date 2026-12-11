"""Saved risk preferences override the built-in Risk Engine policy (owner decision 2026-12-10).

Full override: the owner's saved values apply in live evaluation, looser ones included, within
the engine's own hard bounds; a combination the engine cannot accept is refused at save time; a
live provider that fails makes evaluation fail closed; research keeps the built-in policy.
"""

from __future__ import annotations

import copy

import pytest
from risk_fixtures import make_fake, propose
from test_trading_config import APPROVED

from johanna.intelligence.strategy_coordination import _estimate
from johanna.persistence import trading_config as tc
from johanna.risk import risk_engine
from johanna.risk.risk_engine import RISK_POLICY, RiskPolicy, current_policy, set_policy_provider


@pytest.fixture(autouse=True)
def _no_provider():
    previous = set_policy_provider(None)
    yield
    set_policy_provider(previous)


def _saved(**risk_and_restrictions):
    cfg = copy.deepcopy(APPROVED)
    for key, value in risk_and_restrictions.items():
        section = "risk" if key in cfg["risk"] else "restrictions"
        cfg.setdefault(section, {})[key] = value
    return tc.validate(cfg)


def test_nothing_saved_keeps_the_built_in_policy() -> None:
    assert tc.effective_policy(None) is RISK_POLICY
    assert current_policy() is RISK_POLICY


def test_looser_values_apply_within_the_engine_bounds() -> None:
    policy = tc.effective_policy(
        _saved(
            risk_per_trade_pct=3,
            daily_risk_limit_pct=6,
            currency_exposure_limit_pct=4,
            correlated_risk_limit_pct=4,
            correlation_limit=0.8,
            min_reward_risk=1.2,
            max_open_positions=10,
        )
    )
    assert (policy.max_risk_per_trade, policy.max_daily_risk) == (0.03, 0.06)
    assert (policy.max_currency_risk, policy.max_correlated_risk) == (0.04, 0.04)
    assert policy.correlation_threshold == 0.8 and policy.min_reward_risk == 1.2
    assert policy.max_open_positions == 10 and policy.risk_capital == "balance"
    # execution stays manual-only and read-only whatever is saved
    assert policy.execution == "manual_only" and policy.mt5_access == "read_only"


def test_a_combination_the_engine_cannot_use_is_refused_at_save_time() -> None:
    with pytest.raises(tc.ConfigError) as caught:
        _saved(risk_per_trade_pct=3)  # above the built-in 2% daily limit
    assert "raise the daily risk limit" in str(caught.value)
    with pytest.raises(tc.ConfigError) as caught:
        _saved(risk_per_trade_pct=2, daily_risk_limit_pct=5)  # above the 1.5% exposure limits
    assert "currency exposure or correlated-group limit" in str(caught.value)
    with pytest.raises(tc.ConfigError):
        _saved(currency_exposure_limit_pct=50)  # beyond the engine's 10% bound


def test_the_live_provider_drives_evaluation_and_a_failing_one_fails_closed() -> None:
    applied = tc.effective_policy(_saved(min_reward_risk=1.5))
    set_policy_provider(lambda: applied)
    assert current_policy() is applied

    def broken():
        raise ValueError("stored configuration no longer validates")

    set_policy_provider(broken)
    with pytest.raises(ValueError):
        current_policy()  # never a silent fallback to another policy


def test_a_larger_per_trade_limit_sizes_a_larger_budget() -> None:
    base = propose(make_fake(), policy=RISK_POLICY)
    looser = RiskPolicy(
        max_risk_per_trade=0.01, max_daily_risk=0.03, max_currency_risk=0.02,
        max_correlated_risk=0.02,
    )  # fmt: skip
    wider = propose(make_fake(), policy=looser)
    assert base["sizing"]["max_risk_per_trade"] == 5.0  # 0.5% of 1000 USC (built-in)
    assert wider["sizing"]["max_risk_per_trade"] == 10.0  # the saved 1%
    assert wider["policy"]["max_risk_per_trade"] == 0.01


def test_the_service_reads_the_live_policy_at_every_evaluation() -> None:
    looser = RiskPolicy(
        max_risk_per_trade=0.01, max_daily_risk=0.03, max_currency_risk=0.02,
        max_correlated_risk=0.02,
    )  # fmt: skip
    set_policy_provider(lambda: looser)
    result = propose(make_fake())  # no fixed policy: the live one applies
    assert result["sizing"]["max_risk_per_trade"] == 10.0


def test_sizing_on_balance_uses_the_balance() -> None:
    fake = make_fake()
    fake.account.update(balance=1200.0, equity=1000.0, profit=-200.0)
    result = propose(fake, policy=RiskPolicy(risk_capital="balance"))
    assert result["sizing"]["reference_capital"] == "balance"
    assert result["sizing"]["max_risk_per_trade"] == 6.0  # 0.5% of the 1200 USC balance
    on_equity = propose(fake, policy=RISK_POLICY)
    assert on_equity["sizing"]["max_risk_per_trade"] == 5.0
    assert "risk_capital" not in on_equity["policy"]  # built-in records unchanged (v9)


def test_the_coordinator_estimate_uses_the_given_minimum() -> None:
    r = {
        "direction": "bullish",
        "market_context": {"price_reference": 1.1000, "atr": 0.0010},
        "structure_reference": {"price": 1.0990},
        "selected_level": {"low": 1.1015, "high": 1.1020},
    }
    # risk 0.00125, reward 0.0015: ratio 1.2
    assert _estimate(r)["meets_minimum"] is False  # built-in 1:2
    assert _estimate(r, 1.1)["meets_minimum"] is True


def test_research_keeps_the_built_in_policy() -> None:
    from johanna.research.replay import assessment

    set_policy_provider(lambda: RiskPolicy(min_reward_risk=1.0))
    assert assessment.RISK_POLICY is risk_engine.RISK_POLICY
