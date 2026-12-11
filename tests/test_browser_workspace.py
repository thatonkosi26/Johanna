"""Workspace feature pages in a real browser, against the production composition (authentication
gate, business router and workspace router) with temporary stores and the fake MT5 terminal:
the topbar operating mode and emergency stop, Johanna Intelligence (assistant unavailable by
default, deterministic explanations labelled as not AI), the administrator AI & Intelligence
settings (switches audited, deployment gate shown, master switch overriding the capabilities),
Account Configuration (setup required, creation with provenance), the Notebook and the Academy.
No Gemini request is possible: the shipped deployment gate is off and no API key is set."""

from __future__ import annotations

import json

import pytest
from browser_harness import Browser, find_browser
from risk_fixtures import make_fake
from test_browser_smoke import _load, _serve

BROWSER = find_browser()
pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(BROWSER is None, reason="no Chromium-family browser installed"),
]
LOADED = "document.querySelector('#ws-root')?.getAttribute('aria-busy') === 'false'"


@pytest.fixture(scope="module")
def browser():
    instance = Browser(BROWSER)
    instance.set_viewport(1600, 1000)
    yield instance
    instance.close()


def _text(page, selector: str) -> str:
    return page.evaluate(
        f"document.querySelector({json.dumps(selector)})?.textContent"
        ".replace(/\\s+/g, ' ').trim() ?? ''"
    )


def _open(page, url: str, hash_: str) -> None:
    _load(page, url, hash_)
    page.wait_for(LOADED, 15)


def _dialog_action(page, action: str) -> None:
    page.click(f'.j-dialog [data-dialog-action="{action}"]')


