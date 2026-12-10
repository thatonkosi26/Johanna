"""D1 browser-failure policy (2026-12-08): classification, evidence extraction, append-only
recording, the pytest hook and the individual re-run classifier, end to end in subprocesses.
No real browser is needed: the end-to-end cases run tiny ``browser``-marked tests in a
temporary project whose conftest imports the real hook."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

import browser_failure_policy as policy
import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "classify_browser_failures.py"
EVIDENCE = [{"kind": "browser_network_error", "error": "net::ERR_NO_BUFFER_SPACE"}]


# ====================================================================== classification (pure)
def test_no_rerun_means_pending_and_counts_as_failure() -> None:
    out = policy.classify({"environmental_evidence": EVIDENCE}, None)
    assert out["classification"] == policy.PENDING_RERUN and out["counts_as_failure"]


@pytest.mark.parametrize("outcome", ["invalid", "error", None])
def test_an_invalid_rerun_is_still_pending(outcome) -> None:
    rerun = {"outcome": outcome, "returncode": 5, "invalid_reason": "0 test cases executed"}
    out = policy.classify({"environmental_evidence": EVIDENCE}, rerun)
    assert out["classification"] == policy.PENDING_RERUN and out["counts_as_failure"]
    # review D1-3: an executed but invalid re-run says so (it is recorded, not missing)
    assert "re-run was invalid (0 test cases executed)" in out["rationale"]


def test_a_failed_rerun_is_reproduced_even_with_network_evidence() -> None:
    out = policy.classify({"environmental_evidence": EVIDENCE}, {"outcome": "failed"})
    assert out["classification"] == policy.REPRODUCED and out["counts_as_failure"]


def test_not_reproducing_without_evidence_is_never_environmental() -> None:
    out = policy.classify({"environmental_evidence": []}, {"outcome": "passed"})
    assert out["classification"] == policy.UNEXPLAINED and out["counts_as_failure"]
    assert "not evidence of an environmental cause" in out["rationale"]


def test_environmental_needs_evidence_and_a_passing_individual_rerun() -> None:
    out = policy.classify({"environmental_evidence": EVIDENCE}, {"outcome": "passed"})
    assert out["classification"] == policy.ENVIRONMENTAL and not out["counts_as_failure"]
    assert "net::ERR_NO_BUFFER_SPACE" in out["rationale"]


# ====================================================================== evidence extraction
def test_resource_errors_are_evidence_but_application_answers_are_not() -> None:
    failures = [
        {"error": "net::ERR_NO_BUFFER_SPACE", "url": "http://127.0.0.1/a"},
        {"error": "net::ERR_CONNECTION_REFUSED", "url": "http://127.0.0.1/b"},
        {"error": "net::ERR_CONNECTION_RESET", "url": "http://127.0.0.1/c"},
        {"error": "net::ERR_EMPTY_RESPONSE", "url": "http://127.0.0.1/d"},
        {"error": "net::ERR_ABORTED", "url": "http://127.0.0.1/e"},
    ]
    items = policy.environmental_evidence(failures)
    assert [i["error"] for i in items] == ["net::ERR_NO_BUFFER_SPACE"]


def test_only_resource_exhaustion_on_the_devtools_socket_qualifies() -> None:
    transport = [
        {"exception": "OSError", "errno": None, "winerror": 10055, "cdp_method": "x"},
        {"exception": "ConnectionResetError", "errno": 10054, "winerror": 10054},
        {"exception": "ConnectionAbortedError", "errno": 10053, "winerror": 10053},
        {"exception": "ConnectionError", "errno": None, "winerror": None},
    ]
    items = policy.environmental_evidence([], transport)
    assert len(items) == 1 and items[0]["kind"] == "devtools_transport_resource_error"
    assert "winerror=10055" in items[0]["error"]


def test_failure_text_is_never_evidence() -> None:
    """Review D1-1: environmental_evidence takes no text at all, and a recorded failure whose
    message names a socket or network error has no evidence without structured records."""
    import inspect  # noqa: PLC0415

    assert list(inspect.signature(policy.environmental_evidence).parameters) == [
        "network_failures",
        "transport_errors",
    ]
    text = "AssertionError: ConnectionResetError [WinError 10055] net::ERR_NO_BUFFER_SPACE"
    record = policy.build_failure_record("t::x", "call", text, [], run_id="r")
    assert record["environmental_evidence"] == []


# ====================================================================== recording
class _Item:
    def __init__(self, browser: bool, rootpath: Path) -> None:
        self.nodeid = "tests/test_x.py::test_y"
        self._browser = browser
        self.config = SimpleNamespace(rootpath=rootpath)

    def get_closest_marker(self, name):
        return object() if (name == "browser" and self._browser) else None


def _report(failed: bool, when: str = "call", text: str = "AssertionError: x"):
    return SimpleNamespace(failed=failed, when=when, longrepr=text)


@pytest.fixture
def directory(tmp_path, monkeypatch) -> Path:
    target = tmp_path / "failures"
    monkeypatch.setenv("JOHANNA_BROWSER_FAILURE_DIR", str(target))
    monkeypatch.setenv("JOHANNA_BROWSER_RUN_ID", "run-1")
    monkeypatch.delenv("JOHANNA_BROWSER_RERUN_OF", raising=False)
    monkeypatch.setattr(policy, "_RUN", {})
    monkeypatch.setattr(policy, "socket_summary", lambda: {"available": False})
    return target


def test_only_failed_browser_tests_are_recorded(directory, tmp_path) -> None:
    assert policy.record_report(_Item(False, tmp_path), _report(True)) is None
    assert policy.record_report(_Item(True, tmp_path), _report(False)) is None
    assert not directory.exists()
    record = policy.record_report(_Item(True, tmp_path), _report(True, "setup"))
    assert record is not None and record["phase"] == "setup"
    [stored] = policy.read_jsonl(directory / "failures-run-1.jsonl")
    assert stored["failure_id"] == record["failure_id"]
    assert stored["nodeid"] == "tests/test_x.py::test_y"
    assert stored["rootdir"] == str(tmp_path)
    assert stored["environmental_evidence"] == []


def test_records_are_appended_never_rewritten(directory, tmp_path) -> None:
    for _ in range(3):
        policy.record_report(_Item(True, tmp_path), _report(True))
    assert len(policy.read_jsonl(directory / "failures-run-1.jsonl")) == 3


def test_a_rerun_failure_goes_to_the_rerun_file(directory, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("JOHANNA_BROWSER_RERUN_OF", "abc")
    record = policy.record_report(_Item(True, tmp_path), _report(True))
    assert record["rerun_of"] == "abc"
    assert policy.read_jsonl(directory / "reruns.jsonl")[0]["rerun_of"] == "abc"
    assert not list(directory.glob("failures-*.jsonl"))


def test_long_failure_text_is_truncated_and_flagged(directory, tmp_path) -> None:
    record = policy.record_report(_Item(True, tmp_path), _report(True, text="x" * 30_000))
    assert len(record["failure_text"]) == policy.MAX_TEXT and record["failure_text_truncated"]


class _FakeBrowser:
    def __init__(self, failures, transport=()) -> None:
        self._failures, self._transport = list(failures), list(transport)

    def network_failures_since(self, since):
        return [f for f in self._failures if f["monotonic"] >= since]

    def transport_errors_since(self, since):
        return [t for t in self._transport if t["monotonic"] >= since]


def test_only_evidence_inside_the_failing_tests_window_counts(directory, tmp_path, monkeypatch):
    """Review D1-4: a module-scoped browser's earlier failures are not this test's evidence."""
    import browser_harness  # noqa: PLC0415

    item = _Item(True, tmp_path)
    old = {"error": "net::ERR_INSUFFICIENT_RESOURCES", "monotonic": 10.0}
    fake = _FakeBrowser([old])
    monkeypatch.setattr(browser_harness, "live_browsers", lambda: [fake])
    monkeypatch.setattr(policy, "_TEST_START", {item.nodeid: 20.0})
    record = policy.record_report(item, _report(True))
    assert record["network_failures"] == [] and record["environmental_evidence"] == []
    fake._failures.append({"error": "net::ERR_NO_BUFFER_SPACE", "monotonic": 25.0})
    record = policy.record_report(item, _report(True))
    assert [e["error"] for e in record["environmental_evidence"]] == ["net::ERR_NO_BUFFER_SPACE"]
    assert record["evidence_window_start_monotonic"] == 20.0


def test_without_a_recorded_start_no_evidence_is_taken(directory, tmp_path, monkeypatch):
    import browser_harness  # noqa: PLC0415

    fake = _FakeBrowser([{"error": "net::ERR_NO_BUFFER_SPACE", "monotonic": 1.0}])
    monkeypatch.setattr(browser_harness, "live_browsers", lambda: [fake])
    monkeypatch.setattr(policy, "_TEST_START", {})
    record = policy.record_report(_Item(True, tmp_path), _report(True))
    assert record["environmental_evidence"] == []  # fail closed


def test_the_harness_records_its_own_transport_errors_structurally() -> None:
    import browser_harness  # noqa: PLC0415

    page = object.__new__(browser_harness.Browser)
    page._init_network_diagnostics()
    exc = OSError(105, "No buffer space available")
    page._record_transport_error("Runtime.evaluate", exc)
    [error] = page.transport_errors_since(0.0)
    assert error["exception"] == "OSError" and error["errno"] == 105
    assert error["cdp_method"] == "Runtime.evaluate"
    assert page.transport_errors_since(error["monotonic"] + 1) == []


def test_the_harness_registers_live_browsers_weakly() -> None:
    import browser_harness  # noqa: PLC0415

    assert isinstance(browser_harness._LIVE, browser_harness.weakref.WeakSet)
    assert browser_harness.live_browsers() == list(browser_harness._LIVE)


def test_the_conftest_wires_the_hook() -> None:
    import conftest  # noqa: PLC0415

    assert conftest.pytest_runtest_makereport is policy.pytest_runtest_makereport
    assert conftest.pytest_runtest_setup is policy.pytest_runtest_setup


# ====================================================================== end to end
_CONFTEST = f"""
import sys
sys.path.insert(0, {str(REPO / "tests")!r})
from browser_failure_policy import pytest_runtest_makereport, pytest_runtest_setup  # noqa
"""
_TESTS = """
import time
from pathlib import Path

