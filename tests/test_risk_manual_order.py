"""Risk Engine v10 manual-order mode (Milestone A, manual real-account trading, 2026-12-10).

The same engine validates the user's own order: every v9 mandatory area unchanged, plus the
mandatory ``manual`` area. Properties tested here:

- production (every owner decision open) can never approve a manual order;
- the requested volume is used exactly as given and never enlarged; above the engine's own
  permitted maximum the order is REJECTED with that maximum reported, and the maximum itself
  then validates as the exact order;
- every v9 degradation still refuses (or approves no more than requested) in manual mode;
- strategy-path results are unchanged (version 9, no manual keys, same areas).

Synthetic data only (FakeMT5 has no order functions, pinned clock, synthetic cost terms, and
test-only owner-decision values that are NOT production values). No MT5, no network.
"""

from __future__ import annotations

import json
import math

import pytest
from risk_fixtures import (
    BUY_LEVEL,
    PINNED_AT,
    PRODUCTION_COSTS,
    SELL_SYMBOLS,
    FixedClock,
    StubAnalysis,
    envelope,
    evidence_time,
    pinned_fake,
    stack,
    synthetic_terms,
)
from test_p7_risk_intelligence import position
from test_risk_adversarial import DEGRADATIONS

from johanna.risk.manual_order import (
    DECISIONS,
    MANUAL_ORDER_ENGINE_VERSION,
    MANUAL_ORDER_POLICY,
    DrawdownLimit,
    ManualOrderError,
    ManualOrderPolicy,
    ManualOrderRequest,
    open_decisions,
)
from johanna.risk.risk_engine import (
    APPROVED,
    MANDATORY_AREAS,
    MANUAL_REQUIRED_CHECKS,
    REJECTED,
    RISK_ENGINE_VERSION,
    UNVERIFIED,
)

AT = PINNED_AT
# TEST-ONLY decisions (never production values; production keeps every decision open).
DECIDED = ManualOrderPolicy(
    drawdown=DrawdownLimit(max_fraction=0.10, reference="test reference equity"),
    max_spread_points={"EURUSDc": 20, "GBPUSDc": 20, "USDJPYc": 20},
    max_deviation_points=10,
    confirmation_ttl_seconds=15,
    account_type_confirmed=True,
    # 2026-12-10: the daily M-1 limit and the M-6 expected profile (FakeMT5's synthetic account)
    daily_drawdown=DrawdownLimit(max_fraction=0.05, reference="test day-start balance"),
    expected_account={
        "company": "Exness Technologies Ltd",
        "server": "Exness-MT5Trial9",
        "account_type": "demo",
        "currency": "USC",
    },
)
# The guardrail state and calendar assessment the manual checks need (TEST ONLY: clear).
CLEAR_GUARDRAILS = {"status": "not_configured", "checks": [], "blocking": [], "restrictions": []}
CLEAR_EVENTS = {"restrictions": [], "considered_events": 0, "clear": True}
STOP, TARGET = 1.23432, 1.24600  # the v9 baseline's levels: risk 366, reward 802 points
SELL_STOP, SELL_TARGET = 0.96568, 0.95400


def _fake():
    fake = pinned_fake(at=AT)
    fake.account.update(balance=100000.0, equity=100000.0, margin_free=100000.0)
    return fake


def _risk(
    fake=None, *, policy=DECIDED, costs=None, reference=100000.0, clock=None,
    daily_reference=100000.0, guardrails=CLEAR_GUARDRAILS, events=CLEAR_EVENTS,
):  # fmt: skip
    fake = fake if fake is not None else _fake()
    costs = costs if costs is not None else synthetic_terms(when=evidence_time(AT))
    _, _, risk = stack(
        fake,
        StubAnalysis(envelope(level=BUY_LEVEL, evaluated_at=AT)),
        costs=costs,
        clock=clock or FixedClock(AT),
        manual_policy=policy,
        drawdown_reference=lambda: reference,
        daily_drawdown_reference=lambda: daily_reference,
        guardrails=(lambda: guardrails) if guardrails is not None else None,
        event_risk=(lambda symbol, at: events) if events is not None else None,
    )
    return risk


def manual(volume=0.5, side="buy", stop=STOP, target=TARGET, *, symbol="EURUSDc", **kwargs):
    fake = kwargs.pop("fake", None)
    order = ManualOrderRequest(side=side, volume=volume, stop_loss=stop, take_profit=target)
    return _risk(fake, **kwargs).manual_order(symbol, order)


def ids(result, key="rejection_reasons"):
    return {(r["area"], r["id"]) for r in result[key]}


def _baseline_strategy_volume() -> float:
    result = _risk().proposal("EURUSD", "H1")
    assert result["status"] == APPROVED, (result["rejection_reasons"], result["unverified"])
    return result["sizing"]["volume"]


