"""Real authentication in a real browser (desktop transformation, 2026-12-09).

First-run administrator setup (one-time code from the address, removed from history; setup closed
afterwards), sign-in failures and success, logout, the session-expired screen after a server-side
revocation, the required password change for a temporary password, and role-based access (a trader
sees the Trader workspace and "Access denied" for Admin pages). Temporary data and the fake MT5
terminal only; no default credentials exist anywhere.
"""

from __future__ import annotations

import json

import pytest
from auth_fixtures import ADMIN_PASSWORD, ADMIN_USERNAME, TRADER_PASSWORD
from browser_harness import Browser, find_browser
from risk_fixtures import make_fake
from test_browser_smoke import _load, _serve

BROWSER = find_browser()
pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(BROWSER is None, reason="no Chromium-family browser installed"),
]
SHELL_VISIBLE = "document.querySelector('#app-shell')?.hidden === false"


@pytest.fixture(scope="module")
def browser():
    instance = Browser(BROWSER)
    instance.set_viewport(1600, 1000)
    yield instance
    instance.close()


def _fresh(page, url: str, hash_: str) -> None:
    page.open("about:blank")
    page.open(f"{url}#{hash_}")


def _text(page, selector: str) -> str:
    return page.evaluate(
        f"document.querySelector({json.dumps(selector)})?.textContent"
        ".replace(/\\s+/g, ' ').trim() ?? ''"
    )


def _fill(page, form: str, values: dict[str, str]) -> None:
    script = "".join(
        f"document.querySelector('#{form} [name=\"{name}\"]').value = {json.dumps(value)};"
        for name, value in values.items()
    )
    page.evaluate(script + f"document.querySelector('#{form}').requestSubmit();")


def _signin(page, username: str, password: str) -> None:
    page.wait_for("document.querySelector('#signin-form') !== null")
    _fill(page, "signin-form", {"username": username, "password": password})


def test_first_run_setup_creates_admin_and_closes_setup(browser, tmp_path) -> None:
    holder: list = []
    with _serve(tmp_path, fake=make_fake(), bootstrap=False, auth_out=holder) as (url, _):
        auth = holder[0]
        code = auth.setup_code()
        assert code
        # Any destination leads to setup while no account exists; no sign-in form is offered.
        _fresh(browser, url, "overview")
        browser.wait_for("document.querySelector('#setup-form') !== null")
        assert browser.evaluate("location.hash") == "#setup"
        # A wrong code is refused and nothing is created.
        _fill(
            browser,
            "setup-form",
            {
                "setup_code": "WRONG-CODE",
                "username": "first.admin",
                "display_name": "First",
                "password": ADMIN_PASSWORD,
                "confirm": ADMIN_PASSWORD,
            },
        )
        browser.wait_for("document.querySelector('#auth-message').textContent !== ''")
        assert auth.setup_required()
        # The launcher passes the code in the fragment; it pre-fills and leaves the address.
        _fresh(browser, url, f"setup?code={code}")
        browser.wait_for("document.querySelector('#setup-form') !== null")
        assert browser.evaluate("location.hash") == "#setup"
        assert browser.evaluate("document.querySelector('[name=\"setup_code\"]').value") == code
        # Mismatched confirmation is caught before any request.
        _fill(
            browser,
            "setup-form",
            {
                "username": "first.admin",
                "display_name": "First",
                "password": ADMIN_PASSWORD,
                "confirm": ADMIN_PASSWORD + "x",
            },
        )
        browser.wait_for("document.querySelector('#auth-message').textContent !== ''")
        assert auth.setup_required()
        _fill(browser, "setup-form", {"confirm": ADMIN_PASSWORD})
        browser.wait_for(f"location.hash === '#admin' && {SHELL_VISIBLE}")
        assert not auth.setup_required()
        assert auth.setup_code() is None
        assert browser.evaluate("document.body.dataset.role") == "ADMINISTRATOR"
        # Setup is closed: the route now shows the sign-in form after logout.
        browser.click("#profile-button")
        browser.click("#logout-button")
        browser.wait_for(
            "location.hash === '#signin' && document.querySelector('#signin-form') !== null"
        )
        _fresh(browser, url, "setup")
        browser.wait_for("document.readyState === 'complete'")
        browser.wait_for(
            "location.hash === '#signin' && document.querySelector('#signin-form') !== null",
            timeout=20,
        )
        assert browser.evaluate("document.querySelector('#setup-form') === null")


