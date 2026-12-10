"""Owner setup gate (2026-12-10, owner request), in a real browser.

With the gate on (the production default), an administrator who signs in while any of M-1 to
M-7 is unsettled is held on the setup pages (Owner Decisions, Manual order policy, Costs &
Evidence) and sent back there from any other page; a trader is never held; when the backend
reports setup complete there is no step at all; and when the status cannot be read the gate
stays closed. Temporary data directory and a fake MT5 only.
"""

from __future__ import annotations

import json

import pytest
from auth_fixtures import ADMIN_PASSWORD, ADMIN_USERNAME
from browser_harness import Browser, find_browser
from fake_mt5 import FakeMT5
from test_account_intelligence import cent_symbols
from test_browser_auth import SHELL_VISIBLE, _fresh, _signin
from test_browser_smoke import _serve
from test_browser_trader_pages import _as_trader

from johanna.backend.owner_setup import OwnerSetupService

BROWSER = find_browser()
pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(BROWSER is None, reason="no Chromium-family browser installed"),
]
LOCKED = (
    "JSON.stringify([...document.querySelectorAll('.setup-locked')].map(e =>"
    " e.dataset.navTarget || e.dataset.page || e.dataset.tabPage || e.dataset.workspaceSwitch))"
)
ITEMS = (
    "JSON.stringify(Object.fromEntries([...document.querySelectorAll('[data-setup-item]')]"
    ".map(r => [r.dataset.setupItem, r.dataset.setupDone])))"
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


def _admin_signin(browser, url) -> None:
    _fresh(browser, url, "signin")
    _signin(browser, ADMIN_USERNAME, ADMIN_PASSWORD)
    browser.wait_for(SHELL_VISIBLE)
    browser.wait_for("document.querySelector('.page-heading h1') !== null")


def _go(browser, page: str) -> None:
    browser.evaluate(f"location.hash = {json.dumps(page)}")


def test_an_unset_installation_holds_the_administrator_on_the_setup_pages(
    browser, tmp_path
) -> None:
    fake = FakeMT5(symbols=cent_symbols())
    with _serve(tmp_path, fake=fake, owner_setup=True) as (url, _app):
        _admin_signin(browser, url)
        browser.wait_for("location.hash === '#owner-decisions'")
        browser.wait_for("document.querySelector('#setup-gate') !== null", timeout=15)
        assert "Finish setup to continue" in _text(browser, "#setup-gate")
        assert json.loads(browser.evaluate(ITEMS)) == {
            "M-1": "no", "M-2": "no", "M-3": "no", "M-5": "no", "M-6": "no",
            "M-7a": "no", "M-7b": "no",
        }  # fmt: skip
        assert "Nothing is set or approved for you" in _text(browser, "#setup-gate")
        # Every other destination is shown locked; the setup pages stay open.
        locked = json.loads(browser.evaluate(LOCKED))
        assert {"admin", "users", "overview"} <= set(locked)
        assert not {"owner-decisions", "risk-policy", "evidence"} & set(locked)
        assert browser.evaluate(
            "[...document.querySelectorAll('.setup-locked')].every(e =>"
            " e.getAttribute('aria-disabled') === 'true')"
        )
        # The rest of the platform sends the administrator back, Trader pages included.
        for page in ("admin", "overview", "users", "trading", "settings"):
            _go(browser, page)
            browser.wait_for("location.hash === '#owner-decisions'", timeout=15)
            browser.wait_for("document.querySelector('#setup-gate') !== null", timeout=15)
        # The setup pages open, and show the same step.
        for page, marker in (("risk-policy", "#risk-policy-form"), ("evidence", "#cost-approval")):
            _go(browser, page)
            browser.wait_for(f"document.querySelector({json.dumps(marker)}) !== null", timeout=15)
            assert browser.evaluate("location.hash") == f"#{page}"
            browser.wait_for("document.querySelector('#setup-gate') !== null", timeout=15)
        # Sign-out and the emergency stop stay available.
        assert browser.evaluate("document.querySelector('#logout-button') !== null")
        assert browser.evaluate(
            "(b => b !== null && b.offsetParent !== null)"
            "(document.querySelector('#emergency-button'))"
        )


def test_a_saved_setting_is_reflected_without_opening_the_platform(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols()), owner_setup=True) as (url, _):
        _admin_signin(browser, url)
        browser.wait_for("document.querySelector('#setup-gate') !== null", timeout=15)
        saved = browser.evaluate(
            "(async () => { const { wsPost } = await import('/assets/shared/workspace.js');"
            " const r = await wsPost('/risk/policy', { reason: 'Owner sets drawdown',"
            " policy: { daily_drawdown_pct: 3, overall_drawdown_pct: 10,"
            " overall_reference: 'high_water_mark' } }); return r.ok; })()"
        )
        assert saved is True
        _go(browser, "admin")
        browser.wait_for("location.hash === '#owner-decisions'", timeout=15)
        browser.wait_for(
            "document.querySelector('[data-setup-item=\"M-1\"]')?.dataset.setupDone === 'yes'",
            timeout=15,
        )
        items = json.loads(browser.evaluate(ITEMS))
        assert items["M-2"] == items["M-6"] == items["M-7a"] == items["M-7b"] == "no"


