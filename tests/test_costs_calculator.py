"""Trade cost calculator, validation and fail-closed behaviour (synthetic evidence only)."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from cost_fixtures import (
    CONFIG,
    ENTRY,
    EXIT,
    POLICY,
    T0,
    commission,
    eurusd_rate,
    fills,
    full_evidence,
    prov,
    quotes,
    request,
    spec,
    swap,
)

from johanna.risk.costs.calculator import (
    COMPONENTS,
    Completeness,
    CostConfig,
    Direction,
    ExitLeg,
    calculate,
)
from johanna.risk.costs.models import (
    Category,
    CommissionConvention,
    CommissionTerms,
    SlippageAssumption,
    SourceType,
    SpreadAssumption,
    Status,
    SwapCharge,
)
from johanna.risk.costs.validation import SelectionState, assess, select

D = Decimal


def run(evidence=None, req=None, config=CONFIG):
    return calculate(
        req or request(), full_evidence() if evidence is None else evidence, config,
        calculated_at=T0,
    )  # fmt: skip


def without(category):
    return [e for e in full_evidence() if e.provenance.category != category]


# ================================================================ complete calculation
def test_worked_example_is_complete_and_exact() -> None:
    e = run()
    amounts = {n: c.amount for n, c in e.components.items()}
    assert amounts == {
        "entry_spread": D(10),
        "exit_spread": D(10),
        "entry_commission": D("3.5"),
        "exit_commission": D("3.5"),
        "swap": D(20),
        "entry_slippage": D(3),
        "exit_slippage": D(2),
    }
    assert e.total == D(52) and e.total_per_lot == D(52)
    assert e.total_pips == D("5.2") and e.total_r == D("0.26")
    assert e.completeness == Completeness.COMPLETE and e.net_evaluable and not e.includes_estimates
    assert e.currency == "USD" and e.confidence == "OBSERVED"
    assert e.components["entry_commission"].evidence_status == Status.VERIFIED
    assert e.components["entry_spread"].evidence_status == Status.OBSERVED
    assert len(e.evidence_ids) == 5 and all(i.startswith("ev-") for i in e.evidence_ids)
    assert e.describe()["total"] == "52.00000"


def test_costs_convert_to_another_account_currency() -> None:
    e = run(full_evidence() + [eurusd_rate(observed=ENTRY), eurusd_rate(observed=EXIT)],
            request(account_currency="EUR"))  # fmt: skip
    assert e.completeness == Completeness.COMPLETE and e.currency == "EUR"
    # every USD part is divided by the EUR/USD bid (conservative): 52 / 1.08
    assert e.total == pytest.approx(D(52) / D("1.0800"), abs=D("1e-20"))
    assert e.components["swap"].conversion["parts"][0]["side"] == "bid"
    assert e.total_pips == pytest.approx(D("5.2"), rel=D("0.001"))


def test_short_trade_swap_credit_is_not_counted_in_favour_by_default() -> None:
    e = run(req=request(direction=Direction.SHORT))
    assert e.components["swap"].amount == D(0)
    assert any("credit" in w for w in e.components["swap"].warnings)
    counted = run(req=request(direction=Direction.SHORT),
                  config=replace(CONFIG, count_swap_credits=True))  # fmt: skip
    assert counted.components["swap"].amount == D(-4)  # 4 units x +1 point x 1 USD


def test_no_rollover_means_zero_swap_by_schedule_without_rates() -> None:
    short_hold = request(exits=(ExitLeg(ENTRY + timedelta(hours=2), D(1), D("1.101")),))
    e = run(without(Category.SWAP), short_hold)
    swap_c = e.components["swap"]
    assert swap_c.available and swap_c.amount == D(0) and swap_c.evidence_ids == ()
    assert "no broker rollover" in swap_c.method


def test_partial_closes_are_costed_per_leg() -> None:
    legs = (ExitLeg(ENTRY + timedelta(days=1), D("0.4"), D("1.101")),
            ExitLeg(EXIT, D("0.6"), D("1.102")))  # fmt: skip
    e = run(req=request(exits=legs))
    assert e.components["exit_commission"].amount == D("3.5")  # 0.4 x 3.5 + 0.6 x 3.5
    assert e.components["exit_spread"].amount == D(10)
    # swap: 0.4 lot x 1 unit + 0.6 lot x 4 units = 2.8 units x 5 USD
    assert e.components["swap"].amount == D(14)


def test_actual_booked_swap_takes_precedence() -> None:
    charge = SwapCharge(
        provenance=prov(Category.SWAP, source=SourceType.ACCOUNT_STATEMENT),
        trade_ref="T-1",
        amount=D("-12.34"),
        currency="USD",
    )
    e = run(full_evidence() + [charge], request(trade_ref="T-1"))
    assert e.components["swap"].amount == D("12.34")
    assert any(k.startswith("SWAP:SwapCharge@") for k in e.selections)  # audit trail kept
    assert "booked" in e.components["swap"].method
    other = run(full_evidence() + [charge], request(trade_ref="T-2"))
    assert other.components["swap"].amount == D(20)  # the charge belongs to another trade


# ================================================================ fail-closed rules
@pytest.mark.parametrize(
    ("category", "affected"),
    [
        (Category.SPREAD, {"entry_spread", "exit_spread"}),
        (Category.COMMISSION, {"entry_commission", "exit_commission"}),
        (Category.SWAP, {"swap"}),
        (Category.SLIPPAGE, {"entry_slippage", "exit_slippage"}),
    ],
)
def test_unknown_cost_is_never_zero(category, affected) -> None:
    e = run(without(category))
    assert set(e.missing) == affected
    assert all(e.components[n].amount is None for n in affected)
    assert e.total is None and e.completeness == Completeness.PARTIAL and not e.net_evaluable
    assert e.known_subtotal == sum((c.amount for c in e.components.values() if c.available), D(0))
    assert any("no total" in w for w in e.warnings)
    assert e.confidence.startswith("NONE")


def test_missing_instrument_specification_blocks_dependent_components() -> None:
    e = run(without(Category.INSTRUMENT))
    assert set(e.missing) == set(COMPONENTS)  # the swap holding crosses rollovers here
    assert e.completeness == Completeness.UNAVAILABLE and e.known_subtotal == D(0)
    for name in ("entry_spread", "entry_commission", "entry_slippage"):
        assert "instrument specification" in e.components[name].reasons[0]
    assert e.total is None and e.total_pips is None and e.total_r is None


def test_expired_evidence_is_rejected() -> None:
    old = commission(provenance=prov(Category.COMMISSION, end=ENTRY - timedelta(hours=1)))
    evidence = without(Category.COMMISSION) + [old]
    e = run(evidence)
    assert "entry_commission" in e.missing
    assert "EXPIRED" in e.components["entry_commission"].reasons[0]
    stale = quotes(start=ENTRY - timedelta(days=60))
    stale = replace(stale, provenance=prov(
        Category.SPREAD, Status.OBSERVED, SourceType.MARKET_QUOTES, end=None,
        observed=ENTRY - timedelta(days=60), start=ENTRY - timedelta(days=61),
    ))  # fmt: skip
    e = run(without(Category.SPREAD) + [stale])
    assert (
        "entry_spread" in e.missing
        and "more than 30 days" in e.components["entry_spread"].reasons[0]
    )


def test_open_ended_evidence_without_a_max_age_is_not_current() -> None:
    open_ended = commission(provenance=prov(Category.COMMISSION, end=None))
    a = assess(open_ended, ENTRY, policy=POLICY)
    assert not a.usable and a.effective == Status.EXPIRED and "no validity bound" in a.reasons[0]


def test_invalid_evidence_is_rejected() -> None:
    wrong_lot = commission(lot_units=D(1000))
    e = run(without(Category.COMMISSION) + [wrong_lot])
    assert "entry_commission" in e.missing
    assert "INVALID" in e.components["entry_commission"].reasons[0]
    other_account = commission(provenance=prov(Category.COMMISSION, account_type="Pro"))
    e = run(without(Category.COMMISSION) + [other_account], request(account_type="Standard"))
    assert "INVALID" in e.components["entry_commission"].reasons[0]


def test_evidence_for_another_account_currency_is_invalid() -> None:
    usc = commission(provenance=prov(Category.COMMISSION, account_currency="USC"))
    e = run(without(Category.COMMISSION) + [usc])  # request account currency: USD
    assert "entry_commission" in e.missing
    assert "applies to USC accounts" in e.components["entry_commission"].reasons[0]


def test_quality_explains_source_age_and_sample_size() -> None:
    reasons = assess(quotes(), ENTRY, policy=POLICY).quality.reasons
    assert any(r.startswith("source:") for r in reasons)
    assert any(r.startswith("age at evaluation:") for r in reasons)
    assert any(r.startswith("sample size: 40") for r in reasons)


def test_conflicting_evidence_is_reported_and_not_used() -> None:
    e = run(without(Category.COMMISSION) + [commission("7"), commission("8")])
    assert "entry_commission" in e.missing
    assert "conflicting" in e.components["entry_commission"].reasons[0]
    sel = select([commission("7"), commission("8")], at=ENTRY, policy=POLICY)
    assert sel.state == SelectionState.CONFLICT and sel.chosen == ()


def test_verified_evidence_outranks_an_estimate_without_conflict() -> None:
    estimate = commission(
        "9",
        provenance=prov(
            Category.COMMISSION, Status.ESTIMATED, SourceType.ESTIMATE, estimation_method="guess"
        ),
    )
    e = run(full_evidence() + [estimate])
    assert e.components["entry_commission"].amount == D("3.5")


def test_estimates_are_labelled_and_never_complete() -> None:
    p = prov(Category.SPREAD, Status.ESTIMATED, SourceType.ESTIMATE, estimation_method="2 pips")
    assumption = SpreadAssumption(p, D("0.0002"))
    e = run(without(Category.SPREAD) + [assumption])
    assert e.completeness == Completeness.COMPLETE_WITH_ESTIMATES
    assert e.includes_estimates and set(e.estimated) == {"entry_spread", "exit_spread"}
    assert e.confidence == "ESTIMATED"
    slip = SlippageAssumption(
        prov(Category.SLIPPAGE, Status.ESTIMATED, SourceType.ESTIMATE, estimation_method="0.2 pip"),
        D("0.00002"),
    )
    e = run(without(Category.SLIPPAGE) + [slip])
    assert e.components["entry_slippage"].evidence_status == Status.ESTIMATED


def test_missing_currency_conversion_blocks_normalisation() -> None:
    e = run(req=request(account_currency="EUR"))  # USD costs, no EUR/USD rate
    assert e.total is None and e.completeness == Completeness.UNAVAILABLE
    c = e.components["entry_spread"]
    assert c.native_amount == D(10) and c.native_currency == "USD" and c.amount is None
    assert "conversion USD->EUR" in c.reasons[0]


def test_symbol_evidence_is_never_substituted() -> None:
    plain = commission(provenance=prov(Category.COMMISSION, symbol="EURUSD"))
    e = run(without(Category.COMMISSION) + [plain])
    assert (
        "entry_commission" in e.missing
        and "no commission evidence" in e.components["entry_commission"].reasons[0]
    )


def test_volume_outside_the_specification_is_refused() -> None:
    e = run(req=request(volume=D("0.005"), exits=(ExitLeg(EXIT, D("0.005"), D("1.1")),)))
    assert e.total is None
    assert "outside" in e.components["entry_spread"].reasons[0]


def test_insufficient_slippage_sample_is_unknown() -> None:
    e = run(config=replace(CONFIG, min_slippage_samples=31))
    assert {"entry_slippage", "exit_slippage"} <= set(e.missing)


def test_request_and_config_validation() -> None:
    with pytest.raises(ValueError, match="add up"):
        request(exits=(ExitLeg(EXIT, D("0.5"), D("1.1")),))
    with pytest.raises(ValueError, match="precede"):
        request(exits=(ExitLeg(ENTRY - timedelta(hours=1), D(1), D("1.1")),))
    with pytest.raises(ValueError, match="percentile"):
        CostConfig(POLICY, D(101), D(95), 30, 30)
    with pytest.raises(ValueError, match="positive integer"):
        CostConfig(POLICY, D(95), D(95), 0, 30)
    with pytest.raises(ValueError):
        CommissionTerms(
            provenance=prov(Category.COMMISSION),
            convention=CommissionConvention.PER_LOT_PER_SIDE,
            value=None,
            currency="USD",
            lot_units=D(100000),
        )


def test_the_calculation_is_deterministic() -> None:
    assert run().describe() == run().describe()


def test_holding_beyond_the_schedule_limit_makes_swap_unknown() -> None:
    long_hold = request(exits=(ExitLeg(ENTRY + timedelta(days=70), D(1), D("1.1")),))
    e = run(req=long_hold)
    assert "swap" in e.missing and "rollover schedule" in e.components["swap"].reasons[0]


def test_fixture_values_are_marked_synthetic() -> None:
    for record in full_evidence() + [fills(), swap(), spec()]:
        assert "synthetic" in record.provenance.source_reference
