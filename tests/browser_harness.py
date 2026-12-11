"""Dependency-free headless browser driver for smoke tests (test-only code).

Drives an installed Chromium-family browser (Edge or Chrome) through the Chrome DevTools
Protocol using a minimal standard-library WebSocket client. No Playwright/Selenium.

Browser discovery: ``JOHANNA_BROWSER`` (path to an executable), then common Windows install
locations, then ``google-chrome``/``chromium``/``microsoft-edge`` on PATH. When none is
found, ``find_browser()`` returns ``None`` and the browser tests are skipped.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import weakref
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

_WINDOWS_CANDIDATES = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)
# GitHub's Ubuntu 24.04 runners restrict unprivileged user namespaces (AppArmor), so Chrome
# cannot start its sandbox there and exits before DevTools is reachable. On Linux CI only, the
# test browser runs unsandboxed and without /dev/shm (small in containers). It only ever loads
# the local test server; Windows and local runs are unchanged.
_LINUX_CI_FLAGS = (
    ("--no-sandbox", "--disable-dev-shm-usage")
    if sys.platform.startswith("linux") and os.environ.get("CI")
    else ()
)
_PATH_CANDIDATES = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "microsoft-edge",
    "msedge",
    "chrome",
)


def find_browser() -> str | None:
    configured = os.environ.get("JOHANNA_BROWSER")
    if configured:
        return configured if Path(configured).is_file() else None
    for candidate in _WINDOWS_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    for name in _PATH_CANDIDATES:
        found = shutil.which(name)
        if found:
            return found
    return None


class _WebSocket:
    """Just enough RFC 6455 for one CDP connection: masked text frames out, frames in."""

    def __init__(self, url: str, timeout: float = 30.0) -> None:
        parts = urlsplit(url)
        self._sock = socket.create_connection((parts.hostname, parts.port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            f"GET {parts.path} HTTP/1.1\r\nHost: {parts.hostname}:{parts.port}\r\n"
            f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self._sock.sendall(request.encode())
        response = b""
        while b"\r\n\r\n" not in response:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket handshake closed")
            response += chunk
        header, _, self._buffer = response.partition(b"\r\n\r\n")
        if b" 101 " not in header.split(b"\r\n", 1)[0]:
            raise ConnectionError(f"WebSocket handshake failed: {header[:120]!r}")

    def _exact(self, size: int) -> bytes:
        while len(self._buffer) < size:
            chunk = self._sock.recv(max(65536, size - len(self._buffer)))
            if not chunk:
                raise ConnectionError("WebSocket closed")
            self._buffer += chunk
        data, self._buffer = self._buffer[:size], self._buffer[size:]
        return data

    def send(self, text: str, opcode: int = 0x1) -> None:
        payload = text.encode() if isinstance(text, str) else text
        header = bytearray([0x80 | opcode])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header += bytes([0x80 | 126]) + struct.pack("!H", length)
        else:
            header += bytes([0x80 | 127]) + struct.pack("!Q", length)
        mask = os.urandom(4)
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        self._sock.sendall(bytes(header) + mask + masked)

    def recv(self) -> str:
        message = b""
        while True:
            first, second = self._exact(2)
            opcode, fin = first & 0x0F, first & 0x80
            length = second & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._exact(8))[0]
            mask = self._exact(4) if second & 0x80 else None
            payload = self._exact(length)
            if mask:
                payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
            if opcode == 0x9:  # ping
                self.send(payload, opcode=0xA)
                continue
            if opcode == 0x8:
                raise ConnectionError("WebSocket closed by browser")
            if opcode in (0x0, 0x1, 0x2):
                message += payload
                if fin:
                    return message.decode()

    def close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass


def _read_devtools_port(port_file: Path) -> int | None:
    """The DevTools port from Chrome's ``DevToolsActivePort`` file, or ``None`` while the file
    is missing, still locked by Chrome (``PermissionError`` on Windows) or not fully written."""
    try:
        text = port_file.read_text()
    except (FileNotFoundError, PermissionError):
        return None
    first = text.split()[0] if text.split() else ""
    return int(first) if first.isdigit() and int(first) > 0 else None


_MAX_TRACKED_REQUESTS = 2000
_MAX_REPORTED_FAILURES = 10
_MAX_TRACKED_FAILURES = 200


# D1 browser-failure policy: the live harness browsers, so a failed test's network evidence can
# be recorded (``browser_failure_policy``). Weak references: registration never keeps a browser
# alive and changes nothing about how it runs.
_LIVE: weakref.WeakSet[Browser] = weakref.WeakSet()


def live_browsers() -> list[Browser]:
    return list(_LIVE)


class Browser:
    """One headless browser with one page, controlled synchronously over CDP.

    Network diagnostics (passive): the CDP ``Network`` domain is enabled, and the events that
    already arrive on the single CDP connection (``send`` reads past them while waiting for its
    reply) are inspected before being discarded. ``Network.requestWillBeSent`` maps request IDs
    to URLs; ``Network.loadingFailed`` is recorded per navigation, matched by the ``loaderId``
    that ``Page.navigate`` returns, so a previous page's late requests are not attributed to the
    new one. A ``wait_for`` timeout appends these failures (or "none observed") to its message.
    Nothing is retried, reloaded or reclassified, and no timeout changes."""

    def __init__(self, executable: str) -> None:
        self._init_network_diagnostics()
        _LIVE.add(self)
        self._profile = tempfile.mkdtemp(prefix="johanna-browser-")
        self._process = subprocess.Popen(
            [
                executable,
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-extensions",
                # Current Chromium builds reject the harness's local CDP WebSocket origin
                # unless it is explicitly allowed. This enables the test driver only; it
                # does not disable browser security or alter application requests.
                "--remote-allow-origins=*",
                "--remote-debugging-port=0",
                f"--user-data-dir={self._profile}",
                *_LINUX_CI_FLAGS,
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        port_file = Path(self._profile) / "DevToolsActivePort"
        deadline = time.monotonic() + 30
        # Chrome creates the file before it has finished writing it and, on Windows, may still
        # hold it open exclusively: a locked or incomplete file counts as "not ready yet". The
        # same 30 s deadline and 50 ms interval bound the wait; any other failure is raised.
        port = None
        while port is None:
            port = _read_devtools_port(port_file)
            if port is not None:
                break
            if time.monotonic() > deadline or self._process.poll() is not None:
                self.close()
                raise RuntimeError("Browser did not expose a DevTools port")
            time.sleep(0.05)
        targets: list[dict[str, Any]] = []
        while not targets:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10) as r:
                targets = [t for t in json.loads(r.read()) if t.get("type") == "page"]
            if not targets and time.monotonic() > deadline:
                raise RuntimeError("Browser has no page target")
        self._ws = _WebSocket(targets[0]["webSocketDebuggerUrl"])
        self._next_id = 0
        self.send("Page.enable")
        self.send("Runtime.enable")
        self.send("Network.enable")
        self.set_viewport(1600, 1000)

    # ---- passive network diagnostics -----------------------------------------------------
    def _init_network_diagnostics(self) -> None:
        self._request_urls: dict[str, str] = {}
        self._request_loaders: dict[str, str] = {}
        self._network_failures: list[dict[str, Any]] = []
        self._transport_errors: list[dict[str, Any]] = []
        self._navigation: dict[str, Any] | None = None

    def _observe_event(self, message: dict[str, Any]) -> None:
        """Record network events; never raises, so it cannot change any test's outcome."""
        try:
            method = message.get("method")
            params = message.get("params") or {}
            if method == "Network.requestWillBeSent":
                request_id = params.get("requestId")
                if request_id is None:
                    return
                if len(self._request_urls) >= _MAX_TRACKED_REQUESTS:
                    oldest = next(iter(self._request_urls))
                    self._request_urls.pop(oldest, None)
                    self._request_loaders.pop(oldest, None)
                self._request_urls[request_id] = (params.get("request") or {}).get("url")
                if params.get("loaderId"):
                    self._request_loaders[request_id] = params["loaderId"]
            elif method == "Network.loadingFailed":
                request_id = params.get("requestId")
                started = (self._navigation or {}).get("started")
                self._network_failures.append(
                    {
                        "request_id": request_id,
                        "url": self._request_urls.get(request_id),
                        "loader_id": self._request_loaders.get(request_id),
                        "error": params.get("errorText"),
                        "type": params.get("type"),
                        "canceled": params.get("canceled"),
                        "timestamp": params.get("timestamp"),
                        "after_navigation_s": (
                            round(time.monotonic() - started, 3) if started else None
                        ),
                        "monotonic": time.monotonic(),
                    }
                )
                del self._network_failures[:-_MAX_TRACKED_FAILURES]
        except Exception:  # noqa: BLE001 - diagnostics must never alter test behaviour
            pass

    def network_failures(self) -> list[dict[str, Any]]:
        """Failed requests of the current navigation (all failures when its loader is unknown)."""
        loader = (self._navigation or {}).get("loader_id")
        if self._navigation is None:
            return list(self._network_failures)
        if loader is None:
            return [f for f in self._network_failures if f["after_navigation_s"] is not None]
        return [
            f
            for f in self._network_failures
            if f.get("loader_id") == loader
            or (f.get("loader_id") is None and f["after_navigation_s"] is not None)
        ]

    def network_failures_since(self, since: float) -> list[dict[str, Any]]:
        """Every recorded failed request observed at or after ``since`` (``time.monotonic``),
        whatever navigation it belongs to (D1 policy: evidence from one test's run window)."""
        return [f for f in self._network_failures if f.get("monotonic", -1.0) >= since]

    def transport_errors_since(self, since: float) -> list[dict[str, Any]]:
        """Socket errors raised on this harness's own DevTools connection at or after
        ``since``, recorded where they were caught (structured: exception type, errno)."""
        return [e for e in self._transport_errors if e["monotonic"] >= since]

    def _record_transport_error(self, method: str, exc: OSError) -> None:
        try:
            self._transport_errors.append(
                {
                    "exception": type(exc).__name__,
                    "errno": exc.errno,
                    "winerror": getattr(exc, "winerror", None),
                    "cdp_method": method,
                    "monotonic": time.monotonic(),
                }
            )
            del self._transport_errors[:-_MAX_TRACKED_FAILURES]
        except Exception:  # noqa: BLE001 - diagnostics must never alter test behaviour
            pass

    def network_diagnostic(self) -> str:
        nav = self._navigation or {}
        where = f" for {nav['url']}" if nav.get("url") else ""
        failures = self.network_failures()
        lines = []
        if nav.get("error"):
            lines.append(f"  navigation error: {nav['error']}")
        if not failures:
            lines.append(f"  network: no failed requests observed{where}")
            return "\n".join(lines)
        lines.append(f"  network: {len(failures)} failed request(s){where}:")
        for failure in failures[:_MAX_REPORTED_FAILURES]:
            extras = [
                f"type={failure['type']}" if failure.get("type") else None,
                f"+{failure['after_navigation_s']}s"
                if failure.get("after_navigation_s") is not None
                else None,
                "canceled" if failure.get("canceled") else None,
                f"requestId={failure['request_id']}" if failure.get("request_id") else None,
            ]
            detail = ", ".join(e for e in extras if e)
            lines.append(
                f"    {failure.get('error') or '<no errorText>'} "
                f"{failure.get('url') or '<url unknown>'}" + (f" ({detail})" if detail else "")
            )
        if len(failures) > _MAX_REPORTED_FAILURES:
            lines.append(f"    ... {len(failures) - _MAX_REPORTED_FAILURES} more")
        return "\n".join(lines)

    def send(self, method: str, **params: Any) -> dict[str, Any]:
        self._next_id += 1
        message_id = self._next_id
        try:
            self._ws.send(json.dumps({"id": message_id, "method": method, "params": params}))
        except OSError as exc:  # recorded, then re-raised unchanged
            self._record_transport_error(method, exc)
            raise
        while True:
            try:
                raw = self._ws.recv()
            except OSError as exc:  # recorded, then re-raised unchanged
                self._record_transport_error(method, exc)
                raise
            message = json.loads(raw)
            if message.get("id") == message_id:
                if "error" in message:
                    raise RuntimeError(f"{method} failed: {message['error']}")
                return message.get("result", {})
            if "method" in message:
                self._observe_event(message)

    def evaluate(self, expression: str) -> Any:
        result = self.send(
            "Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True
        )
        if "exceptionDetails" in result:
            raise RuntimeError(f"JS error: {result['exceptionDetails'].get('text')}: {expression}")
        return result.get("result", {}).get("value")

    def wait_for(self, expression: str, timeout: float = 10.0) -> bool:
        """Poll until the expression is truthy *in JavaScript* (DOM nodes serialize as {})."""
        deadline = time.monotonic() + timeout
        last: Any = None
        while time.monotonic() < deadline:
            try:
                last = self.evaluate(f"!!({expression})")
            except RuntimeError:
                last = None
            if last:
                return last
            time.sleep(0.05)
        raise AssertionError(
            f"Timed out waiting for: {expression} (last={last!r})\n{self.network_diagnostic()}"
        )

    def open(self, url: str) -> None:
        self._network_failures.clear()
        self._navigation = {"url": url, "started": time.monotonic(), "loader_id": None}
        result = self.send("Page.navigate", url=url)
        self._navigation["loader_id"] = result.get("loaderId")
        self._navigation["error"] = result.get("errorText")
        self.wait_for("document.readyState === 'complete'")

    def set_viewport(self, width: int, height: int, *, mobile: bool = False) -> None:
        self.send(
            "Emulation.setDeviceMetricsOverride",
            width=width,
            height=height,
            deviceScaleFactor=1,
            mobile=mobile,
        )

    def text(self, selector: str) -> str:
        return self.evaluate(
            f"(document.querySelector({json.dumps(selector)})?.innerText ?? '').trim()"
        )

    def click(self, selector: str) -> None:
        clicked = self.evaluate(
            f"(() => {{ const el = document.querySelector({json.dumps(selector)});"
            " if (!el) return false; el.click(); return true; })()"
        )
        if not clicked:
            raise AssertionError(f"No element to click: {selector}")

    def select(self, selector: str, value: str) -> None:
        self.evaluate(
            f"(() => {{ const el = document.querySelector({json.dumps(selector)});"
            f" el.value = {json.dumps(value)};"
            " el.dispatchEvent(new Event('change', { bubbles: true })); })()"
        )

    def close(self) -> None:
        _LIVE.discard(self)
        try:
            if hasattr(self, "_ws"):
                try:
                    self.send("Browser.close")
                except Exception:
                    pass
                self._ws.close()
        finally:
            try:
                self._process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait(timeout=10)
            shutil.rmtree(self._profile, ignore_errors=True)