# ---------------------------------------------------------------- production fails closed
def test_production_policy_never_approves_and_names_every_open_decision() -> None:
    result = manual(policy=MANUAL_ORDER_POLICY)
    assert result["status"] == UNVERIFIED
    assert result["mode"] == "manual_order"
    assert result["risk_engine_version"] == MANUAL_ORDER_ENGINE_VERSION == 10
    open_ = {r["id"] for r in result["unverified"] if r["category"] == "OWNER_DECISION"}
    assert open_ >= {"spread", "deviation", "confirmation_expiry", "account_type", "drawdown"}
    assert open_decisions(MANUAL_ORDER_POLICY) == ["M-1", "M-2", "M-3", "M-5", "M-6"]
    assert [d["id"] for d in DECISIONS] == [f"M-{n}" for n in range(1, 8)]


def test_production_costs_block_even_with_every_decision_made() -> None:
    result = manual(costs=PRODUCTION_COSTS)
    assert result["status"] == UNVERIFIED
    assert result["sizing"]["volume"] is None
    assert "COST_EVIDENCE" in result["categories"]["unverified"]
    # the drawdown cannot be established without the final (cost-inclusive) loss
    assert ("manual", "drawdown") in ids(result, "unverified")


@pytest.mark.parametrize(
    "field_, value",
    [
        ("drawdown", None),
        ("max_spread_points", None),
        ("max_deviation_points", None),
        ("confirmation_ttl_seconds", None),
        ("account_type_confirmed", None),
    ],
)
def test_each_open_decision_alone_blocks_approval(field_, value) -> None:
    values = {
        "drawdown": DECIDED.drawdown,
        "max_spread_points": DECIDED.max_spread_points,
        "max_deviation_points": DECIDED.max_deviation_points,
        "confirmation_ttl_seconds": DECIDED.confirmation_ttl_seconds,
        "account_type_confirmed": DECIDED.account_type_confirmed,
        field_: value,
    }
    result = manual(policy=ManualOrderPolicy(**values))
    assert result["status"] == UNVERIFIED
    assert "OWNER_DECISION" in result["categories"]["unverified"]


# ---------------------------------------------------------------- volume: exact, never enlarged
def test_decided_policy_approves_the_exact_requested_volume() -> None:
    result = manual(volume=0.5)
    assert result["status"] == APPROVED, (result["rejection_reasons"], result["unverified"])
    assert result["sizing"]["volume"] == 0.5
    assert result["sizing"]["manual_volume"]["requested"] == 0.5
    assert result["sizing"]["manual_volume"]["within_maximum"] is True
    assert result["proposal"]["stop_loss"] == STOP and result["proposal"]["take_profit"] == TARGET
    assert result["proposal"]["entry_price"] == 1.23798  # the ask (BUY)
    passed = {c["id"] for c in result["validations"]["manual"]["checks"]}
    assert set(MANUAL_REQUIRED_CHECKS) <= passed


def test_small_request_is_not_raised_to_the_permitted_maximum() -> None:
    result = manual(volume=0.02)
    assert result["status"] == APPROVED
    assert result["sizing"]["volume"] == 0.02
    assert result["sizing"]["manual_volume"]["permitted_maximum"] > 0.02


def test_request_above_the_maximum_is_rejected_with_the_maximum_reported() -> None:
    permitted = _baseline_strategy_volume()  # same stop-loss as the v9 baseline
    result = manual(volume=50.0)
    assert result["status"] == REJECTED
    assert ("manual", "permitted_volume") in ids(result)
    assert result["sizing"]["volume"] is None  # nothing actionable is offered
    assert result["sizing"]["manual_volume"]["permitted_maximum"] == permitted
    reason = next(r for r in result["rejection_reasons"] if r["id"] == "permitted_volume")
    assert f"{permitted} lots" in reason["reason"] and reason["category"] == "RISK_LIMIT"
    # the reported maximum, requested explicitly, validates as that exact order
    again = manual(volume=permitted)
    assert again["status"] == APPROVED and again["sizing"]["volume"] == permitted


def test_maximum_is_never_above_the_strategy_engine_sizing() -> None:
    permitted = _baseline_strategy_volume()
    result = manual(volume=permitted + 0.01)
    assert result["status"] == REJECTED


@pytest.mark.parametrize("volume", [0.015, 0.001, 300.0])
def test_volume_off_the_broker_grid_is_rejected(volume) -> None:
    result = manual(volume=volume)
    assert result["status"] == REJECTED
    assert ("manual", "volume_grid") in ids(result) or ("manual", "permitted_volume") in ids(result)


