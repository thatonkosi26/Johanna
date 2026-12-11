"""Phase 3 frontend audit corrections (2026-12-04): what the four-strategy engine, its coordinator
and Phase 4 already return is now visible in the UI.

- Strategies panel: the coordinator's candidate comparison (ranking, estimated structural
  reward:risk, preferred/deferred standing), directions and agreement, overlaps, duplicates,
  evaluation-integrity defects, and every final state including ``EVALUATION_INCOMPLETE``.
- Current Candidate: a strategy selector using the existing ``strategy`` parameter of
  ``/api/risk/proposal``, with the coordinator authorisation and market-ambiguity blocks.
- Decision Log: a read-only detail view of one decision's recorded strategy results,
  coordination and risk assessments (``GET /api/journal/decisions/{id}``).

Real headless browser against the real backend (FakeMT5; the analysis service replaced by stubs
returning real envelopes). Coordination blocks other than the genuine one are synthetic test data
shown verbatim by the presentation layer; the backend's coordinator is not changed or bypassed.
"""

from __future__ import annotations

import copy
import json

import pytest
from browser_harness import Browser
from fake_mt5 import FakeMT5
from risk_fixtures import BUY_LEVEL, StubAnalysis, envelope, make_fake
from test_browser_analysis import BROWSER, ENVELOPES
from test_browser_analysis import StubAnalysis as AnalysisStub
from test_browser_risk import _open, _serve_risk
from test_browser_smoke import _load, _serve
from test_browser_strategies import setup, show

from johanna.persistence.decision_journal import CapturingAnalysis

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
    browser.set_viewport(1600, 1000)
    browser.evaluate("(() => { try { localStorage.clear(); } catch (e) {} })()")
    return browser


@pytest.fixture
def served(tmp_path):
    stub = AnalysisStub(ENVELOPES["R7"])
    with _serve(tmp_path, fake=FakeMT5()) as (url, app):
        app.market_analysis = stub
        yield url, app, stub


IDS = ["trend_continuation", "breakout_retest", "range_reversal", "liquidity_sweep_reversal"]
LABELS = {
    "trend_continuation": "Trend continuation",
    "breakout_retest": "Breakout and retest",
    "range_reversal": "Range reversal",
    "liquidity_sweep_reversal": "Liquidity sweep and reversal",
}
BAD_TOKENS = ("undefined", "NaN", "[object Object]")


def _text(page, selector: str) -> str:
    return page.evaluate(
        f"(document.querySelector({json.dumps(selector)})?.innerText ?? '')"
        ".replace(/\\s+/g, ' ').trim()"
    )


def _cards(page) -> int:
    return page.evaluate(
        "document.querySelectorAll('#analysis-full-body [data-strategy-card]').length"
    )


def _risk_status(page) -> str:
    return page.evaluate("document.querySelector('#risk-status-chip').dataset.riskStatus")


def _clean(text: str) -> None:
    for token in BAD_TOKENS:
        assert token not in text, token


def _estimate(ratio, meets=True):
    return {
        "available": True,
        "ratio": ratio,
        "minimum": 2.0,
        "meets_minimum": meets,
        "note": "estimate (test data)",
    }


def _with_coordination(env: dict, coordination: dict) -> dict:
    env = copy.deepcopy(env)
    base = env["strategies"]["coordination"]
    env["strategies"]["coordination"] = {**base, **coordination}
    return env


# ---------------------------------------------------------------- strategies panel


def test_genuine_coordination_shows_candidate_estimate_and_ranking(page, served) -> None:
    setup(page, served)
    page.wait_for("document.querySelector('#analysis-full-body #coordination-candidates')")
    rows = page.evaluate(
        "[...document.querySelectorAll('#analysis-full-body [data-coordination-candidate]')]"
        ".map(r => [r.dataset.coordinationCandidate, r.innerText.replace(/\\s+/g, ' ')])"
    )
    assert [r[0] for r in rows] == ["trend_continuation"]
    assert rows[0][1].startswith("1 TC Trend continuation")
    assert "1 : 6.70 · meets the Phase 4 minimum (minimum 2)" in rows[0][1]
    # the test server's timeframe is H1, research-only under DD-06 (timeframe-eligibility
    # enhancement): the preferred candidate is labelled as a research comparison, never as a
    # Phase 4 candidate (the M15 wording is covered in test_browser_timeframe_eligibility.py)
    assert "preferred in the research comparison (not actionable)" in rows[0][1]
    assert "Phase 4 still decides" not in rows[0][1]
    integrity = page.evaluate(
        "document.querySelector('#analysis-full-body [data-integrity]').dataset.integrity"
    )
    assert integrity == "complete"
    directions = _text(page, "#analysis-full-body [data-coordination-directions]")
    assert directions == "Agreement: single · Bullish: Trend continuation · Bearish: none"
    # every card states its estimate (or that it is not a candidate)
    estimates = page.evaluate(
        "Object.fromEntries([...document.querySelectorAll("
        "'#analysis-full-body [data-strategy-estimate]')]"
        ".map(e => [e.dataset.strategyEstimate, e.textContent]))"
    )
    assert set(estimates) == set(IDS)
    assert estimates["trend_continuation"].startswith("1 : 6.70")
    for sid in IDS[1:]:
        assert estimates[sid] == "not a candidate"
    _clean(_text(page, "#analysis-full-body #strategies-section"))


