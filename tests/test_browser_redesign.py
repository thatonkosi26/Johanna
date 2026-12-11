"""UI/UX redesign in a real browser: the floating navbar per workspace, the More sheet and
workspace switch, the Strategies evidence drawer, the Configuration workspace (save with
confirmation,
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
def test_navbar_follows_workspace_and_marks_current(browser, tmp_path) -> None:
    """The floating navbar shows the five destinations of the current workspace (Admin or
    Trader), marks the current one and survives a real reload."""
    navbar = (
        "[...document.querySelectorAll('#navbar [data-nav-target]')].map(e => e.dataset.navTarget)"
    )
    current = "document.querySelector('#navbar [aria-current=\"page\"]')?.dataset.navTarget ?? null"
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        _load(browser, url, "admin")
        assert browser.evaluate(navbar) == [
            "admin", "users", "strategies", "configuration", "control",
        ]  # fmt: skip
        assert browser.evaluate(current) == "admin"
        # every navbar destination has an accessible name
        assert browser.evaluate(
            "[...document.querySelectorAll('#navbar .navbar-item')]"
            ".every(e => (e.getAttribute('aria-label') || e.textContent).trim().length > 0)"
        )
        _reload(browser, url, "config-risk")  # a configuration page keeps its section marked
        assert browser.evaluate(navbar)[0] == "admin"
        assert browser.evaluate(current) == "configuration"
        _reload(browser, url, "overview")  # trader-first redesign (2026-12-09)
        # minimalist redesign (2026-12-10): the Trading workspace (chart + ticket) joins the
        # navbar; Markets moves under More
        assert browser.evaluate(navbar) == [
            "overview", "order", "trading", "positions", "history",
        ]  # fmt: skip
        assert browser.evaluate(current) == "overview"


def test_more_sheet_sections_and_workspace_switch(browser, tmp_path) -> None:
    """The More sheet groups every page of the workspace; the profile menu switches an
    administrator between the Admin and Trader workspaces."""
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        _load(browser, url, "admin")
        browser.click("#navbar [data-sheet-toggle]")
        browser.wait_for("document.querySelector('#workspace-sheet').hidden === false")
        sections = browser.evaluate(
            "[...document.querySelectorAll('#primary-nav [data-nav-section]')]"
            ".map(e => e.dataset.navSection)"
        )
        assert {"admin", "users", "configuration", "operations"} <= set(sections)
        pages = browser.evaluate(
            "[...document.querySelectorAll('#primary-nav [data-page]')].map(e => e.dataset.page)"
        )
        assert {"users", "audit", "config-sessions", "control"} <= set(pages)
        # Escape closes the sheet without navigating
        browser.evaluate(
            "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))"
        )
        browser.wait_for("document.querySelector('#workspace-sheet').hidden === true")
        assert browser.evaluate("location.hash") == "#admin"
        browser.click("#navbar [data-sheet-toggle]")
        browser.wait_for("document.querySelector('#workspace-sheet').hidden === false")
        browser.click('#primary-nav [data-page="config-sessions"]')
        _wait_heading(browser, "Trading Sessions")
        assert browser.evaluate("document.querySelector('#workspace-sheet').hidden")
        # profile menu: Admin -> Trader workspace and back
        browser.click("#profile-button")
        assert _text(browser, "[data-workspace-switch] span") == "Open Trader workspace"
        browser.click("[data-workspace-switch]")
        browser.wait_for("location.hash === '#overview'")
        assert browser.evaluate("document.querySelector('#admin-band').hidden")
        browser.click("#profile-button")
        assert _text(browser, "[data-workspace-switch] span") == "Open Admin workspace"
        browser.click("[data-workspace-switch]")
        browser.wait_for("location.hash === '#admin'")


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
        # owner decision 2026-12-10 (full override): the saved risk values are applied
        assert _status(browser, "risk.risk_per_trade_pct") == "enforced"
        assert _status(browser, "risk.risk_capital_reference") == "enforced"
        assert _status(browser, "risk.min_reward_risk") == "enforced"
        assert _status(browser, "risk.max_aggregate_open_risk_pct") == "awaiting_approval"
        assert _status(browser, "risk.max_open_positions") == "enforced"
        active = _text(browser, '[data-cfg-row="risk.risk_per_trade_pct"] .field-active')
        assert "Enforced" in active and "built-in 0.5" in active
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


def test_consecutive_loss_rule_is_shown_as_enforced(browser, tmp_path) -> None:
    # Owner decision (2026-12-10): the rule is enforced by the guardrails from broker-verified
    # MT5 outcomes. The configuration page shows the rule and its status; the live count is
    # evaluated by the guardrails (Risk Protection), never invented here.
    with _serve(tmp_path, fake=make_fake()) as (url, app):
        app.trading_config.save(APPROVED, None)
        _load(browser, url, "config-risk")
        browser.wait_for(CONFIG_LOADED)
        panel = _text(browser, "#config-consecutive-loss")
        assert "Enforced" in panel and "awaiting approval" not in panel
        assert "00:00 SAST" in panel and "break-even is not a loss" in panel
        state = _text(browser, "#consecutive-loss-state")
        assert "Evaluated live — see Risk Protection" in state
        assert "Not evaluated here" in state  # never "Blocked" / "Not blocked" from no data
        metrics = browser.evaluate(
            "Object.fromEntries([...document.querySelectorAll('#consecutive-loss-state .metric')]"
            ".map(m => [m.querySelector('.metric-label').textContent.trim(),"
            " m.querySelector('.metric-value').textContent.trim()]))"
        )
        assert metrics["Consecutive losses"] == "Evaluated live — see Risk Protection"
        assert metrics["Third-trade allowance"] == "Evaluated live — see Risk Protection"
        assert metrics["New entries"] == "Not evaluated here"
        assert "broker-verified" in metrics["Outcome source"]
        assert _text(browser, "#consecutive-loss-reset").endswith("00:00 SAST")


def test_saving_applies_the_risk_settings_and_starts_nothing(browser, tmp_path) -> None:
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
        # owner decision 2026-12-10 (full override): the saved risk settings now apply
        assert json.loads(before)["risk_per_trade_pct"] == 0.5  # built-in before saving
        active = json.loads(after)
        assert active["risk_per_trade_pct"] == 1.0 and active["daily_risk_limit_pct"] == 2.0
        assert active["risk_capital_reference"] == "balance" and active["min_reward_risk"] == 2.0
        assert active["max_open_positions"] == 5
        # ...and saving still starts nothing and enables no execution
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
    # The session summary card lives on Market Operations (the former Overview, 2026-12-09).
    with _serve(tmp_path, fake=make_fake()) as (url, _):
        _load(browser, url, "market-ops")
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


# The public landing page, real sign-in/setup/logout and session expiry are covered in
# test_browser_auth.py (the former demo sign-in no longer exists).
