"""The feature-freeze gate (``scripts/feature_freeze_gate.py``) refuses the freeze on any failure,
error, skip, missing test, incomplete coverage, unresolved or unreviewed known risk (L-P3) or
gate error.

Every scenario checks the gate's exit code and status. Synthetic results only: the harness
itself is not run here (``decide`` takes the registry and the per-case outcomes). Registries
marked "hypothetical" exist only in this module; they are never evidence about the code."""

from __future__ import annotations

import copy
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "feature_freeze_gate", ROOT / "scripts" / "feature_freeze_gate.py"
)
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)
REGISTRY = gate.load_registry(ROOT)  # the real registry, as in the working tree
PENDING = "L-P3: corrected; resolution evidence awaiting independent review"


def _names(reg):
    names = {n for e in reg["features"].values() for n in e["prefix_tests"] + e["lookahead_tests"]}
    for risk in reg["risks"].values():
        names |= {risk["test"], *(risk.get("verification_tests") or [])}
    return names


def _all_passing(reg=REGISTRY):
    return [{"name": f"{n}[case]", "classname": "t", "outcome": "passed"} for n in _names(reg)]


def _lp3(reg=REGISTRY, **changes):
    """A hypothetical copy of ``reg`` with the L-P3 record changed."""
    out = copy.deepcopy(reg)
    out["risks"]["L-P3"].update(changes)
    return out


def _lp3_resolved(reg=REGISTRY, evidence="reviewed record", reviewed=True):
    review = {"reviewed": reviewed, "reviewer": "user" if reviewed else "", "date": "2026-12-02"}
    return _lp3(reg, status="resolved", evidence=evidence, review=review)


def _decide(reg, cases, pytest_exit=0):
    code, status, reasons, _ = gate.decide(reg, cases, pytest_exit)
    return code, status, reasons


def test_the_gate_reads_the_harness_registry_of_all_audited_features() -> None:
    assert REGISTRY["harness"] == gate.HARNESS == "tests/test_feature_prefix_invariance.py"
    assert REGISTRY["modules"] == (
        gate.HARNESS,
        "tests/test_range_reversal_event_time.py",
        "tests/test_lp1_closure_contract.py",  # Day 8: L-P1 contract evidence
    )
    assert len(REGISTRY["audit_ids"]) == 24
    assert sorted(REGISTRY["features"]) == sorted(REGISTRY["audit_ids"])
    assert sorted(REGISTRY["audit_rows"]) == sorted(REGISTRY["audit_ids"])
    assert set(gate.REQUIRED_RISKS) <= set(REGISTRY["risks"])


# ------------------------------------------------ 1. clean harness run: the real registry today
def test_the_real_registry_records_the_completed_lp3_review_and_a_clean_run_passes() -> None:
    """L-P3 resolved on 2026-12-03 (independent review of the v3 correction accepted all
    conditions; design doc §18.15): a completed review with reviewer, date and record. With every
    harness and L-P3 test passing, the harness criterion is met (exit 0). This is the gate's
    harness criterion only -- it never declares the feature freeze."""
    record = REGISTRY["risks"]["L-P3"]
    assert record["status"] == "resolved"
    assert record["review"]["reviewed"] is True
    assert record["review"]["reviewer"] and record["review"]["date"] == "2026-12-03"
    assert record["evidence"] and record["verification_tests"]
    code, status, reasons = _decide(REGISTRY, _all_passing())
    assert (code, status, reasons) == (0, "PERMITTED", [])


def test_a_clean_run_is_blocked_while_an_lp3_correction_awaits_review() -> None:
    """Hypothetical (the state before 2026-12-03): every test passes, the correction is in
    place, but its evidence has not been independently reviewed: BLOCKED with that single
    reason."""
    reg = _lp3(
        status="corrected_pending_review",
        review={"reviewed": False, "reviewer": "", "date": "", "record": ""},
    )
    code, status, reasons = _decide(reg, _all_passing(reg))
    assert (code, status, reasons) == (1, "BLOCKED", [PENDING])


def test_a_clean_run_with_lp3_unresolved_is_blocked() -> None:
    reg = _lp3(status="unresolved")
    code, status, reasons = _decide(reg, _all_passing(reg))
    assert (code, status) == (1, "BLOCKED")
    assert reasons == ["L-P3: unresolved production lookahead risk (detected, not fixed)"]


