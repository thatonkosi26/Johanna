"""Passive CDP network-failure diagnostics in the browser harness (synthetic CDP, no browser).

A scripted WebSocket stands in for the single CDP connection: each command gets its reply,
preceded by whatever events the scenario queues. Nothing here reproduces a real browser
failure; the events are synthetic and only exercise the harness's reporting.
"""

from __future__ import annotations

import json
from collections import deque

import pytest
from browser_harness import Browser


class ScriptedCDP:
    """Replies to CDP commands; ``events[method]`` are delivered before that command's reply."""

    def __init__(self, *, loader_id: str | None = "L-new", evaluate=None) -> None:
        self.loader_id = loader_id
        self.evaluate = evaluate or (lambda expression: True)
        self.events: dict[str, list[dict]] = {}
        self.sent: list[dict] = []
        self._inbox: deque[str] = deque()

    def send(self, text: str, opcode: int = 0x1) -> None:
        message = json.loads(text)
        self.sent.append(message)
        for event in self.events.pop(message["method"], []):
            self._inbox.append(json.dumps(event))
        result: dict = {}
        if message["method"] == "Page.navigate":
            result = {"frameId": "F1"}
            if self.loader_id is not None:
                result["loaderId"] = self.loader_id
        elif message["method"] == "Runtime.evaluate":
            value = self.evaluate(message["params"]["expression"])
            result = {"result": {"type": type(value).__name__, "value": value}}
        self._inbox.append(json.dumps({"id": message["id"], "result": result}))

    def recv(self) -> str:
        return self._inbox.popleft()

    def close(self) -> None:
        pass


def _browser(cdp: ScriptedCDP) -> Browser:
    browser = Browser.__new__(Browser)  # no process: only the CDP layer is exercised
    browser._init_network_diagnostics()
    browser._ws = cdp
    browser._next_id = 0
    return browser


def _sent(url: str, request_id: str, loader: str | None = "L-new", **extra) -> dict:
    params = {"requestId": request_id, "request": {"url": url}, **extra}
    if loader is not None:
        params["loaderId"] = loader
    return {"method": "Network.requestWillBeSent", "params": params}


def _failed(request_id: str | None, error: str | None = "net::ERR_NO_BUFFER_SPACE", **p) -> dict:
    params = {"requestId": request_id, "errorText": error, **p}
    return {"method": "Network.loadingFailed", "params": {k: v for k, v in params.items() if v}}


def _heading_never_renders(expression: str):
    return "readyState" in expression  # page "complete", heading never present


def _timeout_message(browser: Browser) -> str:
    with pytest.raises(AssertionError) as raised:
        browser.wait_for("document.querySelector('.page-heading h1')", timeout=0.2)
    return str(raised.value)


def test_loading_failed_is_captured_and_associated_with_its_url() -> None:
    cdp = ScriptedCDP(evaluate=_heading_never_renders)
    url = "http://127.0.0.1:5000/assets/modules/evidence.js"
    cdp.events["Page.navigate"] = [
        _sent(url, "R1"),
        _failed("R1", type="Script", canceled=False, timestamp=123.5),
    ]
    browser = _browser(cdp)
    browser.open("http://127.0.0.1:5000/#overview")

    [failure] = browser.network_failures()
    assert failure["request_id"] == "R1"
    assert failure["url"] == url
    assert failure["error"] == "net::ERR_NO_BUFFER_SPACE"
    assert failure["type"] == "Script"
    assert failure["timestamp"] == 123.5
    assert failure["after_navigation_s"] is not None


def test_error_text_and_url_appear_in_the_timeout_diagnostic() -> None:
    cdp = ScriptedCDP(evaluate=_heading_never_renders)
    url = "http://127.0.0.1:5000/assets/modules/evidence.js"
    cdp.events["Page.navigate"] = [_sent(url, "R1"), _failed("R1", type="Script")]
    browser = _browser(cdp)
    browser.open("http://127.0.0.1:5000/#overview")

    message = _timeout_message(browser)
    # The existing first line is unchanged; the diagnostic follows it.
    assert message.splitlines()[0] == (
        "Timed out waiting for: document.querySelector('.page-heading h1') (last=False)"
    )
    assert "1 failed request(s) for http://127.0.0.1:5000/#overview" in message
    assert f"net::ERR_NO_BUFFER_SPACE {url}" in message
    assert "type=Script" in message and "requestId=R1" in message


def test_multiple_failed_requests_are_all_reported_in_order() -> None:
    cdp = ScriptedCDP(evaluate=_heading_never_renders)
    cdp.events["Page.navigate"] = [
        _sent("http://h/assets/app.js", "A"),
        _sent("http://h/assets/modules/panels.js", "B"),
        _sent("http://h/api/market/quotes", "C"),
        _failed("B"),
        _failed("C", error="net::ERR_CONNECTION_REFUSED", type="Fetch"),
    ]
    browser = _browser(cdp)
    browser.open("http://h/#charts")

    assert [f["url"] for f in browser.network_failures()] == [
        "http://h/assets/modules/panels.js",
        "http://h/api/market/quotes",
    ]
    message = _timeout_message(browser)
    assert "2 failed request(s)" in message
    lines = message.splitlines()
    first = next(i for i, line in enumerate(lines) if "panels.js" in line)
    second = next(i for i, line in enumerate(lines) if "quotes" in line)
    assert first < second
    assert "net::ERR_CONNECTION_REFUSED http://h/api/market/quotes" in message


