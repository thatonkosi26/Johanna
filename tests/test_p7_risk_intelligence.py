"""Phase 7: cost and risk intelligence in the Risk Engine (v8).

Synthetic fixtures only (FakeMT5, synthetic cost terms labelled as test data); no broker, no
credentials, no network. Acceptance IDs refer to ``docs/PHASE_7_ACCEPTANCE_MATRIX.md``.
"""

from __future__ import annotations

import copy
import json

import pytest
from r45_fixtures import AT, buy
from risk_fixtures import (
    BUY_LEVEL,
    BUY_SYMBOLS,
    PRODUCTION_COSTS,
    FixedClock,
    StubAnalysis,
    check_ids,
    envelope,
    evidence_time,
    make_fake,
    negative_swap,
    pinned_fake,
    propose,
    stack,
    synthetic_terms,
)
from test_risk_corrections import run, terms
from test_risk_safeguards import rich
from test_strategy_integration import br_level, proposal, record

from johanna.risk import risk_engine
from johanna.risk.risk_engine import (
    APPROVED,
    CATEGORIES,
    MANDATORY_AREAS,
    REJECTED,
    RISK_ENGINE_VERSION,
    UNVERIFIED,
    RiskPolicy,
    apply_allocation,
)


def position(symbol="EURUSDc", side=0, volume=0.02, open_=1.2400, risk_distance=0.0050):
    """An open position whose MT5 risk to stop is ``risk_distance x 1000 x volume x 100``."""
    sl = open_ - risk_distance if side == 0 else open_ + risk_distance
    return {
        "symbol": symbol,
        "type": side,
        "volume": volume,
        "price_open": open_,
        "sl": round(sl, 5),
        "tp": 0.0,
        "price_current": open_,
        "profit": 0.0,
        "swap": 0.0,
        "time": 0,
    }


def reasons(result: dict, key: str = "rejection_reasons") -> dict:
    return {(r["area"], r["id"]): r for r in result[key]}


WIDE_CURRENCY = RiskPolicy(max_currency_risk=0.05)  # isolates the correlation limit


# ---------------------------------------------------------------- RE-1 / RE-2 structure
def test_version_area_and_categories_are_published() -> None:
    assert RISK_ENGINE_VERSION == 9 and MANDATORY_AREAS[-1] == "exposure"
    result = propose()
    assert result["status"] == APPROVED, check_ids(result, "unverified")
    exposure = result["validations"]["exposure"]
    assert exposure["status"] == "passed"
    assert {c["id"] for c in exposure["checks"]} == {
        "open_positions",
        "currency_exposure",
        "correlated_exposure",
    }
    assert result["categories"] == {"rejection_reasons": [], "unverified": []}
    for area in result["validations"].values():
        for check in area["checks"]:
            assert check["category"] in CATEGORIES
    json.dumps(result, allow_nan=False)


def test_policy_limits_are_validated() -> None:
    with pytest.raises(ValueError, match="max_open_positions"):
        RiskPolicy(max_open_positions=0)
    with pytest.raises(ValueError, match="max_open_positions"):
        RiskPolicy(max_open_positions=True)
    with pytest.raises(ValueError, match="below the per-trade"):
        RiskPolicy(max_currency_risk=0.001)
    with pytest.raises(ValueError):
        RiskPolicy(correlation_threshold=1.5)


# ---------------------------------------------------------------- CX: open positions & currency
def test_open_position_count_limit_rejects() -> None:  # CX-1
    fake = make_fake()
    # four opposite-side EURUSD positions: no currency or correlated overlap, tiny risk
    fake.positions = [position(side=1, volume=0.01, risk_distance=0.001) for _ in range(4)]
    result = propose(fake)
    assert result["status"] == REJECTED
    item = reasons(result)[("exposure", "open_positions")]
    assert item["category"] == "EXPOSURE" and "exceeds the limit of 4" in item["reason"]


def test_three_open_positions_still_fit() -> None:
    fake = make_fake()
    fake.positions = [position(side=1, volume=0.01, risk_distance=0.001) for _ in range(3)]
    result = propose(fake)
    assert result["status"] == APPROVED, check_ids(result) + check_ids(result, "unverified")