def test_evaluation_incomplete_is_labelled_and_defects_are_listed(page, served) -> None:
    stub, env, _ = setup(page, served)
    incomplete = _with_coordination(
        env,
        {
            "preferred": None,
            "ranking": [],
            "deferred": [
                {
                    "strategy_id": "trend_continuation",
                    "reason": "evaluation incomplete: another strategy was not reliably evaluated",
                }
            ],
            "evaluation_integrity": {
                "classification_version": 1,
                "complete": False,
                "results": [],
                "defects": [
                    {"strategy_id": "range_reversal", "reason": "contract violation (test data)"}
                ],
            },
            "final": {
                "state": "EVALUATION_INCOMPLETE",
                "reasons": ["evaluation incomplete: at least one strategy was not reliably"],
            },
        },
    )
    show(page, stub, incomplete)
    page.wait_for(
        "document.querySelector('#analysis-full-body [data-final-state]')"
        "?.dataset.finalState === 'EVALUATION_INCOMPLETE'"
    )
    badge = _text(page, "#analysis-full-body [data-final-state]")
    assert badge == "EVALUATION INCOMPLETE"
    defects = _text(page, "#analysis-full-body [data-integrity='incomplete']")
    assert "Evaluation incomplete:" in defects and "RR: contract violation (test data)" in defects
    row = _text(page, "#analysis-full-body [data-coordination-candidate='trend_continuation']")
    assert "not ranked" in row and "deferred · evaluation incomplete" in row
    assert "No preferred candidate" in _text(page, "#analysis-full-body .strategy-coordination")


def test_conflict_overlaps_and_duplicates_are_all_surfaced(page, served) -> None:
    stub, env, _ = setup(page, served)
    conflict = _with_coordination(
        env,
        {
            "candidates": ["trend_continuation", "breakout_retest", "range_reversal"],
            "agreement": "conflicting",
            "directions": {
                "bullish": ["trend_continuation", "breakout_retest"],
                "bearish": ["range_reversal"],
            },
            "estimates": {
                "trend_continuation": _estimate(2.5),
                "breakout_retest": _estimate(2.5),
                "range_reversal": {"available": False, "reason": "level missing (test data)"},
            },
            "duplicates": [
                {
                    "key": "k",
                    "strategies": ["trend_continuation", "breakout_retest"],
                    "note": "one underlying opportunity; records kept",
                }
            ],
            "overlaps": [
                {
                    "direction": "bullish",
                    "strategies": ["trend_continuation", "breakout_retest"],
                    "note": "same direction on the same candle",
                }
            ],
            "ranking": [],
            "preferred": None,
            "deferred": [
                {"strategy_id": s, "reason": "opposing qualified results (RQ-X-2 interim rule)"}
                for s in ("trend_continuation", "breakout_retest", "range_reversal")
            ],
            "final": {
                "state": "CONFLICT_NO_PREFERENCE",
                "reasons": ["both directions are surfaced; no candidate is preferred"],
            },
        },
    )
    show(page, stub, conflict)
    page.wait_for(
        "document.querySelectorAll('#analysis-full-body [data-coordination-candidate]')"
        ".length === 3"
    )
    assert _text(page, "#analysis-full-body [data-final-state]") == "CONFLICT · NO PREFERENCE"
    assert _text(page, "#analysis-full-body [data-coordination-directions]") == (
        "Agreement: conflicting · Bullish: Trend continuation, Breakout and retest"
        " · Bearish: Range reversal"
    )
    rr = _text(page, "#analysis-full-body [data-coordination-candidate='range_reversal']")
    assert "bearish" in rr and "not available · level missing (test data)" in rr
    assert "deferred · opposing qualified results" in rr
    overlap = _text(page, "#analysis-full-body [data-coordination-overlap]")
    assert overlap.startswith("bullish: Trend continuation, Breakout and retest")
    duplicate = _text(page, "#analysis-full-body [data-coordination-duplicate]")
    assert duplicate == (
        "Trend continuation, Breakout and retest · one underlying opportunity; records kept"
    )
    # range and trend results are both visible as candidates; neither card is suppressed
    assert _cards(page) == 4
    _clean(_text(page, "#analysis-full-body #strategies-section"))


