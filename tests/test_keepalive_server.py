"""Test-only HTTP/1.1 keep-alive server used by the browser suites (``_serve``).

Raw-socket checks of the select-based idle wait, buffered and pipelined requests, framing,
teardown and the standard-library assumptions the implementation depends on. Loopback only,
temporary ports, no production backend, no MT5.

Cleanup rule: a reader is only ever closed by its own handler thread; these tests close
client sockets and servers, never a server-side reader another thread may be blocked on.
"""

from __future__ import annotations

import contextlib
import hashlib
import inspect
import io
import socket
import threading
import time

import pytest
from test_browser_smoke import (
    _KeepAliveQuietHandler,
    _KeepAliveServer,
    _SocketReader,
    _stop_keep_alive,
)

# ------------------------------------------------------------------------------- helpers


def _ok_app(environ, start_response):
    body = f"ok {environ['PATH_INFO']}".encode()
    start_response("200 OK", [("Content-Type", "text/plain"), ("Content-Length", str(len(body)))])
    return [body]


@contextlib.contextmanager
def _running(app=_ok_app, handler=_KeepAliveQuietHandler, wait_s=5.0):
    server = _KeepAliveServer(("127.0.0.1", 0), handler)
    server.set_app(app)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server
    finally:
        if not server.closing:
            _stop_keep_alive(server, wait_s)


def _connect(server, timeout=10.0) -> socket.socket:
    return socket.create_connection(server.server_address, timeout=timeout)


def _get(path="/", extra="") -> bytes:
    return f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1\r\n{extra}\r\n".encode()


class _Response:
    def __init__(self, status_line: str, headers: dict[str, list[str]], body: bytes) -> None:
        self.status_line = status_line
        self.headers = headers
        self.body = body

    def header(self, name: str) -> list[str]:
        return self.headers.get(name.lower(), [])


_LEFTOVER: dict[socket.socket, bytes] = {}  # bytes of the next response read with this one


def _read_response(sock: socket.socket, *, head_only: bool = False) -> _Response:
    """One response: the head, then exactly Content-Length bytes when it is one valid integer,
    otherwise everything until the server closes. Bytes beyond the response (a pipelined next
    response) are kept for the next call."""
    data = _LEFTOVER.pop(sock, b"")
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(65536)
        if not chunk:
            raise ConnectionError(f"closed before a complete head: {data!r}")
        data += chunk
    head, _, rest = data.partition(b"\r\n\r\n")
    lines = head.decode("iso-8859-1").split("\r\n")
    headers: dict[str, list[str]] = {}
    for line in lines[1:]:
        name, _, value = line.partition(":")
        headers.setdefault(name.strip().lower(), []).append(value.strip())
    if head_only:
        return _Response(lines[0], headers, rest)
    lengths = headers.get("content-length", [])
    if len(lengths) == 1 and lengths[0].isdigit():
        size = int(lengths[0])
        while len(rest) < size:
            chunk = sock.recv(65536)
            if not chunk:
                break
            rest += chunk
        if len(rest) > size:
            _LEFTOVER[sock] = rest[size:]
        return _Response(lines[0], headers, rest[:size])
    while chunk := sock.recv(65536):
        rest += chunk
    return _Response(lines[0], headers, rest)


def _closed_by_server(sock: socket.socket, within: float = 3.0) -> bool:
    """True when the server ends the connection (EOF or reset) within ``within`` seconds."""
    sock.settimeout(within)
    try:
        while True:
            if not sock.recv(65536):
                return True
    except (ConnectionResetError, ConnectionAbortedError):
        return True
    except TimeoutError:
        return False


def _eventually(predicate, within: float = 5.0) -> bool:
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


class _ShortIdle(_KeepAliveQuietHandler):
    idle_s = 0.6


# ======================================================== gate: select-based idle wait
def test_gate_closing_flag_ends_an_idle_wait_within_one_slice() -> None:
    """No cross-thread wake-up: the idle handler notices the flag on its next slice."""
    with _running() as server:
        client = _connect(server)
        client.sendall(_get("/a"))
        assert _read_response(client).body == b"ok /a"
        time.sleep(0.6)  # the handler is now waiting for a next request
        assert len(server.active_connections()) == 1
        with server._tracking:  # the flag alone (no FIN), as close_connections sets it first
            server.closing = True
        started = time.monotonic()
        assert _closed_by_server(client, within=3.0)
        elapsed = time.monotonic() - started
        assert elapsed < 1.0, f"idle handler took {elapsed:.2f} s to observe closing"
        assert _eventually(lambda: server.active_connections() == [])
        client.close()