# ---------------------------------------------------------------- construction (v9 rules)
def test_buy_stop_above_the_bid_is_rejected() -> None:
    result = manual(stop=1.23800)
    assert result["status"] == REJECTED
    assert ("construction", "stop_direction") in ids(result)


def test_sell_stop_below_the_ask_is_rejected_and_valid_sell_approves() -> None:
    fake = pinned_fake(symbols=SELL_SYMBOLS, at=AT)
    fake.account.update(balance=100000.0, equity=100000.0, margin_free=100000.0)
    bad = manual(side="sell", stop=0.96100, target=SELL_TARGET, fake=fake)
    assert bad["status"] == REJECTED and ("construction", "stop_direction") in ids(bad)
    fake = pinned_fake(symbols=SELL_SYMBOLS, at=AT)
    fake.account.update(balance=100000.0, equity=100000.0, margin_free=100000.0)
    good = manual(side="sell", volume=0.3, stop=SELL_STOP, target=SELL_TARGET, fake=fake)
    assert good["status"] == APPROVED, (good["rejection_reasons"], good["unverified"])
    assert good["direction"] == "SELL" and good["proposal"]["entry_price"] == 0.96200


def test_missing_take_profit_is_rejected_under_the_unchanged_policy() -> None:
    result = manual(target=None)
    assert result["status"] == REJECTED
    assert ("construction", "take_profit") in ids(result)


def test_take_profit_on_the_wrong_side_is_rejected() -> None:
    result = manual(target=1.23000)
    assert result["status"] == REJECTED
    assert ("construction", "target_direction") in ids(result)


def test_reward_risk_below_the_policy_minimum_is_rejected() -> None:
    result = manual(target=1.24300)  # 502 points for 366 risk: 1.37
    assert result["status"] == REJECTED
    assert ("construction", "reward_risk") in ids(result)


def test_off_tick_prices_are_rejected_not_rounded() -> None:
    result = manual(stop=1.234325)
    assert result["status"] == REJECTED
    assert ("broker", "price_precision") in ids(result)
    assert result["proposal"]["stop_loss"] == 1.234325  # shown exactly as entered


# ---------------------------------------------------------------- manual area decisions
def test_spread_above_the_decided_limit_is_rejected() -> None:
    policy = ManualOrderPolicy(**{**_decided_kwargs(), "max_spread_points": {"EURUSDc": 5}})
    result = manual(policy=policy)  # spread 8 points
    assert result["status"] == REJECTED
    assert ("manual", "spread") in ids(result)


def test_symbol_without_a_decided_spread_limit_is_unverified() -> None:
    policy = ManualOrderPolicy(**{**_decided_kwargs(), "max_spread_points": {"GBPUSDc": 20}})
    result = manual(policy=policy)
    assert result["status"] == UNVERIFIED
    assert ("manual", "spread") in ids(result, "unverified")


def test_account_type_denied_by_the_owner_is_rejected() -> None:
    policy = ManualOrderPolicy(**{**_decided_kwargs(), "account_type_confirmed": False})
    assert manual(policy=policy)["status"] == REJECTED


def test_drawdown_reference_missing_is_unverified() -> None:
    result = manual(reference=None)
    assert result["status"] == UNVERIFIED
    assert ("manual", "drawdown_reference") in ids(result, "unverified")


def test_drawdown_beyond_the_limit_is_rejected() -> None:
    # equity 100,000 already 9.9% below a 111,000 reference; the stop-loss loss would cross 10%
    result = manual(volume=1.0, reference=111000.0)
    assert result["status"] == REJECTED
    reason = next(r for r in result["rejection_reasons"] if r["id"] == "drawdown")
    assert reason["category"] == "RISK_LIMIT"


# ---------------------------------------------------------------- v9 areas still bind
@pytest.mark.parametrize(
    "name, mutate, must_refuse", DEGRADATIONS, ids=[d[0] for d in DEGRADATIONS]
)
def test_every_v9_degradation_still_binds_a_manual_order(name, mutate, must_refuse) -> None:
    requested = 0.5
    result = manual(volume=requested, fake=mutate(_fake()))
    if must_refuse:
        assert result["status"] != APPROVED, name
    elif result["status"] == APPROVED:
        assert result["sizing"]["volume"] == requested  # exact, never more


def test_open_position_limit_binds_a_manual_order() -> None:
    fake = _fake()
    fake.positions = [position(side=1, volume=0.01, risk_distance=0.001) for _ in range(4)]
    result = manual(fake=fake)
    assert result["status"] == REJECTED
    assert "EXPOSURE" in result["categories"]["rejection_reasons"]


