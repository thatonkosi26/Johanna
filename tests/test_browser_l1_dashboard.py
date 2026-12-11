"""L1: E1-specific dashboard recovery on the current (B7.2) frontend, with real captured
envelopes. Offline: real headless browser, real backend app with FakeMT5 chart data, the
analysis service replaced by a stub (no MT5, no live backend, no ``data/``).

Fixtures (``tests/fixtures/l1_live_2026-11-16/``) are **unmodified byte copies** of envelopes
captured from the live Exness pipeline during the E1 open-market verification on Monday
16 November 2026 (03:51-04:03 UTC, backend at commit ``83effad``; originals in
``%TEMP%\\e1mon``). They were inspected before copying: no account, balance, login, server,
path or host data. SHA-256:

- ``r2_EURUSD_H1.json`` 54a652249ff78d728a2b0f170d94f84cb51d7ab6c8e66f5272cefb1ea4532a58
- ``r1_EURUSD_H4.json`` e12c6f808b9a2f4659037deca1b103d054e424dc3408b94526f21cfa0af192d0
- ``r2_EURUSD_H4.json`` 0f70e36ffaace8f5214efd98ac57e2f15987dccd915864710b90f91dfe2f5c51

All three are accepted (T4 verdict ``accepted``, recency ``pass``, T6 R6). The captures contain
no rejected or provisional case, so:

- the **E1 rejection** is the existing synthetic stale envelope (``test_recency._stale_envelope``:
  a real I1 envelope whose candles end one slot behind the tick -> ``closed_history_behind_tick``,
  recency fail, T6 R1);
- **Provisional** stays covered by the existing pipeline-built R2 test
  (``test_browser_analysis.test_r1_and_r2_are_never_current[R2-provisional]``); no live
  provisional capture is fabricated here.

Harness adaptations of a captured envelope (test data only; market evidence and rejection
semantics untouched):

1. ``StubAnalysis`` echoes the requested symbol and timeframe into ``symbol``/``timeframe`` and
   ``result.symbol``/``result.timeframe``. The H1 capture is served for the default chart
   selection ``EURUSD|H1`` (asserted), so these values are unchanged.
2. ``aligned()`` sets ``result.inputs.window.last_t`` to the FakeMT5 chart's latest closed
   candle, so the dashboard's "a newer candle has closed" check compares against the chart the
   test actually shows (the captured window ended 2026-11-16 03:00Z). Nothing else is changed.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from browser_harness import Browser
from fake_mt5 import FakeMT5
from test_browser_analysis import (
    BROWSER,
    StubAnalysis,
    _closed_t,
    _panel_text,
    _ready,
    _show,
    _state,
    aligned,
)
from test_browser_smoke import _serve
from test_recency import _stale_envelope

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(BROWSER is None, reason="no Chromium-family browser installed"),
]

FIXTURES = Path(__file__).parent / "fixtures" / "l1_live_2026-11-16"
STALE_LABEL = "History stale: expected closed candles missing"
STALE_CODE = "closed_history_behind_tick"
DIMENSIONS_JS = (
    "[...document.querySelectorAll('#analysis-full-body .analysis-dimensions .badge')]"
    ".map(b => b.textContent.trim())"
)
STATE_BADGE_JS = (
    "document.querySelector('#analysis-full-body [data-analysis-state]').textContent.trim()"
)


def captured(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def recency_badge(page) -> str:
    badges = [b for b in page.evaluate(DIMENSIONS_JS) if b.lower().startswith("recency:")]
    assert len(badges) == 1, badges
    return badges[0].lower()


@pytest.fixture(scope="module")
def browser():
    instance = Browser(BROWSER)
    yield instance
    instance.close()


@pytest.fixture
def page(browser):
    browser.set_viewport(1600, 1000)
    return browser


@pytest.fixture
def served(tmp_path):
    stub = StubAnalysis(captured("r2_EURUSD_H1.json"))
    with _serve(tmp_path, fake=FakeMT5()) as (url, app):
        app.market_analysis = stub
        yield url, app, stub


def ready(page, served) -> StubAnalysis:
    url, _, stub = served
    _ready(page, url)
    assert page.evaluate("chartKey()") == "EURUSD|H1"  # the H1 capture is not relabelled
    return stub


# ---------------------------------------------------------------- fixture integrity
@pytest.mark.parametrize("name", ["r2_EURUSD_H1.json", "r1_EURUSD_H4.json", "r2_EURUSD_H4.json"])
def test_captured_fixtures_are_accepted_live_envelopes(name) -> None:
    env = captured(name)
    wv = env["window_validation"]
    assert wv["verdict"]["state"] == "accepted" and wv["reason_codes"] == []
    assert wv["recency"]["status"] == "pass" and wv["dimensions"]["recency"]["status"] == "pass"
    assert env["result"]["decision"]["rule"] == "R6"
    assert env["served_at_utc"].startswith("2026-11-16T0")
    text = json.dumps(env).lower()
    for word in ("login", "account", "password", "equity", "server"):
        assert word not in text, word


def test_stale_helper_is_an_e1_recency_rejection() -> None:
    env = _stale_envelope()
    assert env["result"]["decision"]["rule"] == "R1"
    assert STALE_CODE in env["window_validation"]["reason_codes"]
    assert env["window_validation"]["dimensions"]["recency"]["status"] == "fail"


# ---------------------------------------------------------------- A. accepted capture
def test_a_accepted_captured_envelope_is_current(page, served) -> None:
    stub = ready(page, served)
    env = aligned(captured("r2_EURUSD_H1.json"), _closed_t(page))
    _show(page, stub, env, "current")
    page.evaluate("checkExpiry()")
    assert _state(page) == "current"
    assert page.evaluate(STATE_BADGE_JS) == "Current"
    assert recency_badge(page) == "recency: pass"
    text = _panel_text(page)
    assert STALE_LABEL not in text and STALE_CODE not in text


# ---------------------------------------------------------------- B. E1 rejection
def test_b_e1_recency_rejection_is_unavailable_never_current(page, served) -> None:
    stub = ready(page, served)
    stale = aligned(_stale_envelope(), _closed_t(page))  # even fresh and aligned: never current
    _show(page, stub, stale, "unavailable")
    page.evaluate("state.analysisReceivedAt = Date.now(); checkExpiry()")
    assert _state(page) == "unavailable"
    assert page.evaluate("analysisStatus().state") == "unavailable"
    assert page.evaluate(STATE_BADGE_JS) == "Unavailable"
    text = _panel_text(page)
    assert STALE_LABEL in text and STALE_CODE in text
    assert recency_badge(page) == "recency: fail"
    assert "Current" not in page.evaluate(STATE_BADGE_JS)


# ---------------------------------------------------------------- C. E1-specific recovery
def test_c_recovery_from_e1_rejection_to_the_accepted_capture(page, served) -> None:
    stub = ready(page, served)
    closed = _closed_t(page)
    # 1-2: the E1 recency rejection with its complete information
    _show(page, stub, aligned(_stale_envelope(), closed), "unavailable")
    rejected = _panel_text(page)
    assert STALE_LABEL in rejected and STALE_CODE in rejected
    assert recency_badge(page) == "recency: fail"
    assert page.evaluate("state.analysis.result.decision.rule") == "R1"
    # 3-4: replaced by the accepted live capture on the same page
    _show(page, stub, aligned(captured("r2_EURUSD_H1.json"), closed), "current")
    page.evaluate("checkExpiry()")
    assert _state(page) == "current"
    assert page.evaluate(STATE_BADGE_JS) == "Current"
    # 5: recency fail -> pass
    assert recency_badge(page) == "recency: pass"
    # 6-7: the stale label and code are gone, and no rejection state remains visible
    recovered = _panel_text(page)
    assert STALE_LABEL not in recovered and STALE_CODE not in recovered
    assert page.evaluate("state.analysis.result.decision.rule") == "R6"
    assert (
        page.evaluate("document.querySelectorAll('[data-analysis-state=\"unavailable\"]').length")
        == 0
    )
    assert page.evaluate("analysisStatus().state") == "current"


def test_c_recovery_also_on_the_overview_panel(page, served) -> None:
    """The compact Overview panel follows the same status (no stale state left behind)."""
    url, _, stub = served
    _ready(page, url, "market-ops")  # compact panel: Market Operations (2026-12-09)
    closed = _closed_t(page)
    _show(page, stub, aligned(_stale_envelope(), closed), "unavailable", "#analysis-compact-body")
    _show(page, stub, aligned(captured("r2_EURUSD_H1.json"), closed), "current",
          "#analysis-compact-body")  # fmt: skip
    assert (
        page.evaluate("document.querySelectorAll('[data-analysis-state=\"unavailable\"]').length")
        == 0
    )


# ---------------------------------------------------------------- D. outdated
def test_d_accepted_capture_becomes_outdated_when_expired(page, served) -> None:
    stub = ready(page, served)
    _show(page, stub, aligned(captured("r2_EURUSD_H1.json"), _closed_t(page)), "current")
    page.evaluate("stopLivePolling(); state.analysisReceivedAt = Date.now() - 66000; checkExpiry()")
    assert _state(page) == "outdated"
    assert "no new evaluation for over 65 s" in _panel_text(page)
    assert recency_badge(page) == "recency: pass"  # the backend verdict is shown unchanged


def test_d_accepted_capture_becomes_outdated_when_the_chart_is_not_live(page, served) -> None:
    stub = ready(page, served)
    _show(page, stub, aligned(captured("r2_EURUSD_H1.json"), _closed_t(page)), "current")
    page.evaluate(
        "stopLivePolling();"
        " state.barsError = { key: chartKey(), reason: 'synthetic', message: 'x' };"
        " checkExpiry()"
    )
    assert _state(page) == "outdated"
    assert "the chart is not LIVE" in _panel_text(page)


def test_d_unaligned_capture_is_outdated_not_current(page, served) -> None:
    """Without alignment the captured window (ends 2026-11-16 03:00Z) is older than the chart's
    latest closed candle: the dashboard must say Outdated, not Current."""
    stub = ready(page, served)
    _show(page, stub, copy.deepcopy(captured("r2_EURUSD_H1.json")), "outdated")
    assert "a newer candle has closed since this evaluation" in _panel_text(page)
