"""D1 (approved 2026-12-08): traceable browser-failure policy.

A browser-only failure may be classified **ENVIRONMENTAL** only when all three hold:

1. recorded network-layer evidence supports an environmental cause;
2. the individual failed test was re-run on its own and is proven to have **passed** (one test
   executed with outcome passed: a skip, xfail, deselection or collection error is not a pass);
3. the re-run result and the supporting evidence are recorded.

Everything else stays a failure:

- ``PENDING_RERUN``: not yet re-run, or the re-run was invalid (counts as a failure);
- ``REPRODUCED``: the individual re-run failed too (a product or test defect until diagnosed);
- ``UNEXPLAINED_NOT_REPRODUCED``: the re-run passed but there is no environmental network
  evidence. Not reproducing is **not** evidence of an environmental cause.

**Evidence is structured only, never read from failure text** (independent review D1-1: an
application assertion message or a traceback source line can contain any phrase). It comes
from two records the harness keeps itself, and only those observed inside the failing test's
own run window (review D1-4: a module-scoped browser carries earlier tests' records):

- ``Network.loadingFailed`` events whose Chromium error names an OS/socket-resource condition
  (``ENVIRONMENTAL_NET_ERRORS``). Connection refused/reset/closed and empty responses are
  excluded: the application server can cause them;
- socket errors raised on the harness's **own DevTools connection**, recorded where they were
  caught, qualifying only for resource exhaustion (WSAENOBUFS / ENOBUFS). Resets of that
  connection are recorded as context but do not qualify.

How it is integrated:

- ``tests/conftest.py`` imports the hooks below. When a test marked ``browser`` fails (setup,
  call or teardown), one JSON record is appended to ``<dir>/failures-<run id>.jsonl``: test
  id, rootdir, phase, the failure text (context only), the windowed network failures and
  transport errors of every live harness browser, the qualifying evidence and a TCP
  socket-state summary (``netstat``; context only). The report is returned unchanged: no
  retry, no reclassification, no change to the exit status; a passing run writes nothing.
- ``scripts/classify_browser_failures.py`` re-runs each recorded failure individually
  (``--rerun``), appends the re-run outcome and the classification to
  ``classifications.jsonl`` and writes a Markdown report. Files are append-only.

``<dir>`` is ``JOHANNA_BROWSER_FAILURE_DIR`` or ``logs/browser-failures`` (git-ignored).
No assertion or timeout is changed by this module.
"""

from __future__ import annotations

import errno as errno_module
import json
import os
import platform
import subprocess
import sys
import time
import uuid
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

POLICY_VERSION = 2  # 2: structured, windowed evidence only; proven-pass re-runs (review fixes)
PROJECT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = PROJECT / "logs" / "browser-failures"
ENVIRONMENTAL = "ENVIRONMENTAL"
PENDING_RERUN = "PENDING_RERUN"
REPRODUCED = "REPRODUCED"
UNEXPLAINED = "UNEXPLAINED_NOT_REPRODUCED"
CLASSIFICATIONS = (ENVIRONMENTAL, PENDING_RERUN, REPRODUCED, UNEXPLAINED)
MAX_TEXT = 20_000

# Chromium net errors that name an OS or socket-resource condition, not an answer from the
# application. Connection refused/reset/closed/empty-response are deliberately absent.
ENVIRONMENTAL_NET_ERRORS = frozenset(
    {
        "net::ERR_NO_BUFFER_SPACE",
        "net::ERR_INSUFFICIENT_RESOURCES",
        "net::ERR_OUT_OF_MEMORY",
        "net::ERR_ADDRESS_IN_USE",
        "net::ERR_ADDRESS_UNREACHABLE",
        "net::ERR_NETWORK_CHANGED",
        "net::ERR_NETWORK_IO_SUSPENDED",
    }
)
# Resource exhaustion on the harness's own DevTools socket (structured errno / winerror).
WSAENOBUFS = 10055
RESOURCE_ERRNOS = frozenset({getattr(errno_module, "ENOBUFS", 105)})