def test_report_is_capped_and_says_how_many_more() -> None:
    cdp = ScriptedCDP(evaluate=_heading_never_renders)
    events = []
    for index in range(13):
        events += [_sent(f"http://h/m{index}.js", f"R{index}"), _failed(f"R{index}")]
    cdp.events["Page.navigate"] = events
    browser = _browser(cdp)
    browser.open("http://h/")

    message = _timeout_message(browser)
    assert "13 failed request(s)" in message
    assert "... 3 more" in message
    assert "m9.js" in message and "m10.js" not in message


def test_missing_optional_fields_do_not_break_reporting() -> None:
    cdp = ScriptedCDP(evaluate=_heading_never_renders)
    cdp.events["Page.navigate"] = [
        {"method": "Network.requestWillBeSent", "params": {"requestId": "X"}},  # no request
        {"method": "Network.requestWillBeSent", "params": {}},  # no requestId
        {"method": "Network.loadingFailed", "params": {"requestId": "X"}},  # no errorText
        {"method": "Network.loadingFailed", "params": {}},  # nothing at all
        {"method": "Network.loadingFailed"},  # no params
        {"method": "Network.loadingFailed", "params": None},
        {"method": "Network.loadingFailed", "params": {"requestId": "unknown-id"}},
    ]
    browser = _browser(cdp)
    browser.open("http://h/")

    message = _timeout_message(browser)
    assert "failed request(s)" in message
    assert "<no errorText>" in message and "<url unknown>" in message


def test_malformed_events_are_ignored_and_never_raise() -> None:
    browser = _browser(ScriptedCDP())
    for bad in ({"method": "Network.loadingFailed", "params": "oops"}, {"method": 7}):
        browser._observe_event(bad)  # must not raise
    assert isinstance(browser.network_diagnostic(), str)


def test_timeout_without_network_failures_still_gives_the_normal_diagnostic() -> None:
    cdp = ScriptedCDP(evaluate=_heading_never_renders)
    cdp.events["Page.navigate"] = [_sent("http://h/assets/app.js", "A")]  # loads fine
    browser = _browser(cdp)
    browser.open("http://h/#overview")

    message = _timeout_message(browser)
    assert message.splitlines()[0] == (
        "Timed out waiting for: document.querySelector('.page-heading h1') (last=False)"
    )
    assert "network: no failed requests observed for http://h/#overview" in message


def test_a_previous_pages_late_failures_are_not_attributed_to_the_new_navigation() -> None:
    cdp = ScriptedCDP(evaluate=_heading_never_renders, loader_id="L-new")
    cdp.events["Page.navigate"] = [
        _sent("http://old/api/market/quotes", "OLD", loader="L-old"),
        _failed("OLD", error="net::ERR_SOCKET_NOT_CONNECTED"),
        _sent("http://new/assets/app.js", "NEW", loader="L-new"),
        _failed("NEW"),
    ]
    browser = _browser(cdp)
    browser.open("http://new/")

    assert [f["request_id"] for f in browser.network_failures()] == ["NEW"]
    assert "ERR_SOCKET_NOT_CONNECTED" not in _timeout_message(browser)


def test_each_navigation_starts_with_a_clean_failure_record() -> None:
    cdp = ScriptedCDP(evaluate=_heading_never_renders)
    cdp.events["Page.navigate"] = [_sent("http://h/a.js", "A"), _failed("A")]
    browser = _browser(cdp)
    browser.open("http://h/one")
    assert len(browser.network_failures()) == 1

    cdp.loader_id = "L-second"
    browser.open("http://h/two")
    assert browser.network_failures() == []
    assert "no failed requests observed for http://h/two" in _timeout_message(browser)


def test_without_a_loader_id_failures_after_navigation_are_reported() -> None:
    cdp = ScriptedCDP(evaluate=_heading_never_renders, loader_id=None)
    cdp.events["Page.navigate"] = [_sent("http://h/a.js", "A", loader=None), _failed("A")]
    browser = _browser(cdp)
    browser.open("http://h/")
    assert [f["request_id"] for f in browser.network_failures()] == ["A"]


def test_successful_navigation_and_selector_detection_are_unaffected() -> None:
    cdp = ScriptedCDP(evaluate=lambda expression: True)
    cdp.events["Page.navigate"] = [_sent("http://h/assets/app.js", "A")]
    browser = _browser(cdp)
    browser.open("http://h/#overview")
    assert browser.wait_for("document.querySelector('.page-heading h1')") is True
    methods = [m["method"] for m in cdp.sent]
    assert methods.count("Page.navigate") == 1  # no reload or retry
    assert "Page.reload" not in methods


def test_a_failure_does_not_change_wait_success_or_add_a_reload() -> None:
    """A network failure is reported only; if the selector still appears, the wait succeeds."""
    cdp = ScriptedCDP(evaluate=lambda expression: True)
    cdp.events["Page.navigate"] = [_sent("http://h/x.js", "X"), _failed("X")]
    browser = _browser(cdp)
    browser.open("http://h/")
    assert browser.wait_for("document.querySelector('.page-heading h1')") is True
    assert [m["method"] for m in cdp.sent].count("Page.navigate") == 1


def test_wait_for_keeps_its_default_ten_second_timeout() -> None:
    import inspect

    assert inspect.signature(Browser.wait_for).parameters["timeout"].default == 10.0


def test_command_errors_still_propagate_unchanged() -> None:
    class Failing(ScriptedCDP):
        def send(self, text: str, opcode: int = 0x1) -> None:
            message = json.loads(text)
            self._inbox.append(json.dumps(_failed("Z")))
            self._inbox.append(json.dumps({"id": message["id"], "error": {"message": "boom"}}))

    browser = _browser(Failing())
    with pytest.raises(RuntimeError, match="Page.navigate failed"):
        browser.open("http://h/")
