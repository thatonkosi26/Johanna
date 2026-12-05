"""DD-06 timeframe eligibility in the UI (enhancement, 2026-12-04): M15 is shown as DECISION
ELIGIBLE and H1/H4/D1 as RESEARCH ONLY wherever a strategy evaluation, comparison, candidate or
decision is shown, without changing any strategy result.

Real headless browser against the real backend (FakeMT5; the analysis service replaced by a stub
returning one genuine envelope, echoed for the requested timeframe -- test data only). The
policy is read from the backend's read-only GET /api/decision/cycle status, never assumed.
"""

from __future__ import annotations

import json

import pytest
from browser_harness import Browser
from fake_mt5 import FakeMT5
from risk_fixtures import BUY_LEVEL, VERIFIED_COSTS, envelope, make_fake
from test_browser_analysis import BROWSER, ENVELOPES, StubAnalysis
from test_browser_risk import _open, _serve_risk
from test_browser_smoke import _load, _serve

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(BROWSER is None, reason="no Chromium-family browser installed"),
]

IDS = ["trend_continuation", "breakout_retest", "range_reversal", "liquidity_sweep_reversal"]
# the genuine envelope's own strategy results (unchanged on every timeframe)
STATUSES = ["qualified", "not_qualified", "not_applicable", "not_qualified"]
KIND = {"M15": "decision", "H1": "research", "H4": "research", "D1": "research"}
LABEL = {"decision": "DECISION ELIGIBLE", "research": "RESEARCH ONLY"}
SECTION = "#strategies-body #strategies-section"


@pytest.fixture(scope="module")
def browser():
    instance = Browser(BROWSER)
    yield instance
    instance.close()


@pytest.fixture
def page(browser):
    browser.set_viewport(1600, 1100)
    browser.evaluate("(() => { try { localStorage.clear(); } catch (e) {} })()")
    return browser


@pytest.fixture
def served(tmp_path):
    with _serve(tmp_path, fake=FakeMT5()) as (url, app):
        app.market_analysis = StubAnalysis(ENVELOPES["R7"])
        yield url, app


def _text(page, selector: str) -> str:
    return page.evaluate(
        f"(document.querySelector({json.dumps(selector)})?.innerText ?? '')"
        ".replace(/\\s+/g, ' ').trim()"
    )


def _data(page, selector: str, key: str):
    return page.evaluate(f"document.querySelector({json.dumps(selector)})?.dataset.{key}")


def _strategies(page, url) -> None:
    _load(page, url, "strategies")
    page.wait_for(f"document.querySelector({json.dumps(SECTION)})", 20)


def _select(page, timeframe: str) -> None:
    page.evaluate(
        "(v => { const s = document.querySelector('#timeframe-select'); s.value = v;"
        " s.dispatchEvent(new Event('change', { bubbles: true })); })"
        f"({json.dumps(timeframe)})"
    )
    page.wait_for(
        f"state.timeframePolicy?.policy && state.analysis?.timeframe === {json.dumps(timeframe)}"
        f" && document.querySelector({json.dumps(SECTION + ' [data-eligibility-banner]')})"
        f"?.querySelector('[data-eligibility-timeframe]')?.dataset.eligibilityTimeframe"
        f" === {json.dumps(timeframe)}",
        20,
    )


def _banner(page) -> tuple[str, str]:
    kind = page.evaluate(
        f"document.querySelector({json.dumps(SECTION + ' [data-eligibility-banner]')})"
        ".dataset.eligibilityBanner"
    )
    return kind, _text(page, SECTION + " [data-eligibility-banner]")


def _cards(page) -> list[list]:
    return page.evaluate(
        f"[...document.querySelectorAll({json.dumps(SECTION + ' [data-strategy-card]')})]"
        ".map(c => [c.dataset.strategyCard,"
        " c.querySelector('[data-strategy-status]').dataset.strategyStatus,"
        " c.querySelector('header [data-eligibility]')?.dataset.eligibility ?? null])"
    )


