"""Risk Engine adversarial properties (2026-12-09, Risk Engine completion workstream §7).

The central property: **uncertainty or worse inputs can never make a decision more
permissive.** From one approved baseline, every degradation must give a non-approval, or an
approval whose volume and loss are no larger than the baseline's. Plus determinism (duplicate
evaluations), concurrent evaluations and a restart (fresh services over the same broker state).

Synthetic data only (FakeMT5, pinned clock, synthetic cost terms). No MT5, no network, no
orders: FakeMT5 has no order functions.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from risk_fixtures import (
    BUY_LEVEL,
    PINNED_AT,
    PRODUCTION_COSTS,
    FixedClock,
    StubAnalysis,
    envelope,
    evidence_time,
    pinned_fake,
    propose,
    stack,
    synthetic_terms,
)

from johanna.risk.risk_engine import APPROVED, REJECTED, UNVERIFIED

AT = PINNED_AT


def _fake():
    """A pinned broker with a 100,000 USC account, so the baseline sizes above the minimum
    volume and "no larger volume" is a real constraint."""
    fake = pinned_fake(at=AT)
    fake.account.update(balance=100000.0, equity=100000.0, margin_free=100000.0)
    return fake


def _baseline():
    result = propose(_fake(), at=AT)
    assert result["status"] == APPROVED, (result["rejection_reasons"], result["unverified"])
    assert result["sizing"]["volume"] > 0.01  # above the broker minimum
    return result


def _sizing(result) -> dict:
    return result.get("sizing") or {}


def _loss(result) -> float:
    return _sizing(result).get("estimated_loss") or 0.0


def _no_more_permissive(result, base) -> None:
    assert result["status"] in (APPROVED, REJECTED, UNVERIFIED)
    if result["status"] != APPROVED:
        return
    assert _sizing(result)["volume"] <= base["sizing"]["volume"]
    assert _loss(result) <= _loss(base) + 1e-9


def _spec(fake, **info):
    fake.symbols["EURUSDc"].setdefault("info", {}).update(info)
    return fake


def _account(fake, **values):
    fake.account.update(values)
    return fake


def _hook(name, factor):
    return lambda kind, args, value: (
        None if factor is None and kind == name else value * factor if kind == name else value
    )


# Each degradation: (id, mutate(fake) -> fake, must_refuse)
DEGRADATIONS = [
    ("stale_quote", lambda f: setattr(f, "tick_age_seconds", 60) or f, True),
    ("equity_missing", lambda f: f.account_missing.add("equity") or f, True),
    ("balance_missing", lambda f: f.account_missing.add("balance") or f, True),
    ("free_margin_missing", lambda f: f.account_missing.add("margin_free") or f, True),
    # Consistent account: equity = balance + profit, free margin = equity - margin.
    (
        "insufficient_free_margin",
        lambda f: _account(f, margin=99999.0, margin_free=1.0, margin_level=100.0),
        True,
    ),
    ("positions_read_fails", lambda f: f.failing_reads.add("positions_get") or f, True),
    ("orders_read_fails", lambda f: f.failing_reads.add("orders_get") or f, True),
    ("deals_read_fails", lambda f: f.failing_reads.add("history_deals_get") or f, True),
    ("tick_value_understated", lambda f: _spec(f, trade_tick_value_loss=0.5), True),
    ("tick_value_overstated", lambda f: _spec(f, trade_tick_value_loss=2.0), True),
    ("tick_value_zero", lambda f: _spec(f, trade_tick_value_loss=0.0), True),
    ("contract_size_wrong", lambda f: _spec(f, trade_contract_size=100000.0), True),
    ("tick_size_zero", lambda f: _spec(f, trade_tick_size=0.0), True),
    ("volume_step_zero", lambda f: _spec(f, volume_step=0.0), True),
    ("volume_min_above_size", lambda f: _spec(f, volume_min=150.0), True),
    ("trading_disabled", lambda f: _spec(f, trade_mode=0), True),
    (
        "profit_calculator_missing",
        lambda f: setattr(f, "calc_hook", _hook("profit", None)) or f,
        True,
    ),
    (
        "profit_calculator_disagrees",
        lambda f: setattr(f, "calc_hook", _hook("profit", 1.5)) or f,
        True,
    ),
    (
        "margin_calculator_missing",
        lambda f: setattr(f, "calc_hook", _hook("margin", None)) or f,
        True,
    ),
    (
        "margin_calculator_disagrees",
        lambda f: setattr(f, "calc_hook", _hook("margin", 1.5)) or f,
        True,
    ),
    # Worse but still verifiable inputs: approval allowed only at no larger size.
    (
        "floating_loss_lowers_equity",
        lambda f: _account(f, profit=-40000.0, equity=60000.0, margin_free=60000.0),
        False,
    ),
    ("volume_max_capped", lambda f: _spec(f, volume_max=0.05), False),
]


@pytest.mark.parametrize(
    "mutate,must_refuse", [(m, r) for _, m, r in DEGRADATIONS], ids=[d[0] for d in DEGRADATIONS]
)
def test_degraded_input_is_never_more_permissive(mutate, must_refuse) -> None:
    base = _baseline()
    fake = mutate(_fake())
    result = propose(fake, at=AT)
    _no_more_permissive(result, base)
    if must_refuse:
        assert result["status"] != APPROVED, result["status"]


def test_spread_expansion_never_approves_a_worse_trade() -> None:
    base = _baseline()
    fake = _fake()
    fake.symbols["EURUSDc"]["ask"] = fake.symbols["EURUSDc"]["bid"] + 0.00300  # 30 pips
    result = propose(fake, at=AT)
    _no_more_permissive(result, base)
    assert result["status"] != APPROVED  # the executable reward:risk falls below 1:2


def test_production_cost_terms_never_approve() -> None:
    # COST_TERMS is empty in production: costs are unestablished, so nothing is approvable and
    # no actionable volume is produced (never costs-as-zero).
    result = propose(pinned_fake(at=AT), costs=PRODUCTION_COSTS, at=AT)
    assert result["status"] == UNVERIFIED
    assert result["sizing"]["volume"] is None


def test_missing_slippage_evidence_is_never_treated_as_zero() -> None:
    base = _baseline()
    terms = synthetic_terms(when=evidence_time(AT), slippage=None)
    result = propose(_fake(), costs=terms, at=AT)
    assert result["status"] != APPROVED
    _no_more_permissive(result, base)


def _canonical(result) -> str:
    return json.dumps(result, sort_keys=True, default=str)


def test_duplicate_evaluations_are_identical() -> None:
    first, second = propose(_fake(), at=AT), propose(_fake(), at=AT)
    assert _canonical(first) == _canonical(second)


def test_concurrent_evaluations_match_the_sequential_result() -> None:
    fake = _fake()
    _, _, risk = stack(
        fake,
        StubAnalysis(envelope(level=BUY_LEVEL, evaluated_at=AT)),
        costs=synthetic_terms(when=evidence_time(AT)),
        clock=FixedClock(AT),
    )
    sequential = _canonical(risk.proposal("EURUSD", "H1"))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: _canonical(risk.proposal("EURUSD", "H1")), range(8)))
    assert all(r == sequential for r in results)


def test_restart_with_fresh_services_gives_the_same_decision() -> None:
    fake = _fake()
    before = propose(fake, at=AT)
    after = propose(fake, at=AT)  # new live/account/risk services over the same broker state
    assert _canonical(before) == _canonical(after)