def test_no_candidate_state_shows_an_explicit_empty_comparison(page, served) -> None:
    stub, env, _ = setup(page, served)
    none = _with_coordination(
        env,
        {
            "candidates": [],
            "agreement": "none",
            "directions": {"bullish": [], "bearish": []},
            "estimates": {},
            "ranking": [],
            "preferred": None,
            "deferred": [],
            "final": {"state": "NO_CANDIDATE", "reasons": ["no strategy qualified on this candle"]},
        },
    )
    show(page, stub, none)
    page.wait_for(
        "document.querySelector('#analysis-full-body [data-final-state]')"
        "?.dataset.finalState === 'NO_CANDIDATE'"
    )
    assert _text(page, "#analysis-full-body #coordination-candidates") == (
        "No qualified candidate on this candle."
    )
    assert "Bullish: none · Bearish: none" in _text(
        page, "#analysis-full-body [data-coordination-directions]"
    )


def test_missing_coordination_and_unavailable_suite_are_stated(page, served) -> None:
    stub, env, _ = setup(page, served)
    missing = copy.deepcopy(env)
    missing["strategies"]["coordination"] = None
    show(page, stub, missing)
    page.wait_for("document.querySelector('#analysis-full-body [data-coordination-missing]')")
    assert _cards(page) == 4
    unavailable = copy.deepcopy(env)
    unavailable["strategies"] = {"status": "unavailable", "reason": "context refused (test)"}
    show(page, stub, unavailable)
    page.wait_for(
        "(document.querySelector('#analysis-full-body #strategies-section')?.innerText ?? '')"
        ".includes('four-strategy suite unavailable: context refused (test)')"
    )
    assert _cards(page) == 0


# ---------------------------------------------------------------- Current Candidate


# Records every fetch the page makes from now on as [method, url] (a missing method is GET).
SPY_JS = (
    "(() => { window.__p3req = []; if (!window.__p3orig) { window.__p3orig = window.fetch;"
    " window.fetch = (input, init) => { window.__p3req.push([(init && init.method) || 'GET',"
    " String(input)]); return window.__p3orig(input, init); }; } })()"
)


def _requests(page) -> list[list[str]]:
    return page.evaluate("window.__p3req")


def _risk_field(page, key: str) -> str:
    return _text(page, f'#risk-strategy [data-risk-field="{key}"] strong')