@pytest.mark.parametrize("timeframe", ["M15", "H1", "H4", "D1"])
def test_each_timeframe_shows_its_eligibility(page, served, timeframe) -> None:
    url, _ = served
    _strategies(page, url)
    _select(page, timeframe)
    kind, text = _banner(page)
    assert kind == KIND[timeframe]
    assert text.startswith(f"{timeframe} · {LABEL[kind]}")
    cards = _cards(page)
    # the four independent evaluations are intact and unchanged by eligibility
    assert [c[0] for c in cards] == IDS and [c[1] for c in cards] == STATUSES
    coordination = page.evaluate(
        f"document.querySelector({json.dumps(SECTION + ' .strategy-coordination')})"
        ".dataset.coordinationMode"
    )
    heading = _text(page, SECTION + " .strategy-coordination h4")
    rank_header = page.evaluate(  # textContent: the header is uppercased by CSS
        f"document.querySelector({json.dumps(SECTION + ' #coordination-candidates th')})"
        ".textContent.trim()"
    )
    standing = _text(page, SECTION + " [data-coordination-candidate='trend_continuation']")
    final_class = page.evaluate(
        f"document.querySelector({json.dumps(SECTION + ' [data-final-state]')}).className"
    )
    if kind == "decision":
        assert "Risk Engine approval" in text and "Johanna places no orders" in text
        assert [c[2] for c in cards] == [None, None, None, None]
        assert coordination == "decision" and heading == "Coordinated assessment"
        assert rank_header == "Rank"
        assert "preferred (Phase 4 still decides)" in standing
    else:
        assert "cannot produce, rank or veto an actionable decision" in text
        assert "Only M15 is decision-eligible" in text
        assert [c[2] for c in cards] == ["research"] * 4  # every card visibly research-only
        assert coordination == "research"
        assert heading.startswith(
            "Coordinated assessment · research comparison, not an actionable ranking"
        )
        assert f"{timeframe} · RESEARCH ONLY" in heading
        assert rank_header == "Research rank"
        assert "preferred in the research comparison (not actionable)" in standing
        assert "preferred (Phase 4 still decides)" not in _text(page, SECTION)
        assert "good" not in final_class.split()  # never styled as an actionable result
    section = _text(page, SECTION)
    for token in ("undefined", "NaN", "[object Object]"):
        assert token not in section


def test_a_qualified_strategy_on_d1_stays_qualified_but_research_only(page, served) -> None:
    url, _ = served
    _strategies(page, url)
    _select(page, "D1")
    card = SECTION + " [data-strategy-card='trend_continuation'] header"
    assert _data(page, card + " [data-strategy-status]", "strategyStatus") == "qualified"
    assert _text(page, card).endswith("QUALIFIED D1 · RESEARCH ONLY")
    # the coordinator's own state is shown verbatim, but only as a research comparison
    final = _data(page, SECTION + " [data-final-state]", "finalState")
    assert final == "CANDIDATE_FOR_PHASE4_REVIEW"
    assert "research comparison, not an actionable ranking" in _text(
        page, SECTION + " .strategy-coordination h4"
    )
    assert "not an actionable opportunity ranking" in _text(
        page, SECTION + " [data-research-comparison]"
    )


def test_switching_timeframes_updates_the_indicator(page, served) -> None:
    url, _ = served
    _strategies(page, url)
    seen = []
    for timeframe in ("M15", "D1", "H4", "M15", "H1"):
        _select(page, timeframe)
        kind, text = _banner(page)
        seen.append((timeframe, kind))
        assert text.startswith(f"{timeframe} · {LABEL[kind]}")
        decision_chips = page.evaluate(
            f"document.querySelectorAll({json.dumps(SECTION + ' [data-eligibility=decision]')})"
            ".length"
        )
        research_chips = page.evaluate(
            f"document.querySelectorAll({json.dumps(SECTION + ' [data-eligibility=research]')})"
            ".length"
        )
        # never both: a research view never carries a decision indicator, and vice versa
        assert (decision_chips > 0) != (research_chips > 0)
    assert seen == [(tf, KIND[tf]) for tf in ("M15", "D1", "H4", "M15", "H1")]


