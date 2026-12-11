"""The TradingView chart frame (display only).

Johanna embeds TradingView's free Advanced Chart widget (the documented iframe embed:
``https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js`` with a JSON
configuration) for visual technical analysis. Isolation rules:

* The widget never runs in Johanna's own origin. This module renders a small, data-free page
  (``GET /chart-frame``) that the Trading page loads from the OTHER loopback host name: Johanna
  open at http://127.0.0.1:PORT frames http://localhost:PORT/chart-frame and vice versa. The two
  are different origins, so TradingView's code cannot read Johanna's DOM, storage or cookies
  (the session cookie is HttpOnly, SameSite=Strict and host-only) and cannot script the parent.
  (An opaque-origin sandbox was tried first: the widget's own nested frame inherits the sandbox
  and renders blank, so origin isolation by host name is used instead.)
* The frame has its own Content-Security-Policy: scripts only from itself and
  s3.tradingview.com, frames only from the widget hosts the official script uses
  (www.tradingview-widget.com, fallback s.tradingview.com), ``connect-src 'none'`` (the frame
  document cannot make any request), ``form-action 'none'``, and ``frame-ancestors`` set to the
  exact Johanna origin that asked for it. Johanna's main CSP only gains ``frame-src`` for the two
  loopback host names; its ``script-src 'self'`` is unchanged.
* R-6 review hardening (2026-12-10): the frame's sandbox has no popup permission (a popup
  would open at the frame's origin, outside the sandbox, where the widget's script could
  script it), so the TradingView attribution link is shown in Johanna's own caption beside the
  frame. The page is refused unless the browser loads it as an iframe (``Sec-Fetch-Dest``), and
  the frame script refuses to load the widget when it is not framed.
* Only allowlisted symbols and intervals are accepted; everything else is a 400. The page
  carries no user, account or market data from Johanna.
* TradingView data is licensed for display only (TradingView Terms of Use, section 4: no
  "price referencing" and no use "in operations control or risk management programs"). No value
  from the chart is read by Johanna; the Risk Engine and the broker gateway use MT5 data only.
"""

from __future__ import annotations

import json
import re
from typing import Any

SCRIPT_URL = "https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js"
WIDGET_HOSTS = ("https://www.tradingview-widget.com", "https://s.tradingview.com")

# Johanna instrument -> TradingView reference symbol. Exness Standard Cent symbols (``c`` suffix)
# are not listed on TradingView; FX_IDC is the symbol TradingView's own EURUSD page charts.
# These are REFERENCE prices: they are not Exness bid/ask and never feed any calculation.
SYMBOLS: dict[str, dict[str, str]] = {
    "EURUSD": {"tradingview": "FX_IDC:EURUSD", "broker": "EURUSDc", "label": "EUR/USD"},
    "GBPUSD": {"tradingview": "FX_IDC:GBPUSD", "broker": "GBPUSDc", "label": "GBP/USD"},
    "USDJPY": {"tradingview": "FX_IDC:USDJPY", "broker": "USDJPYc", "label": "USD/JPY"},
}
# Johanna timeframe -> widget interval.
INTERVALS: dict[str, str] = {
    "M1": "1", "M5": "5", "M15": "15", "M30": "30", "H1": "60", "H4": "240", "D1": "D", "W1": "W",
}  # fmt: skip

LOOPBACK = ("127.0.0.1", "localhost")
_PARENT = re.compile(r"http://(127\.0\.0\.1|localhost):([0-9]{1,5})")


def csp(parent: str) -> str:
    return (
        "default-src 'none'; "
        "script-src 'self' https://s3.tradingview.com; "
        f"frame-src {' '.join(WIDGET_HOSTS)}; "
        # the widget script sizes its own iframe with inline styles; nothing of Johanna's is here
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'none'; font-src 'none'; object-src 'none'; "
        f"base-uri 'none'; form-action 'none'; frame-ancestors {parent}"
    )


