"""R-14 (owner, 2026-12-11): the Shadow Research switch appears only when activation is
authorised, and drives the backend's audited setting. Temporary data and a fake MT5 only."""

from __future__ import annotations

import pytest
from browser_harness import Browser, find_browser
from risk_fixtures import make_fake
from shadow_activation import authorised
from test_browser_shadow import _text
from test_browser_smoke import _load, _serve

BROWSER = find_browser()
pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(BROWSER is None, reason="no Chromium-family browser installed"),
]


@pytest.fixture(scope="module")
def browser():
    instance = Browser(BROWSER)
    instance.set_viewport(1500, 1100)
    yield instance
    instance.close()


def test_locked_scheduler_has_no_switch(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, _app):
        _load(browser, url, "analytics")
        browser.wait_for("document.querySelector('#shadow-state') !== null", 15)
        assert browser.evaluate("document.querySelector('[data-shadow-scheduler]')") is None
        assert "requires separate approval" in _text(browser, "#shadow-scheduler-readonly")


def test_authorised_owner_turns_shadow_evaluation_on_and_off(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        authorised(app.shadow)  # as [shadow] activation_authorised = true would
        _load(browser, url, "analytics")
        browser.wait_for("document.querySelector('[data-shadow-scheduler=\"on\"]') !== null", 15)
        assert "Disabled" in _text(browser, "#shadow-state")  # never on by itself
        assert "No orders are placed" in _text(browser, "#shadow-scheduler-control")
        browser.click('[data-shadow-scheduler="on"]')
        browser.wait_for(
            "document.querySelector('#shadow-state')?.textContent.includes('Enabled')", 15
        )
        assert app.shadow.enabled() is True
        browser.wait_for("document.querySelector('[data-shadow-scheduler=\"off\"]') !== null", 15)
        browser.click('[data-shadow-scheduler="off"]')
        browser.wait_for(
            "document.querySelector('#shadow-state')?.textContent.includes('Disabled')", 15
        )
        assert app.shadow.enabled() is False