def test_currency_headroom_caps_the_sizing_budget() -> None:  # CX-2
    fake = make_fake()
    fake.positions = [position(risk_distance=0.00525)]  # long EUR / short USD risk 10.5 of 15
    result = propose(fake)
    assert result["status"] == APPROVED, check_ids(result) + check_ids(result, "unverified")
    s = result["sizing"]
    assert s["risk_budget"] == pytest.approx(4.5, abs=1e-6)
    assert s["risk_budget_basis"] == "remaining currency-exposure headroom"
    assert s["estimated_loss"] <= 4.5 + 1e-9
    rows = {r["currency"]: r for r in result["exposure"]["currency"]}
    assert rows["EUR"]["direction"] == "long"
    assert rows["EUR"]["existing_risk"] == pytest.approx(10.5)


def test_a_headroom_below_the_minimum_volume_names_the_exposure_category() -> None:
    fake = make_fake()
    fake.positions = [position(risk_distance=0.006)]  # risk 12 -> headroom 3 < 0.01 lot loss
    result = propose(fake)
    assert result["status"] == REJECTED
    item = reasons(result)[("per_trade_risk", "volume_minimum")]
    assert item["category"] == "EXPOSURE" and "currency-exposure headroom" in item["reason"]


def test_exhausted_currency_limit_is_a_rejection() -> None:  # CX-3
    fake = make_fake()
    fake.positions = [position(risk_distance=0.0075)]  # risk 15 = the 1.5% limit
    result = propose(fake)
    assert result["status"] == REJECTED
    assert reasons(result)[("exposure", "currency_exposure")]["category"] == "EXPOSURE"


def test_boundary_headroom_equal_to_the_per_trade_limit_keeps_the_per_trade_basis() -> None:
    fake = make_fake()
    fake.positions = [position(risk_distance=0.005)]  # risk 10 -> headroom 5 == per-trade 5
    result = propose(fake)
    assert result["status"] == APPROVED
    assert result["sizing"]["risk_budget_basis"] == "per-trade limit"


def test_opposite_currency_directions_do_not_count() -> None:  # CX-4 (no netting either way)
    fake = make_fake()
    fake.positions = [position(side=1, risk_distance=0.0075)]  # short EUR / long USD, risk 15
    result = propose(fake, policy=WIDE_CURRENCY)
    rows = {r["currency"]: r for r in result["exposure"]["currency"]}
    assert rows["EUR"]["existing_risk"] == 0 and rows["USD"]["existing_risk"] == 0
    assert result["status"] == APPROVED, check_ids(result) + check_ids(result, "unverified")


# ---------------------------------------------------------------- CR: statistical correlation
def test_a_correlated_same_side_position_uses_the_group_limit() -> None:  # CR-1
    fake = make_fake()
    fake.positions = [position("GBPUSDc", open_=1.3200, risk_distance=0.0075)]  # risk 15
    result = propose(fake, policy=WIDE_CURRENCY)
    assert result["status"] == REJECTED
    item = reasons(result)[("exposure", "correlated_exposure")]
    assert item["category"] == "CORRELATION"
    member = result["exposure"]["correlated_group"]["members"][0]
    assert member["membership"] == "correlated" and member["rho"] > 0.9


def test_opposite_sides_of_correlated_instruments_offset() -> None:  # CR-2
    fake = make_fake()
    fake.positions = [position("GBPUSDc", side=1, open_=1.3200, risk_distance=0.0050)]
    result = propose(fake, policy=WIDE_CURRENCY)
    assert result["status"] == APPROVED, check_ids(result) + check_ids(result, "unverified")
    member = result["exposure"]["correlated_group"]["members"][0]
    assert member["membership"] == "not_correlated" and member["upper"] < 0


def _short_history(symbol: str):
    def hook(sym, rows):
        return rows[-20:] if sym == symbol else rows

    return hook


def test_missing_correlation_evidence_is_unverified_never_zero() -> None:  # CR-3
    fake = make_fake()
    fake.rates_hook = _short_history("GBPUSDc")
    fake.positions = [position("GBPUSDc", open_=1.3200, risk_distance=0.0020)]
    result = propose(fake, policy=WIDE_CURRENCY)
    assert result["status"] == UNVERIFIED
    item = reasons(result, "unverified")[("exposure", "correlation_evidence")]
    assert item["category"] == "CORRELATION"
    member = result["exposure"]["correlated_group"]["members"][0]
    assert member["membership"] == "unknown" and "paired returns" in member["evidence"]