import browser_harness
import pytest

HERE = Path(__file__).parent


class FakeBrowser:
    def __init__(self):
        self.failures = []

    def network_failures_since(self, since):
        return [f for f in self.failures if f["monotonic"] >= since]

    def transport_errors_since(self, since):
        return []


FAKE = FakeBrowser()  # a strong reference keeps it in the weak registry
browser_harness._LIVE.add(FAKE)


def _first_time(name):
    marker = HERE / f".seen-{name}"
    if marker.exists():
        return False
    marker.write_text("1")
    return True


@pytest.mark.browser
def test_flaky_with_network_evidence():
    if _first_time("net"):
        FAKE.failures.append({"error": "net::ERR_NO_BUFFER_SPACE", "url": "/api/x",
                              "monotonic": time.monotonic()})
        raise AssertionError("timed out")


@pytest.mark.browser
def test_flaky_without_evidence():
    if _first_time("plain"):
        raise AssertionError("assert 'loading' == 'ready'")


@pytest.mark.browser
def test_flaky_app_bug_naming_a_socket_error():
    # review D1-1: text naming socket errors is not evidence
    if _first_time("text"):
        raise AssertionError("backend: ConnectionResetError [WinError 10055] ERR_NO_BUFFER_SPACE")


@pytest.mark.browser
def test_evidence_then_skips_on_rerun():
    # review D1-2: a skipped re-run is not a pass
    if _first_time("skip"):
        FAKE.failures.append({"error": "net::ERR_NO_BUFFER_SPACE", "monotonic": time.monotonic()})
        raise AssertionError("timed out")
    pytest.skip("environment-dependent skip on the re-run")


