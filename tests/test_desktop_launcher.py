"""Desktop shell launcher: pure helpers only (no browser or backend is started by these tests)."""

from __future__ import annotations

import ast
from pathlib import Path

from johanna.desktop import __main__ as desktop

SOURCE = Path(desktop.__file__)


def test_local_url_never_targets_a_wildcard_address() -> None:
    assert desktop.local_url("127.0.0.1", 8765) == "http://127.0.0.1:8765/"
    assert desktop.local_url("0.0.0.0", 8765) == "http://127.0.0.1:8765/"
    assert desktop.local_url("::1", 9000) == "http://[::1]:9000/"


def test_find_edge_prefers_program_files_and_reports_absence() -> None:
    env = {"PROGRAMFILES(X86)": r"C:\PF86", "PROGRAMFILES": r"C:\PF", "LOCALAPPDATA": r"C:\L"}
    found = desktop.find_edge(env, exists=lambda p: str(p).startswith(r"C:\PF"))
    assert found == Path(r"C:\PF86") / desktop.EDGE_RELATIVE
    assert desktop.find_edge(env, exists=lambda p: False) is None


def test_edge_app_command_uses_a_dedicated_profile() -> None:
    profile = desktop.profile_dir({"LOCALAPPDATA": r"C:\L"})
    assert profile == Path(r"C:\L") / "Johanna" / "desktop-profile"
    command = desktop.edge_command(Path("msedge.exe"), "http://127.0.0.1:8765/", profile)
    assert "--app=http://127.0.0.1:8765/" in command
    assert f"--user-data-dir={profile}" in command
    assert not any("disable-web-security" in part or "remote-debugging" in part for part in command)


def test_backend_command_runs_the_normal_backend() -> None:
    assert desktop.backend_command(None)[1:] == ["-m", "johanna"]
    assert desktop.backend_command("j.toml")[-2:] == ["--config", "j.toml"]


def test_wait_until_answering_polls_until_healthy_or_times_out() -> None:
    answers = iter([False, False, True])
    now = [0.0]
    assert desktop.wait_until_answering(
        "u", 10, probe=lambda u: next(answers), sleep=lambda s: now.__setitem__(0, now[0] + s),
        clock=lambda: now[0],
    )  # fmt: skip
    now[0] = 0.0
    assert not desktop.wait_until_answering(
        "u", 2, probe=lambda u: False, sleep=lambda s: now.__setitem__(0, now[0] + s),
        clock=lambda: now[0],
    )  # fmt: skip


def test_launcher_touches_no_execution_scheduler_or_configuration_writes() -> None:
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    imported = {
        node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert not any(
        part in name for name in imported for part in ("execution", "scheduler", "autonomy", "risk")
    )
    assert "order_send" not in SOURCE.read_text(encoding="utf-8")