def test_a_certain_breach_is_not_hidden_by_unknown_correlation() -> None:  # CR-4
    fake = make_fake()
    fake.rates_hook = _short_history("GBPUSDc")
    fake.positions = [
        position(risk_distance=0.0075),  # same instrument and side: identity, risk 15
        position("GBPUSDc", open_=1.3200, risk_distance=0.0010),
    ]
    result = propose(fake, policy=WIDE_CURRENCY)
    assert result["status"] == REJECTED
    assert ("exposure", "correlated_exposure") in reasons(result)


def test_no_exposure_means_no_correlation_reads() -> None:
    fake = make_fake()
    _, _, risk = stack(fake, StubAnalysis(envelope(level=BUY_LEVEL)))
    risk.proposal("EURUSD", "H1")
    assert risk.correlation.reads == 0


def test_unavailable_exposure_is_unverified_in_the_exposure_area() -> None:
    fake = make_fake()
    fake.failing_reads = {"positions_get"}
    result = propose(fake)
    assert result["status"] == UNVERIFIED
    assert ("exposure", "exposure_inputs") in reasons(result, "unverified")


# ---------------------------------------------------------------- RE-3: no masking (S12)
def test_s12_free_margin_failure_is_not_hidden_behind_missing_costs() -> None:
    fake = make_fake()
    # free margin 0.3 (= equity - margin, consistent) is below the minimum-volume margin (0.62)
    fake.account.update(margin=999.7, margin_free=0.3)
    result = propose(fake, costs=PRODUCTION_COSTS)
    assert result["status"] == REJECTED
    item = reasons(result)[("margin", "free_margin")]
    assert item["category"] == "MARGIN" and "every possible volume" in item["reason"]
    unverified = reasons(result, "unverified")
    assert unverified[("costs", "net_reward_risk")]["category"] == "COST_EVIDENCE"
    assert result["categories"]["rejection_reasons"] == ["MARGIN"]
    assert {"COST_EVIDENCE", "BLOCKED_BY_COSTS"} <= set(result["categories"]["unverified"])
    assert result["margin"]["mode"] == "bounds"


def test_margin_depending_on_the_cost_inclusive_volume_is_blocked_by_costs() -> None:
    fake = rich()
    # free margin 50 (= equity - margin): the minimum volume fits, the price-only maximum not
    fake.account.update(margin=99_950.0, margin_free=50.0)
    result = run(fake, costs=terms(commission=None))
    assert result["status"] == UNVERIFIED
    item = reasons(result, "unverified")[("margin", "free_margin")]
    assert item["blocked_by"] == "costs" and item["category"] == "BLOCKED_BY_COSTS"
    assert ("margin", "free_margin") in {(b["area"], b["id"]) for b in result["blocked_checks"]}


def test_profit_calculator_disagreement_is_an_independent_unverified() -> None:
    fake = make_fake()
    fake.calc_hook = lambda kind, args, value: value * 1.5 if kind == "profit" else value
    result = propose(fake, costs=PRODUCTION_COSTS)
    assert result["status"] == UNVERIFIED
    item = reasons(result, "unverified")[("per_trade_risk", "mt5_profit_calculator")]
    assert item["category"] == "CALCULATION_INCOMPLETE" and "blocked_by" not in item


def test_broker_checks_run_even_when_the_conversion_is_unverified() -> None:
    fake = make_fake()
    fake.account["trade_allowed"] = False
    result = propose(fake, costs=PRODUCTION_COSTS)
    assert result["status"] == REJECTED
    assert reasons(result)[("broker", "account_trading")]["category"] == "BROKER_SPECIFICATION"


# ---------------------------------------------------------------- CC: cost calculation
def test_established_costs_alone_can_reject_the_net_ratio() -> None:  # CC-4
    result = run(costs=terms(commission=400.0, holding=0, slippage=None))
    assert result["status"] == REJECTED
    item = reasons(result)[("costs", "net_reward_risk_bound")]
    assert item["category"] == "COST_LIMIT" and "can only lower it" in item["reason"]
    impact = result["cost_impact"]
    assert impact["established"] is False and impact["cost_per_lot_lower_bound"] == 400.0
    assert impact["net_reward_risk_upper_bound"] < 2