def test_existing_risk_lowers_the_permitted_maximum() -> None:
    clean = manual(volume=50.0)["sizing"]["manual_volume"]["permitted_maximum"]
    fake = _fake()
    # long EUR / short USD risk 1,300 USC: 200 USC currency headroom left of the 1,500 limit,
    # below the 500 USC per-trade limit, so the permitted maximum must fall
    fake.positions = [position(volume=2.6, risk_distance=0.0050)]
    loaded = manual(volume=50.0, fake=fake)["sizing"]["manual_volume"]["permitted_maximum"]
    assert 0 < loaded < clean


def test_stale_quote_blocks_a_manual_order() -> None:
    fake = _fake()
    fake.tick_age_seconds = 60
    result = manual(fake=fake)
    assert result["status"] == UNVERIFIED
    assert ("data", "quote_fresh") in ids(result, "unverified")


# ---------------------------------------------------------------- determinism and shape
def test_identical_orders_give_identical_results() -> None:
    a, b = manual(volume=0.4), manual(volume=0.4)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_strategy_results_are_unchanged_by_v10() -> None:
    result = _risk().proposal("EURUSD", "H1")
    assert result["risk_engine_version"] == RISK_ENGINE_VERSION == 9
    assert result["versions"]["risk_engine_version"] == 9
    assert "manual_policy_fingerprint" not in result["versions"]
    for key in ("mode", "manual_order", "manual_policy"):
        assert key not in result
    assert set(result["validations"]) == set(MANDATORY_AREAS)
    assert "manual_volume" not in (result["sizing"] or {})


def test_manual_results_carry_the_policy_fingerprint() -> None:
    a = manual()["versions"]["manual_policy_fingerprint"]
    b = manual(policy=MANUAL_ORDER_POLICY)["versions"]["manual_policy_fingerprint"]
    assert a.startswith("sha256:") and a != b


def test_a_manual_check_that_never_ran_is_not_a_pass() -> None:
    # calculators unavailable: finalise returns before the drawdown check runs
    fake = _fake()
    fake.calc_hook = lambda kind, args, value: None
    result = manual(fake=fake)
    assert result["status"] != APPROVED


# ---------------------------------------------------------------- request and policy parsing
@pytest.mark.parametrize(
    "body, message",
    [
        ({"side": "buy", "volume": 0.1}, "missing"),
        ({"side": "buy", "volume": 0.1, "stop_loss": 1.2, "price": 1.3}, "unknown"),
        ({"side": "hold", "volume": 0.1, "stop_loss": 1.2}, "side"),
        ({"side": "buy", "volume": True, "stop_loss": 1.2}, "volume"),
        ({"side": "buy", "volume": "0.1", "stop_loss": 1.2}, "volume"),
        ({"side": "buy", "volume": math.nan, "stop_loss": 1.2}, "volume"),
        ({"side": "buy", "volume": -0.1, "stop_loss": 1.2}, "volume"),
        ({"side": "buy", "volume": 0.1, "stop_loss": 0}, "stop_loss"),
        ({"side": "buy", "volume": 0.1, "stop_loss": 1.2, "take_profit": math.inf}, "take_profit"),
        ({"side": 1, "volume": 0.1, "stop_loss": 1.2}, "side"),
    ],
)
def test_malformed_requests_are_refused(body, message) -> None:
    with pytest.raises(ManualOrderError, match=message):
        ManualOrderRequest.from_body(body)


def test_request_values_are_kept_exactly() -> None:
    order = ManualOrderRequest.from_body(
        {"side": " BUY ", "volume": 0.37, "stop_loss": 1.23432, "take_profit": 1.246}
    )
    assert order.view() == {
        "side": "buy",
        "volume": 0.37,
        "stop_loss": 1.23432,
        "take_profit": 1.246,
    }


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_deviation_points": True},
        {"max_deviation_points": -1},
        {"confirmation_ttl_seconds": 0},
        {"confirmation_ttl_seconds": 600},
        {"max_spread_points": {"EURUSDc": -1}},
        {"account_type_confirmed": "yes"},
    ],
)
def test_invalid_owner_decision_values_are_refused(kwargs) -> None:
    with pytest.raises(ManualOrderError):
        ManualOrderPolicy(**kwargs)


@pytest.mark.parametrize("fraction", [0, 1, 1.5, math.nan])
def test_invalid_drawdown_limits_are_refused(fraction) -> None:
    with pytest.raises(ManualOrderError):
        DrawdownLimit(max_fraction=fraction, reference="x")


def _decided_kwargs() -> dict:
    return {
        "drawdown": DECIDED.drawdown,
        "max_spread_points": DECIDED.max_spread_points,
        "max_deviation_points": DECIDED.max_deviation_points,
        "confirmation_ttl_seconds": DECIDED.confirmation_ttl_seconds,
        "account_type_confirmed": DECIDED.account_type_confirmed,
    }
