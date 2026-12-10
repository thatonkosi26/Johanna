"""P6.2b.9: the backend server's listen backlog.

The browser opens parallel connections for the dashboard's ES modules and live polls; with the
``socketserver`` default backlog of 5, Windows refused some of them and the page never rendered.
These tests check the configured backlog on real servers over loopback (temporary ports, no
production backend, no MT5).
"""

from __future__ import annotations

import json
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest
from auth_fixtures import ADMIN_PASSWORD, ADMIN_USERNAME
from fake_mt5 import FakeMT5
from test_browser_smoke import _serve

import johanna
from johanna.__main__ import ExclusiveWSGIServer, LoggingRequestHandler

BACKLOG = 64
BURST = 32  # simultaneous connections while the accept loop is not running
_WEB = Path(johanna.__file__).parent / "web"
MODULES = sorted(
    p.relative_to(_WEB).as_posix()
    for folder in ("shared", "public", "trader", "admin")
    for p in (_WEB / folder).glob("*.js")
)
STYLES = sorted(p.relative_to(_WEB).as_posix() for p in (_WEB / "styles").glob("*.css"))


class _Quiet(WSGIRequestHandler):
    def log_message(self, format, *args) -> None:  # noqa: A002
        return


def _ok_app(environ, start_response):
    start_response("200 OK", [("Content-Type", "text/plain")])
    return [b"ok"]


def test_the_server_class_configures_a_backlog_of_64() -> None:
    assert ExclusiveWSGIServer.request_queue_size == BACKLOG


def test_the_backend_construction_path_uses_the_configured_backlog() -> None:
    # main() builds its server exactly like this (make_server with the production classes)
    with make_server(
        "127.0.0.1",
        0,
        _ok_app,
        server_class=ExclusiveWSGIServer,
        handler_class=LoggingRequestHandler,
    ) as server:
        assert isinstance(server, ExclusiveWSGIServer)
        assert server.request_queue_size == BACKLOG
        assert server.allow_reuse_address is False  # unchanged port exclusivity
        assert server.daemon_threads is True


def test_a_connection_burst_is_queued_not_refused_and_then_served() -> None:
    """The listening socket itself must hold the burst: no accept loop runs while connecting."""
    server = ExclusiveWSGIServer(("127.0.0.1", 0), _Quiet)
    server.set_app(_ok_app)
    port = server.server_address[1]
    sockets: list[socket.socket] = []
    errors: list[BaseException] = []
    lock = threading.Lock()
    serving = False

    def connect() -> None:
        s = socket.socket()
        s.settimeout(10)
        try:
            s.connect(("127.0.0.1", port))
        except OSError as exc:
            s.close()
            with lock:
                errors.append(exc)
            return
        with lock:
            sockets.append(s)

    try:
        threads = [threading.Thread(target=connect) for _ in range(BURST)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert errors == []
        assert len(sockets) == BURST
        # now start accepting: every queued connection is answered normally
        threading.Thread(target=server.serve_forever, daemon=True).start()
        serving = True
        for s in sockets:
            s.sendall(b"GET / HTTP/1.0\r\nHost: localhost\r\n\r\n")
        for s in sockets:
            response = b""
            while chunk := s.recv(4096):
                response += chunk
            assert response.startswith(b"HTTP/1.0 200")
            assert response.endswith(b"ok")
    finally:
        for s in sockets:
            s.close()
        if serving:  # shutdown() waits for serve_forever and would block if it never ran
            server.shutdown()
        server.server_close()


def test_concurrent_module_and_api_requests_all_succeed_then_shutdown_is_clean(
    tmp_path,
) -> None:
    """The real application: the page, every frontend module and API endpoints, all at once."""
    paths = ["/", "/assets/app.js", *(f"/assets/{name}" for name in STYLES)]
    paths += [f"/assets/{name}" for name in MODULES]
    paths += ["/api/dashboard", "/api/market/quotes", "/api/operations/readiness"] * 3
    assert len(MODULES) >= 25

    # keep_alive=False: this test covers the standard one-request-per-connection server
    with _serve(tmp_path, fake=FakeMT5(), keep_alive=False) as (url, _app):
        base = url.rstrip("/")
        port = int(base.rsplit(":", 1)[1])

        # API endpoints sit behind the authentication gate: sign in once (real login).
        login = Request(
            base + "/auth/login",
            data=json.dumps({"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(login, timeout=30) as response:
            cookie = response.headers["Set-Cookie"].split(";", 1)[0]

        def fetch(path: str) -> tuple[str, int, int]:
            request = Request(base + path, headers={"Cookie": cookie})
            with urlopen(request, timeout=30) as response:
                return path, response.status, len(response.read())

        with ThreadPoolExecutor(max_workers=len(paths)) as pool:
            results = list(pool.map(fetch, paths))

    assert [(path, status) for path, status, _ in results] == [(p, 200) for p in paths]
    assert all(size > 0 for _, _, size in results)
    # after the context exits the listening socket is closed (cleanup is unchanged)
    with pytest.raises(OSError), socket.create_connection(("127.0.0.1", port), timeout=5):
        pass