def test_gate_a_request_arriving_during_the_wait_is_detected() -> None:
    with _running() as server:
        client = _connect(server)
        client.sendall(_get("/first"))
        assert _read_response(client).body == b"ok /first"
        time.sleep(0.6)  # several slices pass with nothing to read
        started = time.monotonic()
        client.sendall(_get("/second"))
        response = _read_response(client)
        assert response.body == b"ok /second"
        assert time.monotonic() - started < 1.0
        assert server.accepted == 1 and server.requests == 2
        client.close()


def test_gate_a_buffered_pipelined_request_is_served_without_waiting() -> None:
    """Both requests arrive in one segment; the second sits in the reader's buffer, which
    select() cannot see. It must be served at once, not after the 12 s idle limit."""
    with _running() as server:
        client = _connect(server)
        started = time.monotonic()
        client.sendall(_get("/one") + _get("/two") + _get("/three"))
        bodies = [_read_response(client).body for _ in range(3)]
        assert bodies == [b"ok /one", b"ok /two", b"ok /three"]
        assert time.monotonic() - started < 1.0
        assert server.accepted == 1 and server.requests == 3
        client.close()


def test_gate_a_partly_buffered_request_is_completed_not_lost() -> None:
    """The start of the next request is buffered, the rest arrives later: the handler reads
    the remainder as part of the request (no idle limit applies) and loses nothing."""
    with _running(handler=_ShortIdle) as server:
        client = _connect(server)
        second = _get("/second")
        client.sendall(_get("/first") + second[:10])
        assert _read_response(client).body == b"ok /first"
        time.sleep(1.0)  # longer than the 0.6 s idle limit: buffered bytes are not idle
        client.sendall(second[10:])
        assert _read_response(client).body == b"ok /second"
        client.close()


def test_gate_the_idle_limit_closes_a_quiet_connection() -> None:
    with _running(handler=_ShortIdle) as server:
        client = _connect(server)
        client.sendall(_get())
        _read_response(client)
        started = time.monotonic()
        assert _closed_by_server(client, within=5.0)
        elapsed = time.monotonic() - started
        assert 0.5 <= elapsed < 1.5, elapsed
        assert _eventually(lambda: server.active_connections() == [])
        client.close()


def test_gate_end_of_stream_ends_the_handler() -> None:
    with _running() as server:
        client = _connect(server)
        client.sendall(_get())
        _read_response(client)
        started = time.monotonic()
        client.shutdown(socket.SHUT_WR)  # the client is done
        assert _closed_by_server(client, within=3.0)
        assert time.monotonic() - started < 1.0
        assert _eventually(lambda: server.active_connections() == [])
        client.close()


class _ExplodingSocket:
    def recv(self, size):  # any I/O would mean the buffer check is not I/O-free
        raise AssertionError("buffered() must not read from the socket")


def test_gate_the_buffer_check_performs_no_io() -> None:
    reader = _SocketReader(_ExplodingSocket())  # type: ignore[arg-type]
    started = time.monotonic()
    assert reader.buffered() == 0
    assert time.monotonic() - started < 0.05


def test_gate_the_standard_buffered_reader_would_block_on_an_empty_buffer() -> None:
    """Why the custom reader exists: ``peek`` on an empty ``io.BufferedReader`` reads from the
    raw stream, so it cannot answer "is anything buffered?" without blocking."""

    class _CountingRaw(io.RawIOBase):
        reads = 0

        def readable(self):
            return True

        def readinto(self, buffer):
            type(self).reads += 1
            buffer[:1] = b"x"
            return 1

    reader = io.BufferedReader(_CountingRaw())
    reader.peek(1)
    assert _CountingRaw.reads == 1


# ============================================================ reader parity with stdlib
_STREAM = (
    b"GET /x HTTP/1.1\r\nHost: a\r\n\r\n"
    + b"line without end of line in limit " * 3
    + b"\nshort\n"
    + b"y" * 70000
    + b"\nbody-bytes-0123456789"
)
_OPS = [
    ("readline", -1),
    ("readline", -1),
    ("readline", -1),
    ("readline", 5),
    ("readline", 40),
    ("readline", -1),
    ("readline", 0),
    ("read", 3),
    ("readline", 65537),
    ("readline", 65537),
    ("read", 0),
    ("read", 5),
    ("read", 100),
    ("readline", -1),
    ("read", -1),
]