def test_an_unconfirmed_policy_never_shows_decision_eligible(page, served) -> None:
    url, app = served

    def broken_status():
        raise RuntimeError("status unavailable (test)")

    app.decision_cycles.status = broken_status  # GET /api/decision/cycle fails
    _strategies(page, url)
    page.evaluate(
        "(v => { const s = document.querySelector('#timeframe-select'); s.value = v;"
        " s.dispatchEvent(new Event('change', { bubbles: true })); })('M15')"
    )
    page.wait_for(
        "state.timeframePolicy?.error && state.analysis?.timeframe === 'M15'"
        f" && document.querySelector({json.dumps(SECTION + ' [data-eligibility-banner]')})"
        "?.dataset.eligibilityBanner === 'unknown'",
        20,
    )
    kind, text = _banner(page)
    assert kind == "unknown" and text.startswith("M15 · ELIGIBILITY UNKNOWN")
    assert "Treat this evaluation as research only" in text
    decision = page.evaluate("document.querySelectorAll('main [data-eligibility=decision]').length")
    assert decision == 0


def test_a_research_timeframe_approval_is_not_presented_as_actionable(browser, tmp_path) -> None:
    # synthetic verified test costs: the RE approves the H1 trend-continuation proposal
    served, url, app = _serve_risk(tmp_path, make_fake(), envelope(level=BUY_LEVEL), VERIFIED_COSTS)
    try:
        _open(browser, url)
        browser.wait_for(
            "state.timeframePolicy?.policy"
            " && document.querySelector('#risk-content [data-eligibility-banner]')"
            "?.dataset.eligibilityBanner === 'research'",
            20,
        )
        # the RE's own status is shown unchanged ...
        assert _data(browser, "#risk-status-chip", "riskStatus") == "APPROVED_FOR_MANUAL_REVIEW"
        # ... but never as an actionable candidate on a research-only timeframe
        verdict = _text(browser, "#candidate-verdict")
        assert verdict.upper().startswith("RESEARCH CANDIDATE · NOT DECISION-ELIGIBLE")
        assert "H1 cannot produce an actionable opportunity" in verdict
        assert _data(browser, "#candidate-verdict", "verdict") == "no-trade"
        facts = _text(browser, "#candidate-facts")
        assert "Not decision-eligible · H1 is research-only" in facts
        assert "Eligible for manual review" not in facts
        assert _text(browser, "#risk-content [data-eligibility-banner]").startswith(
            "H1 · RESEARCH ONLY"
        )
    finally:
        served.__exit__(None, None, None)


def test_decision_log_and_detail_carry_the_eligibility(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        h1 = app.decisions.capture_analysis(envelope(level=BUY_LEVEL, symbol="GBPUSD"))
        _load(browser, url, "signals")
        browser.wait_for("document.querySelector('#decisions-table') !== null", 15)
        cell = f'#decisions-table tr[data-decision="{h1}"] [data-col="market"]'
        browser.wait_for(
            f"document.querySelector({json.dumps(cell + ' [data-eligibility]')})"
            "?.dataset.eligibility === 'research'",
            15,
        )
        assert _text(browser, cell) == "GBPUSD · H1 RESEARCH ONLY"
        browser.click(f'[data-decision-detail="{h1}"]')
        detail_id = "document.querySelector('#decision-detail-panel')?.dataset.detailId"
        browser.wait_for(f"{detail_id} === {json.dumps(h1)}", 15)
        assert "H1 · RESEARCH ONLY" in _text(browser, "#decision-detail-panel .panel-head")
