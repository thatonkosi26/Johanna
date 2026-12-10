"""DQ-A cost-evidence workbench in a real browser (2026-12-08): the complete record -> review ->
typed-back approval / rejection workflow against the real backend, on TEMPORARY journals only.

Every test serves the real application on a temporary data directory and proves at the end that
the production journal, registry and cost gate are unchanged. No MT5 terminal is involved."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from browser_harness import Browser, find_browser
from risk_fixtures import make_fake
from test_browser_smoke import _listener_count, _load, _serve

BROWSER = find_browser()
pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(BROWSER is None, reason="no Chromium-family browser installed"),
]
FP_EUR = "sha256:" + "a" * 64
FP_GBP = "sha256:" + "b" * 64
WHEN = (datetime.now(UTC) - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture(scope="module")
def browser():
    instance = Browser(BROWSER)
    instance.set_viewport(1600, 1000)
    yield instance
    instance.close()


def _text(page, selector: str) -> str:
    return page.evaluate(
        f"(document.querySelector({json.dumps(selector)})?.textContent ?? '')"
        ".replace(/\\s+/g, ' ').trim()"
    )


def _fill(page, form: str, values: dict) -> None:
    """Type into the workbench form like a user: set each control and fire input/change."""
    page.evaluate(
        f"(() => {{ const form = document.querySelector({json.dumps(form)});"
        f" for (const [name, value] of Object.entries({json.dumps(values)})) {{"
        ' const el = form.querySelector(`[name="${name}"]`);'
        " if (!el) throw new Error('no field ' + name);"
        " if (el.type === 'checkbox') el.checked = Boolean(value); else el.value = value;"
        " el.dispatchEvent(new Event('input', { bubbles: true }));"
        " el.dispatchEvent(new Event('change', { bubbles: true })); } })()"
    )


def _submit(page, form: str) -> None:
    page.evaluate(f"document.querySelector({json.dumps(form)}).requestSubmit()")


def _idle(page) -> None:
    page.wait_for(
        "document.querySelector('#cost-workbench')?.getAttribute('aria-busy') === 'false'"
    )


def _click(page, selector: str) -> None:
    page.evaluate(f"document.querySelector({json.dumps(selector)}).click()")
    _idle(page)


def _message(page) -> str:
    return _text(page, "#wb-message")


def _record_ids(page) -> list[str]:
    return page.evaluate(
        "[...document.querySelectorAll('.wb-record')].map(e => e.dataset.recordId)"
    )


def _card(record_id: str) -> str:
    return f'.wb-record[data-record-id="{record_id}"]'


def _open_workbench(page, url: str) -> None:
    _load(page, url, "evidence")
    page.wait_for(
        "document.querySelector('#wb-banner')?.dataset.productionWrites === 'disabled'", 15
    )


def _start(page) -> str:
    _click(page, '[data-wb-action="start"]')
    page.wait_for("document.querySelector('#wb-session') !== null", 15)
    return page.evaluate("document.querySelector('#wb-session').dataset.sessionId")


def _production_unchanged(app) -> None:
    terms, view = app.cost_gate.snapshot()
    assert terms.configured is False and view["status"] != "configured"
    assert app.cost_registry.history()["records"] == []
    with app.journal_store.read() as conn:
        actions = [r[0] for r in conn.execute("SELECT action FROM audit_log")]
    assert not any(str(a).startswith("cost_policy.") for a in actions)


COMMISSION = {
    "component": "commission",
    "value": "0.035",
    "currency": "USD",
    "unit": "amount_per_lot",
    "basis": "per_side",
    "lot_units": "1000",
    "source_reference": "browser e2e document ref 1",
    "source_description": "commission per lot per side as stated",
    "evidence_date": WHEN,
    "effective_utc": WHEN,
    "use_EURUSDc": True,
    "fp_EURUSDc": FP_EUR,
}


def _terms(page, symbol="EURUSDc", fingerprint=FP_EUR, digits="5") -> None:
    _fill(
        page,
        "#wb-terms-form",
        {"symbol": symbol, "fingerprint": fingerprint, "contract_size": "1000", "digits": digits},
    )
    _submit(page, "#wb-terms-form")
    _idle(page)
    assert "Reference terms saved" in _message(page), _message(page)


def _evidence(page, values: dict) -> None:
    _fill(page, "#wb-evidence-form", values)
    _submit(page, "#wb-evidence-form")
    _idle(page)


# ====================================================================== workflow
def test_record_review_and_typed_back_approval_in_a_temporary_journal(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        _open_workbench(browser, url)
        # the production registry panel is unchanged: production evidence stays NOT AVAILABLE
        assert "NOT AVAILABLE" in _text(browser, "#evidence-registry")
        assert "TEMPORARY JOURNALS ONLY" in _text(browser, "#wb-banner")
        assert "DISABLED" in _text(browser, "#wb-banner")
        _start(browser)
        _terms(browser)
        _evidence(browser, COMMISSION)
        assert "recorded as PROVISIONAL" in _message(browser), _message(browser)
        [record_id] = _record_ids(browser)
        card = _card(record_id)
        assert browser.evaluate(f"document.querySelector('{card}').dataset.state") == "RECORDED"
        text = _text(browser, card)
        # provenance, instrument, currency, units, effective date and conversion are shown
        for fragment in (
            "browser e2e document ref 1",
            "EURUSDc",
            "USD",
            "amount per lot",
            "per side",
            "lot 1000 units",
            WHEN.replace("Z", ""),
            "x 100 USC per USD",
            "= 7 USC per lot round trip",
            "NOT_APPROVED",
        ):
            assert fragment in text, fragment
        # the typed-back value is never pre-filled: the input is empty, only its format is shown
        assert (
            browser.evaluate(f"document.querySelector('{card} [name=\"confirmed_value\"]').value")
            == ""
        )
        assert "N USC/lot RT per 1000 units" in text
        # a wrong typed-back value is refused by the backend
        _fill(browser, card, {"confirmed_value": "70 USC/lot RT per 1000 units", "reason": "x"})
        _click(browser, f'{card} [data-wb-action="approve"]')
        assert "decision_refused" in _message(browser)
        assert browser.evaluate(f"document.querySelector('{card}').dataset.state") == "RECORDED"
        # an approval without a reason is refused
        _fill(browser, card, {"confirmed_value": "7 USC/lot RT per 1000 units", "reason": ""})
        _click(browser, f'{card} [data-wb-action="approve"]')
        assert "Refused" in _message(browser)
        # the correct typed-back value and a reason approve it (temporary journal only)
        _fill(browser, card, {"confirmed_value": "7 USC/lot RT per 1000 units", "reason": "ok"})
        _click(browser, f'{card} [data-wb-action="approve"]')
        assert "temporary journal only" in _message(browser), _message(browser)
        assert browser.evaluate(f"document.querySelector('{card}').dataset.state") == "APPROVED"
        text = _text(browser, card)
        assert "VERIFIED" in text and "typed: 7 USC/lot RT per 1000 units" in text
        assert "Expires" in text and "not approved" not in text
        # gate simulation: configured for THIS temporary registry, never production
        gate = "#wb-gate"
        assert (
            browser.evaluate(f"document.querySelector('{gate}').dataset.appliesToProduction")
            == "false"
        )
        assert "applies to production: NO" in _text(browser, gate)
        # audit: append-only entries with a verified hash chain
        assert browser.evaluate("document.querySelector('#wb-audit').dataset.chainValid") == "true"
        audit = _text(browser, "#wb-audit")
        assert "cost_policy.recorded" in audit and "cost_policy.approved" in audit
        # refused attempts (wrong typed-back value, missing reason) wrote nothing
        assert audit.count("cost_policy.") == 2
        _production_unchanged(app)


def test_rejection_closes_the_record_and_fingerprint_mismatch_is_excluded(
    browser, tmp_path
) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        _open_workbench(browser, url)
        _start(browser)
        _terms(browser, fingerprint=FP_GBP)  # the broker's current terms differ from the record
        _evidence(browser, COMMISSION)
        [record_id] = _record_ids(browser)
        card = _card(record_id)
        text = _text(browser, card)
        assert "CHANGED" in text  # instrument terms do not match the record's fingerprint
        _fill(browser, card, {"reason": "terms changed since the source"})
        _click(browser, f'{card} [data-wb-action="reject"]')
        assert "Rejected in the temporary journal only" in _message(browser)
        assert browser.evaluate(f"document.querySelector('{card}').dataset.state") == "REJECTED"
        assert "No further decision" in _text(browser, card)
        assert browser.evaluate(f"document.querySelector('{card} [data-wb-action]')") is None
        assert "REJECTED" in _text(browser, f"{card} .wb-exclusions")
        _production_unchanged(app)


def test_unconvertible_pips_cannot_be_approved_from_the_page(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        _open_workbench(browser, url)
        _start(browser)
        # no reference terms: the quote precision is unknown, so pips do not convert
        _evidence(
            browser,
            {
                "component": "slippage",
                "value": "1.5",
                "currency": "",
                "unit": "pips",
                "basis": "per_side",
                "source_reference": "provisional research assumption",
                "source_description": "1.5 pips adverse per execution (provisional)",
                "evidence_date": WHEN,
                "effective_utc": WHEN,
                "use_EURUSDc": True,
                "fp_EURUSDc": FP_EUR,
            },
        )
        [record_id] = _record_ids(browser)
        card = _card(record_id)
        assert "UNCONVERTIBLE" in _text(browser, card)
        assert "Approval unavailable" in _text(browser, card)
        assert browser.evaluate(
            f"document.querySelector('{card} [data-wb-action=\"approve\"]').disabled"
        )
        # with 5-digit reference terms it converts at 10 points per pip
        _terms(browser)
        _click(browser, '[data-wb-action="refresh"]')
        assert "N points/side" in _text(browser, card)
        _production_unchanged(app)


# ====================================================================== refusals and boundaries
def test_invalid_input_is_refused_with_its_reason(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        _open_workbench(browser, url)
        _start(browser)
        _fill(browser, "#wb-terms-form", {"fingerprint": "not-a-fingerprint"})
        _submit(browser, "#wb-terms-form")
        _idle(browser)
        assert "invalid_field" in _message(browser)
        _evidence(browser, {**COMMISSION, "source_reference": ""})
        assert "Refused" in _message(browser) and _record_ids(browser) == []
        _evidence(browser, {**COMMISSION, "evidence_date": "2999-01-01T00:00:00Z"})
        assert "in the future" in _message(browser) and _record_ids(browser) == []
        # the holding form offers only the registry's timeframes: no M15
        frames = browser.evaluate(
            "[...document.querySelectorAll('#wb-holding-form [name=\"timeframe\"] option')]"
            ".map(o => o.value)"
        )
        assert frames == ["H1", "H4", "D1"]
        _production_unchanged(app)


def test_the_token_stays_in_memory_and_writes_without_it_are_refused(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        _open_workbench(browser, url)
        # test-only capture of the token the backend returns once, to prove where it is NOT kept
        browser.evaluate(
            "const realFetch = window.fetch; window.fetch = async (url, opts = {}) => {"
            " const response = await realFetch(url, opts);"
            " if (String(url) === '/api/costs/workbench' && opts.method === 'POST')"
            " { window.__token = (await response.clone().json()).token; } return response; }"
        )
        session_id = _start(browser)
        token = browser.evaluate("window.__token")
        assert isinstance(token, str) and len(token) >= 40
        stored = browser.evaluate(
            "JSON.stringify([Object.entries(localStorage), Object.entries(sessionStorage),"
            " location.href, document.cookie, document.documentElement.outerHTML])"
        )
        assert token not in stored  # not in storage, the URL, cookies or the DOM
        # the session's writes work with the in-memory token (sent as a header only)
        _terms(browser)
        # a write from the page without the token header is refused
        status = browser.evaluate(
            f"fetch('/api/costs/workbench/{session_id}/reference-terms', {{method: 'POST',"
            " headers: {'Content-Type': 'application/json'}, body: JSON.stringify({terms: {}})})"
            ".then(r => r.status)"
        )
        assert status == 401
        # starting a session needs the explicit temporary mode
        status = browser.evaluate(
            "fetch('/api/costs/workbench', {method: 'POST', headers: {'Content-Type':"
            " 'application/json'}, body: JSON.stringify({mode: 'production'})}).then(r => r.status)"
        )
        assert status == 400
        _production_unchanged(app)


def test_mismatched_terms_refuse_approval_and_ending_the_session_deletes_it(
    browser, tmp_path
) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        _open_workbench(browser, url)
        # the page-exit close listener exists only while a session is open
        before = _listener_count(browser, "window", "pagehide")
        session_id = _start(browser)
        assert _listener_count(browser, "window", "pagehide") == before + 1
        _terms(browser, fingerprint=FP_GBP)  # the broker's terms differ from the evidence
        _evidence(browser, COMMISSION)
        [record_id] = _record_ids(browser)
        card = _card(record_id)
        assert "BROKER_TERMS_CHANGED" in _text(browser, f"{card} .wb-exclusions")
        _fill(browser, card, {"confirmed_value": "7 USC/lot RT per 1000 units", "reason": "x"})
        _click(browser, f'{card} [data-wb-action="approve"]')
        assert "terms_mismatch" in _message(browser), _message(browser)
        assert browser.evaluate(f"document.querySelector('{card}').dataset.state") == "RECORDED"
        directory = app.cost_workbench._sessions[session_id].directory
        assert directory.exists()
        _click(browser, '[data-wb-action="close"]')
        assert "ended" in _message(browser), _message(browser)
        assert browser.evaluate("document.querySelector('#wb-session')") is None
        assert browser.evaluate("document.querySelector('[data-wb-action=\"start\"]') !== null")
        assert app.cost_workbench._sessions == {} and not directory.exists()
        assert _listener_count(browser, "window", "pagehide") == before
        _production_unchanged(app)


def test_a_session_the_backend_no_longer_knows_is_dropped_from_the_page(browser, tmp_path) -> None:
    """Final review WB-2: after the backend forgets the session (its sessions end when it
    stops), the page drops the dead session and offers a new one instead of failing forever."""
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        _open_workbench(browser, url)
        _start(browser)
        before = _listener_count(browser, "window", "pagehide")
        app.cost_workbench.shutdown()  # every session ends (as on a backend stop)
        _click(browser, '[data-wb-action="refresh"]')
        assert "has ended" in _message(browser), _message(browser)
        assert browser.evaluate("document.querySelector('#wb-session')") is None
        assert browser.evaluate("document.querySelector('[data-wb-action=\"start\"]') !== null")
        assert _listener_count(browser, "window", "pagehide") == before - 1
        assert "non-synthetic" not in _text(browser, "#cost-workbench")  # no records shown
        _start(browser)  # a new session can be started
        _production_unchanged(app)
