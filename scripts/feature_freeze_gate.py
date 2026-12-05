"""Feature-freeze gate: the prefix-invariance and no-lookahead harness must pass in full, and no
known production lookahead risk may remain unresolved.

The Phase 2 feature freeze ("Phase 2 acceptance and feature freeze", roadmap 7 Dec) may be
declared complete only when this gate reports PERMITTED. It runs
``tests/test_feature_prefix_invariance.py`` (or evaluates an existing JUnit XML result) and
refuses the freeze -- exit code 1, BLOCKED -- unless:

1. the coverage registry (``tests/feature_harness.FEATURES``) and the audit reconciliation
   (``AUDIT_ROWS``) list exactly the audited features;
2. pytest exited 0;
3. the harness produced results, and none failed, errored or was skipped (an expected failure
   counts as skipped: a skip is never a pass);
4. every feature names at least one prefix-invariance and one no-lookahead test, and every
   named test ran (at least one case) and every one of its cases passed;
5. the known-risk register (``KNOWN_RISKS``) holds every audited risk (L-P1..L-P4) with a valid
   status, a detection test and its verification tests, all of which ran and passed; no risk
   is "unresolved" or "corrected_pending_review" (a correction whose evidence has not been
   independently reviewed); a risk of kind "production_lookahead" (L-P3) passes only as
   "resolved" -- never as "mitigated" or "by_design"; and "resolved" always needs evidence and
   a completed review (``review.reviewed`` true, with reviewer and date).

A passing harness is therefore not enough: while L-P3 is unresolved or awaiting review of its
correction, a clean run is BLOCKED. This is the harness criterion only: the gate never
declares the freeze itself, which still needs the other Phase 2 acceptance criteria and the
user's acceptance.

Usage::

    python scripts/feature_freeze_gate.py                # run the harness, then evaluate
    python scripts/feature_freeze_gate.py --junit FILE   # evaluate an existing JUnit result

Exit codes: 0 PERMITTED, 1 BLOCKED, 2 the gate itself could not run (never a pass).
"""

from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
HARNESS = "tests/test_feature_prefix_invariance.py"
PASSED, FAILED, ERROR, SKIPPED = "passed", "failed", "error", "skipped"
REQUIRED_RISKS = ("L-P1", "L-P2", "L-P3", "L-P4")  # the Day 1 audit's lookahead register
STATUSES = ("unresolved", "corrected_pending_review", "mitigated", "by_design", "resolved")
PERMITTED_EXIT, BLOCKED_EXIT, ERROR_EXIT = 0, 1, 2


