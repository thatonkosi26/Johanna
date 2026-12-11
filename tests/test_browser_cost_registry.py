"""M-7 trading-cost evidence and approval on Costs & Evidence, in a real browser (2026-12-10).

Temporary data directory and a fake MT5 (cent instruments) only: nothing reaches the root data/
directory or a broker. Checks the owner flow end to end: the evidence already held is listed
with its class and original dates; a template only fills the form; recording is not approval;
approval is refused without the provenance acknowledgement and the exact converted value; an
approval shows its 30-day expiry; the automatic production evidence panel stays NOT AVAILABLE.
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
STATE = "(document.querySelector('#cost-records [data-cost-record]')?.dataset.costState ?? '')"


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


def _open(browser, url) -> None:
    _load(browser, url, "evidence")
    browser.wait_for("document.querySelector('#cost-summary') !== null", timeout=15)


def test_evidence_held_is_listed_and_nothing_is_approved_by_default(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _open(browser, url)
        summary = _text(browser, "#cost-summary")
        assert "0 approved" in summary and "commission and slippage" in summary
        assert "never counted as zero" in summary
        assert "Nothing recorded yet" in _text(browser, "#cost-approval")
        rows = browser.evaluate(
            "document.querySelectorAll('#cost-catalogue [data-catalogue]').length"
        )
        assert rows >= 6
        held = _text(browser, "#cost-catalogue")
        # classes are stated honestly: the commission figure is a claim, slippage an assumption
        assert "Documented claim" in held and "Assumption" in held
        assert "2026-12-07" in held  # original capture dates are kept, never re-stamped
        # the automatic production evidence path stays inactive
        assert "NOT AVAILABLE" in _text(browser, "#evidence-registry")


def test_owner_records_then_explicitly_approves_the_exact_value(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, app):
        _open(browser, url)
        browser.click('[data-cost-template="commission"]')
        browser.wait_for("document.querySelector('#cost-record')?.open === true", timeout=5)
        form = json.loads(
            browser.evaluate(
                "JSON.stringify(Object.fromEntries(new FormData("
                "document.querySelector('#cost-record-form'))))"
            )
        )
        assert form["kind"] == "commission" and form["evidence_class"] == "documented_claim"
        assert form["evidence_date"] == "2026-12-09" and form["lot_units"] == "1000"
        # a template fills the form only: nothing has been recorded
        assert browser.evaluate("document.querySelector('#cost-records')") is None
        browser.evaluate("document.querySelector('#cost-record-form').requestSubmit(); 1")
        browser.wait_for(f"{STATE} === 'RECORDED'", timeout=10)
        assert "0 approved" in _text(browser, "#cost-summary")  # recording is not approval

        browser.click("[data-cost-review]")
        browser.wait_for("document.querySelector('.j-dialog #cost-confirm') !== null", timeout=5)
        assert "not an official dated broker statement" in _text(browser, "#cost-review-warning")
        expected = browser.evaluate("document.querySelector('.j-dialog code').textContent")
        browser.evaluate(
            "document.querySelector('#cost-reason').value = 'Owner reviewed the reported zero';"
            f"document.querySelector('#cost-confirm').value = {json.dumps(expected)}; 1"
        )
        # without the provenance acknowledgement the approval is refused by the backend
        browser.click('[data-dialog-action="APPROVED"]')
        browser.wait_for(
            "document.querySelector('#cost-decision-error')?.textContent.length > 0", timeout=10
        )
        assert browser.evaluate(STATE) == "RECORDED"
        # a wrong value is refused too
        browser.evaluate(
            "document.querySelector('#cost-ack').checked = true;"
            "document.querySelector('#cost-decision-error').textContent = '';"
            "document.querySelector('#cost-confirm').value = '1 USC/lot RT per 1000 units'; 1"
        )
        browser.click('[data-dialog-action="APPROVED"]')
        browser.wait_for(
            "document.querySelector('#cost-decision-error')?.textContent.length > 0", timeout=10
        )
        assert browser.evaluate(STATE) == "RECORDED"
        # the exact value, acknowledged: approved, with its expiry shown
        browser.evaluate(
            f"document.querySelector('#cost-confirm').value = {json.dumps(expected)}; 1"
        )
        browser.click('[data-dialog-action="APPROVED"]')
        browser.wait_for(f"{STATE} === 'APPROVED'", timeout=10)
        row = _text(browser, "#cost-records [data-cost-record]")
        assert "Expires" in row and "Documented claim" in row
        summary = _text(browser, "#cost-summary")
        assert "1 approved" in summary and "Not approved: slippage" in summary
