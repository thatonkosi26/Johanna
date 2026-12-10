"""Place Order (manual real-account trading, Milestone A, 2026-12-10), in a real browser.

The real application with a fake MT5 terminal and the PRODUCTION manual-order policy (every
owner decision open) and production gateway (not activated, no adapter): the page must say
that sending is not available and why, show the Risk Engine's specific blocking reasons,
keep the review button disabled, and never submit anything. Synthetic data only.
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


@pytest.fixture(scope="module")
def browser():
    instance = Browser(BROWSER)
    instance.set_viewport(1440, 1000)
    yield instance
    instance.close()


def _text(page, selector: str) -> str:
    return page.evaluate(
        f"document.querySelector({json.dumps(selector)})?.textContent"
        ".replace(/\\s+/g, ' ').trim() ?? ''"
    )


def _type(page, selector: str, value: str) -> None:
    page.evaluate(
        f"(() => {{ const el = document.querySelector({json.dumps(selector)});"
        f" el.value = {json.dumps(value)};"
        " el.dispatchEvent(new Event('input', {bubbles: true})); })()"
    )


def test_order_page_explains_why_nothing_can_be_sent_and_keeps_review_disabled(
    browser, tmp_path
) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, app):
        _load(browser, url, "order")
        browser.wait_for("document.querySelector('#ticket-form') !== null", timeout=15)
        assert _text(browser, ".page-heading h1") == "Trading"  # Trading workspace (2026-12-10)
        banner = _text(browser, "#ticket-availability")
        assert "Sending orders is not available" in banner
        assert "has not been activated" in banner
        # No account holds the manual execution permission by default.
        assert "has not been given manual execution permission" in banner
        assert "M-1" in banner  # open owner decisions are named
        assert browser.evaluate("document.querySelector('#ticket-review').disabled") is True
        quote = app.live_market.quotes(["EURUSDc"])
        ask = quote["quotes"][0]["ask"] if quote.get("quotes") else 1.1
        _type(browser, "#ticket-volume", "0.01")
        _type(browser, "#ticket-stop_loss", f"{ask - 0.00500:.5f}")
        _type(browser, "#ticket-take_profit", f"{ask + 0.01200:.5f}")
        browser.wait_for(
            "document.querySelector('#ticket-blocking') !== null"
            " || document.querySelector('#ticket-validation .error-text') !== null",
            timeout=20,
        )
        blocking = _text(browser, "#ticket-validation")
        assert "Order blocked:" in blocking
        assert "What you can do:" in blocking
        assert browser.evaluate("document.querySelector('#ticket-review').disabled") is True
        # Nothing was sent, so the manual-order ledger file was never created.
        assert not list(tmp_path.rglob("manual_orders.sqlite3"))


def test_a_wrong_side_stop_loss_is_explained(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _):
        _load(browser, url, "order")
        browser.wait_for("document.querySelector('#ticket-form') !== null", timeout=15)
        _type(browser, "#ticket-volume", "0.01")
        _type(browser, "#ticket-stop_loss", "9.99999")  # above the price for a BUY
        _type(browser, "#ticket-take_profit", "19.99999")
        browser.wait_for(
            "document.querySelector('#ticket-blocking')?.textContent.includes('stop-loss')",
            timeout=20,
        )
        assert "Order blocked: the stop-loss is invalid for this instrument." in _text(
            browser, "#ticket-blocking"
        )
        assert browser.evaluate("document.querySelector('#ticket-review').disabled") is True