def load_registry(root: Path = ROOT) -> dict[str, Any]:
    """The harness registry from ``tests/feature_harness.py``."""
    for path in (root / "src", root / "tests"):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    spec = importlib.util.spec_from_file_location(
        "feature_harness", root / "tests" / "feature_harness.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("tests/feature_harness.py cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {
        "features": dict(module.FEATURES),
        "audit_ids": tuple(module.AUDIT_FEATURE_IDS),
        "audit_rows": dict(module.AUDIT_ROWS),
        "risks": dict(module.KNOWN_RISKS),
        "harness": module.HARNESS_MODULE,
        "modules": tuple(module.GATE_MODULES),
    }


def parse_junit(path: Path) -> list[dict[str, str]]:
    """Every test case of a JUnit XML file as ``{"name", "classname", "outcome"}``."""
    cases = []
    for case in ET.parse(path).getroot().iter("testcase"):
        outcome = PASSED
        for child in case:
            if child.tag in ("failure", FAILED):
                outcome = FAILED
            elif child.tag == ERROR:
                outcome = ERROR
            elif child.tag == SKIPPED and outcome == PASSED:
                outcome = SKIPPED
        cases.append(
            {"name": case.get("name", ""), "classname": case.get("classname", ""),
             "outcome": outcome}
        )  # fmt: skip
    return cases


def _matches(reference: str, name: str) -> bool:
    return name == reference or name.startswith(reference + "[")


def _test_problem(reference: str, cases: list[dict[str, str]]) -> str | None:
    matched = [c for c in cases if _matches(reference, c["name"])]
    if not matched:
        return f"{reference} did not run"
    if any(c["outcome"] != PASSED for c in matched):
        return f"{reference} not passed"
    return None


def risk_problems(risks: Any, cases: list[dict[str, str]]) -> list[str]:
    """Blocking reasons from the known-risk register (empty: no risk blocks the freeze)."""
    if not isinstance(risks, Mapping) or not risks:
        return ["known-risk register missing or empty"]
    reasons = [f"{rid}: missing from the known-risk register" for rid in REQUIRED_RISKS
               if rid not in risks]  # fmt: skip
    for rid, risk in risks.items():
        if not isinstance(risk, Mapping):
            reasons.append(f"{rid}: malformed record")
            continue
        status, kind = risk.get("status"), risk.get("kind")
        evidence = str(risk.get("evidence") or "").strip()
        if status not in STATUSES:
            reasons.append(f"{rid}: invalid status {status!r}")
        elif status == "unresolved":
            label = "production lookahead risk" if kind == "production_lookahead" else "risk"
            reasons.append(f"{rid}: unresolved {label} (detected, not fixed)")
        elif status == "corrected_pending_review":
            reasons.append(f"{rid}: corrected; resolution evidence awaiting independent review")
        elif kind == "production_lookahead" and status != "resolved":
            reasons.append(f"{rid}: production lookahead risk cannot pass as {status!r}")
        if status in ("resolved", "corrected_pending_review") and not evidence:
            reasons.append(f"{rid}: {status} without evidence")
        if status == "resolved":
            review = risk.get("review") if isinstance(risk.get("review"), Mapping) else {}
            if not (review.get("reviewed") is True and review.get("reviewer")
                    and review.get("date")):  # fmt: skip
                reasons.append(f"{rid}: marked resolved without a completed independent review")
        test = risk.get("test")
        if not test:
            reasons.append(f"{rid}: no detection test")
        for name in [test, *(risk.get("verification_tests") or [])] if test else []:
            problem = _test_problem(name, cases)
            if problem:
                reasons.append(f"{rid}: {problem}")
        if status in ("resolved", "corrected_pending_review") and not risk.get(
            "verification_tests"
        ):
            reasons.append(f"{rid}: {status} without verification tests")
    return reasons


def evaluate(
    registry: Mapping[str, Mapping[str, Any]],
    audit_ids: Iterable[str],
    cases: list[dict[str, str]],
    *,
    pytest_exit: int | None,
    risks: Any,
    audit_rows: Mapping[str, Any] | None = None,
) -> tuple[bool, list[str], dict[str, str]]:
    """``(permitted, blocking reasons, per-feature status)``; pure."""
    reasons: list[str] = []
    audit = list(audit_ids)
    if sorted(registry) != sorted(audit) or len(set(audit)) != len(audit):
        missing = sorted(set(audit) - set(registry))
        extra = sorted(set(registry) - set(audit))
        reasons.append(f"registry does not match the audit (missing {missing}, extra {extra})")
    if audit_rows is not None and sorted(audit_rows) != sorted(audit):
        reasons.append("audit reconciliation (AUDIT_ROWS) does not match the audited features")
    if pytest_exit is not None and pytest_exit != 0:
        reasons.append(f"pytest exited {pytest_exit}")
    if not cases:
        reasons.append("the harness produced no test results")
    for c in cases:
        if c["outcome"] != PASSED:
            reasons.append(f"{c['outcome']}: {c['name']}")
    per_feature: dict[str, str] = {}
    for fid in audit:
        entry = registry.get(fid) or {}
        problems = []
        for kind in ("prefix_tests", "lookahead_tests"):
            refs = list(entry.get(kind) or [])
            if not refs:
                problems.append(f"no {kind}")
            problems += [p for ref in refs if (p := _test_problem(ref, cases))]
        per_feature[fid] = "covered" if not problems else "; ".join(dict.fromkeys(problems))
        if problems:
            reasons.append(f"{fid}: {per_feature[fid]}")
    reasons += risk_problems(risks, cases)
    return not reasons, reasons, per_feature


def decide(reg: Mapping[str, Any], cases: list[dict[str, str]], pytest_exit: int | None):
    """``(exit code, status, reasons, per-feature)`` for a loaded registry and results."""
    permitted, reasons, per_feature = evaluate(
        reg["features"], reg["audit_ids"], cases, pytest_exit=pytest_exit,
        risks=reg.get("risks"), audit_rows=reg.get("audit_rows"),
    )  # fmt: skip
    if permitted:
        return PERMITTED_EXIT, "PERMITTED", reasons, per_feature
    return BLOCKED_EXIT, "BLOCKED", reasons, per_feature


def run_harness(junit: Path, modules=(HARNESS,), root: Path = ROOT) -> int:
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rfEs",
               *modules, f"--junitxml={junit}"]  # fmt: skip
    return subprocess.run(command, cwd=root, check=False).returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--junit", type=Path, help="evaluate this JUnit XML instead of running")
    args = parser.parse_args(argv)
    try:
        reg = load_registry()
        if reg["harness"] != HARNESS or HARNESS not in reg["modules"]:
            raise RuntimeError(f"registry harness {reg['harness']!r} is not {HARNESS!r}")
        if args.junit:
            exit_code, cases = None, parse_junit(args.junit)
        else:
            with tempfile.TemporaryDirectory() as tmp:
                junit = Path(tmp) / "harness.xml"
                exit_code = run_harness(junit, reg["modules"])
                cases = parse_junit(junit) if junit.exists() else []
        code, status, reasons, per_feature = decide(reg, cases, exit_code)
    except Exception as exc:  # the gate itself failed: never a pass
        print(f"FEATURE FREEZE GATE ERROR: {type(exc).__name__}: {exc}")
        return ERROR_EXIT
    passed = sum(1 for c in cases if c["outcome"] == PASSED)
    print(f"harness cases: {len(cases)} ({passed} passed)")
    for fid, feature_status in per_feature.items():
        print(f"  {fid:6} {feature_status}")
    for rid, risk in reg["risks"].items():
        print(f"  {rid:6} risk: {risk.get('status')} ({risk.get('kind')})")
    if code == PERMITTED_EXIT:
        print("FEATURE FREEZE (harness criterion): PERMITTED")
    else:
        print("FEATURE FREEZE: BLOCKED")
        for reason in reasons:
            print(f"  - {reason}")
    return code


if __name__ == "__main__":
    sys.exit(main())
