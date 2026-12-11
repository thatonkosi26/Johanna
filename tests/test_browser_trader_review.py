"""Broker Journal, Results, Price Alerts, Notebook tools and the Sanctuary focus timer in a real
browser (EdgeFlo gap programme, minimalist redesign, 2026-12-10). Synthetic data only; no AI
provider is called (the AI capability is off by default, so reflections are rule-based)."""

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


@pytest.fixture(scope="module")
def browser():
    instance = Browser(BROWSER)
    instance.set_viewport(1440, 1000)
    yield instance
    instance.close()


def _text(page, selector: str) -> str:
    return page.evaluate(
        f"document.querySelector({json.dumps(selector)})?.textContent"
        ".replace(/\\s+/g, ' ').trim() ?? ''"
    )


def _ready(browser) -> None:
    browser.wait_for(
        "document.querySelector('#ws-root')?.getAttribute('aria-busy') === 'false'", timeout=15
    )


def test_broker_journal_shows_a_month_calendar_and_honest_empty_state(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _load(browser, url, "broker-journal")
        _ready(browser)
        assert "No imported trades" in _text(browser, "#ws-root")
        assert "Not imported yet" in _text(browser, "#journal-import-status")
        cells = browser.evaluate("document.querySelectorAll('.jc-cell[data-day]').length")
        assert 28 <= cells <= 31
        assert browser.evaluate("document.querySelectorAll('.jc-head').length") == 7
        month = browser.evaluate("document.querySelector('.jc-bar strong').textContent")
        browser.click("[data-jc-month='-1']")
        browser.wait_for(
            f"document.querySelector('.jc-bar strong')?.textContent !== {json.dumps(month)}",
            timeout=10,
        )


def test_results_never_invent_a_profit_factor_or_percentage(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _load(browser, url, "results")
        _ready(browser)
        assert _text(browser, "#results-pf .tr-stat-value") == "—"
        browser.click("[data-results-unit='r']")
        browser.wait_for(
            "document.querySelector('[data-results-unit=\"r\"]')"
            "?.getAttribute('aria-pressed') === 'true'",
            timeout=10,
        )
        assert "R uses only trades where you recorded the planned risk amount" in _text(
            browser, "#results-net"
        )
        browser.click("[data-results-period='week']")
        browser.wait_for(
            "document.querySelector('[data-results-period=\"week\"]')"
            "?.getAttribute('aria-pressed') === 'true'",
            timeout=10,
        )
        assert "No trade plans yet" in _text(browser, "#ws-root")


def test_price_alert_is_added_and_cancelled(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _load(browser, url, "alerts")
        _ready(browser)
        browser.evaluate(
            "(() => { const f = document.querySelector('#alert-form');"
            " f.querySelector('[name=symbol]').value = 'GBPUSD';"
            " f.querySelector('[name=condition]').value = 'above';"
            " f.querySelector('[name=price]').value = '9.5';"
            " f.requestSubmit(); })()"
        )
        browser.wait_for("document.querySelector('#alerts-table') !== null", timeout=10)
        assert "GBPUSD" in _text(browser, "#alerts-table") and "active" in _text(
            browser, "#alerts-table"
        )
        browser.click("[data-alert-cancel]")
        browser.wait_for("!document.querySelector('[data-alert-cancel]')", timeout=10)


def test_workspace_forms_keep_working_after_a_full_dashboard_render(browser, tmp_path) -> None:
    """A full dashboard render (e.g. the first load finishing after the page opened) rebuilds
    the page from its cache; its handlers must be reattached, or the form submits as a plain
    page reload (seen on CI, 2026-12-11)."""
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _load(browser, url, "alerts")
        _ready(browser)
        browser.evaluate("loadDashboard().then(() => { window.__rendered = 1; }); 1")
        browser.wait_for("window.__rendered === 1", timeout=15)
        browser.evaluate(
            "(() => { const f = document.querySelector('#alert-form');"
            " f.querySelector('[name=symbol]').value = 'EURUSD';"
            " f.querySelector('[name=price]').value = '9.5';"
            " f.requestSubmit(); })()"
        )
        browser.wait_for("document.querySelector('#alerts-table') !== null", timeout=10)
        assert browser.evaluate("window.__rendered") == 1  # same document: no page reload


def test_notebook_templates_search_and_pins(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _load(browser, url, "notebook")
        _ready(browser)
        options = browser.evaluate(
            "[...document.querySelectorAll('[data-note-template] option')].map(o => o.value)"
        )
        assert {"pre-market", "trade-plan", "post-trade", "weekly-review"} <= set(options)
        # a template opens the editor prefilled; the trader saves it
        browser.select("[data-note-template]", "pre-market")
        browser.wait_for(
            "document.querySelector('#note-form [name=title]')?.value === 'Pre-market plan'",
            timeout=5,
        )
        browser.click(".j-dialog [data-action='save'], .j-dialog button.primary")
        browser.wait_for("document.querySelector('[data-note-pin]') !== null", timeout=10)
        browser.click("[data-note-pin]")
        browser.wait_for("document.querySelector('.nb-pinned') !== null", timeout=10)
        browser.evaluate(
            "(() => { const f = document.querySelector('#notebook-search');"
            " f.querySelector('[name=q]').value = 'nothing-like-this'; f.requestSubmit(); })()"
        )
        browser.wait_for(
            "document.querySelector('#ws-root')?.textContent.includes('Nothing matches')",
            timeout=10,
        )


def test_sanctuary_focus_session_is_recorded(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _load(browser, url, "sanctuary")
        _ready(browser)
        browser.evaluate("document.querySelector('#focus-form').requestSubmit(); 1")
        browser.wait_for("document.querySelector('.focus-clock') !== null", timeout=10)
        browser.click("[data-focus-done]")
        browser.wait_for("document.querySelector('#focus-form') !== null", timeout=10)
        assert "focus" in _text(browser, "#focus-timer")


def test_numbers_use_a_decimal_point_whatever_the_browser_locale(browser, tmp_path) -> None:
    """Owner decision 2026-12-10: a decimal point everywhere, a space between thousands (as MT5
    shows money); never the browser locale's decimal comma."""
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _load(browser, url, "overview")
        got = browser.evaluate(
            "Promise.all([import('/assets/shared/format.js'),"
            " import('/assets/shared/discipline.js')])"
            ".then(([f, d]) => [f.decimal(1000), f.decimal(75.5), f.decimal(-1234567.891),"
            " f.decimal(0.001, null), f.decimal(null), f.decimal('x'),"
            " d.moneyText(75.5, 'USC').replace(/<[^>]+>/g, '')])"
        )
        assert got[:6] == ["1 000.00", "75.50", "-1 234 567.89", "0.001", None, None]
        assert "75.50" in got[6] and "," not in got[6]


def test_results_equity_chart_has_axes_dates_and_per_trade_details(
    browser, tmp_path, monkeypatch
) -> None:
    """The equity chart (owner feedback 2026-12-10): a value axis, a date axis and one marker
    per closed trade whose label gives the date, the trade's result and the running total, plus
    an exact trade-by-trade list. Synthetic broker history only."""
    from datetime import UTC, datetime, timedelta

    from test_guardrails import IDENTITY, Live, trade

    import johanna.execution.broker_history as bh

    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    nets = [(5, 25.0), (4, -10.0), (2, 40.0)]
    deals = []
    for i, (days, net) in enumerate(nets):
        closed = now - timedelta(days=days)
        deals += trade(800 + i, closed - timedelta(minutes=30), closed, net, start=20 * i + 1)
    original = bh.BrokerHistoryService.__init__

    def with_history(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self.live_market = Live(deals, identity=IDENTITY)

    monkeypatch.setattr(bh.BrokerHistoryService, "__init__", with_history)
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _load(browser, url, "broker-journal")
        _ready(browser)
        browser.click("[data-journal-import]")
        browser.wait_for(
            "document.querySelector('#journal-import-status')?.textContent.includes('3 new')",
            timeout=15,
        )
        _load(browser, url, "results")
        _ready(browser)
        browser.wait_for("document.querySelector('#equity-chart') !== null", timeout=15)
        assert browser.evaluate("document.querySelectorAll('#equity-chart .eq-pt').length") == 3
        y_labels = browser.evaluate(
            "[...document.querySelectorAll('#equity-chart .eq-y')].map(e => e.textContent)"
        )
        assert len(y_labels) >= 3 and "0" in y_labels and all("," not in v for v in y_labels)
        assert browser.evaluate("document.querySelectorAll('#equity-chart .eq-x').length") >= 2
        titles = browser.evaluate(
            "[...document.querySelectorAll('#equity-chart .eq-pt title')].map(e => e.textContent)"
        )
        assert "trade -10.00" in titles[1] and "total +15.00" in titles[1] and "SAST" in titles[1]
        assert "total +55.00" in titles[2]
        rows = browser.evaluate("document.querySelectorAll('#equity-trades tbody tr').length")
        assert rows == 3
        label = browser.evaluate(
            "document.querySelector('#equity-chart').getAttribute('aria-label')"
        )
        assert "3 trades" in label and "+55.00" in label
