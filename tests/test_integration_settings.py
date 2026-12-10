"""In-app switches for news, the calendar and the AI assistant (owner decision 2026-12-10).

Saved switches override johanna.toml at the next start; unset ones follow the file; only an
administrator changes them, every change is audited first, and execution is never a switch.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from workspace_fixtures import Env

from johanna.backend import integration_settings as integ
from johanna.infrastructure.config import AppConfig

URL = "/api/workspace/settings/integrations"


def test_unset_switches_follow_the_configuration_file(tmp_path) -> None:
    settings = integ.IntegrationSettings(tmp_path / "integration_settings.json")
    assert settings.load() == {"calendar": None, "news": None, "ai_assistant": None}
    config = AppConfig.load(environ={})
    assert integ.apply(config, settings.load()) is config


def test_saved_switches_override_the_file_and_fill_what_the_feature_needs(tmp_path) -> None:
    (tmp_path / integ.DEFAULT_COLLECTORS_CONFIG).write_text("", encoding="utf-8")
    settings = integ.IntegrationSettings(tmp_path / "s.json")
    settings.save({"calendar": True, "news": True, "ai_assistant": True})
    config = integ.apply(AppConfig.load(environ={}), settings.load(), base_dir=tmp_path)
    i = config.integrations
    assert i.calendar_enabled and i.forex_factory_authorized and i.news_enabled
    assert i.collectors_config == tmp_path / integ.DEFAULT_COLLECTORS_CONFIG
    assert i.news_sources == integ.DEFAULT_NEWS_SOURCES and i.gemini_enabled
    assert i.execution_enabled is False  # never a switch
    off = integ.apply(config, {"calendar": False, "news": False, "ai_assistant": False})
    assert integ.running_state(off) == {"calendar": False, "news": False, "ai_assistant": False}


def test_invalid_switches_are_refused_and_nothing_is_written(tmp_path) -> None:
    settings = integ.IntegrationSettings(tmp_path / "s.json")
    for bad in ({}, {"execution": True}, {"news": "yes"}, None):
        with pytest.raises(integ.IntegrationSettingsError):
            settings.save(bad)
    assert not Path(tmp_path / "s.json").exists()


def test_only_an_administrator_switches_and_every_change_is_audited(tmp_path) -> None:
    env = Env(tmp_path)
    env.app.config = AppConfig.load(environ={})
    assert env.client(trader=True).get(URL)[0] == 403
    assert env.client(trader=True).post(URL, {"switches": {"news": True}})[0] == 403
    admin = env.client()
    status, payload, _ = admin.get(URL)
    assert status == 200 and payload["restart_needed"] is False
    assert [s["id"] for s in payload["switches"]] == ["calendar", "news", "ai_assistant"]
    status, payload, _ = admin.post(URL, {"switches": {"news": True}})
    assert status == 200
    news = next(s for s in payload["switches"] if s["id"] == "news")
    assert news == {**news, "saved": True, "running": False, "on_next_start": True}
    assert payload["restart_needed"] is True
    actions = [r["action"] for r in env.auth.store.audit_records(limit=20)]
    assert "INTEGRATION_SWITCHES_SAVE_REQUESTED" in actions
    assert "INTEGRATION_SWITCHES_SAVED" in actions
    assert admin.post(URL, {"switches": {"execution": True}})[0] == 400
