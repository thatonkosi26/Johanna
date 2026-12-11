"""R-14 (owner, 2026-12-11): the owner's TOML can lift the RD-12 shadow activation lock.

The lock stays the default: without ``[shadow] activation_authorised = true`` nothing changes
(test_shadow_api covers that path). With it, the scheduler is still OFF at start-up and only an
explicit enable turns it on; no environment variable can set it. Temporary directories only;
MT5 is the in-process fake. No orders exist on this path.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from test_decision_journal import _app, _call
from test_shadow_api import _post

from johanna.backend.api import BackendAPI
from johanna.infrastructure.config import AppConfig, ConfigurationError, ShadowConfig


def _write(tmp_path, text: str):
    path = tmp_path / "johanna.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_activation_stays_locked_by_default(tmp_path) -> None:
    assert AppConfig.load(environ={}).shadow.activation_authorised is False
    path = _write(tmp_path, "[server]\nport = 8765\n")
    assert AppConfig.load(path, environ={}).shadow.activation_authorised is False


def test_the_owner_toml_authorises_activation(tmp_path) -> None:
    path = _write(tmp_path, "[shadow]\nactivation_authorised = true\n")
    assert AppConfig.load(path, environ={}).shadow.activation_authorised is True


@pytest.mark.parametrize(
    "body",
    [
        '[shadow]\nactivation_authorised = "true"\n',
        "[shadow]\nactivation_authorised = 1\n",
        "[shadow]\nenabled = true\n",
    ],
)
def test_invalid_shadow_settings_are_refused(tmp_path, body) -> None:
    with pytest.raises(ConfigurationError):
        AppConfig.load(_write(tmp_path, body), environ={})


def test_no_environment_variable_can_authorise(tmp_path) -> None:
    for key in ("JOHANNA_SHADOW_ACTIVATION_AUTHORISED", "JOHANNA_ACTIVATION_AUTHORISED"):
        assert AppConfig.load(environ={key: "true"}).shadow.activation_authorised is False


def test_authorised_application_starts_off_and_enables_only_on_request(tmp_path) -> None:
    app = _app(tmp_path)
    app.config = replace(app.config, shadow=ShadowConfig(True))
    # rebuild with the authorised config, as __main__ would
    authorised = type(app)(app.config, live_market=app.live_market)
    authorised.journal_store._acl = app.journal_store._acl
    authorised.journal_store._acl_check = app.journal_store._acl_check
    authorised.start()
    try:
        api = BackendAPI(authorised)
        body = _call(api, "/api/shadow/status")[1]
        assert body["activation"] == "authorised"
        assert body["enabled"] is False and body["state"] == "disabled"  # never on by itself
        assert body["execution"] == "none"
        status, body, _ = _post(api, "/api/shadow/scheduler", {"enabled": True})
        assert status == "200 OK" and body["enabled"] is True
        status, body, _ = _post(api, "/api/shadow/scheduler", {"enabled": False})
        assert status == "200 OK" and body["enabled"] is False
    finally:
        authorised.stop()