@pytest.mark.browser
def test_always_fails():
    FAKE.failures.append({"error": "net::ERR_NO_BUFFER_SPACE", "monotonic": time.monotonic()})
    raise AssertionError("a real defect")


@pytest.mark.browser
def test_passes():
    pass


def test_not_a_browser_test_fails():
    raise AssertionError("ordinary failure: not recorded")
"""


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    project.mkdir()
    (project / "conftest.py").write_text(_CONFTEST, encoding="utf-8")
    (project / "test_inner.py").write_text(textwrap.dedent(_TESTS), encoding="utf-8")
    (project / "pytest.ini").write_text(
        "[pytest]\nmarkers =\n    browser: inner browser marker\n", encoding="utf-8"
    )
    return project


def _env(directory: Path) -> dict:
    import os  # noqa: PLC0415

    env = {k: v for k, v in os.environ.items() if not k.startswith("JOHANNA_BROWSER_")}
    env["JOHANNA_BROWSER_FAILURE_DIR"] = str(directory)
    env["JOHANNA_BROWSER_RUN_ID"] = "e2e"
    return env


def test_record_rerun_and_classify_end_to_end(tmp_path) -> None:
    project = _project(tmp_path)
    directory = tmp_path / "failures"
    env = _env(directory)
    first = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "test_inner.py"],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    # the hook changes nothing about the run: four failures are reported and the exit is 1
    assert first.returncode == 1, first.stdout + first.stderr
    assert "6 failed, 1 passed" in first.stdout
    recorded = policy.failure_records(directory, "e2e")
    assert sorted(r["nodeid"].split("::")[1] for r in recorded) == [
        "test_always_fails",
        "test_evidence_then_skips_on_rerun",
        "test_flaky_app_bug_naming_a_socket_error",
        "test_flaky_with_network_evidence",
        "test_flaky_without_evidence",
    ]
    evidence = {r["nodeid"].split("::")[1]: r["environmental_evidence"] for r in recorded}
    assert evidence["test_flaky_app_bug_naming_a_socket_error"] == []
    assert evidence["test_flaky_without_evidence"] == []
    # the evidence of one test never leaks into the next (window per test)
    assert len(evidence["test_flaky_with_network_evidence"]) == 1
    # without --rerun everything is PENDING_RERUN and the exit status is 1
    pending = subprocess.run(
        [sys.executable, str(SCRIPT), "--dir", str(directory)],
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert pending.returncode == 1 and pending.stdout.count("PENDING_RERUN") == 5
    # with --rerun each failure is re-run individually and classified
    report = tmp_path / "report.md"
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--dir", str(directory), "--rerun", "--report", str(report)],
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert done.returncode == 1, done.stdout + done.stderr  # two still count as failures
    latest = {
        v["nodeid"].split("::")[1]: v for v in policy.latest_classifications(directory).values()
    }
    assert latest["test_flaky_with_network_evidence"]["classification"] == policy.ENVIRONMENTAL
    assert latest["test_flaky_without_evidence"]["classification"] == policy.UNEXPLAINED
    assert latest["test_always_fails"]["classification"] == policy.REPRODUCED
    # review D1-1: a passing re-run of an app bug whose text names socket errors is unexplained
    text_case = latest["test_flaky_app_bug_naming_a_socket_error"]
    assert text_case["classification"] == policy.UNEXPLAINED
    # review D1-2: the skipped re-run (exit 0) is invalid, so it stays pending
    skipped = latest["test_evidence_then_skips_on_rerun"]
    assert skipped["classification"] == policy.PENDING_RERUN and skipped["counts_as_failure"]
    assert skipped["rerun"]["returncode"] == 0 and skipped["rerun"]["outcome"] == "invalid"
    assert "skipped" in skipped["rationale"]
    for verdict in latest.values():
        rerun = verdict["rerun"]
        assert rerun["command"][-1] == verdict["nodeid"]  # one test, on its own
        assert rerun["returncode"] in (0, 1)
    # the reproduced failure's re-run was recorded separately, linked to the original
    assert latest["test_always_fails"]["rerun"]["rerun_failure_ids"]
    # history is append-only: 5 pending lines, then 5 lines from the re-run pass
    lines = policy.read_jsonl(directory / "classifications.jsonl")
    assert [line["classification"] for line in lines[:5]] == [policy.PENDING_RERUN] * 5
    assert len(lines) == 10
    text = report.read_text(encoding="utf-8")
    assert "still counting as failures: 4" in text and "ENVIRONMENTAL" in text
    # final classifications are never re-classified by a later invocation
    again = subprocess.run(
        [sys.executable, str(SCRIPT), "--dir", str(directory), "--rerun"],
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert again.returncode == 1
    # only the still-pending (invalid re-run) failure is re-run and re-classified: 1 new line
    assert len(policy.read_jsonl(directory / "classifications.jsonl")) == 11
    assert json.loads((directory / "classifications.jsonl").read_text().splitlines()[0])


def test_a_clean_directory_exits_zero(tmp_path) -> None:
    directory = tmp_path / "none"
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--dir", str(directory)],
        env=_env(directory),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0 and "Recorded failures: 0" in done.stdout


def test_a_relative_interpreter_path_is_resolved_before_the_rerun(tmp_path) -> None:
    """The re-run executes from the recorded rootdir; a relative --python must still work."""
    project = _project(tmp_path)
    directory = tmp_path / "failures"
    env = _env(directory)
    subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q",
         "test_inner.py::test_always_fails"],
        cwd=project, env=env, capture_output=True, text=True, timeout=300, check=False,
    )  # fmt: skip
    relative = os.path.relpath(sys.executable, tmp_path)
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--dir", str(directory), "--rerun", "--python", relative],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300, check=False,
    )  # fmt: skip
    assert done.returncode == 1, done.stdout + done.stderr
    [verdict] = policy.latest_classifications(directory).values()
    assert verdict["classification"] == policy.REPRODUCED
    assert Path(verdict["rerun"]["command"][0]).is_absolute()


# ====================================================================== raw-count reconciliation
def _classifier():
    import importlib.util  # noqa: PLC0415

    spec = importlib.util.spec_from_file_location("classify_browser_failures", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_LOG = """\
