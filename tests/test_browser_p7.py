"""Phase 7 dashboard: cost and risk intelligence (presentation only; synthetic data).

The page shows the backend's categories, exposure, correlation, cost impact, blocked checks,
bounds-mode margin, cost readiness and the cycle's simultaneous allocation verbatim -- nothing
is recalculated in the browser, and no new control is introduced on the risk page."""

from __future__ import annotations

import pytest
from browser_harness import Browser, find_browser
from r45_fixtures import buy
from risk_fixtures import BUY_LEVEL, VERIFIED_COSTS, envelope, make_fake
from test_browser_r45_decision import PANEL, _run_cycle, _serve_cycle
from test_browser_risk import _open, _row, _serve_risk
from test_p7_risk_intelligence import position

BROWSER = find_browser()
pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(BROWSER is None, reason="no Chromium-family browser installed"),
]


@pytest.fixture(scope="module")
def browser():
    instance = Browser(BROWSER)
    yield instance
    instance.close()


@pytest.fixture
def page(browser):
    browser.set_viewport(1600, 1100)
    return browser


def test_exposure_and_cost_intelligence_render_from_the_backend(page, tmp_path) -> None:  # FE-1
    fake = make_fake()
    fake.positions = [position("GBPUSDc", open_=1.3200, risk_distance=0.002)]
    served, url, _ = _serve_risk(tmp_path, fake, envelope(level=BUY_LEVEL), VERIFIED_COSTS)
    try:
        _open(page, url)
        page.wait_for("document.querySelector('#risk-exposure-members') !== null", 20)
        membership = page.evaluate(
            "document.querySelector('#risk-exposure-members [data-member=\"GBPUSDc\"]')"
            ".dataset.membership"
        )
        assert membership == "correlated"
        assert "Exposure & correlation" in page.text("#risk-validations")
        assert "ALL COSTS ESTABLISHED" in page.text("#risk-cost-intelligence")
        assert _row(page, "ci_net").startswith("1 : ")
        assert "of max 4" in _row(page, "exposure_count")
        assert page.evaluate("document.querySelector('#risk-blocked')") is None
    finally:
        served.__exit__(None, None, None)


def test_missing_costs_show_categories_blocked_checks_and_bounds(page, tmp_path) -> None:  # FE-2
    served, url, _ = _serve_risk(tmp_path, make_fake(), envelope(level=BUY_LEVEL))  # production
    try:
        _open(page, url)
        page.wait_for("document.querySelector('#risk-blocked') !== null", 20)
        assert "unverified" in page.text("#risk-heading-badge").lower()
        cats = page.text("#risk-categories").upper()  # chips are styled upper-case
        assert "UNVERIFIED BECAUSE OF" in cats and "COST EVIDENCE MISSING" in cats
        assert "BLOCKED BY COSTS" in cats
        blocked = page.evaluate(
            "[...document.querySelectorAll('#risk-blocked [data-blocked]')]"
            ".map(e => e.dataset.blocked)"
        )
        assert "per_trade_risk.limit" in blocked and "per_trade_risk.final_budget" in blocked
        assert page.evaluate("document.querySelectorAll('[data-blocked-by-costs]').length") >= 2
        assert "COSTS NOT ESTABLISHED" in page.text("#risk-cost-intelligence")
        assert _row(page, "ci_cost").startswith("at least")
        assert "COST_COMMISSION_MISSING" in _row(page, "ci_codes")
        assert _row(page, "margin_mode").startswith("Volume bounds")
        # no misleading green: the status chip is not the verified tone
        tone = page.evaluate("document.querySelector('#risk-status-chip').className")
        assert "verified" not in tone.split() and "unverified" in tone.split()
    finally:
        served.__exit__(None, None, None)


def test_a_margin_rejection_is_not_hidden_by_missing_costs(page, tmp_path) -> None:  # FE-3
    fake = make_fake()
    fake.account.update(margin=999.7, margin_free=0.3)
    served, url, _ = _serve_risk(tmp_path, fake, envelope(level=BUY_LEVEL))
    try:
        _open(page, url)
        page.wait_for("document.querySelector('#risk-categories') !== null", 20)
        assert "rejected" in page.text("#risk-heading-badge").lower()
        assert "REJECTED BY MARGIN" in page.text("#risk-categories").upper()
        assert page.evaluate(
            "document.querySelector('.rejections [data-reason-category=\"MARGIN\"]') !== null"
        )
    finally:
        served.__exit__(None, None, None)


