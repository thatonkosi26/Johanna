"""Calendar refresh restart (2026-12-10): reports a disabled or unconfigured calendar, never
restarts a running refresher and never fetches from the provider itself."""

from __future__ import annotations

from datetime import UTC, datetime

from johanna.backend.data_services import CalendarService


class Worker:
    def __init__(self, state: str) -> None:
        self.state, self.starts = state, 0

    def status(self) -> dict:
        return {"state": self.state}

    def start(self) -> None:
        self.starts += 1
        self.state = "running"


def _service(tmp_path, *, enabled=True, worker=None) -> CalendarService:
    service = CalendarService(
        snapshot_dir=tmp_path / "snapshots",
        collector_state_path=tmp_path / "calendar.json",
        enabled=enabled,
        refresh_task=None,
        clock=lambda: datetime(2026, 12, 10, tzinfo=UTC),
    )
    service._worker = worker
    return service


def test_disabled_and_unconfigured_calendars_are_reported_not_changed(tmp_path) -> None:
    worker = Worker("stopped")
    assert _service(tmp_path, enabled=False, worker=worker).retry_refresh()["result"] == "disabled"
    assert worker.starts == 0
    assert _service(tmp_path, worker=None).retry_refresh()["result"] == "not_configured"


def test_a_running_refresher_is_left_alone(tmp_path) -> None:
    worker = Worker("running")
    assert _service(tmp_path, worker=worker).retry_refresh()["result"] == "running"
    assert worker.starts == 0


def test_a_stopped_or_failed_refresher_is_restarted(tmp_path) -> None:
    for state in ("stopped", "exited", "error"):
        worker = Worker(state)
        service = _service(tmp_path, worker=worker)
        assert service.retry_refresh()["result"] == "restarted"
        assert worker.starts == 1 and service.status()["state"] == "running"
