"""D15/D16: production cost-gate reconciliation and the four-strategy approval pathway.

Everything here is synthetic and labelled so: the fixtures demonstrate that the pathway works,
never that real broker evidence exists. Registry tests use throw-away journals in pytest's
temporary directory (no production database or journal is touched).
"""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from risk_fixtures import (
    BUY_LEVEL,
    PRODUCTION_COSTS,
    StubAnalysis,
    check_ids,
    envelope,
    fixture_broker_terms,
    make_fake,
    negative_swap,
    stack,
)
from test_journal_store import started
from test_mt5_cost_collector import cent_mt5, setup_guard
from test_p7_risk_intelligence import position, reasons
from test_risk_corrections import terms
from test_strategy_integration import br_level, record

from johanna.persistence import journal_store as js
from johanna.risk import risk_engine
from johanna.risk.cost_evidence import ACCOUNT_TYPE, CostComponent, CostTerms, HoldingAssumption
from johanna.risk.cost_gate import ProductionCostGate, evidence_class, static_view
from johanna.risk.cost_policy import CostPolicyRegistry, confirmation_value
from johanna.risk.costs.admission import SYNTHETIC_PREFIX, admit, records_from_capture
from johanna.risk.costs.models import (
    Category,
    CommissionConvention,
    CommissionTerms,
    InstrumentSpec,
    Provenance,
    SlippageAssumption,
    SourceType,
    SpreadObservation,
    SpreadQuoteKind,
    SpreadSample,
    SpreadScope,
    Status,
    SwapKind,
    SwapMode,
    SwapTerms,
)
from johanna.risk.risk_engine import APPROVED, REJECTED, UNVERIFIED, apply_allocation
from scripts import collect_mt5_cost_evidence as collector

T = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def now() -> datetime:
    return datetime.now(UTC)


# ====================================================================== admission (costs/)
def prov(category=Category.COMMISSION, **change) -> Provenance:
    base = {
        "category": category,
        "status": Status.VERIFIED,
        "source_type": SourceType.BROKER_DOCUMENT,
        "source_reference": "https://example.invalid/standard-cent-terms",
        "collection_method": "reviewed broker document",
        "broker": "Exness",
        "broker_symbol": "EURUSDc",
        "price_family": "EURUSD",
        "observed_at": T - timedelta(days=1),
        "effective_from": T - timedelta(days=1),
        "account_type": "Standard Cent",
        "account_currency": "USC",
    }
    return Provenance(**{**base, **change})


def commission(value="0", convention=CommissionConvention.PER_LOT_PER_SIDE, **change):
    return CommissionTerms(
        provenance=prov(**change),
        convention=convention,
        value=Decimal(value),
        currency="USD",
        lot_units=Decimal("1000"),
    )


def slippage(per_side="0.00002", **change):
    p = {
        "status": Status.ESTIMATED,
        "source_type": SourceType.ESTIMATE,
        "estimation_method": "documented bound",
        **change,
    }
    return SlippageAssumption(provenance=prov(Category.SLIPPAGE, **p), per_side_price=per_side)


LIVE = {"EURUSDc": fixture_broker_terms()["EURUSDc"]}


def test_a_verified_standard_cent_commission_is_admitted_provisional_never_verified() -> None:
    result = admit(commission("0.035"), at=T, live_terms=LIVE)
    c = result.component
    assert result.admitted and result.evidence_class == "production"
    assert c.status == "PROVISIONAL" and c.approved_at_utc is None  # approval is the user's
    assert (c.component, c.value, c.currency, c.basis, c.lot_units) == (
        "commission",
        0.035,
        "USD",
        "per_side",
        1000.0,
    )
    assert c.account_type == ACCOUNT_TYPE and c.instruments == ("EURUSDc",)
    assert c.broker_terms == LIVE and "BROKER-PUBLISHED" in c.source_description


def test_a_zero_commission_is_admitted_as_an_explicit_value() -> None:
    assert admit(commission("0"), at=T, live_terms=LIVE).component.value == 0.0


