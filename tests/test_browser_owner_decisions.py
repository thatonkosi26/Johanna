"""Owner Decisions page (programme §9, 2026-12-10), in a real browser.

Temporary data directory and a fake MT5 only. Checks that every owner decision is listed with
its evidence, recommendation and consequence; that statuses come from the backend (a policy
saved through the API turns M-1 to "Set", nothing else changes); that M15 and the cost
decisions stay open by default; and that unavailable capabilities are stated as unavailable.
"""

from __future__ import annotations

import json

import pytest
from browser_harness import Browser, find_browser
from fake_mt5 import FakeMT5
from test_account_intelligence import cent_symbols
from test_browser_smoke import _load, _serve

BROWSER = find_browser()
pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(BROWSER is None, reason="no Chromium-family browser installed"),
]
STATUSES = (
    "JSON.stringify(Object.fromEntries([...document.querySelectorAll('[data-decision]')]"
    ".map(r => [r.dataset.decision, r.dataset.decisionStatus])))"
)


@pytest.fixture(scope="module")
def browser():
    instance = Browser(BROWSER)
    instance.set_viewport(1440, 1000)
    yield instance
    instance.close()


def _text(page, selector: str) -> str:
    return page.evaluate(
        f"(document.querySelector({json.dumps(selector)})?.textContent ?? '')"
        ".replace(/\\s+/g, ' ').trim()"
    )


def _open(browser, url) -> dict:
    _load(browser, url, "owner-decisions")
    browser.wait_for("document.querySelector('#owner-decisions-table') !== null", timeout=15)
    return json.loads(browser.evaluate(STATUSES))


def test_every_decision_is_listed_open_by_default_with_its_evidence(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        statuses = _open(browser, url)
        assert statuses == {
            "M-1": "Open", "M-2": "Open", "M-3": "Open", "M-4": "v9 rule applies",
            "M-5": "Open", "M-6": "Open", "M-7a": "Open", "M-7b": "Open",
            "M15": "Decided: option A",
        }  # fmt: skip
        assert "approves no manual order" in _text(browser, "#owner-decisions-summary")
        m6 = _text(browser, '[data-decision="M-6"]')
        assert "Standard Cent" in m6 and "not a confirmation" in m6
        m15 = _text(browser, '[data-decision="M15"]')
        assert "option A" in m15 and "no M15 history" in m15 and "stay unverified" in m15
        assert "time stop" in m15
        assert "provisional assumption" in _text(browser, '[data-decision="M-7b"]')
        activation = _text(browser, "#owner-activation")
        assert "refused at the execution boundary" in activation
        assert "Not completed" in activation  # reviews are never shown as done


def test_statuses_follow_the_backend(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _open(browser, url)
        saved = browser.evaluate(
            "(async () => { const { wsPost } = await import('/assets/shared/workspace.js');"
            " const r = await wsPost('/risk/policy', { reason: 'Owner sets drawdown',"
            " policy: { daily_drawdown_pct: 3, overall_drawdown_pct: 10,"
            " overall_reference: 'high_water_mark' } }); return r.ok; })()"
        )
        assert saved is True
        statuses = _open(browser, url)
        assert statuses["M-1"] == "Set"
        assert statuses["M-2"] == statuses["M-6"] == "Open"
        assert statuses["M15"] == "Decided: option A"
        assert statuses["M-7a"] == statuses["M-7b"] == "Open"
