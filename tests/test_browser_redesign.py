"""UI/UX redesign (2026-12-01) in a real browser: the collapsible eight-destination sidebar,
workspace tabs, the Strategies evidence drawer, the Configuration workspace (save with confirmation,
versions, validation errors shown and nothing written, version conflicts, saved-vs-active labels,
the consecutive-loss rule shown as not yet active), Trading Sessions countdowns, layout without
horizontal overflow, and the safety guarantees (saving changes no enforced policy, starts nothing).
Temporary data and the fake MT5 terminal only."""

from __future__ import annotations

import json

import pytest
from browser_harness import Browser, find_browser
from risk_fixtures import make_fake
from test_browser_smoke import _load, _serve
from test_trading_config import APPROVED

BROWSER = find_browser()
pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(BROWSER is None, reason="no Chromium-family browser installed"),
]
NEW_PAGES = [
    "strategies",
    "configuration",
    "config-risk",
    "config-sessions",
    "config-management",
    "config-restrictions",
]
RECORD_FETCH = (
    "window.__requests = []; const realFetch = window.fetch;"
    " window.fetch = (url, opts = {}) => { window.__requests.push([(opts.method || 'GET'),"
    " String(url), opts.body ?? null]); return realFetch(url, opts); };"
)
CONFIG_LOADED = "document.querySelector('#config-version') !== null"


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


def _status(page, path: str) -> str | None:
    return page.evaluate(
        f"document.querySelector('[data-cfg-row=\"{path}\"] [data-cfg-status]')"
        "?.dataset.cfgStatus ?? null"
    )


def _attr(page, selector: str, attribute: str):
    return page.evaluate(
        f"document.querySelector({json.dumps(selector)})?.getAttribute({json.dumps(attribute)})"
    )


def _value(page, selector: str):
    return page.evaluate(f"document.querySelector({json.dumps(selector)})?.value ?? null")


def _count(page, selector: str) -> int:
    return page.evaluate(f"document.querySelectorAll({json.dumps(selector)}).length")


def _wait_heading(page, title: str) -> None:
    page.wait_for(
        f"document.querySelector('.page-heading h1')?.textContent === {json.dumps(title)}"
    )


def _reload(page, url: str, hash_: str) -> None:
    """A real document reload (re-opening the same URL+hash is only a same-page navigation)."""
    page.open(f"{url}#{hash_}")
    page.evaluate("location.reload()")
    page.wait_for("document.readyState === 'complete'")
    page.wait_for("document.querySelector('.page-heading h1') !== null")


def _set(page, selector: str, value) -> None:
    """Change a form control the way a user does (value, then a change event)."""
    page.evaluate(
        f"(() => {{ const el = document.querySelector({json.dumps(selector)});"
        f" if (el.type === 'checkbox') el.checked = {json.dumps(bool(value))};"
        f" else el.value = {json.dumps(str(value))};"
        " el.dispatchEvent(new Event('change', { bubbles: true })); })()"
    )


def _save_and_confirm(page) -> None:
    page.click('[data-cfg-action="save"]')
    page.wait_for("document.querySelector('#config-confirm')?.open === true")
    page.click('[data-cfg-action="confirm"]')
    page.wait_for("document.querySelector('#config-confirm') === null")