def test_without_a_live_fingerprint_the_record_cannot_later_be_approved() -> None:
    assert admit(commission(), at=T).component.broker_terms is None


@pytest.mark.parametrize(
    ("record", "code"),
    [
        (commission(source_reference="synthetic fixture"), "SYNTHETIC_EVIDENCE"),
        (commission(broker="Other Broker"), "BROKER_NOT_APPLICABLE"),
        (commission(account_type="Standard"), "ACCOUNT_TYPE_NOT_APPLICABLE"),
        (commission(account_type=None), "ACCOUNT_TYPE_NOT_APPLICABLE"),
        (commission(account_currency="USD"), "ACCOUNT_CURRENCY_MISMATCH"),
        (
            commission(broker_symbol="EURUSDm", price_family="EURUSD"),
            "INSTRUMENT_NOT_APPLICABLE",
        ),
        (commission(broker_symbol="EURUSD"), "INSTRUMENT_NOT_APPLICABLE"),
        (commission(effective_to=T + timedelta(days=5)), "END_DATE_NOT_REPRESENTABLE"),
        (commission(observed_at=T + timedelta(hours=1)), "EVIDENCE_FROM_FUTURE"),
        (
            commission(source_type=SourceType.ACCOUNT_STATEMENT),
            "COMMISSION_STATEMENT_NOT_A_RATE",
        ),
        (
            CommissionTerms(
                provenance=prov(
                    status=Status.ESTIMATED,
                    source_type=SourceType.ESTIMATE,
                    estimation_method="guess",
                ),
                convention=CommissionConvention.PER_LOT_PER_SIDE,
                value=Decimal("1"),
                currency="USD",
                lot_units=Decimal("1000"),
            ),
            "COMMISSION_NOT_AUTHORITATIVE",
        ),
        (
            CommissionTerms(
                provenance=prov(),
                convention=CommissionConvention.PER_MILLION_NOTIONAL_PER_SIDE,
                value=Decimal("3"),
                currency="USD",
                notional_basis="BASE_UNITS",
            ),
            "COMMISSION_CONVENTION_UNSUPPORTED",
        ),
        (
            CommissionTerms(
                provenance=prov(),
                convention=CommissionConvention.PER_LOT_PER_SIDE,
                value=Decimal("3"),
                currency="EUR",
                lot_units=Decimal("1000"),
            ),
            "COMMISSION_CURRENCY_UNSUPPORTED",
        ),
        (
            CommissionTerms(
                provenance=prov(status=Status.UNKNOWN),
                convention=CommissionConvention.PER_LOT_PER_SIDE,
                value=None,
                currency=None,
            ),
            "EVIDENCE_UNKNOWN",
        ),
    ],
)
def test_inapplicable_or_unrepresentable_evidence_is_refused(record, code) -> None:
    result = admit(record, at=T, live_terms=LIVE)
    assert not result.admitted and result.code == code and result.reason


def test_spread_swap_and_specification_records_never_enter_the_production_gate() -> None:
    """No double counting: spread and swap are read live by the Risk Engine."""
    spread = SpreadSample(
        provenance=prov(
            Category.SPREAD, status=Status.OBSERVED, source_type=SourceType.MARKET_QUOTES
        ),
        quote_kind=SpreadQuoteKind.BID_ASK,
        scope=SpreadScope.HISTORICAL,
        observations=(SpreadObservation(at=T, bid=Decimal("1.1"), ask=Decimal("1.10006")),),
    )
    swap = SwapTerms(
        provenance=prov(Category.SWAP, source_type=SourceType.BROKER_PLATFORM_SPEC),
        kind=SwapKind.PUBLISHED_RATES,
        mode=SwapMode.POINTS,
        long_rate=Decimal("-5.8"),
        short_rate=Decimal("0"),
        triple_weekday=2,
    )
    spec = InstrumentSpec(
        provenance=prov(Category.INSTRUMENT, source_type=SourceType.BROKER_PLATFORM_SPEC),
        base_currency="EUR",
        quote_currency="USD",
        profit_currency="USD",
        contract_size=Decimal("1000"),
        digits=5,
        point=Decimal("0.00001"),
        tick_size=Decimal("0.00001"),
        volume_min=Decimal("0.01"),
        volume_step=Decimal("0.01"),
        volume_max=Decimal("200"),
    )
    codes = [admit(r, at=T, live_terms=LIVE).code for r in (spread, swap, spec)]
    assert codes == ["SPREAD_LIVE_ONLY", "SWAP_LIVE_ONLY", "INSTRUMENT_LIVE_ONLY"]