........F...E
=========================== short test summary info ===========================
FAILED tests/test_browser_smoke.py::test_a - AssertionError: Timed out
FAILED tests/test_journal.py::test_b - assert 1 == 2
ERROR tests/test_browser_x.py::test_c - RuntimeError
SKIPPED [1] tests\test_journal_store.py:107: POSIX chmod
2 failed, 6428 passed, 1 skipped, 1 error in 2000.00s (0:33:20)
"""


def test_raw_counts_keep_every_failed_and_errored_id() -> None:
    raw = _classifier().raw_counts(_LOG)
    assert raw["counts"] == {"failed": 2, "passed": 6428, "skipped": 1, "errors": 1}
    assert raw["failed_ids"] == [
        "tests/test_browser_smoke.py::test_a",
        "tests/test_browser_x.py::test_c",
        "tests/test_journal.py::test_b",
    ]


def test_only_environmental_failures_are_excluded_from_the_raw_count() -> None:
    module = _classifier()
    raw = module.raw_counts(_LOG)
    results = [
        {"nodeid": "tests/test_browser_smoke.py::test_a", "counts_as_failure": False},
        {"nodeid": "tests/test_browser_x.py::test_c", "counts_as_failure": True},
    ]
    rec = module.reconcile(raw, results)
    assert rec["excluded_environmental"] == ["tests/test_browser_smoke.py::test_a"]
    # the unexplained browser error and the non-browser failure both still count
    assert rec["still_counting"] == [
        "tests/test_browser_x.py::test_c",
        "tests/test_journal.py::test_b",
    ]
    text = module.report([], Path("."), raw)
    assert "2 failed, 6428 passed, 1 skipped, 1 error" in text


def _run_with_log(
    tmp_path, log_text: str, run_id: str | None = "e2e", directory: Path | None = None
) -> subprocess.CompletedProcess:
    directory = directory or tmp_path / "failures"
    log = tmp_path / "run.txt"
    log.write_text(log_text, encoding="utf-8")
    extra = ["--run-id", run_id] if run_id else []
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--dir", str(directory), "--pytest-log", str(log), *extra],
        env=_env(directory), capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip


def test_a_non_browser_failure_keeps_the_exit_status_failing(tmp_path) -> None:
    done = _run_with_log(tmp_path, _LOG)
    assert done.returncode == 1 and "still counting as failures: 3" in done.stdout


def test_an_unreadable_log_fails_closed(tmp_path) -> None:
    assert _run_with_log(tmp_path, "interrupted, no summary\n").returncode == 1


def test_a_clean_log_with_no_records_exits_zero(tmp_path) -> None:
    done = _run_with_log(tmp_path, "6431 passed, 1 skipped in 2464.93s (0:41:04)\n")
    assert done.returncode == 0 and "still counting as failures: 0" in done.stdout


def test_a_pytest_log_needs_the_run_id_of_its_run(tmp_path) -> None:
    done = _run_with_log(tmp_path, "6431 passed, 1 skipped in 2464.93s (0:41:04)\n", run_id=None)
    assert done.returncode == 2 and "--pytest-log requires --run-id" in done.stderr


def test_another_runs_environmental_verdict_never_excuses_this_runs_failure(tmp_path) -> None:
    """Final review D1-R1: RUN1 classified test_a ENVIRONMENTAL; RUN2's log fails test_a with
    no record of its own. Reconciled against RUN2 only, it still counts."""
    directory = tmp_path / "failures"
    record = policy.build_failure_record(
        "tests/test_browser_smoke.py::test_a", "call", "", [], run_id="RUN1"
    )
    policy.append_jsonl(directory / "failures-RUN1.jsonl", record)
    policy.append_jsonl(
        directory / "classifications.jsonl",
        {
            "failure_id": record["failure_id"],
            "run_id": "RUN1",
            "nodeid": record["nodeid"],
            "phase": "call",
            "classification": policy.ENVIRONMENTAL,
            "counts_as_failure": False,
            "rationale": "earlier run",
            "environmental_evidence": [],
            "rerun": {"outcome": "passed", "returncode": 0},
        },
    )
    log = (
        "FAILED tests/test_browser_smoke.py::test_a - AssertionError: product defect\n"
        "1 failed, 6430 passed in 2000.00s\n"
    )
    done = _run_with_log(tmp_path, log, run_id="RUN2", directory=directory)
    assert done.returncode == 1 and "still counting as failures: 1" in done.stdout


@pytest.mark.parametrize(
    "tail",
    [
        "!!!!!!!!!!!!!!!!!!!! KeyboardInterrupt !!!!!!!!!!!!!!!!!!!!\n5 passed in 3.00s\n",
        "5 passed in 3.00s\nexit=2\n",
        "Interrupted: 1 error during collection\n5 passed in 3.00s\n",
    ],
)
def test_an_interrupted_run_fails_closed(tmp_path, tail) -> None:
    """Final review D1-3: a summary printed by an interrupted or aborted run is incomplete."""
    done = _run_with_log(tmp_path, tail)
    assert done.returncode == 1 and "interrupted or aborted" in done.stdout


def test_a_completed_run_with_its_exit_line_is_accepted(tmp_path) -> None:
    done = _run_with_log(tmp_path, "6431 passed, 1 skipped in 2464.93s (0:41:04)\nexit=0\n")
    assert done.returncode == 0


def test_a_traceback_mentioning_keyboardinterrupt_is_not_an_interruption(tmp_path) -> None:
    """A completed run's traceback can print pytest's ``reraise`` tuple (2026-12-09 run): the
    word alone is not an interruption marker. The run is complete; it still exits 0 only
    because nothing counts as a failure."""
    tail = (
        "reraise = (<class '_pytest.outcomes.Exit'>, <class 'KeyboardInterrupt'>)\n"
        "6431 passed, 1 skipped in 2464.93s (0:41:04)\nexit=0\n"
    )
    done = _run_with_log(tmp_path, tail)
    assert done.returncode == 0 and "interrupted or aborted" not in done.stdout