def test_risk_page_evaluates_each_of_the_four_strategies(browser, tmp_path) -> None:
    served_ctx, url, app = _serve_risk(tmp_path, make_fake(), envelope(level=BUY_LEVEL))
    try:
        _open(browser, url)
        assert browser.evaluate("document.querySelector('#risk-strategy-select').value") == (
            "trend_continuation"
        )
        assert browser.evaluate("state.risk.key.endsWith('|trend_continuation')")
        # the genuine coordinator authorises trend continuation; costs are unverified by default
        assert _risk_field(browser, "strategy") == "Trend continuation"
        assert _risk_field(browser, "authorisation").startswith("Authorised · ")
        # DD-06 wording (R-Phase 4/5 resume, fix B): the envelope is H1 (research only); the
        # recorded coordinator state is unchanged but shown as a research candidate.
        assert browser.evaluate("state.risk.payload.strategy_authorisation.coordinator_state") == (
            "CANDIDATE_FOR_PHASE4_REVIEW"
        )
        assert _risk_field(browser, "coordinator_state") == (
            "RESEARCH CANDIDATE · NOT DECISION-ELIGIBLE"
        )
        assert _risk_field(browser, "coordinator_preferred") == "Trend continuation"
        assert _risk_field(browser, "market_ambiguity").startswith("directional bias ")
        assert _risk_status(browser) == "UNVERIFIED"
        trades_before = app.trades.list()["trades"]
        browser.evaluate(SPY_JS)
        for sid in IDS[1:]:
            browser.evaluate(
                "(v => { const s = document.querySelector('#risk-strategy-select'); s.value = v;"
                " s.dispatchEvent(new Event('change', { bubbles: true })); })"
                f"({json.dumps(sid)})"
            )
            browser.wait_for(
                f"state.risk.key?.endsWith({json.dumps('|' + sid)})"
                f" && state.risk.payload?.setup?.setup === {json.dumps(sid)}"
                " && document.querySelector('#risk-strategy [data-risk-field=\"strategy\"]')",
                20,
            )
            assert _risk_field(browser, "strategy") == LABELS[sid]
            # not qualified in this market: Phase 4 rejects before the coordinator check
            assert _risk_status(browser) == "REJECTED"
            assert _risk_field(browser, "authorisation").startswith("Not reached")
            verdict = _text(browser, "#candidate-verdict")
            assert verdict.upper().startswith("NO CANDIDATE · A VALID DECISION")  # CSS uppercase
            assert f"no qualified {sid} candidate" in verdict
            facts = _text(browser, "#candidate-facts")
            assert f"{LABELS[sid]} · no qualified candidate" in facts
            assert "Disabled · Johanna never places orders" in facts
            # the panel shows the backend's own response (no client-side decision)
            payload = browser.evaluate("state.risk.payload")
            assert "strategy_authorisation" not in payload
            assert payload["execution_permission"]["execution_permitted"] is False
            _clean(_text(browser, "#risk-content"))
        assert "Rejection reasons" in _text(browser, "#risk-content")
        # read-only: the selector only issued GETs; each strategy change requested the existing
        # proposal endpoint with its existing parameters; nothing was posted, so no setting,
        # execution preference, trade or journal link can have been written by it
        sent = _requests(browser)
        assert sent and all(method == "GET" for method, _ in sent), sent
        risk_urls = [u for _, u in sent if u.startswith("/api/risk/")]
        assert risk_urls and all(u.startswith("/api/risk/proposal?") for u in risk_urls)
        for sid in IDS[1:]:
            assert f"/api/risk/proposal?symbol=EURUSD&timeframe=H1&strategy={sid}" in risk_urls
        assert not [u for _, u in sent if "execution" in u or "autonomy" in u]
        assert app.trades.list()["trades"] == trades_before
        # back to trend continuation: the authorisation panel matches the backend response
        browser.evaluate(
            "(s => { s.value = 'trend_continuation';"
            " s.dispatchEvent(new Event('change', { bubbles: true })); })"
            "(document.querySelector('#risk-strategy-select'))"
        )
        browser.wait_for("state.risk.key?.endsWith('|trend_continuation')", 20)
        auth = browser.evaluate("state.risk.payload.strategy_authorisation")
        ambiguity = browser.evaluate("state.risk.payload.market_ambiguity")
        assert auth["authorised"] is True and auth["preferred"] == "trend_continuation"
        assert _risk_field(browser, "authorisation") == f"Authorised · {auth['reason']}"
        # H1 is research only: the recorded Phase 4 candidate state uses research wording (fix B)
        assert auth["coordinator_state"] == "CANDIDATE_FOR_PHASE4_REVIEW"
        assert _risk_field(browser, "coordinator_state") == (
            "RESEARCH CANDIDATE · NOT DECISION-ELIGIBLE"
        )
        bias = str(ambiguity["directional_bias"]).replace("_", " ")
        assert _risk_field(browser, "market_ambiguity").startswith(f"directional bias {bias}")
    finally:
        served_ctx.__exit__(None, None, None)


# ---------------------------------------------------------------- Decision Log detail


def _open_signals(page, url) -> None:
    _load(page, url, "signals")
    page.wait_for("document.querySelector('#decisions-table') !== null", 15)


