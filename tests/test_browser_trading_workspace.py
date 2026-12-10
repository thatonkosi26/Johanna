"""Trading workspace, TradingView chart component and the risk-first Trader pages, in a real
browser (minimalist redesign, 2026-12-10).

No internet is needed: the tests check Johanna's own component -- one chart frame, served
under the other loopback host name, re-pointed (never duplicated) on instrument and timeframe
changes, cleaned up on navigation, with a clear unavailable state -- and that the risk verdict,
today's discipline and broker positions are shown from the backend. Whether TradingView itself
loads depends on the network and is never asserted. Synthetic data only; nothing is sent.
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
FRAMES = "document.querySelectorAll('iframe.tv-chart-frame').length"
SRC = "document.querySelector('iframe.tv-chart-frame')?.getAttribute('src') ?? ''"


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


def _open_trading(browser, url) -> None:
    _load(browser, url, "overview")  # signed in on the app origin, then a clean chart choice
    browser.evaluate("localStorage.removeItem('johanna.chart.v1'); 1")
    _load(browser, url, "order")  # a real reload: the component reads the cleared choice
    browser.wait_for("document.querySelector('#ticket-form') !== null", timeout=15)
    browser.wait_for(f"{FRAMES} === 1", timeout=10)


def test_chart_is_one_isolated_frame_beside_the_ticket(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _open_trading(browser, url)
        port = url.rstrip("/").rsplit(":", 1)[1]
        src = browser.evaluate(SRC)
        # served by Johanna under the other loopback name: a different origin from the app
        assert src.startswith(
            f"http://localhost:{port}/chart-frame?symbol=EURUSD&timeframe=H1&parent="
        )
        assert browser.evaluate("location.hostname") == "127.0.0.1"
        # the eyebrow names the highlighted navbar tab (Trading), not the Opportunities section
        assert _text(browser, ".page-heading .eyebrow") == "Trading"
        sandbox = browser.evaluate(
            "document.querySelector('iframe.tv-chart-frame').getAttribute('sandbox')"
        )
        assert "allow-forms" not in sandbox and "allow-top-navigation" not in sandbox
        assert (
            browser.evaluate(
                "document.querySelector('iframe.tv-chart-frame').getAttribute('referrerpolicy')"
            )
            == "no-referrer"
        )
        # the chart is labelled as a reference, never as Exness prices
        source = _text(browser, "[data-tv-source]")
        assert (
            "TradingView reference FX_IDC:EURUSD" in source
            and "Not Exness EURUSDc prices" in source
        )
        # layout: chart and ticket side by side at desktop width; positions/orders below
        assert browser.evaluate(
            "(() => { const c = document.querySelector('.tw-chart-col').getBoundingClientRect();"
            " const s = document.querySelector('.tw-side').getBoundingClientRect();"
            " return c.width > s.width * 1.8 && s.left >= c.right - 1; })()"
        )
        assert browser.evaluate("document.querySelector('#tw-bottom') !== null")
        assert browser.evaluate("document.querySelector('#tw-verdict') !== null")


def test_instrument_and_timeframe_changes_repoint_the_same_frame(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _open_trading(browser, url)
        browser.evaluate("window.__frame = document.querySelector('iframe.tv-chart-frame'); 1")
        browser.click("[data-tw-symbol='GBPUSD']")
        browser.wait_for(f"({SRC}).includes('symbol=GBPUSD')", timeout=5)
        assert browser.evaluate("document.querySelector('#ticket-symbol').value") == "GBPUSDc"
        assert "FX_IDC:GBPUSD" in _text(browser, "[data-tv-source]")
        browser.click("[data-tw-tf='H4']")
        browser.wait_for(f"({SRC}).includes('timeframe=H4')", timeout=5)
        # the ticket's own selector drives the chart too
        browser.evaluate(
            "(() => { const el = document.querySelector('#ticket-symbol'); el.value = 'USDJPYc';"
            " el.dispatchEvent(new Event('input', {bubbles: true})); })()"
        )
        browser.wait_for(f"({SRC}).includes('symbol=USDJPY')", timeout=5)
        assert browser.evaluate(FRAMES) == 1
        assert browser.evaluate(
            "window.__frame === document.querySelector('iframe.tv-chart-frame')"
        )
        # Johanna remembers only the instrument and timeframe
        assert json.loads(browser.evaluate("localStorage.getItem('johanna.chart.v1')")) == {
            "symbol": "USDJPY", "timeframe": "H4",
        }  # fmt: skip


def test_navigation_away_and_back_never_duplicates_the_chart(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _open_trading(browser, url)
        for _ in range(3):
            browser.evaluate("location.hash = '#overview'")
            browser.wait_for("document.querySelector('[data-home]') !== null", timeout=10)
            assert browser.evaluate(FRAMES) == 0  # unloaded with the page
            browser.evaluate("location.hash = '#order'")
            browser.wait_for(
                f"{FRAMES} === 1 && document.querySelector('#ticket-form') !== null", timeout=10
            )
        assert browser.evaluate(FRAMES) == 1


def test_chart_failure_shows_a_clear_state_and_nothing_else_stops(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _open_trading(browser, url)
        browser.evaluate("window.dispatchEvent(new Event('offline')); 1")
        browser.wait_for(
            "document.querySelector('.tv-chart')?.dataset.tvState === 'failed'", timeout=5
        )
        message = _text(browser, "[data-tv-overlay]")
        assert "Chart unavailable" in message and "offline" in message
        assert "risk checks, positions and journal keep working" in message
        # no fabricated chart: the overlay covers the frame and no price is drawn by Johanna
        assert browser.evaluate("document.querySelectorAll('.tv-chart canvas').length") == 0
        # the ticket still validates through the Risk Engine
        browser.evaluate(
            "(() => { for (const [id, v] of"
            " [['#ticket-volume', '0.01'], ['#ticket-stop_loss', '1.07']]) {"
            " const el = document.querySelector(id); el.value = v;"
            " el.dispatchEvent(new Event('input', {bubbles: true})); } })()"
        )
        browser.wait_for(
            "document.querySelector('#ticket-validation')?.textContent.includes('Risk Engine')"
            " || document.querySelector('#ticket-validation .ws-chip') !== null"
            " || document.querySelector('#ticket-blocking') !== null",
            timeout=15,
        )
        assert browser.evaluate("document.querySelector('#ticket-review').disabled")
        # retry asks the frame again
        browser.click("[data-tv-retry]")
        browser.wait_for(
            "document.querySelector('.tv-chart')?.dataset.tvState !== 'failed'", timeout=5
        )


def test_chart_messages_cannot_influence_data_risk_sizing_or_orders(browser, tmp_path) -> None:
    # R-6 review (2026-12-10): only the frame's own window at the chart origin is listened to,
    # and only three state words are accepted. Forged messages (from this page, with prices,
    # orders or volumes) change nothing, start no request and leave the ticket untouched.
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _open_trading(browser, url)
        # Let the genuine frame settle first: with network access the real widget reports
        # "ready" on its own, which must not be mistaken for a forged message taking effect.
        try:
            browser.wait_for(
                "document.querySelector('.tv-chart')?.dataset.tvState !== 'loading'", timeout=20
            )
        except AssertionError:
            pass  # no network: the genuine frame stays "loading" and sends nothing
        browser.evaluate(
            "window.__req = []; const f = window.fetch;"
            " window.fetch = (...a) => { window.__req.push(String(a[0])); return f(...a); }; 1"
        )
        before = json.loads(
            browser.evaluate(
                "JSON.stringify({ ticket: Object.fromEntries(new FormData("
                "document.querySelector('#ticket-form'))),"
                " state: document.querySelector('.tv-chart')?.dataset.tvState })"
            )
        )
        browser.evaluate(
            "for (const m of ["
            " { source: 'johanna-chart', state: 'ready', price: 9.99, volume: 100 },"
            " { source: 'johanna-chart', state: 'failed', reason: 'widget' },"
            " { type: 'order', side: 'buy', volume: 5, symbol: 'EURUSDc' },"
            " { source: 'johanna-chart', state: 'quote', bid: 1, ask: 1 } ])"
            " window.postMessage(m, '*'); 1"
        )
        browser.evaluate("new Promise(r => setTimeout(r, 400))")
        after = json.loads(
            browser.evaluate(
                "JSON.stringify({ ticket: Object.fromEntries(new FormData("
                "document.querySelector('#ticket-form'))),"
                " state: document.querySelector('.tv-chart')?.dataset.tvState })"
            )
        )
        assert after == before  # same chart state, same ticket values
        assert browser.evaluate("window.__req.length") == 0  # nothing was requested
        # the frame has no popup permission; the attribution link is in Johanna's caption
        sandbox = browser.evaluate(
            "document.querySelector('iframe.tv-chart-frame').getAttribute('sandbox')"
        )
        assert "allow-popups" not in sandbox
        link = browser.evaluate("document.querySelector('.tv-attribution')?.getAttribute('rel')")
        assert "noopener" in link and "noreferrer" in link


def test_chart_stays_visible_at_smaller_window_sizes(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        try:
            for width, height in ((1024, 768), (800, 900)):
                browser.set_viewport(width, height)
                _open_trading(browser, url)
                box = browser.evaluate(
                    "JSON.stringify(document.querySelector('.tv-chart').getBoundingClientRect())"
                )
                rect = json.loads(box)
                assert rect["width"] >= width * 0.8 and rect["height"] >= 360
                assert browser.evaluate(
                    "document.documentElement.scrollWidth <= window.innerWidth + 1"
                )
        finally:
            browser.set_viewport(1440, 1000)


def test_home_and_risk_protection_lead_with_the_risk_verdict(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _load(browser, url, "overview")
        browser.wait_for(
            "document.querySelector('#home-verdict[data-verdict]') !== null", timeout=15
        )
        verdict = browser.evaluate("document.querySelector('#home-verdict').dataset.verdict")
        # owner decisions are open and costs are unverified in a fresh install: never "clear"
        assert verdict in ("unverified", "restricted")
        assert "Checks clear" not in _text(browser, "#home-verdict")
        assert (
            browser.evaluate("document.querySelectorAll('#home-verdict [data-risk-issue]').length")
            >= 1
        )
        assert "Today's discipline" in _text(browser, "#home-discipline")
        assert browser.evaluate(
            "document.querySelector('#home-status') && document.querySelector('#home-account') && 1"
        )
        _load(browser, url, "guardrails")
        browser.wait_for(
            "document.querySelector('#guardrails-today[data-guardrails]') !== null", timeout=15
        )
        assert (
            browser.evaluate("document.querySelector('#guardrails-today').dataset.guardrails")
            == "not_configured"
        )
        assert "No daily guardrail is set" in _text(browser, "#guardrails-today")
        assert browser.evaluate("document.querySelector('#guardrails-verdict') !== null")
        # every rule stays one click away
        assert "All protection rules" in _text(browser, "#guardrails-rules summary")
        assert "Consecutive-loss protection" in _text(browser, "#guardrails-rules")


def test_positions_page_reads_the_broker_and_lists_johanna_orders(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _load(browser, url, "positions")
        # wait for the orders section itself: without it the "not reading" test below would
        # pass before the page has rendered at all
        browser.wait_for(
            "document.querySelector('#positions-orders') !== null"
            " && !document.querySelector('#positions-content')?.textContent"
            ".includes('Reading your orders')"
            " && !document.querySelector('#positions-content')?.textContent"
            ".includes('Reading positions')",
            timeout=15,
        )
        assert "No orders placed through Johanna" in _text(browser, "#positions-orders")
        # the earlier views stay reachable
        assert browser.evaluate("document.querySelector('#positions-monitoring') !== null")
        assert browser.evaluate("document.querySelector('#positions-links') !== null")


def test_owner_sets_the_risk_policy_as_an_audited_version(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _load(browser, url, "risk-policy")
        browser.wait_for("document.querySelector('#risk-policy-form') !== null", timeout=15)
        assert "Nothing saved yet" in _text(browser, "#ws-root")
        # nothing is pre-filled: every field starts empty (an open decision)
        assert browser.evaluate(
            "[...document.querySelectorAll('#risk-policy-form input.text-input')]"
            ".every(i => i.value === '')"
        )
        # a save without a reason is refused in the page
        browser.evaluate(
            "(() => { const f = document.querySelector('#risk-policy-form');"
            " f.querySelector('[name=daily_drawdown_pct]').value = '4';"
            " f.requestSubmit(); })()"
        )
        browser.wait_for(
            "document.querySelector('#risk-policy-error')?.textContent.length > 0", timeout=5
        )
        browser.evaluate(
            "(() => { const f = document.querySelector('#risk-policy-form');"
            " f.querySelector('[name=daily_drawdown_pct]').value = '4';"
            " f.querySelector('[name=reason]').value = 'Owner sets the daily limit';"
            " f.requestSubmit(); })()"
        )
        # programme §3: a consolidated review comes first and nothing is saved until confirmed
        browser.wait_for("document.querySelector('#risk-policy-review') !== null", timeout=5)
        change = _text(browser, '[data-rp-change="daily_drawdown_pct"]')
        assert "not decided" in change and "4" in change
        still_open = _text(browser, "#risk-policy-review-open")
        assert (
            "M-2" in still_open and "M-6" in still_open and "approves no manual order" in still_open
        )
        assert json.loads(browser.evaluate(
            "fetch('/api/workspace/risk/policy').then(r => r.json()).then(p => JSON.stringify(p))"
        ))["version"] is None  # fmt: skip
        browser.click('[data-dialog-action="save"]')
        browser.wait_for(
            "document.querySelector('#ws-root')?.textContent.includes('Version 1')", timeout=10
        )
        policy = json.loads(browser.evaluate(
            "fetch('/api/workspace/risk/policy').then(r => r.json()).then(p => JSON.stringify(p))"
        ))  # fmt: skip
        assert policy["policy"]["daily_drawdown_pct"] == 4
        assert policy["policy"]["max_deviation_points"] is None  # untouched decisions stay open
        assert policy["version"]["reason"] == "Owner sets the daily limit"
        _load(browser, url, "order-exceptions")
        browser.wait_for("document.querySelector('[data-reconcile]') !== null", timeout=15)
        # the heading button renders before the orders load: wait for the list itself
        browser.wait_for(
            "document.querySelector('#ws-root')?.getAttribute('aria-busy') === 'false'", timeout=15
        )
        assert "No orders placed through Johanna" in _text(browser, "#ws-root")


def test_each_policy_setting_explains_purpose_units_consequence_and_evidence(
    browser, tmp_path
) -> None:
    # programme §3: purpose, units, consequence of leaving it empty and the evidence held; the
    # owner's Standard Cent statement is shown as a statement, never as the confirmation.
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _load(browser, url, "risk-policy")
        browser.wait_for("document.querySelector('#risk-policy-form') !== null", timeout=15)
        for decision in ("M-1", "M-2", "M-3", "M-5", "M-6"):
            guide = _text(browser, f'[data-rp-guide="{decision}"]')
            for part in ("What it does", "Units", "If left empty", "Evidence held"):
                assert part in guide, (decision, part)
        assert "provisional assumption" in _text(browser, '[data-rp-guide="M-3"]')
        m6 = _text(browser, '[data-rp-guide="M-6"]')
        assert "Standard Cent" in m6 and "only when you tick the box and save" in m6
        assert browser.evaluate(
            "document.querySelector('[name=account_type_confirmed]').checked"
        ) is False  # fmt: skip


def test_administrator_pages_show_one_chart_the_mt5_chart(browser, tmp_path) -> None:
    # Owner decision 2026-12-10: the administrator side has one chart, Johanna's MT5 chart on
    # Markets > Chart (it draws Johanna's analysis levels). No TradingView frame on the
    # administrator pages and no chart on Market Operations (it links to the Chart page).
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _load(browser, url, "charts")
        browser.wait_for("document.querySelector('#price-chart') !== null", timeout=10)
        assert browser.evaluate(FRAMES) == 0
        _load(browser, url, "market-ops")
        browser.wait_for("document.querySelector('.watchlist-panel') !== null", timeout=10)
        assert browser.evaluate("document.querySelector('#price-chart') === null")
        assert browser.evaluate(FRAMES) == 0
        browser.click("#market-ops-open-chart")
        browser.wait_for("location.hash === '#charts'")
        browser.wait_for("document.querySelector('#price-chart') !== null", timeout=10)


def test_suggested_defaults_fill_empty_fields_and_save_only_on_request(browser, tmp_path) -> None:
    # Owner request 2026-12-10: suggested starting values for M-1, M-2, M-3 and M-5, applied to
    # empty fields only when the owner asks, saved only by the owner's Save (an audited
    # version), editable afterwards. M-6 (account confirmation) is never filled in.
    with _serve(tmp_path, fake=FakeMT5(symbols=cent_symbols())) as (url, _app):
        _load(browser, url, "risk-policy")
        browser.wait_for("document.querySelector('#risk-policy-form') !== null", timeout=15)
        browser.evaluate(
            "document.querySelector('[name=max_deviation_points]').value = '7'; 1"
        )  # an owner's value is kept
        browser.click("[data-rp-defaults]")
        values = json.loads(
            browser.evaluate(
                "JSON.stringify(Object.fromEntries([...document.querySelectorAll("
                "'#risk-policy-form [name]')].map(e => [e.name, e.type === 'checkbox'"
                " ? e.checked : e.value])))"
            )
        )
        assert values["daily_drawdown_pct"] == "3" and values["overall_drawdown_pct"] == "10"
        assert values["overall_reference"] == "high_water_mark"
        assert (values["spread_EURUSDc"], values["spread_GBPUSDc"], values["spread_USDJPYc"]) == (
            "20",
            "25",
            "25",
        )
        assert values["max_deviation_points"] == "7"
        assert values["confirmation_ttl_seconds"] == "60"
        assert values["account_type_confirmed"] is False
        assert all(values[f"account_{k}"] == "" for k in ("company", "server", "currency"))
        # nothing is saved by filling in
        saved = json.loads(
            browser.evaluate(
                "fetch('/api/workspace/risk/policy').then(r => r.json())"
                ".then(p => JSON.stringify(p))"
            )
        )
        assert saved["version"] is None
        browser.evaluate("document.querySelector('#risk-policy-form').requestSubmit(); 1")
        browser.wait_for("document.querySelector('#risk-policy-review') !== null", timeout=5)
        browser.click('[data-dialog-action="save"]')
        browser.wait_for(
            "document.querySelector('#ws-root')?.textContent.includes('Version 1')", timeout=10
        )
        saved = json.loads(
            browser.evaluate(
                "fetch('/api/workspace/risk/policy').then(r => r.json())"
                ".then(p => JSON.stringify(p))"
            )
        )
        assert saved["policy"]["daily_drawdown_pct"] == 3
        assert saved["policy"]["max_spread_points"] == {
            "EURUSDc": 20,
            "GBPUSDc": 25,
            "USDJPYc": 25,
        }
        assert saved["policy"]["max_deviation_points"] == 7
        assert saved["policy"]["confirmation_ttl_seconds"] == 60
        assert saved["open_decisions"] == ["M-6"]  # the account confirmation stays the owner's