def test_a_slippage_assumption_becomes_points_and_stays_labelled_as_a_model() -> None:
    result = admit(slippage(), at=T, live_terms=LIVE, point=Decimal("0.00001"))
    c = result.component
    assert (c.component, c.unit, c.basis, c.value, c.currency) == (
        "slippage",
        "points",
        "per_side",
        2.0,
        None,
    )
    assert "MODELLING ASSUMPTION" in c.source_description
    missing_point = admit(slippage(), at=T, live_terms=LIVE)
    assert missing_point.code == "SLIPPAGE_POINT_UNKNOWN"


def test_synthetic_evidence_admitted_only_on_request_and_always_labelled() -> None:
    record = commission(source_reference="synthetic fixture")
    result = admit(record, at=T, live_terms=LIVE, allow_synthetic=True)
    assert result.admitted and result.evidence_class == "synthetic"
    assert result.component.source_reference.startswith(SYNTHETIC_PREFIX)
    assert evidence_class(result.component) == "synthetic"


# ====================================================================== collector captures
def capture(monkeypatch, *, stale=False):
    setup_guard(monkeypatch)
    mt5 = cent_mt5()
    if stale:
        original = mt5.symbol_info_tick
        mt5.symbol_info_tick = lambda s: SimpleNamespace(**{**vars(original(s)), "time": 1})
    return json.loads(json.dumps(collector.collect(mt5), default=str))


def test_a_capture_maps_to_research_records_without_asserting_the_account_type(
    monkeypatch,
) -> None:
    mapped = records_from_capture(capture(monkeypatch))
    specs = [r for r in mapped["records"] if isinstance(r, InstrumentSpec)]
    spreads = [r for r in mapped["records"] if isinstance(r, SpreadSample)]
    assert {s.provenance.broker_symbol for s in specs} == {"EURUSDc", "GBPUSDc", "USDJPYc"}
    assert len(spreads) == 3
    eur = next(s for s in specs if s.provenance.broker_symbol == "EURUSDc")
    assert eur.contract_size == Decimal("1000.0") and eur.point == Decimal("0.00001")
    assert eur.provenance.account_currency == "USC"
    assert eur.provenance.account_type is None  # indicated, not conclusive: never assumed
    assert any("commission" in item for item in mapped["outstanding"])
    # research records are never admitted into the production gate
    codes = {admit(r, at=now(), live_terms=LIVE).code for r in mapped["records"]}
    assert codes == {"INSTRUMENT_LIVE_ONLY", "SPREAD_LIVE_ONLY"}


def test_stale_capture_quotes_produce_no_spread_records(monkeypatch) -> None:
    mapped = records_from_capture(capture(monkeypatch, stale=True))
    assert not [r for r in mapped["records"] if isinstance(r, SpreadSample)]
    assert {s["reason"] for s in mapped["skipped"]} == {
        "no current (non-stale) bid/ask observation"
    }


def test_a_non_usc_or_foreign_document_is_refused(monkeypatch) -> None:
    data = capture(monkeypatch)
    with pytest.raises(ValueError, match="USC"):
        records_from_capture({**data, "account": {**data["account"], "currency": "USD"}})
    with pytest.raises(ValueError, match="mt5_cost_capture"):
        records_from_capture({**data, "schema": "other"})


# ====================================================================== the production gate
def registry(tmp_path, clock=now):
    store = started(tmp_path, migrations=js.MIGRATIONS, clock=clock)
    return CostPolicyRegistry(store, clock=clock), store


def provisional(c: CostComponent) -> CostComponent:
    return dataclasses.replace(c, status="PROVISIONAL", approved_at_utc=None)