def test_decision_detail_shows_recorded_strategies_coordination_and_risk(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        # Isolation (investigated 2026-12-04): signing in lands on Overview, whose live analysis
        # of the selected market (EURUSD H1) is journaled and supersedes the latest EURUSD H1
        # decision at an uncontrolled moment, changing its derived ``state``/``superseded_by``.
        # The decision under test is therefore on GBPUSD H1, a market the browser never
        # analyses, and is superseded by a second seeded GBPUSD decision before the page opens:
        # both derived fields are fixed (SUPERSEDED takes precedence over clock-based EXPIRED),
        # so the complete journal record can be compared.
        stub = StubAnalysis(envelope(level=BUY_LEVEL, symbol="GBPUSD"))
        # the production wrapper, so the analysis made inside the risk request is journaled
        app.risk.analysis = CapturingAnalysis(stub, app.decisions)
        app.risk_proposal("GBPUSD", "H1", "breakout_retest")  # journals analysis and risk
        decision = app.decisions.list(symbol="GBPUSD", limit=1)["decisions"][0]["id"]
        newer = app.decisions.capture_analysis(envelope("bearish", symbol="GBPUSD"))
        assert newer and newer != decision
        _open_signals(browser, url)
        assert _text(browser, f'[data-decision-detail="{decision}"]') == "Details"
        record_before = app.decisions.get(decision)
        assert record_before["decision"]["state"] == "SUPERSEDED"
        assert record_before["decision"]["superseded_by"] == newer
        market_before = app.decisions.list(symbol="GBPUSD", limit=100)
        trades_before = app.trades.list()["trades"]
        browser.evaluate(SPY_JS)
        browser.click(f'[data-decision-detail="{decision}"]')
        browser.wait_for(
            f"document.querySelector('#decision-detail-panel')?.dataset.detailId"
            f" === {json.dumps(decision)}",
            15,
        )
        # read-only: one GET of the existing record; nothing posted; the journal record, its
        # risk assessments and trade links are unchanged; no trade link was created
        sent = _requests(browser)
        assert all(method == "GET" for method, _ in sent), sent
        assert [u for _, u in sent if u.startswith("/api/journal/decisions/")] == [
            f"/api/journal/decisions/{decision}"
        ]
        assert app.decisions.get(decision) == record_before  # the complete record
        assert app.decisions.list(symbol="GBPUSD", limit=100) == market_before  # no new write
        assert app.trades.list()["trades"] == trades_before
        execution = f'#decisions-table tr[data-decision="{decision}"] [data-col="execution"]'
        assert _text(browser, execution).upper() == "NONE"
        assert browser.evaluate("document.querySelector('#decision-link-panel select')") is None
        rows = browser.evaluate(
            "[...document.querySelectorAll('#decision-detail-strategies [data-detail-strategy]')]"
            ".map(r => r.dataset.detailStrategy)"
        )
        assert rows == IDS
        tc = _text(
            browser, "#decision-detail-strategies [data-detail-strategy='trend_continuation']"
        )
        assert "qualified" in tc and "bullish" in tc and "valid" in tc
        state = "document.querySelector('[data-detail-coordination]').dataset.detailCoordination"
        assert browser.evaluate(state) == "CANDIDATE_FOR_PHASE4_REVIEW"
        coordination = _text(browser, "[data-detail-coordination]")
        assert "Preferred Trend continuation" in coordination
        assert "Ranking 1. Trend continuation" in coordination
        risk = browser.evaluate(
            "[...document.querySelectorAll('#decision-detail-panel [data-detail-risk]')]"
            ".map(e => e.dataset.detailRisk)"
        )
        assert risk == ["REJECTED"]
        panel = _text(browser, "#decision-detail-panel")
        assert "REJECTIONS" in panel.upper() and "strategy_candidate" in panel
        assert "nothing here was executed" in panel
        _clean(panel)
        browser.click("[data-decision-detail-close]")
        browser.wait_for("document.querySelector('#decision-detail-panel') === null", 10)


def test_decision_detail_without_strategy_record_and_unknown_decision(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        legacy = envelope(level=BUY_LEVEL)
        del legacy["strategies"]
        decision = app.decisions.capture_analysis(legacy, "analysis_request")
        _open_signals(browser, url)
        browser.click(f'[data-decision-detail="{decision}"]')
        browser.wait_for(
            "document.querySelector('[data-detail-strategies]')?.dataset.detailStrategies"
            " === 'none'",
            15,
        )
        panel = _text(browser, "#decision-detail-panel")
        assert "This decision has no four-strategy record." in panel
        assert "No coordination recorded." in panel
        assert "No risk assessment recorded for this decision." in panel
        # an id the journal does not hold: the backend's 404 is shown as an error state
        missing = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
        browser.evaluate(
            "document.querySelector('#decisions-content').insertAdjacentHTML('beforeend',"
            f" '<button id=probe-detail data-decision-detail={missing}>x</button>')"
        )
        browser.click("#probe-detail")
        browser.wait_for(
            "(document.querySelector('#decision-detail-panel')?.innerText ?? '')"
            ".includes('Decision unavailable')",
            15,
        )