def test_topbar_mode_comes_from_backend_and_emergency_stop_engages(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        _open(browser, url, "trading")
        browser.wait_for("document.querySelector('#autonomy-button')?.dataset.mode === 'MANUAL'")
        assert _text(browser, "#mode-label") == "MANUAL"
        browser.click("#autonomy-button")
        browser.wait_for("document.querySelector('.j-dialog .mode-options') !== null")
        modes = browser.evaluate(
            "[...document.querySelectorAll('.j-dialog [name=mode]')].map(e => e.value)"
        )
        assert modes == ["MANUAL", "ASSISTED", "AUTONOMOUS"]
        assert "Every feature of Johanna stays available" in _text(browser, ".j-dialog")
        browser.click(".j-dialog [data-dialog-close]")
        browser.click("#emergency-button")
        browser.wait_for("document.querySelector('.j-dialog [data-dialog-action=confirm]')")
        _dialog_action(browser, "confirm")
        browser.wait_for("document.querySelector('#autonomy-button')?.dataset.mode === 'STOPPED'")
        assert browser.evaluate("document.querySelector('#emergency-button').disabled") is True
        # Every feature stays usable while the agent is stopped.
        _open(browser, url, "academy")
        assert "lessons completed" in _text(browser, "#ws-root")


def test_intelligence_assistant_unavailable_and_explanations_are_not_ai(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        _open(browser, url, "intelligence")
        assert browser.evaluate("document.querySelector('#chat-input').disabled") is True
        assert "DISABLED" in _text(browser, ".chat-panel .panel-meta")
        topic = browser.evaluate(
            "document.querySelector('[data-explain-topic]')?.dataset.explainTopic ?? null"
        )
        assert topic
        browser.click("[data-explain-topic]")
        browser.wait_for("document.querySelector('.explanation') !== null")
        explanation = _text(browser, ".explanation")
        assert "not AI" in explanation
        assert "No language model is used" in explanation


def test_ai_settings_switches_are_audited_and_deployment_gate_shown(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        _open(browser, url, "ai-settings")
        assert "integrations.gemini_enabled = false" in _text(browser, "#ws-root")
        for key in ("master_enabled", "trading_intelligence_enabled", "assistant_enabled"):
            assert (
                browser.evaluate(f"document.querySelector('[data-ai-toggle={key}]').checked")
                is False
            )
        # Capability on, master off: still disabled (the master switch overrides).
        browser.click("[data-ai-toggle=assistant_enabled]")
        browser.wait_for(
            "[...document.querySelectorAll('.timeline li')].length === 1"
            " && document.querySelector('[data-ai-toggle=assistant_enabled]').checked",
            15,
        )
        assert "DISABLED" in _text(browser, "#ws-root .kpi-grid")
        # Master on: the provider is not configured (deployment gate off, no key) -> UNAVAILABLE.
        browser.click("[data-ai-toggle=master_enabled]")
        browser.wait_for("[...document.querySelectorAll('.timeline li')].length === 2", 15)
        assert "UNAVAILABLE" in _text(browser, "#ws-root .kpi-grid")
        history = _text(browser, ".timeline")
        assert "master_enabled: false → true" in history
        assert "assistant_enabled: false → true" in history
        # The assistant input stays disabled with the reason; nothing was sent anywhere.
        _open(browser, url, "intelligence")
        assert browser.evaluate("document.querySelector('#chat-input').disabled") is True
        assert "UNAVAILABLE" in _text(browser, ".chat-panel .panel-meta")


def test_account_configuration_setup_and_provenance(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        _open(browser, url, "account-config")
        assert "Set up your account" in _text(browser, "#ws-root")
        browser.click("[data-account-setup]")
        browser.wait_for("document.querySelector('#account-form') !== null")
        browser.evaluate(
            "const f = document.querySelector('#account-form');"
            " f.querySelector('[name=label]').value = 'Desk account';"
            " const c = f.querySelector('[name=account_currency]');"
            " if (c) c.value = 'USC';"
        )
        _dialog_action(browser, "save")
        # Saved: the form closes (a recalibration notice may follow for material values).
        browser.wait_for(
            "document.querySelector('#account-form') === null"
            " || document.querySelector('#account-error')?.textContent",
            15,
        )
        assert _text(browser, "#account-error") == ""
        if browser.evaluate("document.querySelector('.j-dialog [data-dialog-action=ok]') !== null"):
            assert "Recalibration required" in _text(browser, ".j-dialog")
            _dialog_action(browser, "ok")
        browser.wait_for(
            "document.querySelector('[data-account-field]') !== null"
            " && document.querySelector('.j-dialog') === null",
            15,
        )
        text = _text(browser, "#ws-root")
        assert "Desk account" in text
        assert "Configuration history" in text
        assert browser.evaluate("document.querySelectorAll('[data-account-field]').length") > 3


def test_notebook_note_and_academy_lesson(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        _open(browser, url, "notebook")
        browser.click("[data-note-new]")
        browser.wait_for("document.querySelector('.j-dialog form') !== null")
        browser.evaluate(
            "const f = document.querySelector('.j-dialog form');"
            " f.querySelector('[name=title]').value = 'London open plan';"
            " f.querySelector('[name=body]').value = 'Wait for the retest.';"
        )
        _dialog_action(browser, "save")
        browser.wait_for("document.querySelector('[data-note]') !== null", 15)
        assert "London open plan" in _text(browser, "#ws-root")

        _open(browser, url, "academy")
        browser.click("[data-lesson]")
        browser.wait_for("document.querySelector('#quiz-form') !== null", 15)
        width = browser.evaluate("document.querySelector('.academy-progress .bar').style.width")
        assert width.endswith("%")
        browser.evaluate(
            "document.querySelectorAll('#quiz-form fieldset').forEach(fs =>"
            " fs.querySelector('input').checked = true);"
            " document.querySelector('#quiz-form').requestSubmit();"
        )
        browser.wait_for("/\\d+% · /.test(document.querySelector('#quiz-form').textContent)", 15)


def test_performance_r_matches_the_backend_formula_and_cent_equivalent(browser, tmp_path) -> None:
    from decimal import Decimal

    from johanna.risk.currency import r_multiple

    def trade(direction, entry, stop, exits):
        return {
            "status": "CLOSED",
            "direction": direction,
            "protection": {"initial_stop_loss": stop},
            "accounting": {
                "average_entry_price": entry,
                "exits": [{"exit_price": p, "volume": v} for p, v in exits],
            },
        }

    cases = [
        trade("buy", 1.1000, 1.0950, [(1.1100, 0.1)]),
        trade("sell", 1.1000, 1.1050, [(1.0975, 0.05), (1.0950, 0.05)]),
        trade("buy", 150.00, 149.00, [(149.50, 1)]),
    ]
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        _load(browser, url, "performance")  # a regular page (no workspace loader)
        got = browser.evaluate(
            "import('/assets/trader/performance.js').then(m => ["
            f"{json.dumps(cases)}.map(m.tradeR),"
            # no stop, stop on the wrong side, still open: no R
            " m.tradeR({status:'CLOSED', direction:'buy', protection:{},"
            "  accounting:{average_entry_price:1.1, exits:[{exit_price:1.2, volume:1}]}}),"
            " m.tradeR({status:'CLOSED', direction:'buy', protection:{initial_stop_loss:1.2},"
            "  accounting:{average_entry_price:1.1, exits:[{exit_price:1.2, volume:1}]}}),"
            " m.tradeR({status:'OPEN', direction:'buy', protection:{initial_stop_loss:1.0},"
            "  accounting:{average_entry_price:1.1, exits:[]}}),"
            f" m.rStats({json.dumps(cases)})])"
        )
        values, no_stop, wrong_side, still_open, stats = got
        for case, value in zip(cases, values, strict=True):
            exits = case["accounting"]["exits"]
            volume = sum(Decimal(str(e["volume"])) for e in exits)
            exit_price = sum(
                Decimal(str(e["exit_price"])) * Decimal(str(e["volume"])) for e in exits
            )
            expected = r_multiple(
                case["accounting"]["average_entry_price"], exit_price / volume,
                case["protection"]["initial_stop_loss"], case["direction"],
            )  # fmt: skip
            assert abs(value - float(expected)) < 1e-9
        assert no_stop is None and wrong_side is None and still_open is None
        assert stats["count"] == 3 and abs(stats["total"] - sum(values)) < 1e-9

        cent = {"value": "USC", "status": "verified",
                "unit": {"kind": "cent", "units_per_major": 100, "major": "USD",
                         "confirmation": "consistent"}}  # fmt: skip
        equivalents = browser.evaluate(
            "import('/assets/admin/market_ops.js').then(m => ["
            f" m.majorEquivalent({{value: 12345.6, status: 'verified'}}, {json.dumps(cent)}),"
            f" m.majorEquivalent({{value: 12345.6, status: 'verified'}},"
            f"   {json.dumps({**cent, 'unit': {**cent['unit'], 'confirmation': 'not_checked'}})}),"
            " m.majorEquivalent({value: 100, status: 'verified'},"
            "   {value: 'USD', status: 'verified', unit: {kind: 'iso'}})])"
        )
        assert "123.46 USD" in equivalents[0]
        assert "not confirmed" in equivalents[1] and "USD<" not in equivalents[1]
        assert equivalents[2] == ""


def test_agent_page_shows_recorded_ai_assessments_section(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        _load(browser, url, "agent")
        browser.wait_for(
            "/No contextual AI assessment was recorded/.test("
            "document.querySelector('[data-ai-annotations] .ai-annotations-body')?.textContent"
            " ?? '')",
            15,
        )
        section = _text(browser, "[data-ai-annotations]")
        assert "SHADOW · ADVISORY" in section
        assert "Absence of an assessment is not a positive signal" in section