def approve_all(reg: CostPolicyRegistry, cost_terms: CostTerms) -> list[str]:
    """Record every component and holding period, then approve each as the user would (the
    converted value typed back). Returns the record ids."""
    ids = []
    for c in cost_terms.components:
        rid = reg.record_evidence(provisional(c))
        record = next(i for i in reg.history()["records"] if i["id"] == rid)["record"]
        reg.decide(
            rid,
            "APPROVED",
            "test approval",
            actor="user",
            confirmed_value=confirmation_value(c.component, record, 5),
            digits=5,
        )
        ids.append(rid)
    for h in cost_terms.holding.values():
        if h.timeframe not in ("H1", "H4", "D1"):
            continue  # the v5/v6 registry has no M15 slot (documented dependency)
        rid = reg.record_holding(
            HoldingAssumption(
                timeframe=h.timeframe,
                max_hours=h.max_hours,
                rationale=h.rationale,
                status="PROPOSED",
                effective_utc=h.effective_utc,
                policy_version=h.policy_version,
            )
        )
        reg.decide(
            rid,
            "APPROVED",
            "test approval",
            actor="user",
            confirmed_value=f"{float(h.max_hours):g} hours",
        )
        ids.append(rid)
    return ids


def test_an_empty_or_uninstalled_registry_supplies_nothing(tmp_path) -> None:
    reg, _ = registry(tmp_path / "a")
    empty, view = ProductionCostGate(reg).snapshot()
    assert not empty.configured and view["status"] == "no_approved_terms"
    assert view["evidence_class"] == "none" and view["source"] == "cost_policy_registry"
    old = started(tmp_path / "b", migrations=js.MIGRATIONS[:4], clock=now)
    none, view = ProductionCostGate(CostPolicyRegistry(old, clock=now)).snapshot()
    assert not none.configured and view["status"] == "not_installed"


def test_an_unreadable_registry_or_journal_fails_closed(tmp_path) -> None:
    class Broken:
        def installed(self):
            return True

        def approved_records(self):
            raise RuntimeError("disk")

    terms_, view = ProductionCostGate(Broken()).snapshot()
    assert not terms_.configured and view["status"] == "registry_error"
    terms_, view = ProductionCostGate(Broken(), ready=lambda: False).snapshot()
    assert view["status"] == "journal_unavailable"


def test_recorded_but_unapproved_evidence_is_never_supplied(tmp_path) -> None:
    reg, _ = registry(tmp_path)
    for c in terms().components:
        reg.record_evidence(provisional(c))
    supplied, view = ProductionCostGate(reg, allow_synthetic=True).snapshot()
    assert not supplied.configured and view["status"] == "no_approved_terms"


def test_synthetic_approvals_are_excluded_from_production_by_default(tmp_path) -> None:
    reg, _ = registry(tmp_path)
    approve_all(reg, terms())
    supplied, view = ProductionCostGate(reg).snapshot()
    assert supplied.components == () and view["excluded"]
    assert {e["code"] for e in view["excluded"]} == {"SYNTHETIC_EVIDENCE"}
    allowed, view = ProductionCostGate(reg, allow_synthetic=True).snapshot()
    assert len(allowed.components) == len(terms().components)
    assert view["evidence_class"] == "synthetic"  # never presented as production


def test_conflicting_approvals_exclude_both_records(tmp_path) -> None:
    reg, _ = registry(tmp_path)
    approve_all(reg, terms(commission=0.0, holding=None, slippage=None))
    approve_all(reg, terms(commission=0.035, holding=None, slippage=None))
    supplied, view = ProductionCostGate(reg, allow_synthetic=True).snapshot()
    assert supplied.component("commission", "EURUSDc") is None
    assert "CONFLICTING_APPROVALS" in {e["code"] for e in view["excluded"]}


def test_an_expired_approval_is_not_supplied(tmp_path) -> None:
    clock = SimpleNamespace(t=now() - timedelta(days=31))
    reg, store = registry(tmp_path, clock=lambda: clock.t)
    approve_all(reg, terms(holding=None, when=clock.t))
    clock.t = now()
    supplied, _ = ProductionCostGate(reg, allow_synthetic=True).snapshot()
    assert not supplied.components


