"""D1 browser-failure policy: re-run recorded browser failures individually and classify them.

Usage (from the repository root, after a run that recorded failures)::

    python scripts/classify_browser_failures.py --rerun [--run-id ID] [--report PATH]

For every recorded failure (``failures-*.jsonl`` written by ``tests/browser_failure_policy``)
that has no final classification yet:

- without ``--rerun`` it is classified ``PENDING_RERUN`` (it counts as a failure);
- with ``--rerun`` the single test is run again on its own (one ``pytest <nodeid>`` subprocess,
  no retries). Its outcome is proven from a JUnit XML report: exactly one executed test case,
  passed or failed. A skip, xfail, deselection or collection error is an invalid re-run, so the
  failure stays PENDING_RERUN. It is then classified by ``browser_failure_policy.classify``.

Results are appended to ``classifications.jsonl`` (append-only; earlier lines are never edited)
and summarised in a Markdown report. Exit status: 0 only when no recorded failure still counts
as a failure, 1 otherwise, 2 for a usage error. A failure is ENVIRONMENTAL only with recorded
network-layer evidence AND a passing individual re-run; a re-run that merely passes is
UNEXPLAINED_NOT_REPRODUCED and still counts.

``--pytest-log`` adds the full run's raw pytest result to the report (summary line, counts and
every failed test id) and reconciles it: only failures classified ENVIRONMENTAL are excluded;
any other raw failure, browser or not, keeps the exit status at 1.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tests"))

import browser_failure_policy as policy  # noqa: E402

FINAL = (policy.ENVIRONMENTAL, policy.REPRODUCED, policy.UNEXPLAINED)
RERUN_TIMEOUT_S = 900
OUTPUT_TAIL = 4000


def junit_outcome(path: Path) -> tuple[str, str | None]:
    """The proven outcome of a single-test re-run from its JUnit XML (review D1-2).

    ``passed`` only when exactly one test case was executed with no failure, error or skip
    element; ``failed`` when that one case has a failure or error; otherwise ``invalid`` with a
    reason (skip, xfail, nothing executed, several cases, unreadable report)."""
    try:
        root = ElementTree.parse(path).getroot()  # noqa: S314 - our own pytest output
    except (OSError, ElementTree.ParseError) as exc:
        return "invalid", f"no readable JUnit report ({type(exc).__name__})"
    cases = list(root.iter("testcase"))
    if len(cases) != 1:
        return "invalid", f"{len(cases)} test cases executed (exactly 1 required)"
    children = {child.tag for child in cases[0]}
    if "skipped" in children:
        return "invalid", "the re-run was skipped or xfailed: not a pass"
    if children & {"failure", "error"}:
        return "failed", None
    return "passed", None


def rerun_one(record: dict[str, Any], directory: Path, python: str) -> dict[str, Any]:
    """Run the recorded test once on its own and return the re-run record."""
    env = {
        **os.environ,
        "JOHANNA_BROWSER_RERUN_OF": record["failure_id"],
        "JOHANNA_BROWSER_FAILURE_DIR": str(directory),
    }
    started = policy.utc_now()
    junit = directory / "reruns" / f"{record['failure_id']}-{uuid.uuid4().hex[:8]}.xml"
    junit.parent.mkdir(parents=True, exist_ok=True)
    command = [
        python, "-m", "pytest", "-p", "no:cacheprovider", "-q", "-rA",
        f"--junitxml={junit}", record["nodeid"],
    ]  # fmt: skip
    try:
        done = subprocess.run(
            command,
            cwd=record.get("rootdir") or str(REPO),
            env=env,
            capture_output=True,
            text=True,
            timeout=RERUN_TIMEOUT_S,
            check=False,
        )
        code, output = done.returncode, (done.stdout or "") + (done.stderr or "")
    except subprocess.TimeoutExpired as exc:
        code, output = None, f"re-run timed out after {RERUN_TIMEOUT_S} s: {exc}"
    # pytest exit 0 or 1 is required, AND the JUnit report must prove the single test's outcome
    # (exit 0 also covers skips, xfails and deselection). Anything else is invalid, so the
    # failure stays PENDING_RERUN.
    if code not in (0, 1):
        outcome, reason = "invalid", f"pytest exit {code}"
    else:
        outcome, reason = junit_outcome(junit)
        if outcome != "invalid" and (outcome == "passed") != (code == 0):
            outcome, reason = "invalid", f"exit {code} contradicts the JUnit outcome {outcome}"
    rerun_failures = [
        r["failure_id"]
        for r in policy.read_jsonl(directory / "reruns.jsonl")
        if r.get("rerun_of") == record["failure_id"]
    ]
    return {
        "command": command,
        "started_utc": started,
        "finished_utc": policy.utc_now(),
        "returncode": code,
        "outcome": outcome,
        "invalid_reason": reason,
        "junit_report": str(junit),
        "output_tail": output[-OUTPUT_TAIL:],
        "rerun_failure_ids": rerun_failures,
    }


def classify_all(
    directory: Path, *, run_id: str | None, rerun: bool, python: str
) -> list[dict[str, Any]]:
    previous = policy.latest_classifications(directory)
    results = []
    for record in policy.failure_records(directory, run_id):
        earlier = previous.get(record["failure_id"])
        if earlier and earlier["classification"] in FINAL:
            results.append(earlier)  # already final: never re-classified
            continue
        rerun_record = rerun_one(record, directory, python) if rerun else None
        verdict = policy.classify(record, rerun_record)
        entry = {
            "policy_version": policy.POLICY_VERSION,
            "failure_id": record["failure_id"],
            "run_id": record["run_id"],
            "nodeid": record["nodeid"],
            "phase": record["phase"],
            "classified_utc": policy.utc_now(),
            "environmental_evidence": record.get("environmental_evidence") or [],
            "network_failures": record.get("network_failures") or [],
            "rerun": rerun_record,
            **verdict,
        }
        policy.append_jsonl(directory / "classifications.jsonl", entry)
        results.append(entry)
    return results


_SUMMARY = re.compile(r"(\d+) (failed|passed|skipped|errors?|xfailed|xpassed|deselected)")
# "exit=N" is the line the documented regression procedure appends; only 0 and 1 are results
# Only pytest's own markers, at the start of a line: the "!!! KeyboardInterrupt !!!" banner, the
# "Interrupted:" line and a non-result exit code (2 = interrupted). A bare "KeyboardInterrupt"
# also occurs inside printed tracebacks of completed runs (pytest's own ``reraise`` tuple), so it
# is not evidence of an interruption (2026-12-09: it flagged a completed run as interrupted).
_INTERRUPTED = re.compile(r"^!{3,}|^Interrupted:|^exit=(?![01]\s*$)", re.MULTILINE)
_FAILED_ID = re.compile(r"^(?:FAILED|ERROR) (\S+)", re.MULTILINE)


def raw_counts(log_text: str) -> dict[str, Any]:
    """The raw pytest result of a full run, from its ``-q -rfE`` output: the counts of the
    final summary line and the ids of every failed or errored test (browser or not)."""
    lines = [line for line in log_text.splitlines() if _SUMMARY.search(line) and " in " in line]
    counts: dict[str, int] = {}
    if lines:
        for number, kind in _SUMMARY.findall(lines[-1]):
            counts["errors" if kind.startswith("error") else kind] = int(number)
    failed_ids = sorted({m.split(" - ")[0] for m in _FAILED_ID.findall(log_text)})
    # final review D1-3: an interrupted or aborted run is never a complete result
    interrupted = bool(_INTERRUPTED.search(log_text))
    return {"summary_line": lines[-1].strip() if lines else None, "counts": counts,
            "failed_ids": failed_ids, "interrupted": interrupted}  # fmt: skip


def reconcile(raw: dict[str, Any], results: list[dict[str, Any]]) -> dict[str, Any]:
    """Raw failures minus ONLY the recorded failures classified ENVIRONMENTAL. A raw failure
    with no browser record (any non-browser failure, or a browser failure the hook did not
    record) always counts."""
    environmental = {r["nodeid"] for r in results if not r["counts_as_failure"]}
    excluded = [n for n in raw["failed_ids"] if n in environmental]
    counting = [n for n in raw["failed_ids"] if n not in environmental]
    unexplained_count = (
        raw["counts"].get("failed", 0) + raw["counts"].get("errors", 0) - len(raw["failed_ids"])
    )
    return {"excluded_environmental": excluded, "still_counting": counting,
            "summary_without_ids": max(unexplained_count, 0)}  # fmt: skip


def report(
    results: list[dict[str, Any]], directory: Path, raw: dict[str, Any] | None = None
) -> str:
    counted = [r for r in results if r["counts_as_failure"]]
    lines = [
        f"# Browser failure classification (D1 policy v{policy.POLICY_VERSION})",
        "",
        f"Directory: `{directory}` · generated {policy.utc_now()}",
        "",
        f"Recorded failures: {len(results)} · still counting as failures: {len(counted)}",
        "",
        "A failure is ENVIRONMENTAL only with recorded network-layer evidence and a passing "
        "individual re-run. Not reproducing is not evidence of an environmental cause.",
        "",
    ]
    if raw is not None:
        rec = reconcile(raw, results)
        lines += [
            "## Raw pytest result (unchanged)",
            "",
            f"`{raw['summary_line']}`",
            "",
            *(
                ["- **the run was interrupted or aborted: not a complete result**"]
                if raw["interrupted"]
                else []
            ),  # fmt: skip
            f"- raw counts: {json.dumps(raw['counts'], sort_keys=True)}",
            f"- failed/errored test ids in the log: {len(raw['failed_ids'])}",
            f"- excluded as ENVIRONMENTAL (evidence below): {len(rec['excluded_environmental'])}",
            *[f"  - `{n}`" for n in rec["excluded_environmental"]],
            "- still counting as failures: "
            f"{len(rec['still_counting']) + rec['summary_without_ids']}",
            *[f"  - `{n}`" for n in rec["still_counting"]],
            "",
        ]
    if results:
        lines += [
            "| Test | Phase | Classification | Counts | Evidence | Re-run | Rationale |",
            "|---|---|---|---|---|---|---|",
        ]
        for r in results:
            evidence = ", ".join(str(i.get("error")) for i in r["environmental_evidence"]) or "—"
            rerun = r.get("rerun") or {}
            lines.append(
                f"| `{r['nodeid']}` | {r['phase']} | {r['classification']} | "
                f"{'yes' if r['counts_as_failure'] else 'no'} | {evidence} | "
                f"{rerun.get('outcome', 'not run')} (exit {rerun.get('returncode', '—')}) | "
                f"{r['rationale']} |"
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", type=Path, default=None, help="failure directory")
    parser.add_argument("--run-id", default=None, help="only this recorded run")
    parser.add_argument("--rerun", action="store_true", help="re-run each failure individually")
    parser.add_argument("--report", type=Path, default=None, help="Markdown report path")
    parser.add_argument("--python", default=sys.executable, help="interpreter for re-runs")
    parser.add_argument(
        "--pytest-log", type=Path, default=None, help="the full run's pytest -q -rfE output"
    )
    args = parser.parse_args(argv)
    directory = args.dir or policy.failure_dir()
    # an interpreter given as a relative path or a bare name is resolved here, because the
    # re-run executes from the recorded rootdir, not from the current directory
    # absolute(), not resolve(): a POSIX venv's bin/python is a symlink to the base interpreter,
    # and following it would drop the venv (final review D1-2)
    python = str(Path(shutil.which(args.python) or args.python).absolute())
    if args.pytest_log is not None and not args.run_id:
        # final review D1-R1: the raw log is reconciled ONLY against its own run's records,
        # never against another run's ENVIRONMENTAL classification of the same test
        parser.error("--pytest-log requires --run-id (the run that produced the log)")
    results = classify_all(directory, run_id=args.run_id, rerun=args.rerun, python=python)
    raw = (
        raw_counts(args.pytest_log.read_text(encoding="utf-8", errors="replace"))
        if (args.pytest_log)
        else None
    )
    text = report(results, directory, raw)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    if raw is not None:
        rec = reconcile(raw, results)
        incomplete = raw["summary_line"] is None or raw["interrupted"]
        if incomplete or rec["still_counting"] or rec["summary_without_ids"]:
            return 1  # a raw failure not justified as ENVIRONMENTAL, or an unreadable log
    return 1 if any(r["counts_as_failure"] for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
