"""Administrator user management in a real browser: creating an account from the Users page.

Regression test for "the admin can't create users" (2026-12-09). Temporary data and the fake MT5
terminal only; no default credentials exist anywhere.
"""

from __future__ import annotations

import json

import pytest
from auth_fixtures import ADMIN_PASSWORD, ADMIN_USERNAME
from browser_harness import Browser, find_browser
from risk_fixtures import make_fake
from test_browser_smoke import _serve

BROWSER = find_browser()
pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(BROWSER is None, reason="no Chromium-family browser installed"),
]


@pytest.fixture(scope="module")
def browser():
    instance = Browser(BROWSER)
    instance.set_viewport(1600, 1000)
    yield instance
    instance.close()


def _signin(page, url: str) -> None:
    page.open("about:blank")
    page.open(f"{url}#signin")
    page.wait_for("document.querySelector('#signin-form') !== null")
    page.evaluate(
        "document.querySelector('#signin-form [name=\"username\"]').value = "
        f"{json.dumps(ADMIN_USERNAME)};"
        "document.querySelector('#signin-form [name=\"password\"]').value = "
        f"{json.dumps(ADMIN_PASSWORD)};"
        "document.querySelector('#signin-form').requestSubmit();"
    )
    page.wait_for("document.querySelector('#app-shell')?.hidden === false", timeout=20)


def test_administrator_creates_a_trader_account_from_the_users_page(browser, tmp_path) -> None:
    holder: list = []
    with _serve(tmp_path, fake=make_fake(), auth_out=holder) as (url, _):
        auth = holder[0]
        _signin(browser, url)
        browser.open(f"{url}#users")
        browser.wait_for("document.querySelector('[data-user-create]') !== null", timeout=20)
        browser.click("[data-user-create]")
        browser.wait_for("document.querySelector('#user-create-form') !== null")
        browser.evaluate(
            "document.querySelector('#new-username').value = 'new.trader';"
            "document.querySelector('#new-display').value = 'New Trader';"
        )
        browser.click('[data-dialog-action="create"]')
        browser.wait_for(
            "document.querySelector('#user-create-form') === null"
            " || document.querySelector('#user-create-error')?.textContent !== ''",
            timeout=20,
        )
        error = browser.evaluate("document.querySelector('#user-create-error')?.textContent ?? ''")
        assert error == "", error
        browser.wait_for("document.body.textContent.includes('new.trader')", timeout=20)
        dialog_text = browser.evaluate("document.querySelector('.j-dialog')?.textContent ?? ''")
        assert "Account created" in dialog_text  # the temporary password is shown once
        assert any(u.username == "new.trader" for u in auth.store.list_users())


def test_an_invalid_username_is_explained_before_any_request(browser, tmp_path) -> None:
    """A full name typed as the username (a space) is explained in the dialog, with the fix, and
    nothing is sent or created; the corrected username then succeeds."""
    holder: list = []
    with _serve(tmp_path, fake=make_fake(), auth_out=holder) as (url, _):
        auth = holder[0]
        _signin(browser, url)
        browser.open(f"{url}#users")
        browser.wait_for("document.querySelector('[data-user-create]') !== null", timeout=20)
        browser.click("[data-user-create]")
        browser.wait_for("document.querySelector('#user-create-form') !== null")
        before = len(auth.store.list_users())
        for value, expected in (
            ("Thato Nkosi", "can't contain spaces"),
            ("thato#1", "not allowed: #"),
            (".thato", "must start with a letter or a digit"),
            ("@@thato", "must start with a letter or a digit"),
        ):
            browser.evaluate(
                f"document.querySelector('#new-username').value = {json.dumps(value)};"
            )
            browser.click('[data-dialog-action="create"]')
            browser.wait_for(
                "document.querySelector('#user-create-error')?.textContent.includes("
                f"{json.dumps(expected)})"
            )
            assert len(auth.store.list_users()) == before  # refused before any request
        browser.evaluate(
            "document.querySelector('#new-username').value = '@Thato_Nkosi26';"
            "document.querySelector('#new-display').value = 'Thato Nkosi';"
        )
        browser.click('[data-dialog-action="create"]')
        browser.wait_for(
            "document.querySelector('.j-dialog')?.textContent.includes('Account created')",
            timeout=20,
        )
        assert any(
            u.username == "@Thato_Nkosi26" and u.display_name == "Thato Nkosi"
            for u in auth.store.list_users()
        )