def test_static_view_labels_the_source() -> None:
    assert static_view(PRODUCTION_COSTS)["evidence_class"] == "none"
    assert static_view(terms())["evidence_class"] == "synthetic"


# ====================================================================== approval pathway (x4)
STRATEGIES = risk_engine.STRATEGY_IDS


def env_for(sid: str) -> dict:
    env = envelope(level=BUY_LEVEL)
    if sid != "trend_continuation":
        env = record(env, "trend_continuation", "not_qualified")
        env = record(env, sid, level=br_level())
    return env


def run(sid, costs, fake=None):
    _, _, risk = stack(fake or make_fake(), StubAnalysis(env_for(sid)), costs=costs)
    return risk.proposal("EURUSD", "H1", sid)


def gate_with(tmp_path, cost_terms) -> ProductionCostGate:
    reg, _ = registry(tmp_path)
    approve_all(reg, cost_terms)
    return ProductionCostGate(reg, allow_synthetic=True)


def unverified_codes(result) -> set:
    return set(result["costs"]["reason_codes"]) if result.get("costs") else set()


@pytest.mark.parametrize("sid", STRATEGIES)
def test_case_01_complete_verified_evidence_is_approved(sid) -> None:
    result = run(sid, terms())
    assert result["status"] == APPROVED, check_ids(result) + check_ids(result, "unverified")


@pytest.mark.parametrize("sid", STRATEGIES)
def test_case_02_missing_evidence_is_unverified_with_margin_still_evaluated(sid, tmp_path):
    reg, _ = registry(tmp_path)
    result = run(sid, ProductionCostGate(reg))
    assert result["status"] == UNVERIFIED
    assert "COST_EVIDENCE" in result["categories"]["unverified"]
    assert result["validations"]["margin"]["status"] == "passed"
    assert result["costs"]["terms"]["source"]["status"] == "no_approved_terms"


@pytest.mark.parametrize("sid", STRATEGIES)
def test_case_03_stale_evidence_is_unverified(sid, tmp_path) -> None:
    clock = SimpleNamespace(t=now() - timedelta(days=31))
    reg, _ = registry(tmp_path, clock=lambda: clock.t)
    approve_all(reg, terms(when=clock.t))
    clock.t = now()
    result = run(sid, ProductionCostGate(reg, allow_synthetic=True))
    assert result["status"] == UNVERIFIED
    assert {"COST_COMMISSION_MISSING", "COST_SLIPPAGE_MISSING"} <= unverified_codes(result)
    stale_static = run(sid, terms(when=now() - timedelta(days=31)))
    assert stale_static["status"] == UNVERIFIED
    assert "COST_COMMISSION_EXPIRED" in unverified_codes(stale_static)


@pytest.mark.parametrize("sid", STRATEGIES)
def test_case_04_wrong_instrument_applicability_is_unverified(sid, tmp_path) -> None:
    result = run(sid, gate_with(tmp_path, terms(symbols=("GBPUSDc",))))
    assert result["status"] == UNVERIFIED
    assert "COST_COMMISSION_MISSING" in unverified_codes(result)


@pytest.mark.parametrize("sid", STRATEGIES)
def test_case_05_invalid_units_are_unverified(sid) -> None:
    base = terms()
    wrong_lot = tuple(
        dataclasses.replace(c, lot_units=100000.0) if c.component == "commission" else c
        for c in base.components
    )
    result = run(sid, CostTerms(components=wrong_lot, holding=dict(base.holding)))
    assert result["status"] == UNVERIFIED
    assert "COST_COMMISSION_LOT_SIZE_MISMATCH" in unverified_codes(result)


@pytest.mark.parametrize("sid", STRATEGIES)
def test_case_06_commission_calculation_failure_changed_broker_terms(sid) -> None:
    base = terms()
    changed = tuple(
        dataclasses.replace(c, broker_terms={s: "sha256:" + "0" * 64 for s in c.instruments})
        for c in base.components
    )
    result = run(sid, CostTerms(components=changed, holding=dict(base.holding)))
    assert result["status"] == UNVERIFIED
    assert "COST_COMMISSION_BROKER_TERMS_CHANGED" in unverified_codes(result)


