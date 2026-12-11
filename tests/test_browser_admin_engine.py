"""Administrator dashboard areas and "How the Engine Works" (2026-12-09), in a real browser.

Synthetic data only (FakeMT5, throwaway accounts). The engine-flow page must say it is an
architectural explanation and show a state only where the backend reports one; the dashboard
must keep "checking", "not live" and "interrupted" distinct and show the scheduler as locked.
"""

from __future__ import annotations

import json

import pytest
from browser_harness import Browser, find_browser
from fake_mt5 import FakeMT5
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


def test_engine_flow_is_labelled_architectural_and_shows_only_reported_states(
    browser, tmp_path
) -> None:
    with _serve(tmp_path, fake=FakeMT5()) as (url, _):
        _load(browser, url, "engine-flow")
        browser.wait_for("document.querySelector('#flow-a') !== null", 15)
        assert "Architectural explanation, not a live trace" in _text(browser, ".flow-banner")
        assert browser.evaluate("document.querySelectorAll('.flow-diagram').length") == 3
        # Execution is reported as disabled; ML is not built (facts, not telemetry).
        assert "Blocked: Disabled" in _text(browser, '[data-flow-node="b:execution"]')
        # Simple mode hides detailed-only steps; detailed mode reveals them.
        assert browser.evaluate("document.querySelector('[data-flow-node=\"b:ml\"]')") is None
        browser.click('[data-flow-mode="detailed"]')
        browser.wait_for("document.querySelector('[data-flow-node=\"b:ml\"]') !== null")
        assert "Not active: Not built" in _text(browser, '[data-flow-node="b:ml"]')
        # A step without backend facts is labelled architecture, never given a status.
        assert _text(browser, '[data-flow-node="a:quality"] .flow-node-state') == "Architecture"
        # Clicking a step opens its details with blockers and a link.
        browser.click('[data-flow-node="b:gateway"]')
        browser.wait_for(
            "document.querySelector('#flow-detail-b')?.textContent.includes('Re-runs the Risk')"
        )
        detail = _text(browser, "#flow-detail-b")
        assert "Can be blocked by" in detail and "Open the detailed page" in detail
        expanded = browser.evaluate(
            "document.querySelector('[data-flow-node=\"b:gateway\"]').getAttribute('aria-expanded')"
        )
        assert expanded == "true"
        # The authority statement is always present.
        assert "An approved decision is not an executable order" in _text(browser, "main")


def test_admin_dashboard_areas_scheduler_locked_and_market_state_truthful(
    browser, tmp_path
) -> None:
    with _serve(tmp_path, fake=FakeMT5()) as (url, _):
        _load(browser, url, "admin")
        # Redesign 2026-12-10: "Needs attention" (full sentences, only what needs action) and
        # "At a glance" (one row per area); each fact appears once.
        browser.wait_for("document.querySelector('#admin-area-glance') !== null", 15)
        areas = browser.evaluate(
            "[...document.querySelectorAll('#admin-answers .admin-area')].map(e => e.id)"
        )
        assert areas == ["admin-area-attention", "admin-area-glance"]
        rows = browser.evaluate(
            "[...document.querySelectorAll('#admin-area-glance [data-admin-answer]')]"
            ".map(e => e.dataset.adminAnswer)"
        )
        assert len(rows) == len(set(rows)) == 10
        assert browser.evaluate("document.querySelector('.shortcut-card') === null")
        # The readiness snapshot arrives by its own request after the areas render; wait for it
        # (it must then say "Locked", never anything else).
        browser.wait_for(
            "document.querySelector('#admin-scheduler .admin-answer-value')?.textContent"
            " !== 'Checking'",
            15,
        )
        assert _text(browser, "#admin-scheduler .admin-answer-value") == "Locked"
        # Once quotes are live the market-data tile says so (never "Interrupted" while live).
        browser.wait_for(
            "document.querySelector('#admin-market .admin-answer-value')?.textContent === 'Live'",
            20,
        )
        assert "Market data: Interrupted" not in _text(browser, "#admin-area-attention")
