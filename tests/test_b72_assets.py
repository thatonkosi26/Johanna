"""B7.2 static assets: the ES-module dashboard is served from an explicit allowlist with a
JavaScript MIME type; no path is derived from the request."""

from __future__ import annotations

import pytest
from test_decision_journal import _app

from johanna.backend import api as api_module
from johanna.backend.api import BackendAPI

WEB = api_module.WEB_ROOT


def _get(api, path: str, method: str = "GET"):
    response: dict = {}

    def start(status, headers):
        response["status"], response["headers"] = status, dict(headers)

    body = b"".join(
        api({"REQUEST_METHOD": method, "PATH_INFO": path, "HTTP_HOST": "127.0.0.1:8765"}, start)
    )
    return response["status"], response["headers"], body


@pytest.fixture
def api(tmp_path):
    app = _app(tmp_path)
    app.start()
    try:
        yield BackendAPI(app)
    finally:
        app.stop()


FOLDERS = ("shared", "public", "trader", "admin")


def _module_paths() -> list[str]:
    return [
        f"{folder}/{name}.js" for folder, names in api_module._WEB_MODULES.items() for name in names
    ]


def test_allowlist_matches_the_module_files_exactly() -> None:
    assert set(api_module._WEB_MODULES) == set(FOLDERS)
    files = {
        p.relative_to(WEB).as_posix() for folder in FOLDERS for p in (WEB / folder).glob("*.js")
    }
    assert set(_module_paths()) == files
    assert len(_module_paths()) == len(set(_module_paths()))
    styles = {p.stem for p in (WEB / "styles").glob("*.css")}
    assert set(api_module._STYLES) == styles
    # the pre-transformation flat layout is gone
    assert not (WEB / "modules").exists()
    assert not (WEB / "styles.css").exists()


def test_every_module_is_served_as_javascript(api) -> None:
    for name in ("app.js", *_module_paths()):
        status, headers, body = _get(api, f"/assets/{name}")
        assert status == "200 OK", name
        assert headers["Content-Type"] == "text/javascript; charset=utf-8", name
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert body == (WEB / name).read_bytes()
    for name in api_module._STYLES:
        status, headers, body = _get(api, f"/assets/styles/{name}.css")
        assert status == "200 OK" and headers["Content-Type"] == "text/css; charset=utf-8"
        assert body == (WEB / "styles" / f"{name}.css").read_bytes()
    # the retired single stylesheet is no longer served
    assert _get(api, "/assets/styles.css")[0].startswith("404")


@pytest.mark.parametrize(
    "path",
    [
        "/assets/shared/unknown.js",
        "/assets/shared/../app.js",
        "/assets/../api.py",
        "/assets/shared/%2e%2e/app.js",
        "/assets/shared/",
        "/assets/shared/state.js.map",
        "/assets/modules/state.js",
        "/assets/styles/../app.js",
        "/assets/index.html",
    ],
)
def test_unlisted_or_traversal_paths_are_not_served(api, path) -> None:
    status, _, _ = _get(api, path)
    assert status.startswith("404")


def test_assets_are_get_only(api) -> None:
    status, _, _ = _get(api, "/assets/shared/state.js", method="POST")
    assert status.startswith("405")


def test_index_loads_the_entry_as_a_module() -> None:
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert '<script type="module" src="/assets/app.js"></script>' in html
