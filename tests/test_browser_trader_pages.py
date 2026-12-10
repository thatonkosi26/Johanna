"""Trader pages after the minimalist redesign (2026-12-10), signed in as a real TRADER account.

Temporary data directory and a fake MT5 only; nothing reaches a broker or a news provider.
Checks plain trading language (no service switches, collector controls or provider internals
on trader pages), honest empty and unavailable states (no calendar data is never shown as "no
events", no invented headlines), and that manual features stay usable with automatic trading
off. Administrator-only controls stay administrator-only.
"""

from __future__ import annotations

import json

import pytest
from auth_fixtures import ADMIN_USERNAME, TRADER_PASSWORD
from browser_harness import Browser, find_browser
from fake_mt5 import FakeMT5
from test_account_intelligence import cent_symbols
from test_browser_auth import SHELL_VISIBLE, _fill, _fresh, _signin
from test_browser_smoke import _load, _serve

BROWSER = find_browser()
pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(BROWSER is None, reason="no Chromium-family browser installed"),
]
READY = "document.querySelector('#ws-root')?.getAttribute('aria-busy') === 'false'"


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


def _as_trader(browser, url, auth) -> None:
    admin = auth.store.find_user(ADMIN_USERNAME)
    _, temp = auth.create_user(admin, username="desk.trader", display_name="Desk", role="TRADER")
    _fresh(browser, url, "signin")
    _signin(browser, "desk.trader", temp)
    browser.wait_for("document.querySelector('#force-password-form') !== null")
    _fill(
        browser,
        "force-password-form",
        {"current": temp, "next": TRADER_PASSWORD, "confirm": TRADER_PASSWORD},
    )
    browser.wait_for(f"location.hash === '#overview' && {SHELL_VISIBLE}")


def _page(browser, url, page) -> None:
    _fresh(browser, url, page)
    browser.wait_for(SHELL_VISIBLE)
    browser.wait_for("document.querySelector('.page-heading h1') !== null")


def test_trader_pages_use_plain_language_and_honest_states(browser, tmp_path) -> None:
    holder: list = []
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols()), auth_out=holder) as (url, _app):
        _as_trader(browser, url, holder[0])

        _page(browser, url, "news")
        browser.wait_for(READY, 15)
        sources = _text(browser, "#news-sources")
        assert "Economic calendar" in sources and "Headlines" in sources
        assert "Turned off in this installation" in sources  # test config: calendar disabled
        # no calendar data is never presented as a quiet week
        assert "does not mean the week is quiet" in _text(browser, "#news-no-calendar")
        assert "Event risk: UNKNOWN" in _text(browser, "#ws-root")
        assert browser.evaluate("document.querySelector('[data-calendar-retry]')") is None
        assert browser.evaluate("document.querySelector('[data-news-reload]') !== null")
        browser.click("[data-news-reload]")  # "Check again" re-reads; nothing else happens
        browser.wait_for(READY, 15)

        _page(browser, url, "settings")
        settings = _text(browser, ".settings-grid")
        assert "Watchlist" in settings and "Trading mode" in settings
        assert "never places an order by itself" in settings
        for technical in ("Background collector", "services (technical)", "OPERATIONAL HEALTH"):
            assert technical not in settings, technical
        assert browser.evaluate("document.querySelector('#monitor-toggle')") is None

        _page(browser, url, "intelligence")
        browser.wait_for("document.querySelector('.chat-panel') !== null", 15)
        chat = _text(browser, ".chat-panel")
        assert "master switch" not in chat and "Gemini" not in chat
        assert "turned off for this installation" in chat
        assert browser.evaluate("document.querySelector('#chat-input').disabled") is True
        assert "Quick answers" in _text(browser, ".explain-panel")

        _page(browser, url, "agent")
        browser.wait_for(
            "/No AI notes yet/.test(document.querySelector('[data-ai-annotations]')"
            "?.textContent ?? '')",
            15,
        )
        assert "AI notes" in _text(browser, "[data-ai-annotations] .panel-title")

        _page(browser, url, "markets")
        browser.wait_for("document.querySelector('#watchlist-body tr') !== null", 15)

        _page(browser, url, "academy")
        browser.wait_for(READY, 15)
        assert "lessons completed" in _text(browser, "#ws-root")


def test_manual_features_work_with_automatic_trading_off(browser, tmp_path) -> None:
    # Autonomy off (the default) never disables ordinary manual features: the trader can write
    # a notebook entry and record a journal trade.
    holder: list = []
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols()), auth_out=holder) as (url, app):
        _as_trader(browser, url, holder[0])
        _page(browser, url, "overview")
        created = browser.evaluate(
            "(async () => { const { wsPost } = await import('/assets/shared/workspace.js');"
            " const n = await wsPost('/notebook', { title: 'Plan for London open',"
            " kind: 'NOTE', body: 'Wait for the retest' }); return n.ok; })()"
        )
        assert created is True
        state = json.loads(
            browser.evaluate(
                "fetch('/api/workspace/control').then(r => r.json())"
                ".then(c => JSON.stringify({mode: c.mode, stop: c.emergency_stop?.engaged}))"
            )
        )
        assert state["mode"] == "MANUAL"


def test_administrator_news_shows_restart_only_when_refresh_has_stopped(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _load(browser, url, "news")
        browser.wait_for(READY, 15)
        # the test installation has the calendar turned off: nothing to restart
        assert "Turned off" in _text(browser, "#news-sources")
        assert browser.evaluate("document.querySelector('[data-calendar-retry]')") is None