def test_a_clean_run_with_a_reviewed_resolution_is_permitted() -> None:
    """Hypothetical: only shows that the gate can open once a review is recorded."""
    reg = _lp3_resolved()
    code, status, reasons = _decide(reg, _all_passing(reg))
    assert (code, status, reasons) == (0, "PERMITTED", [])


# ------------------------------------------------ 2. failing / skipped / errored tests
@pytest.mark.parametrize("outcome", ["failed", "error", "skipped"])
def test_a_failing_errored_or_skipped_required_test_blocks(outcome) -> None:
    reg = _lp3_resolved()
    cases = _all_passing(reg)
    target = next(c for c in cases if c["name"].startswith("test_prefix_invariance"))
    target["outcome"] = outcome
    code, status, reasons = _decide(reg, cases)
    assert (code, status) == (1, "BLOCKED")
    assert f"{outcome}: {target['name']}" in reasons
    assert any("historical_truncation not passed" in r for r in reasons)


def test_a_nonzero_pytest_exit_blocks_even_with_all_cases_passed() -> None:
    reg = _lp3_resolved()
    code, status, reasons = _decide(reg, _all_passing(reg), pytest_exit=1)
    assert (code, status) == (1, "BLOCKED") and "pytest exited 1" in reasons


def test_a_required_test_that_did_not_run_blocks() -> None:
    reg = _lp3_resolved()
    cases = [c for c in _all_passing(reg) if not c["name"].startswith("test_lp4_")]
    code, status, reasons = _decide(reg, cases)
    assert (code, status) == (1, "BLOCKED")
    assert any("T5f:" in r and "did not run" in r for r in reasons)
    assert any(r.startswith("L-P4:") and "did not run" in r for r in reasons)


def test_no_results_block() -> None:
    code, status, reasons = _decide(_lp3_resolved(), [])
    assert (code, status) == (1, "BLOCKED")
    assert "the harness produced no test results" in reasons


# ------------------------------------------------ 3. registration and inventory
def test_a_missing_feature_registration_blocks() -> None:
    reg = _lp3_resolved()
    del reg["features"]["T5f"]
    code, status, reasons = _decide(reg, _all_passing(_lp3_resolved()))
    assert (code, status) == (1, "BLOCKED")
    assert any("missing ['T5f']" in r for r in reasons)


def test_an_incomplete_coverage_inventory_blocks() -> None:
    reg = _lp3_resolved()
    reg["features"]["T2"] = {**reg["features"]["T2"], "lookahead_tests": []}
    code, status, reasons = _decide(reg, _all_passing(_lp3_resolved()))
    assert (code, status) == (1, "BLOCKED") and "T2: no lookahead_tests" in reasons
    reg = _lp3_resolved()
    del reg["audit_rows"]["T6h"]
    code, status, reasons = _decide(reg, _all_passing(reg))
    assert (code, status) == (1, "BLOCKED")
    assert any("AUDIT_ROWS" in r for r in reasons)


# ------------------------------------------------ 4. the known-risk register (L-P3)
def test_lp3_cannot_be_relabelled_to_open_the_gate() -> None:
    for status in ("mitigated", "by_design"):
        reg = _lp3(status=status)
        code, gate_status, reasons = _decide(reg, _all_passing(reg))
        assert (code, gate_status) == (1, "BLOCKED"), status
        assert any("cannot pass as" in r for r in reasons)


def test_lp3_resolved_without_evidence_or_without_a_review_blocks() -> None:
    reg = _lp3_resolved(evidence="")
    code, status, reasons = _decide(reg, _all_passing(reg))
    assert (code, status) == (1, "BLOCKED") and "L-P3: resolved without evidence" in reasons
    reg = _lp3_resolved(reviewed=False)
    code, status, reasons = _decide(reg, _all_passing(reg))
    assert (code, status) == (1, "BLOCKED")
    assert "L-P3: marked resolved without a completed independent review" in reasons


def test_a_correction_without_evidence_or_verification_tests_blocks() -> None:
    reg = _lp3(status="corrected_pending_review", evidence="")
    code, status, reasons = _decide(reg, _all_passing(reg))
    assert (code, status) == (1, "BLOCKED")
    assert "L-P3: corrected_pending_review without evidence" in reasons
    reg = _lp3_resolved()
    reg["risks"]["L-P3"]["verification_tests"] = []
    code, status, reasons = _decide(reg, _all_passing(reg))
    assert (code, status) == (1, "BLOCKED")
    assert "L-P3: resolved without verification tests" in reasons