@pytest.mark.parametrize("sid", STRATEGIES)
def test_case_07_swap_evidence_unavailable_is_unverified(sid, tmp_path) -> None:
    result = run(sid, gate_with(tmp_path, terms(holding=None)), fake=negative_swap(make_fake()))
    assert result["status"] == UNVERIFIED
    assert result["costs"]["swap"]["reason_code"] == "COST_SWAP_HOLDING_NOT_APPROVED"


@pytest.mark.parametrize("sid", STRATEGIES)
def test_case_08_margin_failure_is_rejected_even_without_costs(sid, tmp_path) -> None:
    fake = make_fake()
    fake.account.update(margin=999.7, margin_free=0.3)
    reg, _ = registry(tmp_path)
    result = run(sid, ProductionCostGate(reg), fake=fake)
    assert result["status"] == REJECTED
    assert reasons(result)[("margin", "free_margin")]["category"] == "MARGIN"


@pytest.mark.parametrize("sid", STRATEGIES)
def test_case_09_risk_limit_failure_is_rejected(sid, tmp_path) -> None:
    fake = make_fake()
    fake.positions = [position(side=1, volume=0.01, risk_distance=0.001) for _ in range(4)]
    result = run(sid, gate_with(tmp_path, terms()), fake=fake)
    assert result["status"] == REJECTED
    assert ("exposure", "open_positions") in reasons(result)


@pytest.mark.parametrize("sid", STRATEGIES)
def test_case_10_correlation_or_exposure_restriction_is_rejected(sid, tmp_path) -> None:
    fake = make_fake()
    fake.positions = [position(risk_distance=0.0075)]
    result = run(sid, gate_with(tmp_path, terms()), fake=fake)
    assert result["status"] == REJECTED
    assert ("exposure", "currency_exposure") in reasons(result)


@pytest.mark.parametrize("sid", STRATEGIES)
def test_case_11_simultaneous_allocation_restriction_lowers_but_never_raises(sid, tmp_path):
    approved = run(sid, gate_with(tmp_path, terms()))
    assert approved["status"] == APPROVED
    lowered = apply_allocation(
        approved,
        {"outcome": "rejected", "category": "ALLOCATION", "reason": "combined limit"},
    )
    assert lowered["status"] == REJECTED
    reg, _ = registry(tmp_path / "empty")
    unverified = run(sid, ProductionCostGate(reg))
    assert apply_allocation(unverified, {"outcome": "allocated"})["status"] == UNVERIFIED


@pytest.mark.parametrize("sid", STRATEGIES)
def test_case_12_valid_candidate_through_the_full_registry_pathway(sid, tmp_path) -> None:
    """Recorded -> user-approved -> gate -> Risk Engine -> APPROVED_FOR_MANUAL_REVIEW. The
    result names its evidence class, so a synthetic approval can never pass as real."""
    result = run(sid, gate_with(tmp_path, terms()))
    assert result["status"] == APPROVED, check_ids(result) + check_ids(result, "unverified")
    source = result["costs"]["terms"]["source"]
    assert source["source"] == "cost_policy_registry" and source["status"] == "configured"
    assert source["evidence_class"] == "synthetic"
    assert all(c["evidence_class"] == "synthetic" for c in source["components"])


@pytest.mark.parametrize("sid", STRATEGIES)
def test_the_default_production_gate_never_approves_synthetic_evidence(sid, tmp_path) -> None:
    reg, _ = registry(tmp_path)
    approve_all(reg, terms())
    result = run(sid, ProductionCostGate(reg))  # allow_synthetic False: production default
    assert result["status"] == UNVERIFIED
    assert result["costs"]["terms"]["source"]["excluded"]