def test_zero_cost_operation_is_supported_and_explicit() -> None:  # CC-6
    result = run(costs=terms(commission=0.0, holding=0, slippage=0.0))
    assert result["status"] == APPROVED
    impact = result["cost_impact"]
    assert impact["established"] is True and impact["cost_per_lot"] == 0.0
    assert impact["cost_share_of_risk_pct"] == 0.0 and impact["reason_codes"] == []
    assert result["net_reward_risk"]["value"] == pytest.approx(
        impact["price_reward_per_lot"] / impact["price_risk_per_lot"], abs=1e-3
    )


def test_cost_impact_reports_share_and_net_ratio() -> None:  # CC-5
    result = run(costs=terms(commission=20.0, holding=0, slippage=1.0))
    impact = result["cost_impact"]
    assert impact["cost_per_lot"] == pytest.approx(22.0)
    assert impact["cost_share_of_risk_pct"] == pytest.approx(
        22.0 / impact["price_risk_per_lot"] * 100, abs=1e-3
    )
    assert impact["net_reward_risk"] == result["net_reward_risk"]["value"]


def test_production_costs_give_structured_reason_codes() -> None:  # CC-7 / CE-3
    result = propose(costs=PRODUCTION_COSTS)
    codes = result["costs"]["reason_codes"]
    assert "COST_COMMISSION_MISSING" in codes and "COST_SLIPPAGE_MISSING" in codes
    assert result["costs"]["commission"]["cause"] == "cost_evidence"
    assert result["cost_impact"]["components"]["spread"]["status"] == "included_in_prices"


def test_swap_causes_are_distinguished() -> None:  # CE-4 (U2 broker data vs U3 evidence)
    no_holding = run(negative_swap(make_fake()), costs=terms(holding=None))
    swap = no_holding["costs"]["swap"]
    assert swap["reason_code"] == "COST_SWAP_HOLDING_NOT_APPROVED"
    assert swap["cause"] == "cost_evidence"
    fake = make_fake()
    fake.symbols["EURUSDc"]["info"] = {"swap_mode": 6}
    unconvertible = run(fake, costs=terms())["costs"]["swap"]
    assert unconvertible["reason_code"] == "COST_SWAP_MODE_UNCONVERTIBLE"
    assert unconvertible["cause"] == "broker_data"


def test_an_m15_negative_swap_can_be_established_with_an_approved_m15_holding() -> None:  # CE-5
    fake = negative_swap(pinned_fake(copy.deepcopy(BUY_SYMBOLS), at=AT))
    with_m15 = synthetic_terms(
        when=evidence_time(AT), holding_timeframes=("M15", "H1", "H4", "D1"), holding_hours=1.0
    )
    _, _, risk = stack(fake, StubAnalysis(buy("M15")), costs=with_m15, clock=FixedClock(AT))
    result = risk.proposal("EURUSDc", "M15")
    assert result["costs"]["swap"]["status"] == "established"
    assert result["costs"]["swap"]["cost_per_lot"] >= 0
    without = synthetic_terms(when=evidence_time(AT))  # no M15 value: never invented
    _, _, risk = stack(fake, StubAnalysis(buy("M15")), costs=without, clock=FixedClock(AT))
    swap = risk.proposal("EURUSDc", "M15")["costs"]["swap"]
    assert swap["status"] == "unverified"
    assert swap["reason_code"] == "COST_SWAP_HOLDING_NOT_APPROVED"


# ---------------------------------------------------------------- SA: apply_allocation
def test_apply_allocation_is_lower_only_and_does_not_mutate() -> None:
    approved = propose()
    before = copy.deepcopy(approved)
    rejected = apply_allocation(approved, {"outcome": "rejected", "reason": "combined breach"})
    assert approved == before
    assert rejected["status"] == REJECTED and rejected["categories"]["rejection_reasons"] == [
        "ALLOCATION"
    ]
    kept = apply_allocation(approved, {"outcome": "allocated", "reason": "fits"})
    assert kept["status"] == APPROVED and kept["validations"]["allocation"]["status"] == "passed"
    unverified = apply_allocation(approved, {"outcome": "unverified", "category": "CORRELATION"})
    assert unverified["status"] == UNVERIFIED
    base = propose(costs=PRODUCTION_COSTS)
    assert apply_allocation(base, {"outcome": "allocated"})["status"] == UNVERIFIED  # never up
    with pytest.raises(ValueError):
        apply_allocation(approved, {"outcome": "approved"})
    with pytest.raises(ValueError):
        apply_allocation(approved, {"outcome": "rejected", "category": "NOPE"})


