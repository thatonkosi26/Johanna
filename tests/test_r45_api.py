"""R-Phase 4/5 API: ``GET/POST /api/decision/cycle`` (read-only; nothing is executed).

The real ``JohannaApplication`` and ``BackendAPI`` on a temporary storage directory; the
``decision_cycles`` service is the real fixture-built service (``r45_fixtures``: synthetic test
costs, pinned clock, stub calendar).
"""

from __future__ import annotations

import json
from io import BytesIO

import pytest
from r45_fixtures import build, buy
from test_decision_journal import _app

from johanna.backend.api import BackendAPI

PAIR = "EURUSD"


@pytest.fixture
def api(tmp_path):
    app = _app(tmp_path)
    app.decision_cycles, _, _ = build({(PAIR, "M15"): buy("M15")})
    return BackendAPI(app), app


def _request(api, method, *, body=None, content_type="application/json", raw=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else b"")
    response: dict = {}
    out = b"".join(
        api(
            {
                "PATH_INFO": "/api/decision/cycle",
                "REQUEST_METHOD": method,
                "QUERY_STRING": "",
                "CONTENT_TYPE": content_type,
                "CONTENT_LENGTH": str(len(data)),
                "wsgi.input": BytesIO(data),
            },
            lambda status, headers: response.update(status=status, headers=dict(headers)),
        )
    )
    return response["status"], json.loads(out) if out else None


def test_get_reports_the_policy_and_no_cycle_before_a_request(api) -> None:
    backend, _ = api
    status, payload = _request(backend, "GET")
    assert status.startswith("200")
    assert payload["last"] is None
    s = payload["status"]
    assert s["decision_timeframe"] == "M15" and s["research_timeframes"] == ["H1", "H4", "D1"]
    assert s["execution"] == "DISABLED" and s["runs"] == 0


def test_post_runs_one_cycle_and_get_returns_it(api) -> None:
    backend, app = api
    members = [{"symbol": "EURUSDc", "timeframe": "M15"}]
    status, payload = _request(backend, "POST", body={"members": members})
    assert status.startswith("200")
    assert payload["final_decision"]["state"] == "REVIEW_MANUAL"
    assert payload["execution"] == "DISABLED"
    status, again = _request(backend, "GET")
    assert again["last"]["cycle_id"] == payload["cycle_id"]
    assert again["status"]["runs"] == 1  # GET evaluates nothing


@pytest.mark.parametrize(
    "body",
    [
        {"members": []},
        {"members": [{"symbol": PAIR, "timeframe": "M5"}]},
        {"members": [{"symbol": "XAUUSD", "timeframe": "M15"}]},
        {"members": [{"symbol": PAIR, "timeframe": "M15"}] * 2},
        {"members": [{"symbol": s, "timeframe": tf} for s in (PAIR, "GBPUSD")
                     for tf in ("M15", "H1", "H4")][:5]},
    ],
)  # fmt: skip
def test_invalid_cycle_requests_are_400(api, body) -> None:
    backend, _ = api
    status, payload = _request(backend, "POST", body=body)
    assert status.startswith("400") and payload["error"] == "invalid_cycle_request"


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"body": {"members": [], "extra": 1}}, "400"),
        ({"body": [1]}, "400"),
        ({"raw": b"{not json"}, "400"),
        ({"raw": b""}, "400"),
        ({"body": {"members": []}, "content_type": "text/plain"}, "415"),
    ],
)
def test_malformed_bodies_are_refused(api, kwargs, code) -> None:
    backend, app = api
    status, payload = _request(backend, "POST", **kwargs)
    assert status.startswith(code)
    assert app.decision_cycles.runs == 0


@pytest.mark.parametrize("method", ["PUT", "DELETE", "PATCH"])
def test_other_methods_are_405(api, method) -> None:
    backend, _ = api
    status, _ = _request(backend, method)
    assert status.startswith("405")


def test_the_application_wires_a_cache_only_calendar_by_default(tmp_path) -> None:
    app = _app(tmp_path)
    status = app.decision_cycles.status()
    assert status["calendar"]["fetch_allowed"] is False  # built-in config: no runtime fetch
    assert status["journal"]["state"] in ("not_installed", "unavailable")  # v7 staged only
