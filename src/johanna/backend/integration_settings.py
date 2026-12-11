"""Integration switches set in the app (owner decision 2026-12-10): news, the economic calendar
and the AI assistant can be switched on or off by an administrator; the saved choice overrides
``johanna.toml`` (and the built-in defaults) the next time Johanna starts.

The services are built once at start-up, so a change applies at the next start; the API says so
and reports what the running backend uses. A switch left unset follows the configuration file.
The file lives next to the account store (per-user application data, never inside ``data/``).
Execution is not a switch here and can never be turned on.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

from johanna.infrastructure.config import AppConfig

SWITCHES = ("calendar", "news", "ai_assistant")
LABELS = {
    "calendar": "Economic calendar",
    "news": "News",
    "ai_assistant": "AI assistant (Gemini)",
}
# The owner's authorised calendar refresh configuration and news sources (johanna.toml,
# 2026-12-04 / 2026-12-09), used when a switch turns a feature on but the configuration file in
# use does not name them.
DEFAULT_COLLECTORS_CONFIG = "collectors.calendar.toml"
DEFAULT_NEWS_SOURCES = ("fed-press", "ecb-press", "boe-news", "boj-whatsnew")


class IntegrationSettingsError(ValueError):
    pass


def settings_path(auth_store: str | Path) -> Path:
    return Path(auth_store).with_name("integration_settings.json")


class IntegrationSettings:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def load(self) -> dict[str, bool | None]:
        """Saved switches; ``None`` = follow the configuration file. Unreadable = all unset."""
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        return {k: raw.get(k) if isinstance(raw.get(k), bool) else None for k in SWITCHES}

    def save(self, values: Any) -> dict[str, bool | None]:
        if not isinstance(values, dict) or not values:
            raise IntegrationSettingsError("send at least one switch")
        unknown = [k for k in values if k not in SWITCHES]
        if unknown:
            raise IntegrationSettingsError(f"unknown switch: {', '.join(sorted(unknown))}")
        for key, value in values.items():
            if value is not None and not isinstance(value, bool):
                raise IntegrationSettingsError(f"{key} must be true, false or null")
        with self._lock:
            current = self.load()
            current.update(values)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(current, indent=2), encoding="utf-8")
            os.replace(temp, self.path)
            return current


def apply(config: AppConfig, saved: dict[str, bool | None], *, base_dir: Path | None = None):
    """``config`` with the saved switches applied (unset switches keep the file's value)."""
    integrations = config.integrations
    changes: dict[str, Any] = {}
    if saved.get("calendar") is not None:
        on = bool(saved["calendar"])
        changes["calendar_enabled"] = on
        if on:
            # switching the calendar on in the app is the owner's authorisation for the
            # existing provider; the refresh needs the collector configuration
            changes["forex_factory_authorized"] = True
            if integrations.collectors_config is None:
                candidate = (base_dir or Path.cwd()) / DEFAULT_COLLECTORS_CONFIG
                if candidate.is_file():
                    changes["collectors_config"] = candidate
    if saved.get("news") is not None:
        on = bool(saved["news"])
        changes["news_enabled"] = on
        if on and not integrations.news_sources:
            changes["news_sources"] = DEFAULT_NEWS_SOURCES
    if saved.get("ai_assistant") is not None:
        changes["gemini_enabled"] = bool(saved["ai_assistant"])
    if not changes:
        return config
    return replace(config, integrations=replace(integrations, **changes))


def running_state(config: AppConfig) -> dict[str, bool]:
    i = config.integrations
    return {
        "calendar": bool(i.calendar_enabled and i.forex_factory_authorized),
        "news": bool(i.news_enabled and i.news_sources),
        "ai_assistant": bool(i.gemini_enabled),
    }


__all__ = ["IntegrationSettings", "IntegrationSettingsError", "apply", "settings_path"]
