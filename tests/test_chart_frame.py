"""TradingView chart frame (display only): isolation, allowlists and data separation.

The chart is TradingView's free Advanced Chart widget, loaded by Johanna's own data-free page
``/chart-frame`` under the *other* loopback host name, so TradingView's code never runs in
Johanna's origin. These tests need no internet: they check what Johanna serves and what its
code is allowed to do, never TradingView itself.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from test_phase1_remediation import _config

from johanna.backend import chart_frame
from johanna.backend.api import _CSP, BackendAPI, _csp
from johanna.backend.application import JohannaApplication

ROOT = Path(__file__).resolve().parents[1] / "src" / "johanna"


def _get(api, path, host="localhost:8765", dest=None):
    response: dict = {}

    def start_response(status, headers):
        response["status"] = status
        response["headers"] = dict(headers)

    body = b"".join(
        api(
            {
                "PATH_INFO": path.split("?")[0],
                "QUERY_STRING": path.partition("?")[2],
                "REQUEST_METHOD": "GET",
                "HTTP_HOST": host,
                **({"HTTP_SEC_FETCH_DEST": dest} if dest is not None else {}),
            },
            start_response,
        )  # fmt: skip
    )
    return response, body.decode("utf-8")


@pytest.fixture
def api(tmp_path):
    return BackendAPI(JohannaApplication(_config(tmp_path)))


PARENT = "parent=http%3A%2F%2F127.0.0.1%3A8765"


def test_frame_is_served_with_its_own_narrow_policy(api) -> None:
    response, body = _get(api, f"/chart-frame?symbol=EURUSD&timeframe=H1&{PARENT}")
    assert response["status"] == "200 OK"
    headers = response["headers"]
    csp = headers["Content-Security-Policy"]
    assert "default-src 'none'" in csp
    assert "script-src 'self' https://s3.tradingview.com;" in csp
    assert "frame-src https://www.tradingview-widget.com https://s.tradingview.com;" in csp
    assert "connect-src 'none'" in csp and "form-action 'none'" in csp
    assert csp.endswith("frame-ancestors http://127.0.0.1:8765")  # exactly the asking origin
    assert "X-Frame-Options" not in headers  # cannot name another origin; CSP does
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["X-Content-Type-Options"] == "nosniff"
    # the page: the official embed script, no inline executable script; the attribution is the
    # caption link beside the frame (test_browser_trading_workspace), not a dead copy inside it
    assert (
        'data-script="https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js"'
        in body
    )
    assert "tradingview-widget-copyright" not in body
    scripts = re.findall(r"<script([^>]*)>", body)
    assert all("src=" in attrs or 'type="application/json"' in attrs for attrs in scripts)


def test_frame_configuration_uses_reference_symbols_and_documented_options(api) -> None:
    _, body = _get(api, f"/chart-frame?symbol=USDJPYc&timeframe=M15&{PARENT}")
    config = json.loads(re.search(r'id="tv-config">(.*?)</script>', body).group(1))
    assert config["symbol"] == "FX_IDC:USDJPY"  # a TradingView reference, not Exness USDJPYc
    assert config["interval"] == "15" and config["theme"] == "dark" and config["style"] == "1"
    assert config["hide_side_toolbar"] is False  # drawing tools available
    assert config["allow_symbol_change"] is False  # Johanna's selector decides
    assert config["save_image"] is False  # no snapshot upload to TradingView
    assert {s["broker"] for s in chart_frame.SYMBOLS.values()} == {"EURUSDc", "GBPUSDc", "USDJPYc"}


@pytest.mark.parametrize(
    "query",
    [
        f"symbol=XAUUSD&timeframe=H1&{PARENT}",  # not an allowlisted instrument
        f"symbol=EURUSD&timeframe=H2&{PARENT}",  # not an allowlisted timeframe
        f"symbol=%3Cscript%3E&timeframe=H1&{PARENT}",
        "symbol=EURUSD&timeframe=H1",  # no parent
        "symbol=EURUSD&timeframe=H1&parent=https%3A%2F%2Fattacker.example",
        "symbol=EURUSD&timeframe=H1&parent=http%3A%2F%2Flocalhost%3A8765",  # same host as frame
        "symbol=EURUSD&timeframe=H1&parent=http%3A%2F%2F127.0.0.1%3A9999",  # other port
    ],
)
def test_frame_refuses_anything_outside_the_allowlist(api, query) -> None:
    response, body = _get(api, f"/chart-frame?{query}")
    assert response["status"].startswith("400")
    assert json.loads(body)["error"] == "invalid_chart"


def test_frame_is_never_served_under_the_app_host_that_embeds_it(api) -> None:
    # Johanna at 127.0.0.1 frames localhost; the frame is refused on 127.0.0.1 itself.
    response, _ = _get(
        api, f"/chart-frame?symbol=EURUSD&timeframe=H1&{PARENT}", host="127.0.0.1:8765"
    )
    assert response["status"].startswith("400")
    response, _ = _get(
        api, "/chart-frame?symbol=EURUSD&timeframe=H1&parent=http%3A%2F%2Flocalhost%3A8765",
        host="127.0.0.1:8765",
    )  # fmt: skip
    assert response["status"] == "200 OK"


def test_main_policy_frames_only_its_own_chart_origin() -> None:
    """R-6 review (2026-12-10): the main policy frames exactly one origin, the other loopback
    name on Johanna's own port; never any local port, never a third party."""
    assert "script-src 'self';" in _CSP  # no third-party script in Johanna's own origin
    assert "connect-src 'self';" in _CSP and "frame-ancestors 'none'" in _CSP
    assert "tradingview" not in _CSP

    def frame_src(host):
        return re.search(r"frame-src ([^;]+)", _csp(host)).group(1).split()

    assert frame_src("127.0.0.1:8765") == ["http://localhost:8765"]
    assert frame_src("localhost:8765") == ["http://127.0.0.1:8765"]
    for host in (None, "", "example.com:8765", "127.0.0.1", "127.0.0.1:0", "127.0.0.1:99999",
                 "10.0.0.5:8765", "127.0.0.1:87a5"):  # fmt: skip
        assert frame_src(host) == ["'none'"], host
    assert "*" not in _csp("127.0.0.1:8765")