def test_landing_signin_failure_success_and_logout(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        _fresh(browser, url, "home")
        browser.wait_for("document.querySelector('.lp-hero-copy') !== null")
        assert browser.evaluate("document.querySelector('#app-shell').hidden")
        assert browser.evaluate("document.querySelector('a[href=\"#signin\"]') !== null")
        # Protected destinations send unauthenticated visitors to sign in.
        _fresh(browser, url, "overview")
        browser.wait_for("location.hash === '#signin'")
        browser.wait_for("document.querySelector('#signin-form') !== null")
        # There is no public registration: a sign-up address leads to sign-in only.
        _fresh(browser, url, "signup")
        browser.wait_for("location.hash === '#signin'")
        assert browser.evaluate("document.querySelector('#signup-form') === null")
        # Reveal toggles the password field and its pressed state.
        browser.click('[data-reveal="au-password"]')
        assert browser.evaluate("document.querySelector('#au-password').type") == "text"
        browser.click('[data-reveal="au-password"]')
        assert browser.evaluate("document.querySelector('#au-password').type") == "password"
        _signin(browser, ADMIN_USERNAME, "not-the-password")
        browser.wait_for("document.querySelector('#auth-message').textContent !== ''")
        assert "incorrect" in _text(browser, "#auth-message").lower()
        assert browser.evaluate("document.querySelector('#app-shell').hidden")
        _signin(browser, ADMIN_USERNAME, ADMIN_PASSWORD)
        browser.wait_for(f"location.hash === '#admin' && {SHELL_VISIBLE}")
        # No password or token is kept in browser storage.
        storage = browser.evaluate(
            "JSON.stringify({...localStorage}) + JSON.stringify({...sessionStorage})"
        )
        assert ADMIN_PASSWORD not in storage
        browser.click("#profile-button")
        browser.click("#logout-button")
        browser.wait_for("location.hash === '#signin'")
        browser.wait_for("document.querySelector('#signin-form') !== null")
        # The server session is gone: a protected page needs signing in again.
        _fresh(browser, url, "overview")
        browser.wait_for("document.querySelector('#signin-form') !== null")


def test_server_side_revocation_shows_session_expired(browser, tmp_path) -> None:
    holder: list = []
    with _serve(tmp_path, fake=make_fake(), auth_out=holder) as (url, _):
        auth = holder[0]
        _load(browser, url, "admin")
        admin = auth.store.find_user(ADMIN_USERNAME)
        assert auth.revoke_sessions(admin, admin.id) >= 1
        browser.click('#navbar [data-nav-target="users"]')
        browser.wait_for("location.hash === '#expired'")
        browser.wait_for("document.querySelector('.au-card h1') !== null")
        assert "session has ended" in _text(browser, ".au-card h1").lower()
        assert browser.evaluate("document.querySelector('#app-shell').hidden")
        browser.click('.au-card a[href="#signin"]')
        browser.wait_for("document.querySelector('#signin-form') !== null")


def test_trader_password_change_workspace_and_access_denied(browser, tmp_path) -> None:
    holder: list = []
    with _serve(tmp_path, fake=make_fake(), auth_out=holder) as (url, _):
        auth = holder[0]
        admin = auth.store.find_user(ADMIN_USERNAME)
        _, temporary = auth.create_user(
            admin, username="desk.trader", display_name="Desk Trader", role="TRADER"
        )
        _fresh(browser, url, "signin")
        _signin(browser, "desk.trader", temporary)
        # A temporary password must be replaced before anything else opens.
        browser.wait_for("document.querySelector('#force-password-form') !== null")
        assert browser.evaluate("location.hash") == "#change-password"
        assert browser.evaluate("document.querySelector('#app-shell').hidden")
        _fresh(browser, url, "overview")
        browser.wait_for("document.querySelector('#force-password-form') !== null")
        _fill(
            browser,
            "force-password-form",
            {"current": temporary, "next": TRADER_PASSWORD, "confirm": TRADER_PASSWORD},
        )
        browser.wait_for(f"location.hash === '#overview' && {SHELL_VISIBLE}")
        assert browser.evaluate("document.body.dataset.role") == "TRADER"
        targets = browser.evaluate(
            "[...document.querySelectorAll('#navbar [data-nav-target]')]"
            ".map(e => e.dataset.navTarget)"
        )
        # trader redesign (2026-12-10): Home, Trading, Opportunities, Positions, Journal
        assert targets == ["overview", "order", "trading", "positions", "history"]
        # The Trade Journal tells a trader why there is no record form (administrator-only write)
        # and points to the Broker Journal, instead of showing an empty card.
        _fresh(browser, url, "history")
        browser.wait_for("document.querySelector('#trade-record-locked') !== null")
        assert browser.evaluate("document.querySelector('#trade-record-form') === null")
        assert "administrator" in _text(browser, "#trade-record-locked").lower()
        assert browser.evaluate(
            "document.querySelector('#trade-record-locked a[href=\"#broker-journal\"]') !== null"
        )
        _fresh(browser, url, "overview")
        browser.wait_for(SHELL_VISIBLE)
        # The workspace switch is for administrators only.
        assert browser.evaluate("document.querySelector('[data-workspace-switch]').hidden")
        # Admin pages render "Access denied" (the backend refuses their data anyway).
        # Engine diagnostics moved to the administrator workspace (2026-12-09).
        for page in ("users", "audit", "admin", "risk", "signals", "market-ops", "engine-flow"):
            _fresh(browser, url, page)
            browser.wait_for("document.querySelector('.denied-page') !== null")
            assert "access denied" in _text(browser, ".denied-page h1").lower()
        # The temporary password no longer works; the new one does.
        browser.click("#profile-button")
        browser.click("#logout-button")
        _signin(browser, "desk.trader", temporary)
        browser.wait_for("document.querySelector('#auth-message').textContent !== ''")
        _signin(browser, "desk.trader", TRADER_PASSWORD)
        browser.wait_for(f"location.hash === '#overview' && {SHELL_VISIBLE}")
