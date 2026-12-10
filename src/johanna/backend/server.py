"""Composition of the production WSGI application: the auth gate in front of the API.

``build_wsgi_app`` is the only place the business router (``BackendAPI``) is exposed to a
server. There is no switch that removes the gate.
"""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from johanna.backend.api import BackendAPI
from johanna.backend.application import JohannaApplication
from johanna.backend.auth.gate import AuthGate
from johanna.backend.auth.service import AuthService
from johanna.backend.workspace_api import Workspace, WorkspaceAPI
from johanna.infrastructure.config import AppConfig, ConfigurationError
from johanna.persistence.accounts import AccountStore
from johanna.persistence.workspace_store import WorkspaceStore

REPOSITORY = Path(__file__).resolve().parents[3]


def default_auth_store() -> Path:
    """Per-user application data, outside the repository and the protected ``data/``."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "Johanna" / "accounts.sqlite3"
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "johanna" / "accounts.sqlite3"


def _inside(path: Path, directory: Path) -> bool:
    try:
        path.resolve().relative_to(directory.resolve())
    except ValueError:
        return False
    return True


def auth_store_path(config: AppConfig) -> Path:
    path = config.auth.store_path or default_auth_store()
    for protected in (config.storage.data_dir, REPOSITORY / "data"):
        if _inside(path, protected):
            raise ConfigurationError(
                f"auth.store_path must not be inside the data directory ({protected})"
            )
    return path


def build_auth_service(config: AppConfig) -> AuthService:
    return AuthService(
        AccountStore(auth_store_path(config)),
        idle_timeout=timedelta(minutes=config.auth.session_idle_minutes),
        absolute_lifetime=timedelta(hours=config.auth.session_absolute_hours),
    )


def execution_boundary(application: JohannaApplication):
    """The registered execution service (verified at start-up to refuse every order)."""
    for service in application.services.services:
        if getattr(service, "contract", "") == "johanna.domain.execution.ExecutionService":
            return service
    raise ConfigurationError("no execution boundary is registered")


def workspace_path_for(auth: AuthService) -> Path:
    """The workspace store lives next to the account store (per-user application data, outside
    the repository and the protected ``data/``; the account store path is already checked)."""
    return Path(auth.store.path).with_name("workspace.sqlite3")


def build_workspace(application: JohannaApplication, auth: AuthService) -> Workspace:
    path = workspace_path_for(auth)
    for protected in (application.config.storage.data_dir, REPOSITORY / "data"):
        if _inside(path, protected):
            raise ConfigurationError(f"the workspace store must not be inside {protected}")
    now = datetime.now(UTC).isoformat(timespec="seconds")
    store = WorkspaceStore(path, now=now)
    return Workspace(store, application, auth, execution_boundary(application))


def build_wsgi_app(
    application: JohannaApplication, auth: AuthService, workspace: Workspace | None = None
) -> AuthGate:
    workspace = workspace or build_workspace(application, auth)
    api = BackendAPI(application)
    api.audit_hook = auth.record_event  # B-2: attribute operator actions to the account
    return AuthGate(api, auth, WorkspaceAPI(workspace))