def test_the_served_page_carries_the_exact_frame_origin(api) -> None:
    response, _ = _get(api, "/", host="127.0.0.1:8765")
    assert response["status"] == "200 OK"
    policy = response["headers"]["Content-Security-Policy"]
    assert "frame-src http://localhost:8765" in policy and ":*" not in policy


def test_frame_page_is_public_but_data_free(tmp_path) -> None:
    """Served without a session (the other host has no cookie by design); it carries no user,
    account or market data."""
    from risk_fixtures import make_fake
    from test_browser_smoke import _serve

    with _serve(tmp_path, fake=make_fake()) as (url, _app):
        port = url.rstrip("/").rsplit(":", 1)[1]
        frame = f"http://localhost:{port}/chart-frame?symbol=EURUSD&timeframe=H1&parent=http%3A%2F%2F127.0.0.1%3A{port}"
        with urllib.request.urlopen(frame, timeout=10) as response:  # noqa: S310 - loopback
            body = response.read().decode("utf-8")
        assert "FX_IDC:EURUSD" in body
        for word in ("balance", "equity", "login", "csrf", "session", "account"):
            assert word not in body.lower()
        with pytest.raises(urllib.error.HTTPError) as refused:  # the API stays protected
            urllib.request.urlopen(
                f"http://localhost:{port}/api/workspace/risk/overview", timeout=10
            )  # noqa: S310
        assert refused.value.code in (401, 403)


def test_chart_data_never_reaches_risk_or_execution_code() -> None:
    """Data separation: no backend module but the frame renderer and the router knows the chart,
    and no frontend module but the chart component talks to the frame."""
    python = [
        p for p in ROOT.rglob("*.py") if "tradingview" in p.read_text(encoding="utf-8").lower()
    ]
    # the router, the permission rule (comments) and the frame renderer -- nothing in risk,
    # execution, intelligence or persistence
    assert sorted(p.name for p in python) == ["api.py", "chart_frame.py", "permissions.py"]
    for name in ("api.py", "auth/permissions.py"):  # mentioned in comments only
        lines = (ROOT / "backend" / name).read_text(encoding="utf-8").splitlines()
        mentions = [line.strip() for line in lines if "tradingview" in line.lower()]
        assert mentions and all(m.startswith(("#", '"""')) for m in mentions)
    js = [
        p for p in (ROOT / "web").rglob("*.js") if "johanna-chart" in p.read_text(encoding="utf-8")
    ]
    assert sorted(p.name for p in js) == ["frame.js", "tv_chart.js"]
    component = (ROOT / "web" / "shared" / "tv_chart.js").read_text(encoding="utf-8")
    # the message handler accepts only state words from our own frame and origin
    assert "event.source !== tv.frame.contentWindow || event.origin !== chartOrigin()" in component
    assert not re.search(r"data\.(bid|ask|price|close|open|high|low)", component)
    # the order ticket sends only what the trader typed; nothing from the chart component
    ticket = (ROOT / "web" / "trader" / "order_ticket.js").read_text(encoding="utf-8")
    body = re.search(r"function body\(\) \{(.*?)\n\}", ticket, re.S).group(1)
    assert "tv." not in body and "chart" not in body.lower()
    frame_js = (ROOT / "web" / "chart" / "frame.js").read_text(encoding="utf-8")
    assert re.search(
        r"postMessage\(\{ source: \"johanna-chart\", state, reason: reason \|\| null \},"
        r" parentOrigin\)",
        frame_js,
    )
    assert "fetch(" not in frame_js and "XMLHttpRequest" not in frame_js


def test_sandbox_never_allows_forms_or_top_navigation() -> None:
    component = (ROOT / "web" / "shared" / "tv_chart.js").read_text(encoding="utf-8")
    sandbox = re.search(r'TV_SANDBOX = "([^"]+)"', component).group(1).split()
    # R-6 review (2026-12-10): tightened -- no popups (a popup would escape the sandbox at the
    # frame's origin); the attribution link lives in Johanna's own caption instead.
    assert set(sandbox) == {"allow-scripts", "allow-same-origin"}
    assert 'href="https://www.tradingview.com/"' in component and "noopener" in component


@pytest.mark.parametrize(("dest", "ok"), [("iframe", True), (None, True), ("document", False),
                                          ("script", False), ("embed", False)])  # fmt: skip
def test_frame_is_refused_unless_the_browser_loads_it_as_an_iframe(api, dest, ok) -> None:
    """R-6 review (2026-12-10): opened as a page of its own no sandbox applies, so a browser
    that states any destination other than an iframe is refused."""
    response, body = _get(api, f"/chart-frame?symbol=EURUSD&timeframe=H1&{PARENT}", dest=dest)
    if ok:
        assert response["status"] == "200 OK"
    else:
        assert response["status"].startswith("400")
        assert json.loads(body)["error"] == "invalid_chart"


def test_frame_script_refuses_to_run_the_widget_when_not_framed() -> None:
    frame_js = (ROOT / "web" / "chart" / "frame.js").read_text(encoding="utf-8")
    guard = frame_js.index("window.top === window.self")
    assert guard < frame_js.index('document.createElement("script")')
