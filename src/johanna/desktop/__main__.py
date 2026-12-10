"""Open Johanna as a desktop window: ``python -m johanna.desktop [--config johanna.toml]``.

1. Reads the configuration (host and port) exactly as the backend does.
2. If ``/health`` does not answer, starts ``python -m johanna`` in a new console window (the
   first-run setup code is printed there) and waits for it to answer.
3. Opens Microsoft Edge in app mode (no tabs or address bar) with a dedicated profile in
   ``%LOCALAPPDATA%\\Johanna\\desktop-profile``. Without Edge, the default browser is used.

Closing the window does not stop the backend (positions are never affected by the shell);
stop the backend from its console. Nothing here enables execution or starts a scheduler."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Callable, Mapping
from pathlib import Path

from johanna.infrastructure.config import AppConfig, ConfigurationError

EDGE_RELATIVE = Path("Microsoft") / "Edge" / "Application" / "msedge.exe"
STARTUP_WAIT_S = 45.0


def local_url(host: str, port: int) -> str:
    # A wildcard bind address is not a destination; the window always talks to loopback.
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{port}/"


def find_edge(
    environ: Mapping[str, str] = os.environ, exists: Callable[[Path], bool] = Path.is_file
) -> Path | None:
    """The installed Microsoft Edge executable, or None."""
    for variable in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = environ.get(variable)
        if base and exists(Path(base) / EDGE_RELATIVE):
            return Path(base) / EDGE_RELATIVE
    return None


def profile_dir(environ: Mapping[str, str] = os.environ) -> Path:
    base = Path(environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return base / "Johanna" / "desktop-profile"


def edge_command(edge: Path, url: str, profile: Path) -> list[str]:
    return [
        str(edge),
        f"--app={url}",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--window-size=1600,1000",
    ]


def backend_answering(url: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(f"{url}health", timeout=timeout) as response:  # noqa: S310 - loopback
            return response.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def backend_command(config_path: str | None) -> list[str]:
    command = [sys.executable, "-m", "johanna"]
    if config_path:
        command += ["--config", config_path]
    return command


def start_backend(config_path: str | None) -> subprocess.Popen:
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    return subprocess.Popen(backend_command(config_path), creationflags=flags)  # noqa: S603


def wait_until_answering(
    url: str,
    timeout: float = STARTUP_WAIT_S,
    probe: Callable[[str], bool] = backend_answering,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> bool:
    deadline = clock() + timeout
    while clock() < deadline:
        if probe(url):
            return True
        sleep(0.5)
    return probe(url)


def open_window(url: str, environ: Mapping[str, str] = os.environ) -> str:
    edge = find_edge(environ)
    if edge is None:
        webbrowser.open(url)
        return "browser"
    profile = profile_dir(environ)
    profile.mkdir(parents=True, exist_ok=True)
    subprocess.Popen(edge_command(edge, url, profile))  # noqa: S603 - fixed executable
    return "edge-app"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Open Johanna as a desktop window")
    parser.add_argument("--config", help="TOML configuration file (same as the backend)")
    parser.add_argument(
        "--no-start", action="store_true", help="only open the window; never start the backend"
    )
    args = parser.parse_args(argv)
    try:
        config = AppConfig.load(args.config)
    except ConfigurationError as exc:
        print(f"Johanna configuration error: {exc}")
        return 2
    url = local_url(config.server.host, config.server.port)
    if not backend_answering(url):
        if args.no_start:
            print(f"The Johanna backend is not answering at {url}.")
            return 1
        print("Starting the Johanna backend in a new console window…")
        start_backend(args.config)
        if not wait_until_answering(url):
            print(f"The Johanna backend did not answer at {url}; see its console window.")
            return 1
    print(f"Opening Johanna ({open_window(url)}) at {url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
