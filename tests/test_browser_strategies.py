"""Four-strategy frontend: the strategy annotation filter (separate from, and never changing,
the existing Annotations tickboxes), the strategy evidence layer and the four-strategy panel.

Real headless browser against the real backend (FakeMT5 chart data; the analysis service
replaced by a stub returning real envelopes rebased onto the chart's candles, with a
strategies block whose annotations reference those candles -- test data only).
"""

from __future__ import annotations

import copy
import json

import pytest
from browser_harness import Browser
from fake_mt5 import FakeMT5
from test_browser_analysis import BROWSER, ENVELOPES, StubAnalysis, _ready
from test_browser_overlay import _chart, _enable, rebased
from test_browser_smoke import _serve

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(BROWSER is None, reason="no Chromium-family browser installed"),
]

KEYS_JS = (
    "[...document.querySelectorAll('[data-annotation-key]')]"
    ".map(b => [b.dataset.annotationKey, b.checked])"
)
STORED_JS = "window.localStorage.getItem('johanna.chart.annotationPreferences.v1')"


@pytest.fixture(scope="module")
def browser():
    instance = Browser(BROWSER)
    yield instance
    instance.close()


@pytest.fixture
def page(browser):
    browser.set_viewport(1600, 1000)
    browser.evaluate("(() => { try { localStorage.clear(); } catch (e) {} })()")
    return browser


@pytest.fixture
def served(tmp_path):
    stub = StubAnalysis(ENVELOPES["R7"])
    with _serve(tmp_path, fake=FakeMT5()) as (url, app):
        app.market_analysis = stub
        yield url, app, stub


def with_strategies(env: dict, chart: dict) -> dict:
    """Attach strategy annotations that reference the chart's own closed candles."""
    env = copy.deepcopy(env)
    closed = [b for b in chart["bars"] if b["complete"] is True]
    last = closed[-1]
    price = last["c"]
    block = env["strategies"]
    suite = block["suite"]
    suite["as_of_utc"] = env["result"]["as_of_utc"]
    for result in suite["results"].values():
        result["as_of_utc"] = env["result"]["as_of_utc"]
    res = suite["results"]
    res["trend_continuation"]["annotations"] = [
        {
            "strategies": ["trend_continuation"],
            "scope": "strategy",
            "kind": "line",
            "label": "structure reference (L_last)",
            "price": closed[-9]["l"],
            "from_t": closed[-9]["t"],
            "role": "structure_reference",
        },
    ]
    res["breakout_retest"]["annotations"] = [
        {
            "strategies": ["breakout_retest"],
            "scope": "strategy",
            "kind": "zone",
            "label": "broken resistance",
            "low": price - 0.0006,
            "high": price - 0.0004,
            "from_t": closed[-20]["t"],
            "role": "broken_level",
        },
        {
            "strategies": ["breakout_retest"],
            "scope": "strategy",
            "kind": "marker",
            "label": "break",
            "t": closed[-4]["t"],
            "price": closed[-4]["c"],
            "role": "break",
        },
    ]
    res["range_reversal"]["annotations"] = [
        {
            "strategies": ["range_reversal"],
            "scope": "strategy",
            "kind": "zone",
            "label": "range support",
            "low": price - 0.0003,
            "high": price - 0.0001,
            "role": "range_boundary",
        },
    ]
    res["liquidity_sweep_reversal"]["annotations"] = [
        {
            "strategies": ["liquidity_sweep_reversal"],
            "scope": "strategy",
            "kind": "marker",
            "label": "sweep extreme",
            "t": closed[-2]["t"],
            "price": closed[-2]["h"],
            "role": "sweep",
        },
        {
            "strategies": ["liquidity_sweep_reversal"],
            "scope": "strategy",
            "kind": "marker",
            "label": "off chart",
            "t": "2001-01-01T00:00:00Z",
            "price": price,
            "role": "sweep",
        },
    ]
    return env


_SEQ = iter(range(1, 10**6))


def show(page, stub, env, mode="current"):
    env = copy.deepcopy(env)
    marker = f"strategy-test-{next(_SEQ)}"
    for holder in (env["snapshot"], env["result"]["inputs"], env["window_validation"]):
        holder["snapshot_id"] = marker
    if isinstance(env.get("strategies"), dict) and env["strategies"].get("suite"):
        env["strategies"]["suite"]["snapshot_id"] = marker
    stub.envelope = env
    page.evaluate("livePolling.analysis.now()")
    page.wait_for(
        f"state.analysis?.snapshot?.snapshot_id === {json.dumps(marker)}"
        f" && overlayState().last?.mode === {json.dumps(mode)}",
        timeout=10,
    )
    return page.evaluate("overlayState()")


def kinds(state) -> set[str]:
    return {a["kind"] for a in (state["last"] or {}).get("annotations", [])}


def select(page, value) -> dict:
    page.evaluate(
        "(v => { const s = document.querySelector('[data-strategy-filter]'); s.value = v;"
        " s.dispatchEvent(new Event('change', { bubbles: true })); })"
        f"({json.dumps(value)})"
    )
    page.wait_for(f"overlayState().last?.strategyFilter === {json.dumps(value)}")
    return page.evaluate("overlayState()")


def setup(page, served, env_name="R7"):
    url, _, stub = served
    _ready(page, url)
    _enable(page)
    env = with_strategies(rebased(env_name, _chart(page)), _chart(page))
    return stub, env, show(page, stub, env)