def _replay(make_reader) -> list[bytes]:
    a, b = socket.socketpair()
    try:
        sender = threading.Thread(target=lambda: (b.sendall(_STREAM), b.shutdown(socket.SHUT_WR)))
        sender.start()
        reader = make_reader(a)
        results = [getattr(reader, name)(arg) for name, arg in _OPS]
        sender.join(5)
        return results
    finally:
        a.close()
        b.close()


def test_the_socket_reader_matches_the_standard_buffered_reader() -> None:
    expected = _replay(lambda s: s.makefile("rb", -1))
    actual = _replay(_SocketReader)
    assert actual == expected


def test_the_socket_reader_read_returns_exact_sizes_across_segments() -> None:
    a, b = socket.socketpair()
    try:
        reader = _SocketReader(a)

        def trickle():
            for part in (b"ab", b"cde", b"f"):
                b.sendall(part)
                time.sleep(0.05)

        threading.Thread(target=trickle, daemon=True).start()
        assert reader.read(6) == b"abcdef"
        b.close()
        assert reader.read(5) == b""
        assert reader.peek(1) == b""
    finally:
        a.close()
        b.close()


# ============================================================== standard-library guard
# The reproduced single-request body of WSGIRequestHandler.handle and the loop of
# BaseHTTPRequestHandler.handle were reviewed for these exact sources (identical in Python
# 3.11.8 and 3.13.3). Any other source means a Python change that needs a new review.
_REVIEWED_SOURCES = {
    "wsgiref.simple_server.WSGIRequestHandler.handle": (
        "8cb2612de0b200236f1691d511dc3826a2a85ffd194974e188527859ad314ded"
    ),
    "http.server.BaseHTTPRequestHandler.handle": (
        "2f6ec5042f51c6943d0bded0c0d52265d2c866e291d76c57f82e9d9de70cc97f"
    ),
}


def test_the_reproduced_standard_library_code_is_unchanged() -> None:
    from http.server import BaseHTTPRequestHandler
    from wsgiref.simple_server import WSGIRequestHandler

    sources = {
        "wsgiref.simple_server.WSGIRequestHandler.handle": WSGIRequestHandler.handle,
        "http.server.BaseHTTPRequestHandler.handle": BaseHTTPRequestHandler.handle,
    }
    for name, function in sources.items():
        digest = hashlib.sha256(inspect.getsource(function).encode()).hexdigest()
        assert digest == _REVIEWED_SOURCES[name], f"{name} changed: review the keep-alive server"


def test_standard_library_assumptions_hold() -> None:
    """The behaviour the server relies on, checked on the running Python."""
    from wsgiref.handlers import BaseHandler
    from wsgiref.simple_server import ServerHandler

    assert ServerHandler.http_version == "1.0"  # why the subclass is needed
    assert BaseHandler.origin_server is True
    assert _KeepAliveQuietHandler.rbufsize == -1  # replaced reader; nothing else reads
    with _running() as server:
        client = _connect(server)
        client.sendall(_get())
        response = _read_response(client)
        assert response.status_line.startswith("HTTP/1.1 200")
        assert response.header("Content-Length") == [str(len(b"ok /"))]
        assert response.header("Connection") == []
        client.close()


# ========================================================================= persistence
def test_two_get_requests_share_one_connection() -> None:
    with _running() as server:
        client = _connect(server)
        for path in ("/a", "/bb"):
            client.sendall(_get(path))
            response = _read_response(client)
            assert response.status_line == "HTTP/1.1 200 OK"
            assert response.body == f"ok {path}".encode()
            assert response.header("Content-Length") == [str(len(response.body))]
            assert response.header("Connection") == []
        assert server.accepted == 1 and server.requests == 2
        client.close()


# ============================================================== closure decided up front
def _echo_body_app(environ, start_response):
    length = int(environ.get("CONTENT_LENGTH") or 0)
    body = environ["wsgi.input"].read(length)
    reply = f"read {len(body)}".encode()
    start_response("200 OK", [("Content-Length", str(len(reply)))])
    return [reply]