def failure_dir() -> Path:
    configured = os.environ.get("JOHANNA_BROWSER_FAILURE_DIR")
    return Path(configured) if configured else DEFAULT_DIR


def utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


# ====================================================================== evidence
def environmental_evidence(
    network_failures: Iterable[Mapping[str, Any]],
    transport_errors: Iterable[Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    """The structured records that support an environmental cause (empty: none)."""
    items: list[dict[str, Any]] = []
    for failure in network_failures:
        error = failure.get("error")
        if isinstance(error, str) and error in ENVIRONMENTAL_NET_ERRORS:
            items.append(
                {
                    "kind": "browser_network_error",
                    "error": error,
                    "url": failure.get("url"),
                    "after_navigation_s": failure.get("after_navigation_s"),
                }
            )
    for item in transport_errors:
        if item.get("winerror") == WSAENOBUFS or item.get("errno") in RESOURCE_ERRNOS:
            items.append(
                {
                    "kind": "devtools_transport_resource_error",
                    "error": f"{item.get('exception')} errno={item.get('errno')} "
                    f"winerror={item.get('winerror')}",
                    "cdp_method": item.get("cdp_method"),
                }
            )
    return items


def socket_summary(timeout: float = 10.0) -> dict[str, Any]:
    """TCP connection states (counts only; supporting context, never classifying alone)."""
    try:
        command = ["netstat", "-an", "-p", "tcp"] if os.name == "nt" else ["netstat", "-ant"]
        out = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        return {"available": False, "reason": type(exc).__name__}
    counts: dict[str, int] = {}
    for line in out.splitlines():
        parts = line.split()
        if parts and parts[0].upper().startswith("TCP") and len(parts) >= 4:
            counts[parts[-1].upper()] = counts.get(parts[-1].upper(), 0) + 1
    return {"available": True, "tcp_states": dict(sorted(counts.items()))}


# ====================================================================== classification
def classify(original: Mapping[str, Any], rerun: Mapping[str, Any] | None) -> dict[str, Any]:
    """Apply the D1 policy to one recorded failure and its individual re-run (pure)."""
    evidence = list(original.get("environmental_evidence") or [])
    if rerun is None:
        return {
            "classification": PENDING_RERUN,
            "counts_as_failure": True,
            "rationale": "the individual re-run has not been performed",
        }
    if rerun.get("outcome") not in ("passed", "failed"):
        return {
            "classification": PENDING_RERUN,
            "counts_as_failure": True,
            "rationale": "the individual re-run was invalid ("
            + str(rerun.get("invalid_reason") or f"exit {rerun.get('returncode')}")
            + "): no proven result",
        }
    if rerun["outcome"] == "failed":
        return {
            "classification": REPRODUCED,
            "counts_as_failure": True,
            "rationale": "the individual re-run failed: treated as a product or test defect "
            "until diagnosed",
        }
    if not evidence:
        return {
            "classification": UNEXPLAINED,
            "counts_as_failure": True,
            "rationale": "the re-run passed but no environmental network-layer evidence was "
            "recorded; not reproducing is not evidence of an environmental cause",
        }
    return {
        "classification": ENVIRONMENTAL,
        "counts_as_failure": False,
        "rationale": "recorded network-layer evidence ("
        + ", ".join(sorted({str(i.get("error")) for i in evidence}))
        + ") and the individual re-run passed",
    }


# ====================================================================== append-only files
def append_jsonl(path: Path, record: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:  # append only: never rewritten
        handle.write(json.dumps(record, sort_keys=True, default=str) + "\n")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def failure_records(directory: Path, run_id: str | None = None) -> list[dict[str, Any]]:
    pattern = f"failures-{run_id}.jsonl" if run_id else "failures-*.jsonl"
    records: list[dict[str, Any]] = []
    for path in sorted(directory.glob(pattern)):
        records.extend(read_jsonl(path))
    return records


def latest_classifications(directory: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for item in read_jsonl(directory / "classifications.jsonl"):
        out[item["failure_id"]] = item  # later lines are later classifications
    return out


# ====================================================================== pytest hooks
_RUN: dict[str, Any] = {}
_TEST_START: dict[str, float] = {}  # nodeid -> time.monotonic() when its setup began


def _run_id() -> str:
    if "id" not in _RUN:
        _RUN["id"] = os.environ.get("JOHANNA_BROWSER_RUN_ID") or (
            datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + f"-{os.getpid()}"
        )
    return _RUN["id"]


def _live_records(since: float) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Network failures and transport errors of every live harness browser in the window."""
    try:
        from browser_harness import live_browsers  # noqa: PLC0415 (tests/ helper)
    except Exception:  # noqa: BLE001 - the policy must never break a test run
        return [], []
    failures: list[dict[str, Any]] = []
    transport: list[dict[str, Any]] = []
    for browser in live_browsers():
        try:
            failures.extend(browser.network_failures_since(since))
            transport.extend(browser.transport_errors_since(since))
        except Exception:  # noqa: BLE001
            continue
    return failures, transport


def build_failure_record(
    nodeid: str,
    phase: str,
    failure_text: str,
    network_failures: Sequence[Mapping[str, Any]],
    transport_errors: Sequence[Mapping[str, Any]] = (),
    *,
    run_id: str,
    rerun_of: str | None = None,
    sockets: Mapping[str, Any] | None = None,
    rootdir: str | None = None,
    window_start: float | None = None,
) -> dict[str, Any]:
    text = failure_text or ""
    return {
        "policy_version": POLICY_VERSION,
        "failure_id": uuid.uuid4().hex,
        "run_id": run_id,
        "rerun_of": rerun_of,
        "recorded_utc": utc_now(),
        "nodeid": nodeid,
        "rootdir": rootdir,
        "phase": phase,
        "failure_text": text[:MAX_TEXT],  # context only: never used as evidence
        "failure_text_truncated": len(text) > MAX_TEXT,
        "evidence_window_start_monotonic": window_start,
        "network_failures": [dict(f) for f in network_failures][:50],
        "transport_errors": [dict(t) for t in transport_errors][:50],
        "environmental_evidence": environmental_evidence(network_failures, transport_errors),
        "sockets": dict(sockets) if sockets is not None else None,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "browser": os.environ.get("JOHANNA_BROWSER"),
        "monotonic": time.monotonic(),
    }


def record_report(item: Any, report: Any) -> dict[str, Any] | None:
    """Record a failed report of a ``browser``-marked test (append-only); returns the record."""
    if not report.failed or item.get_closest_marker("browser") is None:
        return None
    # without a recorded start, no window can be trusted: no evidence (fail closed)
    since = _TEST_START.get(item.nodeid, float("inf"))
    failures, transport = _live_records(since)
    record = build_failure_record(
        item.nodeid,
        report.when,
        str(report.longrepr),
        failures,
        transport,
        run_id=_run_id(),
        rerun_of=os.environ.get("JOHANNA_BROWSER_RERUN_OF"),
        sockets=socket_summary(),
        rootdir=str(item.config.rootpath),
        window_start=None if since == float("inf") else since,
    )
    target = failure_dir()
    name = "reruns.jsonl" if record["rerun_of"] else f"failures-{record['run_id']}.jsonl"
    append_jsonl(target / name, record)
    return record


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: Any) -> None:
    """Marks the start of the test's evidence window (imported by ``tests/conftest.py``)."""
    _TEST_START[item.nodeid] = time.monotonic()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: Any, call: Any) -> Any:
    """Imported by ``tests/conftest.py``. Records a failed browser test; the report itself is
    returned unchanged (no retry, no reclassification, no change to the exit status)."""
    report = yield
    try:
        record_report(item, report)
    except Exception as exc:  # noqa: BLE001 - recording must never change a test outcome
        sys.stderr.write(f"browser failure policy: could not record ({type(exc).__name__})\n")
    return report