def test_filter_defaults_to_all_and_shows_everything(page, served) -> None:
    _, _, state = setup(page, served)
    assert page.evaluate("document.querySelector('[data-strategy-filter]').value") == "all"
    assert state["last"]["strategyFilter"] == "all" and state["last"]["filteredLayers"] == []
    drawn = kinds(state)
    assert {"ema", "zone", "pivot", "pullback", "check"} <= drawn  # existing layers unchanged
    assert {"strategy_line", "strategy_zone", "strategy_marker"} <= drawn
    owners = {
        s
        for a in state["last"]["annotations"]
        if a["kind"].startswith("strategy_")
        for s in a["strategies"]
    }
    assert owners == {
        "trend_continuation",
        "breakout_retest",
        "range_reversal",
        "liquidity_sweep_reversal",
    }


def test_strategy_filter_never_changes_the_tickboxes(page, served) -> None:
    setup(page, served)
    page.evaluate("document.querySelector('[data-annotation-menu]').click()")
    boxes, stored = page.evaluate(KEYS_JS), page.evaluate(STORED_JS)
    for value in ("range_reversal", "trend_continuation", "liquidity_sweep_reversal", "all"):
        select(page, value)
        assert page.evaluate(KEYS_JS) == boxes, value
        assert page.evaluate(STORED_JS) == stored, value


def test_selecting_a_strategy_filters_by_association(page, served) -> None:
    _, _, all_state = setup(page, served)
    rr = select(page, "range_reversal")
    drawn = kinds(rr)
    assert not drawn & {"ema", "ema_line", "pullback", "check", "check_outline", "pivot"}
    assert "zone" in drawn and "endpoint" in drawn  # shared structure and market context
    owners = {
        s
        for a in rr["last"]["annotations"]
        if a["kind"].startswith("strategy_")
        for s in a["strategies"]
    }
    assert owners == {"range_reversal"}
    assert "ema20" in rr["last"]["filteredLayers"] and rr["last"]["hiddenLayers"] == []
    tc = select(page, "trend_continuation")
    assert {"ema", "pullback", "check"} <= kinds(tc)
    back = select(page, "all")
    assert kinds(back) == kinds(all_state)  # "All strategies" restores the combined view


def test_an_unchecked_tickbox_stays_hidden_under_every_filter(page, served) -> None:
    setup(page, served)
    page.evaluate("document.querySelector('[data-annotation-menu]').click()")
    page.evaluate("document.querySelector('[data-annotation-key=\"ema20\"]').click()")
    page.wait_for("overlayState().last?.hiddenLayers.includes('ema20')")
    for value in ("trend_continuation", "all"):
        state = select(page, value)
        assert not [a for a in state["last"]["annotations"] if a.get("name") == "EMA20"]
        assert "ema20" in state["last"]["hiddenLayers"]
    assert (
        page.evaluate("document.querySelector('[data-annotation-key=\"ema20\"]').checked") is False
    )


def test_invalid_strategy_annotations_are_skipped_not_drawn(page, served) -> None:
    _, _, state = setup(page, served)
    skipped = [s for s in state["last"]["skipped"] if s["kind"] == "strategy_annotation"]
    assert skipped and "off chart" in skipped[0]["name"]


def test_a_suite_from_another_snapshot_draws_nothing(page, served) -> None:
    stub, env, _ = setup(page, served)
    bad = copy.deepcopy(env)
    state = show_mismatched(page, stub, bad)
    assert not [a for a in state["last"]["annotations"] if a["kind"].startswith("strategy_")]
    assert any(s["kind"] == "strategies" for s in state["last"]["skipped"])


def show_mismatched(page, stub, env):
    env = copy.deepcopy(env)
    marker = f"strategy-test-{next(_SEQ)}"
    for holder in (env["snapshot"], env["result"]["inputs"], env["window_validation"]):
        holder["snapshot_id"] = marker
    env["strategies"]["suite"]["snapshot_id"] = "another-snapshot"
    stub.envelope = env
    page.evaluate("livePolling.analysis.now()")
    page.wait_for(f"state.analysis?.snapshot?.snapshot_id === {json.dumps(marker)}")
    page.wait_for(f"overlayState().last?.snapshotId === {json.dumps(marker)}")
    return page.evaluate("overlayState()")


def test_an_envelope_without_a_suite_is_handled_gracefully(page, served) -> None:
    stub, env, _ = setup(page, served)
    old = copy.deepcopy(env)
    del old["strategies"]
    state = show(page, stub, old)
    assert not [a for a in state["last"]["annotations"] if a["kind"].startswith("strategy_")]
    assert not any(s["kind"] == "strategies" for s in state["last"]["skipped"])
    assert select(page, "breakout_retest")["last"]["strategyFilter"] == "breakout_retest"


def test_the_four_strategy_panel_shows_independent_results(page, served) -> None:
    stub, env, _ = setup(page, served)
    page.wait_for(
        "document.querySelectorAll('#analysis-full-body [data-strategy-card]').length === 4"
    )
    statuses = page.evaluate(
        "[...document.querySelectorAll('#analysis-full-body [data-strategy-card]')]"
        ".map(c => [c.dataset.strategyCard,"
        " c.querySelector('[data-strategy-status]').dataset.strategyStatus])"
    )
    assert [s[0] for s in statuses] == [
        "trend_continuation",
        "breakout_retest",
        "range_reversal",
        "liquidity_sweep_reversal",
    ]
    text = page.evaluate("document.querySelector('#strategies-section').innerText")
    assert "does not replace the individual results" in text
    assert "Coordinated assessment" in text and "provisional, unvalidated" in text
    for token in ("undefined", "NaN", "[object Object]"):
        assert token not in text