@pytest.mark.parametrize(
    "missing",
    ["test_lp3_detector_agrees_with_the_risk_register",
     "test_f_reintroducing_the_latest_level_lookup_is_caught",
     "test_c_the_decision_at_t_is_identical_whatever_follows"],
)  # fmt: skip
def test_an_lp3_regression_test_that_did_not_run_or_failed_blocks(missing) -> None:
    reg = _lp3_resolved()
    absent = [c for c in _all_passing(reg) if not c["name"].startswith(missing)]
    code, status, reasons = _decide(reg, absent)
    assert (code, status) == (1, "BLOCKED") and f"L-P3: {missing} did not run" in reasons
    failing = _all_passing(reg)
    next(c for c in failing if c["name"].startswith(missing))["outcome"] = "failed"
    code, status, reasons = _decide(reg, failing)
    assert (code, status) == (1, "BLOCKED") and f"L-P3: {missing} not passed" in reasons


def test_lp3_removed_from_the_register_blocks() -> None:
    reg = copy.deepcopy(REGISTRY)
    del reg["risks"]["L-P3"]
    code, status, reasons = _decide(reg, _all_passing(reg))
    assert (code, status) == (1, "BLOCKED")
    assert "L-P3: missing from the known-risk register" in reasons


def test_any_other_unresolved_risk_or_an_empty_register_blocks() -> None:
    reg = _lp3_resolved()
    reg["risks"]["L-P1"]["status"] = "unresolved"
    code, status, reasons = _decide(reg, _all_passing(reg))
    assert (code, status) == (1, "BLOCKED") and any(
        r.startswith("L-P1: unresolved") for r in reasons
    )
    reg = _lp3_resolved()
    reg["risks"] = {}
    code, status, reasons = _decide(reg, _all_passing(_lp3_resolved()))
    assert (code, status) == (1, "BLOCKED")
    assert "known-risk register missing or empty" in reasons


# ------------------------------------------------ 5. parsing and gate errors
def test_junit_results_are_parsed_with_skips_and_failures_never_counted_as_passes(
    tmp_path,
) -> None:
    xml = tmp_path / "r.xml"
    xml.write_text(
        '<testsuites><testsuite name="pytest">'
        '<testcase classname="t" name="test_a[x]"/>'
        '<testcase classname="t" name="test_b"><failure message="m"/></testcase>'
        '<testcase classname="t" name="test_c"><skipped message="s"/></testcase>'
        '<testcase classname="t" name="test_d"><error message="e"/></testcase>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    assert [(c["name"], c["outcome"]) for c in gate.parse_junit(xml)] == [
        ("test_a[x]", "passed"),
        ("test_b", "failed"),
        ("test_c", "skipped"),
        ("test_d", "error"),
    ]


def test_the_real_registry_with_a_clean_junit_file_exits_0_and_any_failure_exits_1(
    tmp_path, capsys
) -> None:
    names = sorted(_names(REGISTRY))
    xml = tmp_path / "clean.xml"
    body = "".join(f'<testcase classname="t" name="{n}[case]"/>' for n in names)
    xml.write_text(f"<testsuites><testsuite>{body}</testsuite></testsuites>", encoding="utf-8")
    assert gate.main(["--junit", str(xml)]) == 0
    out = capsys.readouterr().out
    assert "FEATURE FREEZE (harness criterion): PERMITTED" in out and PENDING not in out
    # one failing L-P3 verification test still blocks the real registry
    failing = tmp_path / "failing.xml"
    body = "".join(
        f'<testcase classname="t" name="{n}[case]">'
        + ("<failure/>" if n == "test_f_reintroducing_the_latest_level_lookup_is_caught" else "")
        + "</testcase>"
        for n in names
    )
    failing.write_text(f"<testsuites><testsuite>{body}</testsuite></testsuites>", encoding="utf-8")
    assert gate.main(["--junit", str(failing)]) == 1
    assert "FEATURE FREEZE: BLOCKED" in capsys.readouterr().out


@pytest.mark.parametrize("content", [None, "<not-xml"])
def test_a_gate_execution_error_is_exit_2_never_a_pass(tmp_path, capsys, content) -> None:
    path = tmp_path / "results.xml"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    assert gate.main(["--junit", str(path)]) == 2
    assert "GATE ERROR" in capsys.readouterr().out