def test_a_complete_setup_needs_no_step(browser, tmp_path, monkeypatch) -> None:
    real = OwnerSetupService.status

    def complete(self):
        status = real(self)
        items = [{**item, "done": True} for item in status["items"]]
        return {**status, "items": items, "missing": [], "complete": True, "blocking": False}

    monkeypatch.setattr(OwnerSetupService, "status", complete)
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols()), owner_setup=True) as (url, _):
        _admin_signin(browser, url)
        browser.wait_for("location.hash === '#admin'", timeout=15)
        _go(browser, "users")
        browser.wait_for("location.hash === '#users'", timeout=15)
        browser.wait_for("document.querySelector('.page-heading h1') !== null")
        _go(browser, "owner-decisions")
        browser.wait_for("document.querySelector('#owner-decisions-table') !== null", timeout=15)
        assert browser.evaluate("document.querySelector('#setup-gate') === null")
        assert json.loads(browser.evaluate(LOCKED)) == []


def test_an_unreadable_status_keeps_the_gate_closed(browser, tmp_path, monkeypatch) -> None:
    def broken(self):
        raise RuntimeError("status store unavailable")

    monkeypatch.setattr(OwnerSetupService, "status", broken)
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols()), owner_setup=True) as (url, _):
        _admin_signin(browser, url)
        browser.wait_for("location.hash === '#owner-decisions'", timeout=15)
        browser.wait_for(
            "document.querySelector('#setup-gate')?.dataset.setupState === 'unknown'", timeout=15
        )
        assert "could not be checked" in _text(browser, "#setup-gate")
        _go(browser, "admin")
        browser.wait_for("location.hash === '#owner-decisions'", timeout=15)


def test_a_trader_is_never_held(browser, tmp_path) -> None:
    holder: list = []
    with _serve(
        tmp_path, fake=FakeMT5(symbols=cent_symbols()), owner_setup=True, auth_out=holder
    ) as (url, _):
        _as_trader(browser, url, holder[0])  # lands on #overview
        assert browser.evaluate("document.querySelector('#setup-gate') === null")
        _go(browser, "settings")
        browser.wait_for("location.hash === '#settings'", timeout=15)
        browser.wait_for("document.querySelector('#settings-operating-mode') !== null", timeout=15)
        assert browser.evaluate("document.querySelector('#setup-gate') === null")


def test_suggested_settings_settle_the_policy_in_one_step(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols()), owner_setup=True) as (url, _):
        _admin_signin(browser, url)
        browser.wait_for("document.querySelector('[data-setup-suggested]') !== null", timeout=15)
        assert "approval on Costs" in _text(browser, "#setup-costs-note")
        browser.click("[data-setup-suggested]")
        browser.wait_for("document.querySelector('#setup-suggested-list') !== null")
        assert "3% a day" in _text(browser, "#setup-suggested-list")
        assert browser.evaluate("document.querySelector('#setup-confirm-account').checked")
        browser.click('[data-dialog-action="apply"]')
        browser.wait_for(
            "document.querySelector('[data-setup-item=\"M-1\"]')?.dataset.setupDone === 'yes'",
            timeout=20,
        )
        items = json.loads(browser.evaluate(ITEMS))
        assert items == {
            "M-1": "yes", "M-2": "yes", "M-3": "yes", "M-5": "yes", "M-6": "yes",
            "M-7a": "no", "M-7b": "no",
        }  # fmt: skip
        # costs still need the owner's own approval: the platform stays held
        assert browser.evaluate("location.hash") == "#owner-decisions"
        assert browser.evaluate("document.querySelector('[data-setup-suggested]') === null")
