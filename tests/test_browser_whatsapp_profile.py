"""Profile & Security: the WhatsApp section (2026-12-11). Temporary data and a fake MT5 only;
the test message button is never pressed, so nothing reaches CallMeBot."""

from __future__ import annotations

import pytest
from browser_harness import Browser, find_browser
from fake_mt5 import FakeMT5
from test_browser_smoke import _load, _serve

BROWSER = find_browser()
pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(BROWSER is None, reason="no Chromium-family browser installed"),
]


@pytest.fixture(scope="module")
def browser():
    instance = Browser(BROWSER)
    instance.set_viewport(1400, 1000)
    yield instance
    instance.close()


def test_phone_and_key_are_saved_and_the_key_is_never_shown(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5()) as (url, _app):
        _load(browser, url, "profile")
        browser.wait_for("document.querySelector('#whatsapp-form') !== null", 15)
        assert browser.evaluate("document.querySelector('[data-whatsapp-test]').disabled")
        browser.evaluate(
            "(() => { const f = document.querySelector('#whatsapp-form');"
            " f.querySelector('[name=phone]').value = '+27 82 123 4567';"
            " f.querySelector('[name=apikey]').value = 'kq7Z31x';"
            " f.querySelector('[name=approved_trades]').checked = true;"
            " f.requestSubmit(); })()"
        )
        browser.wait_for("document.querySelector('#wa-key')?.placeholder.startsWith('Saved')", 10)
        assert browser.evaluate("document.querySelector('#wa-phone').value") == "+27821234567"
        assert browser.evaluate("document.querySelector('#wa-key').value") == ""
        assert browser.evaluate("document.querySelector('#wa-trades').checked") is True
        assert browser.evaluate("document.querySelector('[data-whatsapp-test]').disabled") is False
        assert "kq7Z31x" not in browser.evaluate("document.body.innerHTML")


def test_switching_on_without_a_number_is_refused(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5()) as (url, _app):
        _load(browser, url, "profile")
        browser.wait_for("document.querySelector('#whatsapp-form') !== null", 15)
        browser.evaluate(
            "(() => { const f = document.querySelector('#whatsapp-form');"
            " f.querySelector('[name=price_alerts]').checked = true; f.requestSubmit(); })()"
        )
        browser.wait_for(
            "document.querySelector('#whatsapp-error')?.textContent.includes('phone')", 10
        )