@pytest.mark.parametrize(
    "request_bytes, app",
    [
        (b"GET / HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n", _ok_app),
        (b"GET / HTTP/1.0\r\nHost: 127.0.0.1\r\nConnection: keep-alive\r\n\r\n", _ok_app),
        (_get(extra="Connection: close\r\n"), _ok_app),
        (b"POST / HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 5\r\n\r\nhello", _echo_body_app),
        (b"POST / HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 5\r\n\r\nhello", _ok_app),
        (_get(extra="Content-Length: 5\r\n") + b"hello", _ok_app),
        (_get(extra="Content-Length: 0\r\n"), _ok_app),
        (_get(extra="Transfer-Encoding: chunked\r\n") + b"0\r\n\r\n", _ok_app),
        (b"HEAD / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n", _ok_app),
        (b"OPTIONS / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n", _ok_app),
    ],
    ids=[
        "http-1.0",
        "http-1.0-keep-alive-header",
        "connection-close",
        "post-body-read",
        "post-body-unread",
        "get-with-body",
        "get-with-zero-length-header",
        "transfer-encoding",
        "head",
        "options",
    ],
)
def test_requests_that_may_not_persist_announce_and_get_closure(request_bytes, app) -> None:
    with _running(app) as server:
        client = _connect(server)
        client.sendall(request_bytes)
        response = _read_response(client, head_only=True)
        assert response.status_line.startswith("HTTP/1.1 ")
        assert response.header("Connection") == ["close"]
        assert _closed_by_server(client)
        assert server.requests == 1
        client.close()


def test_a_malformed_request_line_gets_the_error_and_closes() -> None:
    """A one-word line is an HTTP/0.9-style request: the standard library answers with the
    error body only (HTTP/0.9 has no status line or headers) and the connection ends."""
    with _running() as server:
        client = _connect(server)
        client.sendall(b"GARBAGE\r\n\r\n" + _get("/after"))
        received = b""
        client.settimeout(3)
        with contextlib.suppress(ConnectionResetError, ConnectionAbortedError):
            while chunk := client.recv(65536):
                received += chunk
        assert b"Error code: 400" in received
        assert b"ok /after" not in received
        assert server.requests == 0
        client.close()


_MANY_HEADERS = "".join(f"X-Filler-{index}: {index}\r\n" for index in range(101))


@pytest.mark.parametrize(
    "request_bytes, status",
    [
        (b"GET /" + b"a" * 70000 + b" HTTP/1.1\r\n\r\n", "414"),
        (_get(extra=_MANY_HEADERS), "431"),
        (_get(extra="X-Long: " + "b" * 70000 + "\r\n"), "431"),
    ],
    ids=["request-line-too-long", "too-many-headers", "header-line-too-long"],
)
def test_malformed_and_oversized_requests_close(request_bytes, status) -> None:
    with _running() as server:
        client = _connect(server)
        client.sendall(request_bytes)
        response = _read_response(client, head_only=True)
        assert response.status_line.split()[1] == status
        assert response.header("Connection") == ["close"]
        assert _closed_by_server(client)
        assert server.requests == 0
        client.close()


# ======================================================================== response framing
def _app(status="200 OK", lengths=(), blocks=(b"body!",), raise_after=False):
    def app(environ, start_response):
        start_response(status, [("Content-Length", value) for value in lengths])
        if raise_after:

            def generate():
                yield blocks[0]
                raise RuntimeError("synthetic failure after the headers")

            return generate()
        return list(blocks)

    return app


def _raising_app(environ, start_response):
    raise RuntimeError("synthetic failure before the headers")


@pytest.mark.parametrize(
    "app, announced",
    [
        (_app(lengths=(), blocks=(b"bo", b"dy!")), True),  # missing; multi-block, unframed
        (_app(lengths=()), True),  # missing; wsgiref computes one, the app declared none
        (_app(lengths=("abc",)), True),  # invalid
        (_app(lengths=("5", "5")), True),  # duplicated
        (_app(lengths=("-5",)), True),  # invalid (negative)
        (_app(lengths=("3",)), False),  # too short: noticed only after writing
        (_app(lengths=("50",)), False),  # too long: noticed only after writing
        (_raising_app, True),  # exception before the headers: 500 page
        (_app(lengths=("10",), raise_after=True), False),  # exception after the headers
        (_app(status="204 No Content", lengths=(), blocks=()), True),
        (_app(status="304 Not Modified", lengths=(), blocks=()), True),
        (_app(lengths=(), blocks=()), True),  # empty, length added by wsgiref, not the app
    ],
    ids=[
        "missing-unframed",
        "missing-computed",
        "invalid",
        "duplicated",
        "negative",
        "too-short",
        "too-long",
        "exception-before-headers",
        "exception-after-headers",
        "status-204",
        "status-304",
        "empty-undeclared",
    ],
)
def test_responses_that_are_not_verifiably_framed_close(app, announced) -> None:
    with _running(app) as server:
        client = _connect(server)
        client.sendall(_get())
        response = _read_response(client, head_only=True)
        assert response.status_line.startswith("HTTP/1.1 ")
        assert (response.header("Connection") == ["close"]) is announced
        assert _closed_by_server(client), "an unverified response must end the connection"
        # nothing after it is served on this connection
        assert server.requests == 1
        client.close()