# ====================================================================== application wiring
def test_the_application_risk_service_reads_the_gate_and_production_stays_empty() -> None:
    assert risk_engine.COST_TERMS.configured is False  # no value hard-coded anywhere
    from johanna.backend.risk_service import RiskService

    service = RiskService(None, SimpleNamespace(), SimpleNamespace(), costs=PRODUCTION_COSTS)
    assert service.cost_gate is None and service.cost_snapshot()[1]["evidence_class"] == "none"
    gate = ProductionCostGate(SimpleNamespace(installed=lambda: False))
    service.costs = gate
    assert service.cost_gate is gate and service.costs.configured is False
    with pytest.raises(TypeError):
        service.costs = {"commission": 0}


# ====================================================================== independent review fixes
def _holding(hours: float, timeframe: str = "H1") -> HoldingAssumption:
    return HoldingAssumption(
        timeframe=timeframe,
        max_hours=hours,
        rationale="test approval of a holding period",
        status="PROPOSED",
        effective_utc=now() - timedelta(hours=1),
        policy_version=f"review-test-{hours:g}",
    )


def test_review_two_approved_holding_periods_for_one_timeframe_are_both_excluded(tmp_path):
    """Previously the later record silently won; now neither is used and both are named."""
    reg, _ = registry(tmp_path)
    for hours in (4.0, 8.0):
        rid = reg.record_holding(_holding(hours))
        reg.decide(rid, "APPROVED", "test", actor="user", confirmed_value=f"{hours:g} hours")
    supplied, view = ProductionCostGate(reg).snapshot()
    assert "H1" not in supplied.holding
    excluded = [e for e in view["excluded"] if e["component"] == "holding"]
    assert {e["max_hours"] for e in excluded} == {4.0, 8.0}
    assert {e["code"] for e in excluded} == {"CONFLICTING_APPROVALS"}
    with pytest.raises(ValueError, match="holding"):
        reg.proposed_terms()  # the diagnostic view refuses to pick one too


def test_review_the_gate_view_carries_the_commission_lot_size(tmp_path) -> None:
    _, view = gate_with(tmp_path, terms(holding=None, slippage=None)).snapshot()
    commission = next(c for c in view["components"] if c["component"] == "commission")
    assert commission["lot_units"] == 1000.0


def test_review_an_m15_holding_cannot_be_stored_in_the_v6_registry(tmp_path) -> None:
    """M15 is a valid holding timeframe in code, but the v5/v6 table allows H1/H4/D1 only:
    storing an M15 value needs a journal migration (not made; separate authorisation)."""
    reg, _ = registry(tmp_path)
    with pytest.raises(Exception, match="(?i)constraint|check"):
        reg.record_holding(_holding(6.0, "M15"))
    assert reg.history()["records"] == []


def test_review_usc_evidence_cannot_apply_to_a_usd_account_and_conversion_is_explicit() -> None:
    from johanna.risk.cost_evidence import (
        assess_component,
        broker_terms_fingerprint,
        commission_round_trip_usc,
    )

    spec = {
        "contract_size": 1000.0,
        "digits": 5,
        "point": 0.00001,
        "tick_size": 0.00001,
        "currency_base": "EUR",
        "currency_profit": "USD",
        "currency_margin": "EUR",
        "execution_mode": "market",
    }
    usc = broker_terms_fingerprint("EURUSDc", "USC", "cent", spec)
    usd = broker_terms_fingerprint("EURUSDc", "USD", "iso", spec)
    assert usc != usd
    record = dataclasses.replace(
        terms(holding=None, slippage=None).components[0],
        value=0.035,
        currency="USD",
        basis="per_side",
        instruments=("EURUSDc",),
        broker_terms={"EURUSDc": usc},
    )
    on_usd_account = assess_component(
        record, "commission", now(), "EURUSDc", live_terms=usd, contract_size=1000.0
    )
    assert on_usd_account["status"] == "BROKER_TERMS_CHANGED" and not on_usd_account["usable"]
    steps = commission_round_trip_usc(record)
    assert steps["usc_per_lot_round_trip"] == pytest.approx(7.0)  # 0.035 USD x 100 x 2 sides
    assert any("x 100 USC per USD" in step for step in steps["steps"])
    assert any("x 2 sides" in step for step in steps["steps"])
