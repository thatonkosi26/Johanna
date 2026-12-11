"""R-Phase 4/5 in the UI: the combined-decision panel and research wording (DD-06).

Real headless browser against the real backend. For the combined decision the backend's
``decision_cycles`` service is the real ``DecisionCycleService`` built by ``r45_fixtures.build``:
genuine re-labelled Phase 3 envelopes, the real RE over FakeMT5 with SYNTHETIC test-only cost
terms (production COST_TERMS stays empty), a pinned clock and a stub calendar snapshot. Nothing is
executed: the panel is read-only and execution stays DISABLED.

Screenshots of each scenario are always captured (and checked to be PNGs). When the environment
variable ``JOHANNA_R45_SCREENSHOTS`` names a directory, they are also written there as evidence.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

import pytest
from browser_harness import Browser
from fake_mt5 import FakeMT5
from r45_fixtures import build, buy, sell
from risk_fixtures import BUY_LEVEL, VERIFIED_COSTS, envelope, make_fake
from test_browser_analysis import BROWSER, ENVELOPES, StubAnalysis
from test_browser_risk import _open, _serve_risk
from test_browser_smoke import _load, _serve

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(BROWSER is None, reason="no Chromium-family browser installed"),
]

PAIR = "EURUSD"
SECTION = "#strategies-body #strategies-section"
PANEL = "#combined-decision"


@pytest.fixture(scope="module")
def browser():
    instance = Browser(BROWSER)
    yield instance
    instance.close()


@pytest.fixture
def page(browser):
    browser.set_viewport(1600, 1400)
    browser.evaluate("(() => { try { localStorage.clear(); } catch (e) {} })()")
    return browser


def _text(page, selector: str) -> str:
    return page.evaluate(
        f"(document.querySelector({json.dumps(selector)})?.textContent ?? '')"
        ".replace(/\\s+/g, ' ').trim()"
    )


def _data(page, selector: str, key: str):
    return page.evaluate(f"document.querySelector({json.dumps(selector)})?.dataset.{key}")


# Console capture (this module only; the shared harness is unchanged): installed before any page
# script runs, it records console errors, uncaught exceptions and unhandled rejections.
_CONSOLE_JS = (
    "(() => { window.__r45console = []; const keep = (kind, text) =>"
    " window.__r45console.push([kind, String(text)]);"
    " const orig = console.error.bind(console);"
    " console.error = (...a) => { keep('console.error', a.join(' ')); orig(...a); };"
    " window.addEventListener('error', (e) => keep('error', e.message));"
    " window.addEventListener('unhandledrejection', (e) => keep('rejection', e.reason)); })()"
)


@pytest.fixture
def console(browser):
    """Yields a reader of the captured console problems for pages opened in this test."""
    added = browser.send("Page.addScriptToEvaluateOnNewDocument", source=_CONSOLE_JS)
    ident = added.get("identifier") or added.get("result", {}).get("identifier")
    yield lambda: browser.evaluate("window.__r45console ?? null")
    if ident:
        browser.send("Page.removeScriptToEvaluateOnNewDocument", identifier=ident)


def _screenshot(page, tmp_path: Path, name: str) -> Path:
    """Capture the viewport as PNG; also save as evidence when JOHANNA_R45_SCREENSHOTS is set."""
    shot = page.send("Page.captureScreenshot", format="png", captureBeyondViewport=True)
    data = base64.b64decode(shot.get("data") or shot.get("result", {}).get("data", ""))
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG screenshot"
    out = tmp_path / f"{name}.png"
    out.write_bytes(data)
    target = os.environ.get("JOHANNA_R45_SCREENSHOTS")
    if target:
        Path(target).mkdir(parents=True, exist_ok=True)
        (Path(target) / f"{name}.png").write_bytes(data)
    return out


# ------------------------------------------------------------------ combined decision panel
def _serve_cycle(tmp_path, envs):
    """The real app, with ``decision_cycles`` replaced by the fixture-built real service."""
    ctx = _serve(tmp_path, fake=FakeMT5())
    url, app = ctx.__enter__()
    app.market_analysis = StubAnalysis(ENVELOPES["R7"])
    service, _, _ = build(envs)
    app.decision_cycles = service
    return ctx, url, app


def _run_cycle(page, url, research=()):
    _load(page, url, "strategies")
    page.wait_for(f"document.querySelector({json.dumps(PANEL + ' [data-decision-run]')})", 20)
    page.evaluate(
        "(p => { const s = document.querySelector('#pair-select');"
        " if (s && s.value !== p) { s.value = p;"
        " s.dispatchEvent(new Event('change', { bubbles: true })); } })"
        f"({json.dumps(PAIR)})"
    )
    for tf in research:
        # The pair change re-renders the panel: wait for the checkbox, then click until it is
        # checked (a click landing mid-render hit a detached element -- a test race, not a defect).
        box = f"document.querySelector('{PANEL} [data-cycle-research=\"{tf}\"]')"
        page.wait_for(f"{box} !== null", 10)
        page.wait_for(
            f"(() => {{ const b = {box}; if (b && !b.checked) b.click();"
            " return b?.checked === true; })()",
            10,
        )
    # The run button stays disabled until the timeframe policy has loaded (asynchronously; slow
    # on CI): a click before that does nothing, for a person as for the test.
    page.wait_for(f"document.querySelector('{PANEL} [data-decision-run]')?.disabled === false", 15)
    page.click(f"{PANEL} [data-decision-run]")
    page.wait_for(f"document.querySelector('{PANEL} [data-final-decision-state]')", 30)
    page.evaluate(f"document.querySelector('{PANEL}').scrollIntoView()")


def test_m15_cycle_shows_review_manual_with_research_context(page, tmp_path, console) -> None:
    """M15 BUY + opposing H1 research + failed D1 research: REVIEW_MANUAL, research visible."""
    envs = {
        (PAIR, "M15"): buy("M15"),
        (PAIR, "H1"): sell("H1"),
        (PAIR, "D1"): RuntimeError("research feed down (test)"),
    }
    ctx, url, app = _serve_cycle(tmp_path, envs)
    try:
        _run_cycle(page, url, research=("H1", "D1"))
        assert _data(page, f"{PANEL} [data-final-decision-state]", "finalDecisionState") == (
            "REVIEW_MANUAL"
        )
        explanation = _text(page, f"{PANEL} [data-cycle-explanation]")
        assert "Available for manual review (not an order)" in explanation
        assert "not a veto" in explanation
        assert "informational, not part of the decision" in explanation
        assert _text(page, f"{PANEL} [data-review-not-order]").startswith("Manual review only.")
        meta = _text(page, f"{PANEL} .cycle-result > p:first-child")
        assert "M15 complete" in meta and "1 research member(s) incomplete" in meta
        assert "EURUSD trend_continuation@H1" in _text(
            page, f"{PANEL} [data-cycle-research-context]"
        )
        assert "D1" in _text(page, f"{PANEL} [data-cycle-research-notes]")
        classes = page.evaluate(
            f"[...document.querySelectorAll('{PANEL} [data-cycle-opportunity]')]"
            ".map(r => r.dataset.classification)"
        )
        assert "ACTIONABLE" in classes and len(classes) >= 2  # research record kept and shown
        h1_rows = _text(page, f'{PANEL} [data-cycle-member-row="{PAIR}:H1"]')
        assert "preferred in the research comparison (not actionable)" in h1_rows
        assert "preferred for RE" not in h1_rows
        assert "preferred for RE" in _text(page, f'{PANEL} [data-cycle-member-row="{PAIR}:M15"]')
        d1 = _text(page, f'{PANEL} [data-cycle-member-row="{PAIR}:D1"] h5')
        assert "research only: recorded, does not affect the decision" in d1
        assert _text(page, f"{PANEL} [data-cycle-calendar]").startswith("usable")
        assert console() == [], console()  # no console errors, exceptions or rejections
        _screenshot(page, tmp_path, "r45_combined_decision_m15_review_manual")
    finally:
        ctx.__exit__(None, None, None)


def test_research_only_cycle_never_shows_review_manual(page, tmp_path, console) -> None:
    """The M15 member fails; H1 is RE-approved but research only: NO_TRADE, research wording."""
    envs = {(PAIR, "M15"): RuntimeError("m15 feed down (test)"), (PAIR, "H1"): buy("H1")}
    ctx, url, app = _serve_cycle(tmp_path, envs)
    try:
        _run_cycle(page, url, research=("H1",))
        state = _data(page, f"{PANEL} [data-final-decision-state]", "finalDecisionState")
        assert state == "NO_TRADE"
        assert (
            page.evaluate(f"document.querySelectorAll('{PANEL} [data-review-not-order]').length")
            == 0
        )
        row = f"{PANEL} [data-cycle-opportunity][data-classification='APPROVED_RESEARCH_ONLY']"
        assert _data(page, row + " [data-cycle-re-status]", "cycleReStatus") == (
            "APPROVED_FOR_MANUAL_REVIEW"
        )
        assert _text(page, row + " [data-cycle-re-status]") == (
            "Risk assessment: approved for research review"
        )
        assert "RESEARCH ONLY" in _text(page, row).upper()
        assert _text(page, f"{PANEL} [data-cycle-ranking-empty]") == (
            "No actionable opportunity to rank."
        )
        meta = _text(page, f"{PANEL} .cycle-result > p:first-child")
        assert "M15 incomplete" in meta
        h1 = _text(page, f'{PANEL} [data-cycle-member-row="{PAIR}:H1"] h5')
        assert "CANDIDATE FOR PHASE 4 REVIEW" not in h1.upper()
        panel = _text(page, PANEL)
        assert "Approved for manual review" not in panel
        for token in ("undefined", "NaN", "[object Object]"):
            assert token not in panel
        assert console() == [], console()
        _screenshot(page, tmp_path, "r45_combined_decision_research_only")
    finally:
        ctx.__exit__(None, None, None)


# ------------------------------------------------------------------ wording A (Current Candidate)
def test_research_re_approval_uses_research_wording(browser, tmp_path, console) -> None:
    served, url, app = _serve_risk(tmp_path, make_fake(), envelope(level=BUY_LEVEL), VERIFIED_COSTS)
    try:
        browser.set_viewport(1600, 1100)
        _open(browser, url)
        browser.wait_for(
            "state.timeframePolicy?.policy"
            " && document.querySelector('#risk-status-chip')"
            "?.dataset.researchWording !== undefined",
            20,
        )
        chip = "#risk-status-chip"
        assert _data(browser, chip, "riskStatus") == "APPROVED_FOR_MANUAL_REVIEW"  # unchanged
        label = browser.evaluate(
            f"getComputedStyle(document.querySelector('{chip}')).textTransform"
        )
        assert label == "uppercase"
        assert _text(browser, chip) == "Risk assessment: approved for research review"
        classes = browser.evaluate(f"document.querySelector('{chip}').className").split()
        assert "verified" not in classes and "research" in classes  # never the green chip
        assert _text(browser, "[data-not-decision-eligible]") == (
            "Not decision-eligible — H1 is research only"
        )
        heading = _text(browser, "#risk-heading-badge")
        assert "Approved for manual review" not in heading
        assert "Risk assessment: approved for research review" in _text(
            browser, "#candidate-verdict"
        )
        assert console() == [], console()
        _screenshot(browser, tmp_path, "r45_current_candidate_h1_research_approval")
    finally:
        served.__exit__(None, None, None)


# ------------------------------------------------------------------ wording B (Strategies)
@pytest.fixture
def served(tmp_path):
    with _serve(tmp_path, fake=FakeMT5()) as (url, app):
        app.market_analysis = StubAnalysis(ENVELOPES["R7"])
        yield url, app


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


@pytest.mark.parametrize("timeframe", ["H1", "H4", "D1"])
def test_research_coordinator_candidate_uses_research_wording(
    page, served, timeframe, console
) -> None:
    url, _ = served
    _load(page, url, "strategies")
    page.wait_for(f"document.querySelector({json.dumps(SECTION)})", 20)
    _select(page, timeframe)
    badge = SECTION + " [data-final-state]"
    assert _data(page, badge, "finalState") == "CANDIDATE_FOR_PHASE4_REVIEW"  # unchanged
    assert _text(page, badge) == "RESEARCH CANDIDATE · NOT DECISION-ELIGIBLE"
    assert "PHASE 4 REVIEW" not in _text(page, SECTION).upper()
    assert console() == [], console()


def test_m15_coordinator_candidate_keeps_its_wording(page, served) -> None:
    url, _ = served
    _load(page, url, "strategies")
    page.wait_for(f"document.querySelector({json.dumps(SECTION)})", 20)
    _select(page, "M15")
    badge = SECTION + " [data-final-state]"
    assert _text(page, badge) == "CANDIDATE FOR PHASE 4 REVIEW"
    assert _data(page, badge, "researchWording") is None


# ------------------------------------------------------------------ Decision Log chips
def test_decision_log_chips_use_research_wording_for_research_approvals(page, served) -> None:
    url, _ = served
    _load(page, url, "signals")
    page.wait_for("state.timeframePolicy?.policy || document.querySelector('#decisions-table')", 20)
    page.evaluate("import('/assets/admin/strategies.js').then(m => m.ensureTimeframePolicy?.())")
    page.wait_for("state.timeframePolicy?.policy", 20)
    got = page.evaluate(
        "import('/assets/trader/decisions.js').then(m => ["
        " m.dimensionChip('APPROVED', 'risk', 'H1'),"
        " m.dimensionChip('APPROVED', 'eligibility', 'D1'),"
        " m.dimensionChip('APPROVED', 'risk', 'M15'),"
        " m.dimensionChip('REJECTED', 'risk', 'H1')])"
    )
    research_risk, research_elig, m15_risk, rejected = got
    assert "approved for research review" in research_risk.lower()
    assert 'data-dimension-value="APPROVED"' in research_risk and "verified" not in research_risk
    assert "Not decision-eligible — D1 is research only" in research_elig
    assert "verified" in m15_risk and ">APPROVED<" in m15_risk
    assert "invalid" in rejected


# ------------------------------------------------------------------ L2: backend-sourced policy
def test_without_a_confirmed_policy_no_cycle_can_be_requested(page, tmp_path, console) -> None:
    ctx, url, app = _serve_cycle(tmp_path, {(PAIR, "M15"): buy("M15")})
    try:

        def broken_status():
            raise RuntimeError("status unavailable (test)")

        app.decision_cycles.status = broken_status  # GET /api/decision/cycle fails
        _load(page, url, "strategies")
        page.wait_for(
            f"state.timeframePolicy?.error"
            f" && document.querySelector('{PANEL} [data-cycle-policy-unknown]')",
            20,
        )
        assert page.evaluate(f"document.querySelector('{PANEL} [data-decision-run]').disabled")
        boxes = f"document.querySelectorAll('{PANEL} [data-cycle-research]').length"
        assert page.evaluate(boxes) == 0  # no research timeframes are assumed
        assert app.decision_cycles.runs == 0
    finally:
        ctx.__exit__(None, None, None)