@pytest.mark.parametrize(
    "app, expected",
    [
        (_app(lengths=("0",), blocks=()), b""),  # empty, declared
        (_app(status="404 Not Found", lengths=("9",), blocks=(b"not found",)), b"not found"),
        (_app(lengths=("10",), blocks=(b"01234", b"56789")), b"0123456789"),  # multi-block
    ],
    ids=["empty-declared", "error-status-declared", "multi-block-declared"],
)
def test_verifiably_framed_responses_keep_the_connection(app, expected) -> None:
    with _running(app) as server:
        client = _connect(server)
        for _ in range(2):
            client.sendall(_get())
            response = _read_response(client)
            assert response.body == expected
            assert response.header("Connection") == []
        assert server.accepted == 1 and server.requests == 2
        client.close()


def test_a_client_disconnect_mid_response_ends_the_handler() -> None:
    big = b"z" * (16 * 1024 * 1024)
    with _running(_app(lengths=(str(len(big)),), blocks=(big,))) as server:
        client = _connect(server)
        client.sendall(_get())
        client.recv(1024)
        client.close()  # long before the 16 MB body is written
        assert _eventually(lambda: server.active_connections() == [], within=10)


# ===================================================================== desynchronisation
def test_an_unread_body_is_never_parsed_as_the_next_request() -> None:
    seen: list[str] = []

    def app(environ, start_response):  # never reads the body
        seen.append(environ["PATH_INFO"])
        start_response("415 Unsupported Media Type", [("Content-Length", "0")])
        return []

    smuggled = _get("/smuggled")
    request = (
        f"POST /post HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: {len(smuggled)}\r\n\r\n"
    ).encode()
    with _running(app) as server:
        client = _connect(server)
        client.sendall(request + smuggled + _get("/after"))
        response = _read_response(client, head_only=True)
        assert response.status_line.startswith("HTTP/1.1 415")
        assert response.header("Connection") == ["close"]
        assert _closed_by_server(client)
        assert seen == ["/post"]
        client.close()


# ========================================================== idle limit only while waiting
def test_a_slow_request_body_is_not_interrupted() -> None:
    body = b"0123456789" * 4
    with _running(_echo_body_app, handler=_ShortIdle) as server:
        client = _connect(server)
        client.sendall(
            f"POST / HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: {len(body)}\r\n\r\n".encode()
        )
        for index in range(4):  # 1.6 s in total, idle limit 0.6 s
            time.sleep(0.4)
            client.sendall(body[index * 10 : (index + 1) * 10])
        assert _read_response(client).body == f"read {len(body)}".encode()
        client.close()


def test_slow_application_processing_is_not_interrupted() -> None:
    def slow(environ, start_response):
        time.sleep(1.5)
        return _ok_app(environ, start_response)

    with _running(slow, handler=_ShortIdle) as server:
        client = _connect(server)
        for path in ("/1", "/2"):
            client.sendall(_get(path))
            assert _read_response(client).body == f"ok {path}".encode()
        assert server.accepted == 1
        client.close()


