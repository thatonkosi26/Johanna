"""A-6 (2026-12-09): no horizontal overflow at 360, 768, 1024 and 1440 px on the public landing,
sign-in, the trader Home and an administrator page. Synthetic data only."""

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
WIDTHS = (360, 768, 1024, 1440)
OVERFLOW = "document.documentElement.scrollWidth - document.documentElement.clientWidth"


@pytest.fixture(scope="module")
def browser():
    instance = Browser(BROWSER)
    yield instance
    instance.close()


@pytest.mark.parametrize("width", WIDTHS)
def test_public_pages_fit(browser, tmp_path, width) -> None:
    with _serve(tmp_path, fake=FakeMT5()) as (url, _):
        browser.set_viewport(width, 900, mobile=width < 768)
        for hash_, ready in (
            ("", "document.body.textContent.length > 0"),
            ("signin", "document.querySelector('#signin-form') !== null"),
        ):
            browser.open("about:blank")
            browser.open(f"{url}#{hash_}" if hash_ else url)
            browser.wait_for(ready)
            assert browser.evaluate(OVERFLOW) <= 0, (hash_ or "landing", width)


@pytest.mark.parametrize("width", WIDTHS)
def test_workspace_pages_fit(browser, tmp_path, width) -> None:
    with _serve(tmp_path, fake=FakeMT5()) as (url, _):
        browser.set_viewport(width, 900, mobile=width < 768)
        for page in ("overview", "trading", "admin", "engine-flow"):
            _load(browser, url, page)
            browser.wait_for("document.querySelector('.page-heading h1') !== null")
            assert browser.evaluate(OVERFLOW) <= 0, (page, width)