def headers(parent: str) -> tuple[tuple[str, str], ...]:
    # No X-Frame-Options: it cannot name another origin; frame-ancestors does (exactly one).
    return (
        ("Cache-Control", "no-cache"),
        ("X-Content-Type-Options", "nosniff"),
        ("Content-Security-Policy", csp(parent)),
        ("Referrer-Policy", "no-referrer"),
    )


def frame_origin(host: str | None) -> str | None:
    """The one origin Johanna's page may frame: the other loopback name on the port this
    request came in on. None for any other host (the chart then shows its failure state)."""
    name, sep, port = str(host or "").rpartition(":")
    if not sep or name not in LOOPBACK or not port.isdigit() or not 0 < int(port) < 65536:
        return None
    other = LOOPBACK[1] if name == LOOPBACK[0] else LOOPBACK[0]
    return f"http://{other}:{int(port)}"


def check_parent(parent: str, host: str | None) -> str:
    """The Johanna origin that embeds the frame: the other loopback name on the same port."""
    match = _PARENT.fullmatch(str(parent or ""))
    if match is None:
        raise ChartFrameError(
            "the chart is available only when Johanna is opened at 127.0.0.1 or localhost"
        )
    name, port = match.groups()
    here, _, here_port = str(host or "").rpartition(":")
    if here not in LOOPBACK or here == name or here_port != port:
        raise ChartFrameError("the chart frame must be served from the other loopback host name")
    return parent


def check_destination(destination: str | None) -> None:
    """R-6 review (2026-12-10): the frame is only ever loaded as an iframe. A browser that states
    another destination (a top-level ``document``, where no sandbox applies) is refused. Clients
    that send no ``Sec-Fetch-Dest`` header are not refused here; the frame script itself also
    refuses to load the widget unless it is framed (web/chart/frame.js)."""
    if destination is not None and destination != "iframe":
        raise ChartFrameError("the chart frame can only be shown inside Johanna's chart")


class ChartFrameError(ValueError):
    """An instrument or interval outside the allowlist."""


def widget_config(symbol: str, timeframe: str) -> dict[str, Any]:
    """The documented widget options for one allowlisted instrument and timeframe."""
    text = str(symbol or "").strip()
    key = (text[:-1] if text.endswith("c") else text).upper()
    if key not in SYMBOLS:
        raise ChartFrameError(f"unsupported instrument; use one of {', '.join(SYMBOLS)}")
    if timeframe not in INTERVALS:
        raise ChartFrameError(f"unsupported timeframe; use one of {', '.join(INTERVALS)}")
    return {
        "autosize": True,
        "symbol": SYMBOLS[key]["tradingview"],
        "interval": INTERVALS[timeframe],
        "timezone": "Africa/Johannesburg",
        "theme": "dark",
        "style": "1",  # candlesticks
        "backgroundColor": "rgba(9, 11, 9, 1)",
        "locale": "en",
        "withdateranges": True,
        "hide_side_toolbar": False,  # the drawing tools
        "allow_symbol_change": False,  # Johanna's selector decides the instrument
        "save_image": False,  # would upload a snapshot to TradingView
        "calendar": False,
        "show_popup_button": False,
        "support_host": "https://www.tradingview.com",
    }


def render(symbol: str, timeframe: str, parent: str) -> str:
    config = json.dumps(widget_config(symbol, timeframe), separators=(",", ":"))
    # JSON inside a <script> element: "<" is escaped so the data can never close the element.
    data = config.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="referrer" content="no-referrer">
<title>Chart (TradingView)</title><link rel="stylesheet" href="/assets/chart/frame.css"></head>
<body><div class="tradingview-widget-container" id="tv-container">
<div class="tradingview-widget-container__widget" id="tv-widget"></div>
</div>
<script type="application/json" id="tv-config">{data}</script>
<script src="/assets/chart/frame.js" data-script="{SCRIPT_URL}" data-parent="{parent}"></script>
</body></html>
"""