def test_a_slow_response_write_is_not_interrupted() -> None:
    """The client drains slowly, so the server stays blocked in its writes for well over the
    0.6 s idle limit. The write must complete and the whole body arrive. (Each block is
    written only after the previous write returned, so the block timestamps show how long
    the server was writing.)

    The client is rate-limited by elapsed time, not by a per-read sleep, so the drain takes
    at least ``total / rate`` (24 MiB at 4 MiB/s = 6 s) whatever size each read returns. Even
    if the kernel buffered as much as 10 MiB of the body (the most seen on Windows loopback),
    the server would still be writing for at least (24 - 10) / 4 = 3.5 s, well over the
    3 x 0.6 s = 1.8 s threshold. A small client receive buffer, set before connecting, keeps
    that buffering lower still."""
    block, count = b"w" * (1024 * 1024), 24
    rate = 4 * 1024 * 1024  # bytes per second the client accepts
    marks: list[float] = []

    def app(environ, start_response):
        start_response("200 OK", [("Content-Length", str(len(block) * count))])

        def generate():
            for _ in range(count):
                marks.append(time.monotonic())
                yield block
            marks.append(time.monotonic())

        return generate()

    with _running(app, handler=_ShortIdle) as server:
        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 64 * 1024)  # before connect
        client.settimeout(10.0)
        client.connect(server.server_address)
        client.sendall(_get())
        received = 0
        head = _read_response(client, head_only=True)
        received += len(head.body)
        started = time.monotonic()
        while received < len(block) * count:
            chunk = client.recv(16 * 1024)
            assert chunk, "the connection ended before the full body"
            received += len(chunk)
            ahead = received / rate - (time.monotonic() - started)
            if ahead > 0:
                time.sleep(ahead)  # a slow reader: never faster than `rate`
        assert received == len(block) * count
        assert len(marks) == count + 1
        writing = marks[-1] - marks[0]
        assert writing > 3 * _ShortIdle.idle_s, f"the server wrote for only {writing:.2f} s"
        client.close()


# ============================================================================ lifecycle
def test_teardown_with_idle_persistent_clients_is_clean() -> None:
    with _running() as server:
        clients = [_connect(server) for _ in range(3)]
        for client in clients:
            client.sendall(_get())
            _read_response(client)
        time.sleep(0.6)
        assert len(server.active_connections()) == 3
        started = time.monotonic()
        assert _stop_keep_alive(server) == []
        assert time.monotonic() - started < 1.5
        assert server.active_connections() == []
        for client in clients:
            assert _closed_by_server(client)
            client.close()
        with pytest.raises(OSError):
            socket.create_connection(server.server_address, timeout=2).close()


def test_registration_after_closing_is_refused() -> None:
    with _running() as server:
        server.shutdown()
        assert server.close_connections(1.0) == []
        a, b = socket.socketpair()
        try:
            before = server.accepted
            server.process_request(a, ("127.0.0.1", 1))
            assert server.accepted == before
            assert server.active_connections() == []
            assert _closed_by_server(b)
        finally:
            a.close()
            b.close()
        server.server_close()


def test_a_blocked_handler_is_reported_once_and_teardown_still_completes() -> None:
    entered, release = threading.Event(), threading.Event()

    def blocked(environ, start_response):
        entered.set()
        release.wait(20)
        return _ok_app(environ, start_response)

    server = _KeepAliveServer(("127.0.0.1", 0), _KeepAliveQuietHandler)
    server.set_app(blocked)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = _connect(server)
    try:
        client.sendall(_get())
        assert entered.wait(5)
        started = time.monotonic()
        with pytest.warns(Warning) as caught:
            remaining = _stop_keep_alive(server, wait_s=0.5)
        elapsed = time.monotonic() - started
        names = [type(w.message).__name__ for w in caught]
        assert names == ["KeepAliveTeardownWarning"], names
        assert "NOT clean" in str(caught[0].message)
        assert len(remaining) == 1
        assert elapsed < 2.0, elapsed
        with pytest.raises(OSError):  # the listener is closed regardless
            socket.create_connection(server.server_address, timeout=2).close()
    finally:
        release.set()
        client.close()
    # the handler was not interrupted; it finishes on its own once released
    assert _eventually(lambda: server.active_connections() == [], within=10)


def test_teardown_under_concurrent_keep_alive_traffic_is_clean() -> None:
    stop = threading.Event()
    errors: list[BaseException] = []

    with _running() as server:

        def client_loop():
            try:
                sock = _connect(server, timeout=5)
                with sock:
                    while not stop.is_set():
                        sock.sendall(_get())
                        _read_response(sock)
            except (OSError, ConnectionError):
                pass  # the server closing mid-loop is expected
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=client_loop) for _ in range(16)]
        for thread in threads:
            thread.start()
        time.sleep(1.0)
        assert server.requests > 16
        assert _stop_keep_alive(server) == []
        stop.set()
        for thread in threads:
            thread.join(10)
        assert not any(thread.is_alive() for thread in threads)
        assert errors == []
        assert server.active_connections() == []


