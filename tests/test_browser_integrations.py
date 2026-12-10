"""Settings: the administrator's news, calendar and AI switches (2026-12-10), in a real browser.

Temporary data and a fake MT5 only. An administrator sees what runs now and what the next start
uses; a switch saves at once and asks for a restart; a trader never sees the panel.
"""

from __future__ import annotations

import pytest
from browser_harness import Browser, find_browser
from fake_mt5 import FakeMT5
from test_account_intelligence import cent_symbols
from test_browser_smoke import _load, _serve
from test_browser_trader_pages import _as_trader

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


def test_administrator_switches_news_on_for_the_next_start(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _load(browser, url, "settings")
        browser.wait_for("document.querySelectorAll('[data-integration]').length === 3", 15)
        assert (
            browser.evaluate(
                "document.querySelector('[data-integration=\"news\"]').dataset.integrationOn"
            )
            == "0"
        )
        browser.click('[data-integration="news"]')
        browser.wait_for("document.querySelector('#integrations-restart') !== null", 15)
        assert (
            browser.evaluate(
                "document.querySelector('[data-integration=\"news\"]').dataset.integrationOn"
            )
            == "1"
        )
        row = browser.evaluate(
            "document.querySelector('[data-integration-row=\"news\"]').textContent"
        )
        assert "Running now: Off" in row and "Next start: On" in row and "your setting" in row


def test_a_trader_never_sees_the_switches(browser, tmp_path) -> None:
    holder: list = []
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols()), auth_out=holder) as (url, _):
        _as_trader(browser, url, holder[0])
        browser.evaluate("location.hash = 'settings'")
        browser.wait_for("document.querySelector('#settings-operating-mode') !== null", 15)
        assert browser.evaluate("document.querySelector('#integrations-panel') === null")