def test_cost_readiness_panel_covers_m15_and_its_error_state(page, tmp_path) -> None:  # FE-4
    served, url, _ = _serve_risk(tmp_path, make_fake(), envelope(level=BUY_LEVEL))
    try:
        _open(page, url)
        page.wait_for("document.querySelector('#cost-readiness [data-readiness]') !== null", 20)
        text = page.text("#cost-readiness")
        assert "DIAGNOSTIC ONLY" in text and "M15" in text
        page.evaluate(
            "state.costReadiness.payload = null;"
            " state.costReadiness.error = { message: 'backend unreachable' };"
            " state.costReadiness.busy = true;"  # hold the refresh: show the error state
        )
        page.evaluate("livePolling.risk.now()")
        page.wait_for(
            "document.querySelector('#cost-readiness')?.textContent"
            ".includes('Readiness unavailable')",
            20,
        )
    finally:
        served.__exit__(None, None, None)


def test_the_cycle_shows_allocation_and_enforced_limits(page, tmp_path) -> None:  # FE-5
    ctx, url, _ = _serve_cycle(tmp_path, {("EURUSD", "M15"): buy("M15")})
    try:
        _run_cycle(page, url)
        status = page.evaluate(
            f"document.querySelector('{PANEL} [data-cycle-allocation]').dataset.cycleAllocation"
        )
        assert status == "evaluated"
        outcome = page.evaluate(
            f"document.querySelector('{PANEL} [data-allocation-outcome]').dataset.allocationOutcome"
        )
        assert outcome == "allocated"
        limits = page.text(f"{PANEL} [data-cycle-enforced-limits]")
        assert "max 4 open positions" in limits and "enforced by the Risk Engine" in limits
        assert "saved, not enforced" not in page.text(PANEL)
        pairs = page.evaluate(
            f"[...document.querySelectorAll('{PANEL} [data-cycle-pair]')]"
            ".map(e => e.dataset.cyclePair)"
        )
        assert pairs == ["GBPUSD", "USDJPY"]
        chips = page.evaluate(
            "[...document.querySelectorAll('[data-eligibility]')].map(e => e.textContent)"
        )
        assert any("DECISION ELIGIBLE" in c for c in chips)
    finally:
        ctx.__exit__(None, None, None)


# ---------------------------------------------------------------- D16: the production cost gate
def test_d16_production_gate_source_is_shown_and_empty_by_default(page, tmp_path) -> None:
    served, url, _ = _serve_risk(tmp_path, make_fake(), envelope(level=BUY_LEVEL))  # real gate
    try:
        _open(page, url)
        page.wait_for("document.querySelector('#cost-readiness .cost-gate') !== null", 20)
        source = _row(page, "ci_source")
        assert "cost_policy_registry" in source and "no approved cost terms" in source
        gate = page.evaluate(
            "(() => { const d = document.querySelector('#cost-readiness .cost-gate').dataset;"
            " return { gateStatus: d.gateStatus, gateClass: d.gateClass }; })()"
        )
        assert gate["gateStatus"] == "no_approved_terms" and gate["gateClass"] == "none"
        text = page.text("#cost-readiness")
        assert "exness standard cent" in text and "USC" in text
        assert "nothing is promoted automatically" in text
        assert "unverified" in page.text("#risk-heading-badge").lower()
    finally:
        served.__exit__(None, None, None)


def test_d16_synthetic_registry_approvals_are_labelled_never_production(page, tmp_path) -> None:
    from test_d15_d16_cost_gate import approve_all
    from test_risk_corrections import terms

    from johanna.risk.cost_gate import ProductionCostGate

    served, url, app = _serve_risk(tmp_path, make_fake(), envelope(level=BUY_LEVEL))
    try:
        approve_all(app.cost_registry, terms())
        app.risk.costs = ProductionCostGate(app.cost_registry, allow_synthetic=True)  # test only
        _open(page, url)
        page.wait_for(
            "document.querySelector('#cost-readiness [data-gate-component]') !== null", 20
        )
        assert "SYNTHETIC TEST EVIDENCE" in _row(page, "ci_source")
        gate = page.evaluate(
            "(() => { const d = document.querySelector('#cost-readiness .cost-gate').dataset;"
            " return { gateStatus: d.gateStatus, gateClass: d.gateClass }; })()"
        )
        assert gate["gateClass"] == "synthetic" and gate["gateStatus"] == "configured"
        assert "SYNTHETIC" in page.text("#cost-readiness [data-gate-component]")
        assert "production evidence" not in page.text("#cost-readiness")
    finally:
        served.__exit__(None, None, None)


def test_d16_excluded_records_are_listed_with_their_reason(page, tmp_path) -> None:
    from test_d15_d16_cost_gate import approve_all
    from test_risk_corrections import terms

    served, url, app = _serve_risk(tmp_path, make_fake(), envelope(level=BUY_LEVEL))
    try:
        approve_all(app.cost_registry, terms())  # synthetic: the production gate excludes it
        _open(page, url)
        page.wait_for("document.querySelector('#cost-readiness [data-gate-excluded]') !== null", 20)
        excluded = page.text("#cost-readiness [data-gate-excluded]")
        assert "SYNTHETIC_EVIDENCE" in excluded and "never production evidence" in excluded
        assert "unverified" in page.text("#risk-heading-badge").lower()
    finally:
        served.__exit__(None, None, None)