# ========================================================== _serve with the real application
def test_serve_reuses_connections_for_the_real_application(tmp_path) -> None:
    from fake_mt5 import FakeMT5
    from test_browser_smoke import _serve

    out: list = []
    with _serve(tmp_path, fake=FakeMT5(), server_out=out) as (url, _app):
        server = out[0]
        client = socket.create_connection(server.server_address, timeout=30)
        for path in ("/", "/assets/app.js", "/assets/shared/overlay.js", "/health"):
            client.sendall(_get(path))
            response = _read_response(client)
            assert response.status_line == "HTTP/1.1 200 OK", (path, response.status_line)
            assert response.header("Connection") == []
            assert len(response.body) == int(response.header("Content-Length")[0])
        assert server.accepted == 1 and server.requests == 4
    assert _closed_by_server(client)
    client.close()
    assert server.closing and server.active_connections() == []
    with pytest.raises(OSError):
        socket.create_connection(server.server_address, timeout=2).close()


def test_serve_without_keep_alive_keeps_the_standard_http_1_0_server(tmp_path) -> None:
    from fake_mt5 import FakeMT5
    from test_browser_smoke import _KeepAliveServer as KeepAlive
    from test_browser_smoke import _serve

    out: list = []
    with _serve(tmp_path, fake=FakeMT5(), keep_alive=False, server_out=out) as (url, _app):
        assert not isinstance(out[0], KeepAlive)
        client = socket.create_connection(out[0].server_address, timeout=30)
        client.sendall(_get("/assets/app.js"))
        response = _read_response(client)
        assert response.status_line.startswith("HTTP/1.0 200")
        assert _closed_by_server(client)
        client.close()


# ============================================================ browser: isolation, counts
from browser_harness import Browser, find_browser  # noqa: E402

BROWSER = find_browser()
# Real authentication (2026-12-09): a server-side session; the same cookie is sent to every port
# of 127.0.0.1, so isolation means the second server's account store does not accept it.
SESSION_STATE = (
    "fetch('/auth/session', {credentials: 'same-origin'}).then(r => r.json())"
    ".then(p => p.authenticated === true)"
)


@pytest.fixture(scope="module")
def page():
    if BROWSER is None:
        pytest.skip("no Chromium-family browser installed")
    instance = Browser(BROWSER)
    instance.set_viewport(1600, 1000)
    yield instance
    instance.close()


@pytest.mark.browser
def test_a_page_load_uses_far_fewer_connections_than_requests(page, tmp_path) -> None:
    from fake_mt5 import FakeMT5
    from test_browser_smoke import _load, _serve

    out: list = []
    with _serve(tmp_path, fake=FakeMT5(), server_out=out) as (url, _app):
        _load(page, url)
        server = out[0]
        connections, requests = server.accepted, server.requests
    # With the standard handler every request is its own connection (HTTP/1.0, one request
    # per connection), so `requests` is what the previous approach would have opened.
    print(f"\npage load: {requests} requests over {connections} connections")
    assert requests >= 30  # page, stylesheet, app.js, 27 modules, then API calls
    assert connections <= requests // 2, (connections, requests)


@pytest.mark.browser
def test_consecutive_servers_keep_ports_applications_data_and_storage_isolated(
    page, tmp_path
) -> None:
    from fake_mt5 import FakeMT5
    from test_browser_smoke import _load, _serve

    out: list = []
    first_dir, second_dir = tmp_path / "first", tmp_path / "second"
    first_dir.mkdir()
    second_dir.mkdir()
    with _serve(first_dir, fake=FakeMT5(), server_out=out) as (first_url, first_app):
        _load(page, first_url)
        page.evaluate("localStorage.setItem('keepalive.marker', 'first')")
        assert page.evaluate(SESSION_STATE) is True
    first_server = out[0]
    first_requests = first_server.requests
    assert first_server.closing and first_server.active_connections() == []
    with _serve(second_dir, fake=FakeMT5(), server_out=out) as (second_url, second_app):
        assert second_url != first_url
        assert second_app is not first_app
        assert second_app.config.storage.data_dir == second_dir
        assert first_app.config.storage.data_dir == first_dir
        page.open(f"{second_url}#signin")
        page.wait_for("document.querySelector('#signin-form') !== null")
        assert page.evaluate("localStorage.getItem('keepalive.marker')") is None
        assert page.evaluate(SESSION_STATE) is False
        assert out[1].requests > 0
    assert first_server.requests == first_requests  # nothing reached the closed server