# ---------------------------------------------------------------- ST: all four strategies
def strategy_env(sid: str) -> dict:
    env = envelope(level=BUY_LEVEL)
    if sid != "trend_continuation":
        env = record(env, "trend_continuation", "not_qualified")
        env = record(env, sid, level=br_level())
    return env


def strategy_proposal(sid: str, fake=None, costs=None, **kwargs) -> dict:
    env = strategy_env(sid)
    _, _, risk = stack(fake or make_fake(), StubAnalysis(env), costs=costs or terms(), **kwargs)
    return risk.proposal("EURUSD", "H1", sid)


@pytest.mark.parametrize("sid", risk_engine.STRATEGY_IDS)
def test_each_strategy_valid_proposal_passes_every_area(sid) -> None:  # ST-1
    result = strategy_proposal(sid)
    assert result["status"] == APPROVED, check_ids(result) + check_ids(result, "unverified")
    assert result["setup"]["setup"] == sid
    assert all(result["validations"][a]["status"] == "passed" for a in MANDATORY_AREAS)
    assert result["cost_impact"]["established"] is True


@pytest.mark.parametrize("sid", risk_engine.STRATEGY_IDS)
def test_each_strategy_missing_costs_keeps_independent_checks(sid) -> None:  # ST-2
    result = strategy_proposal(sid, costs=PRODUCTION_COSTS)
    assert result["status"] == UNVERIFIED
    assert result["validations"]["broker"]["status"] == "passed"
    assert result["validations"]["margin"]["status"] == "passed"  # evaluated at the bounds
    assert result["blocked_checks"]
    assert "COST_EVIDENCE" in result["categories"]["unverified"]


@pytest.mark.parametrize("sid", risk_engine.STRATEGY_IDS)
def test_each_strategy_conflicting_exposure_is_rejected(sid) -> None:  # ST-3
    fake = make_fake()
    fake.positions = [position(risk_distance=0.0075)]
    result = strategy_proposal(sid, fake=fake)
    assert result["status"] == REJECTED
    assert ("exposure", "currency_exposure") in reasons(result)


@pytest.mark.parametrize("sid", risk_engine.STRATEGY_IDS)
def test_each_strategy_boundary_and_stale_inputs(sid) -> None:  # ST-4
    fake = make_fake()
    fake.positions = [position(risk_distance=0.005)]  # headroom exactly the per-trade limit
    assert strategy_proposal(sid, fake=fake)["status"] == APPROVED
    stale = make_fake()
    stale.account_missing.add("equity")  # invalid / missing account input
    result = strategy_proposal(sid, fake=stale)
    assert result["status"] == UNVERIFIED and result["sizing"] is None


def test_strategy_fixture_matches_the_integration_fixture() -> None:
    # the same hand-built qualified records the strategy-integration tests use
    env = strategy_env("breakout_retest")
    assert env["strategies"]["coordination"]["preferred"] == "breakout_retest"
    assert proposal(env, "breakout_retest")["status"] == APPROVED


# ---------------------------------------------------------------- independent review corrections
def test_review_l3_a_ceiling_calculator_failure_is_not_blocked_by_costs() -> None:
    fake = rich()
    fake.account.update(margin=99_950.0, margin_free=50.0)
    high_margin = {"n": 0}

    def hook(kind, args, value):
        if kind == "margin" and args[2] > 0.01:  # only the maximum-volume request disagrees
            high_margin["n"] += 1
            return value * 1.5
        return value

    fake.calc_hook = hook
    result = run(fake, costs=terms(commission=None))
    item = reasons(result, "unverified")[("margin", "margin_reconciliation")]
    assert item["category"] == "CALCULATION_INCOMPLETE" and "blocked_by" not in item
    assert ("margin", "free_margin") not in {(b["area"], b["id"]) for b in result["blocked_checks"]}


def test_review_l5_a_malformed_estimate_is_unknown_not_a_breach() -> None:
    eff = risk_engine._effective_correlation({"status": "estimated", "rho": None}, True)
    assert eff["upper"] is None


def test_review_l8_the_backend_publishes_the_open_count() -> None:
    fake = make_fake()
    fake.positions = [position(side=1, volume=0.01, risk_distance=0.001)]
    assert propose(fake)["exposure"]["open_count_with_proposal"] == 2