# ====================================================================== shell
def test_sidebar_collapses_persists_and_expands(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        _load(browser, url)
        browser.evaluate("localStorage.removeItem('johanna.sidebar.collapsed.v1')")
        _reload(browser, url, "overview")
        shell_collapsed = "document.querySelector('#app-shell').classList.contains('nav-collapsed')"
        assert browser.evaluate(shell_collapsed) is False
        assert _attr(browser, "#nav-collapse", "aria-expanded") == "true"
        browser.click("#nav-collapse")
        assert browser.evaluate(shell_collapsed) is True
        assert _attr(browser, "#nav-collapse", "aria-expanded") == "false"
        # icons only, every destination still reachable and named for assistive technology
        titles = browser.evaluate(
            "[...document.querySelectorAll('#primary-nav [data-nav-section] > .nav-link')]"
            ".map(e => e.getAttribute('title'))"
        )
        assert titles == [
            "Overview", "Market Analysis", "Opportunities", "Positions", "Trade History",
            "Strategies", "Performance", "Configuration",
        ]  # fmt: skip
        _reload(browser, url, "config-risk")  # survives a real reload on another page
        assert browser.evaluate(shell_collapsed) is True
        browser.click("#nav-collapse")
        assert browser.evaluate(shell_collapsed) is False
        _reload(browser, url, "overview")
        assert browser.evaluate(shell_collapsed) is False


def test_section_head_and_workspace_tabs_navigate(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        _load(browser, url)
        browser.click('[data-nav-head="configuration"]')
        browser.wait_for("location.hash === '#configuration'")
        assert _text(browser, ".page-heading h1") == "Trading Profile"
        tabs = browser.evaluate(
            "[...document.querySelectorAll('.section-tabs .section-tab')]"
            ".map(t => t.dataset.tabPage)"
        )
        assert tabs == [
            "configuration", "config-risk", "config-sessions", "config-management",
            "config-restrictions", "control", "evidence", "settings",
        ]  # fmt: skip
        assert (
            browser.evaluate(
                "document.querySelector('.section-tab[aria-current=\"page\"]').dataset.tabPage"
            )
            == "configuration"
        )
        # tabs are links (no action controls), so a click is ordinary navigation
        assert browser.evaluate("document.querySelector('.section-tab').tagName") == "A"
        browser.click('.section-tab[data-tab-page="config-sessions"]')
        _wait_heading(browser, "Trading Sessions")
        browser.click('.section-tab[data-tab-page="control"]')
        _wait_heading(browser, "System & Safeguards")
        # a single-page destination has no tab row
        _load(browser, url, "strategies")
        assert _count(browser, ".section-tabs .section-tab") == 0


def test_strategy_evidence_drawer_opens_and_closes(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        _load(browser, url, "strategies")
        browser.wait_for("document.querySelector('[data-strategy-drawer]') !== null", 45)
        first = _attr(browser, "[data-strategy-drawer]", "data-strategy-drawer")
        assert (
            _count(browser, "[data-strategy-drawer]") == 4
        )  # the four strategies, each independently
        browser.click(f'[data-strategy-drawer="{first}"]')
        browser.wait_for("document.querySelector('#strategy-drawer') !== null")
        assert _attr(browser, "#strategy-drawer", "data-drawer-strategy") == first
        assert _attr(browser, "#strategy-drawer", "role") == "dialog"
        browser.evaluate(
            "(() => { const last = document.createElement('button'); last.id = 'drawer-last';"
            " last.textContent = 'Last control';"
            " const drawer = document.querySelector('#strategy-drawer'); drawer.append(last);"
            " document.querySelector('#drawer-close').focus(); })()"
        )
        browser.send("Input.dispatchKeyEvent", type="keyDown", key="Tab", code="Tab")
        browser.send("Input.dispatchKeyEvent", type="keyUp", key="Tab", code="Tab")
        assert browser.evaluate("document.activeElement?.id") == "drawer-last"
        browser.send("Input.dispatchKeyEvent", type="keyDown", key="Tab", code="Tab")
        browser.send("Input.dispatchKeyEvent", type="keyUp", key="Tab", code="Tab")
        assert browser.evaluate("document.activeElement?.id") == "drawer-close"
        browser.send("Input.dispatchKeyEvent", type="keyDown", key="Tab", code="Tab", modifiers=8)
        browser.send("Input.dispatchKeyEvent", type="keyUp", key="Tab", code="Tab", modifiers=8)
        assert browser.evaluate("document.activeElement?.id") == "drawer-last"
        browser.evaluate(
            "document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))"
        )
        browser.wait_for("document.querySelector('#strategy-drawer') === null")
        browser.click(f'[data-strategy-drawer="{first}"]')
        browser.wait_for("document.querySelector('#strategy-drawer') !== null")
        browser.click("#drawer-close")
        browser.wait_for("document.querySelector('#strategy-drawer') === null")
        # the drawer is a Strategies affordance only (Charts keeps its read-only analysis panel)
        _load(browser, url, "charts")
        browser.wait_for("document.querySelector('.strategy-card, #analysis-body') !== null", 45)
        assert _count(browser, "[data-strategy-drawer]") == 0


# ====================================================================== configuration
def test_unconfigured_state_then_approved_profile_saved_as_version_one(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        config_file = tmp_path / "trading_config.sqlite3"
        _load(browser, url, "config-risk")
        browser.wait_for(CONFIG_LOADED)
        assert _text(browser, "#config-version") == "none saved"
        assert "No configuration has been saved" in _text(browser, "#config-empty")
        assert _status(browser, "risk.risk_per_trade_pct") == "unconfigured"
        assert not config_file.exists()  # reading never creates the store
        browser.evaluate(RECORD_FETCH)
        browser.click('[data-cfg-action="approved"]')
        assert _value(browser, "#cfg-risk-risk_per_trade_pct") == "1"
        assert not config_file.exists()  # filling the form saves nothing
        # cancelling the confirmation writes nothing
        browser.click('[data-cfg-action="save"]')
        browser.wait_for("document.querySelector('#config-confirm')?.open === true")
        assert "Save configuration version 1?" in _text(browser, "#config-confirm-title")
        browser.click('[data-cfg-action="cancel"]')
        browser.wait_for("document.querySelector('#config-confirm') === null")
        assert not config_file.exists()
        _save_and_confirm(browser)
        browser.wait_for("document.querySelector('#config-version')?.textContent === 'version 1'")
        posts = browser.evaluate("window.__requests.filter(r => r[0] === 'POST')")
        assert [p[1] for p in posts] == ["/api/configuration"]
        assert json.loads(posts[0][2])["expected_version"] is None
        saved = app.trading_config.latest()
        assert saved["version"] == 1 and saved["config"]["risk"]["risk_per_trade_pct"] == 1
        # saved-versus-active: each requested value against the fixed backend policy
        assert _status(browser, "risk.risk_per_trade_pct") == "conflict"
        assert _status(browser, "risk.risk_capital_reference") == "conflict"
        assert _status(browser, "risk.min_reward_risk") == "matches_active"
        assert _status(browser, "risk.max_aggregate_open_risk_pct") == "awaiting_approval"
        # Phase 7: enforced (fixed 4); the saved 5 conflicts with it
        assert _status(browser, "risk.max_open_positions") == "conflict"
        assert "0.5%" in _text(browser, '[data-cfg-row="risk.risk_per_trade_pct"] .field-active')
        assert "Saved as version 1" in _text(browser, "#config-message")
        # it survives a real reload
        _reload(browser, url, "configuration")
        browser.wait_for(CONFIG_LOADED)
        assert _text(browser, "#config-version") == "version 1"
        assert _status(browser, "trading_profile.direction_timeframe") != "unsupported"
        # M15 is analysed since 2026-12-03: the setup preference is saved, not applied
        assert _status(browser, "trading_profile.setup_timeframe") == "saved_not_active"
        assert _status(browser, "trading_profile.confirmation_timeframes") == "unsupported"
        assert "Saved — not active" in _text(
            browser, '[data-cfg-row="trading_profile.setup_timeframe"] .field-active'
        )
        assert "Saved — Not Currently Supported" in _text(
            browser, '[data-cfg-row="trading_profile.confirmation_timeframes"] .field-active'
        )


def test_invalid_configuration_shows_errors_and_writes_nothing(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        app.trading_config.save(APPROVED, None)
        _load(browser, url, "config-risk")
        browser.wait_for("document.querySelector('#config-version')?.textContent === 'version 1'")
        _set(browser, "#cfg-risk-risk_per_trade_pct", "6")
        _set(browser, "#cfg-risk-max_open_positions", "2.5")
        assert "Unsaved changes" in _text(browser, "#config-message")
        _save_and_confirm(browser)
        browser.wait_for("document.querySelectorAll('.field-error').length >= 2")
        errors = browser.evaluate(
            "[...document.querySelectorAll('.field.invalid')].map(e => e.dataset.cfgRow)"
        )
        assert "risk.risk_per_trade_pct" in errors and "risk.max_open_positions" in errors
        assert "Nothing was written" in _text(browser, "#config-message")
        assert app.trading_config.latest()["version"] == 1  # refused whole
        assert app.trading_config.latest()["config"]["risk"]["risk_per_trade_pct"] == 1
        assert _text(browser, "#config-version") == "version 1"
        # discarding restores the saved values
        browser.click('[data-cfg-action="discard"]')
        assert _value(browser, "#cfg-risk-risk_per_trade_pct") == "1"
        assert browser.evaluate("document.querySelectorAll('.field-error').length") == 0


def test_version_conflict_is_refused_and_reported(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        app.trading_config.save(APPROVED, None)
        _load(browser, url, "config-restrictions")
        browser.wait_for("document.querySelector('#config-version')?.textContent === 'version 1'")
        app.trading_config.save(APPROVED, 1)  # saved elsewhere meanwhile -> version 2
        _set(browser, "#cfg-restrictions-max_spread_pips", "2")
        _save_and_confirm(browser)
        browser.wait_for(
            "(document.querySelector('#config-message')?.textContent ?? '')"
            ".includes('now version 2')"
        )
        latest = app.trading_config.latest()
        assert latest["version"] == 2  # the stale save was refused; nothing was written
        assert not (latest["config"]["restrictions"] or {}).get("max_spread_pips")
        # a reload picks up version 2, then the change saves as version 3
        _reload(browser, url, "config-restrictions")
        browser.wait_for("document.querySelector('#config-version')?.textContent === 'version 2'")
        _set(browser, "#cfg-restrictions-max_spread_pips", "2")
        _save_and_confirm(browser)
        browser.wait_for("document.querySelector('#config-version')?.textContent === 'version 3'")
        assert app.trading_config.latest()["config"]["restrictions"]["max_spread_pips"] == 2
        assert _status(browser, "restrictions.max_spread_pips") == "saved_not_active"
        assert _status(browser, "restrictions.weekly_loss_limit_pct") == "unconfigured"


def test_consecutive_loss_rule_is_shown_as_not_yet_active(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        app.trading_config.save(APPROVED, None)
        _load(browser, url, "config-risk")
        browser.wait_for(CONFIG_LOADED)
        panel = _text(browser, "#config-consecutive-loss")
        assert "Not yet active — awaiting approval" in panel
        assert "00:00 SAST" in panel and "break-even is not a loss" in panel
        state = _text(browser, "#consecutive-loss-state")
        assert "Not available — no verified outcomes" in state
        assert "Not evaluated" in state  # never "Blocked" / "Not blocked" from unverified data
        metrics = browser.evaluate(
            "Object.fromEntries([...document.querySelectorAll('#consecutive-loss-state .metric')]"
            ".map(m => [m.querySelector('.metric-label').textContent.trim(),"
            " m.querySelector('.metric-value').textContent.trim()]))"
        )
        assert metrics["Consecutive losses"] == "Not available — no verified outcomes"
        assert metrics["Third-trade allowance"] == "Not available — no verified outcomes"
        assert metrics["New entries"] == "Not evaluated"
        assert metrics["Outcomes verified"] == "No"
        assert _text(browser, "#consecutive-loss-reset").endswith("00:00 SAST")


def test_saving_changes_no_enforced_policy_and_starts_nothing(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        _load(browser, url, "config-risk")
        browser.wait_for(CONFIG_LOADED)
        before = browser.evaluate(
            "fetch('/api/configuration').then(r => r.json()).then(p => JSON.stringify(p.active))"
        )
        readiness_before = browser.evaluate(
            "fetch('/api/operations/readiness').then(r => r.json())"
            ".then(p => JSON.stringify([p.services.execution, p.scheduler?.enabled ?? null,"
            " p.scheduler?.state ?? null, p.unattended_operation_permitted]))"
        )
        browser.evaluate(RECORD_FETCH)
        browser.click('[data-cfg-action="approved"]')
        _save_and_confirm(browser)
        browser.wait_for("document.querySelector('#config-version')?.textContent === 'version 1'")
        after = browser.evaluate(
            "fetch('/api/configuration').then(r => r.json()).then(p => JSON.stringify(p.active))"
        )
        assert after == before
        active = json.loads(after)
        assert active["risk_per_trade_pct"] == 0.5 and active["daily_risk_limit_pct"] == 2.0
        assert active["risk_capital_reference"] == "equity" and active["min_reward_risk"] == 2.0
        readiness_after = browser.evaluate(
            "fetch('/api/operations/readiness').then(r => r.json())"
            ".then(p => JSON.stringify([p.services.execution, p.scheduler?.enabled ?? null,"
            " p.scheduler?.state ?? null, p.unattended_operation_permitted]))"
        )
        assert readiness_after == readiness_before
        execution = json.loads(readiness_after)[0]
        assert execution["enabled"] is False and json.loads(readiness_after)[3] is False
        # the only write made was the configuration save (no scheduler, intent or order request)
        writes = browser.evaluate("window.__requests.filter(r => r[0] !== 'GET').map(r => r[1])")
        assert writes == ["/api/configuration"]


# ====================================================================== sessions
def test_trading_sessions_show_three_zones_and_tick(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        _load(browser, url, "config-sessions")
        browser.wait_for("document.querySelector('#session-london') !== null")
        for key, zone in (("london", "Europe/London"), ("new_york", "America/New_York")):
            card = _text(browser, f"#session-{key}")
            assert f"Local ({zone})" in card and "UTC" in card and "SAST (UTC+2)" in card
            assert "08:00–17:00" in card
            assert browser.evaluate(
                f"document.querySelector('#session-{key}').dataset.sessionStatus"
            ) in ("active", "upcoming", "closed")
        assert "London / New York overlap" in _text(browser, "#session-overlap")
        assert "never" in _text(browser, "#session-notes").lower()  # never a permission to trade
        # the shared 1 s ticker drives every countdown from the injected clock (no request made)
        target = browser.evaluate(
            "document.querySelector('#session-london [data-countdown-to]').dataset.countdownTo"
        )
        browser.evaluate(RECORD_FETCH)
        browser.evaluate(f"window.sessionClock.now = () => Date.parse('{target}') - 3723000")
        browser.wait_for(
            "document.querySelector('#session-london [data-countdown-to]')?.textContent"
            " === '01:02:03'",
            5,
        )
        assert (
            browser.evaluate("window.__requests.filter(r => r[1].includes('configuration')).length")
            == 0
        )
        browser.evaluate("window.sessionClock.now = () => Date.now()")


def test_overview_shows_session_summary(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        _load(browser, url)
        browser.wait_for("document.querySelector('[data-session-summary=\"london\"]') !== null", 20)
        summary = _text(browser, "#overview-sessions-card")
        assert "London" in summary and "New York" in summary and "SAST" in summary
        browser.click('#overview-sessions-card [data-page="config-sessions"]')
        _wait_heading(browser, "Trading Sessions")


# ====================================================================== layout
@pytest.mark.parametrize("width,height,mobile", [(1600, 1000, False), (390, 844, True)])
def test_new_pages_have_no_horizontal_overflow(browser, tmp_path, width, height, mobile) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        app.trading_config.save(APPROVED, None)
        browser.set_viewport(width, height, mobile=mobile)
        try:
            for page in NEW_PAGES:
                _load(browser, url, page)
                if page != "strategies":
                    browser.wait_for(CONFIG_LOADED)
                overflow = browser.evaluate("document.documentElement.scrollWidth - innerWidth")
                assert overflow <= 0, (page, width, overflow)
        finally:
            browser.set_viewport(1600, 1000)


def test_public_landing_demo_auth_and_logout(browser, tmp_path) -> None:
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        browser.open(url)
        assert browser.wait_for("document.querySelector('.landing-page') !== null")
        assert "Trade with clarity." in _text(browser, ".hero h1")
        assert _count(browser, ".landing-page .public-icon") >= 15
        assert _count(browser, ".feature-icon svg") == 4
        browser.click('a[href="#features"]')
        assert browser.evaluate("location.hash === '#features'")
        assert browser.evaluate(
            "document.querySelector('#features').getBoundingClientRect().top < innerHeight"
        )

        # Protected dashboard destinations send unauthenticated visitors to sign in.
        browser.open(f"{url}#overview")
        assert browser.wait_for("location.hash === '#signin'")
        assert browser.wait_for("document.querySelector('#signin-form') !== null")
        assert browser.evaluate("document.querySelector('.auth-back .public-icon') !== null")
        assert browser.evaluate("document.querySelector('[data-toggle-password] svg') !== null")
        browser.click("[data-toggle-password]")
        assert browser.evaluate("document.querySelector('[name=\"password\"]').type === 'text'")
        browser.click("[data-toggle-password]")
        assert browser.evaluate("document.querySelector('[name=\"password\"]').type === 'password'")
        browser.evaluate(
            "document.querySelector('[name=\"username\"]').value = 'wrong@example.com';"
            "document.querySelector('[name=\"password\"]').value = 'wrong';"
            "document.querySelector('#signin-form').requestSubmit();"
        )
        assert "incorrect" in _text(browser, "#auth-message").lower()

        browser.evaluate(
            "document.querySelector('[name=\"username\"]').value = 'johanna@admin.com';"
            "document.querySelector('[name=\"password\"]').value = '@Thato2607#';"
            "document.querySelector('#signin-form').requestSubmit();"
        )
        browser.wait_for("location.hash === '#overview'")
        _wait_heading(browser, "Overview")
        browser.click("#logout-button")
        assert browser.wait_for("location.hash === '#home'")
        assert browser.wait_for("document.querySelector('.landing-page') !== null")

        browser.open(f"{url}#signup")
        assert browser.wait_for("document.querySelector('#signup-form') !== null")
        browser.evaluate(
            "document.querySelector('[name=\"name\"]').value = 'Demo User';"
            "document.querySelector('[name=\"username\"]').value = 'demo@example.com';"
            "document.querySelector('[name=\"password\"]').value = 'secret';"
            "document.querySelector('[name=\"confirm\"]').value = 'secret';"
            "document.querySelector('#signup-form').requestSubmit();"
        )
        assert "not enabled" in _text(browser, "#auth-message").lower()
