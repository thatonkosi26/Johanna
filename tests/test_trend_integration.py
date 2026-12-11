"""Day 5 -- trend continuation integrated behind the shared strategy interface.

Trend continuation (TC) is the existing T6 setup (``analysis/setups.py``, TC1-TC6 and vetoes).
``analysis/strategy_trend`` maps the unchanged T6 opportunity into the shared contract and the
registry (``strategy_interface.REGISTRY``) runs it through ``evaluate_strategy`` like the other
three strategies. These tests pin that integration to a **pre-integration baseline**:

- ``fixtures/tc_regression_baseline_2026-11-26.json`` was captured from the code *before* any
  Day 5 change, over the regression set below (the real end-to-end analysis service on synthetic
  markets: snapshot -> T4 -> T5 -> T6 -> four-strategy suite -> coordination -> journal record);
- every scenario is re-run and compared field by field (outcome, direction, reason codes,
  parameters, identities, version, journal record) and by digest (the complete TC result, the
  other three strategies, the coordination);
- the T6 opportunity is an independent oracle: TC's outcome and reason codes must be exactly
  T6's (no recomputation, no reinterpretation).

Synthetic data only. Passing says the integration preserves behaviour; it says nothing about
trading effectiveness. No broker, no MT5, no orders, no production data.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from t6_fixtures import FRESH, trend_bars
from test_market_analysis import RETRIEVED, FakeLive, FixedClock, service
from test_window_validation import snapshot

from johanna.intelligence.analysis import strategy_interface as si
from johanna.intelligence.analysis import strategy_records as sr
from johanna.intelligence.analysis import strategy_trend
from johanna.intelligence.analysis.continuity import TIMEFRAME_SECONDS
from johanna.intelligence.analysis.decision import (
    DECISION_VERSION,
    capture_analysis,
    evaluate_market_snapshot_with_validation,
)
from johanna.intelligence.analysis.features import iso_utc, parse_utc
from johanna.intelligence.analysis.strategies import evaluate_strategies
from johanna.intelligence.analysis.strategy_context import build_context, unavailable
from johanna.intelligence.analysis.strategy_contract import STRATEGY_IDS
from johanna.intelligence.strategy_coordination import coordinate
from johanna.persistence.decision_journal import analysis_record
from johanna.risk.autonomy import decide_execution

BASELINE = Path(__file__).parent / "fixtures" / "tc_regression_baseline_2026-11-26.json"
TC = "trend_continuation"
OTHERS = tuple(s for s in STRATEGY_IDS if s != TC)

# The regression set: (trend_bars keyword arguments, clock offset in seconds). Chosen to cover
# every TC outcome the real pipeline produces: qualified both ways, each TC1-TC6 failure, both
# vetoes, T6 rules R4/R5/R6/R7, a T6 not_evaluable opportunity, and a refused (stale) window.
SCENARIOS: dict[str, tuple[dict[str, Any], float]] = {
    "default_bullish_R7": ({}, 0.8),
    "default_bearish_R7": ({"sign": -1}, 0.8),
    "slow_bullish_R7": ({"drift": 0.00005, "amp": 0.0005, "period": 16}, 0.8),
    "slow_bearish_R7": ({"drift": 0.00005, "amp": 0.0005, "period": 16, "sign": -1}, 0.8),
    "no_target_TC6": ({"target": False}, 0.8),
    "slow_no_target_TC6": ({"drift": 0.00005, "amp": 0.0005, "period": 16, "target": False}, 0.8),
    "not_trending_TC1": ({"drift": 0.00005, "amp": 0.0005, "period": 8}, 0.8),
    "flat_TC1_TC2_R6": ({"drift": 0.0, "amp": 0.0005, "period": 8}, 0.8),
    "flat_TC1_TC2_R4": ({"drift": 0.0, "amp": 0.0005, "period": 40}, 0.8),
    "bias_TC2_R4": ({"drift": 0.00005, "amp": 0.004, "period": 40}, 0.8),
    "pullback_TC4": ({"drift": 0.00005, "amp": 0.0005, "period": 40}, 0.8),
    "resumption_TC5": ({"drift": 0.00005, "amp": 0.002, "period": 40}, 0.8),
    "veto_V1": ({"drift": 0.00005, "amp": 0.002, "period": 8}, 0.8),
    "veto_V1_bearish": ({"drift": 0.00005, "amp": 0.002, "period": 8, "sign": -1}, 0.8),
    "veto_V2_R4": ({"drift": 0.0002, "amp": 0.0005, "period": 16}, 0.8),
    "t6_not_evaluable_R5": ({"drift": 0.0002, "amp": 0.0005, "period": 16, "target": False}, 0.8),
    "stale_window_refused": ({}, 6 * 3600.0),
}


# ---------------------------------------------------------------- capture
def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canon(value).encode()).hexdigest()


def envelope_for(name: str) -> dict[str, Any]:
    """The genuine analysis-service envelope for one regression scenario."""
    kwargs, offset = SCENARIOS[name]
    live = FakeLive(lambda s, t, c, n: snapshot(trend_bars(**kwargs)))
    clock = FixedClock(RETRIEVED + timedelta(seconds=offset))
    return service(live, clock).analyse("EURUSD", "H1")


def summarise(env: dict[str, Any]) -> dict[str, Any]:
    """Everything the baseline pins for one scenario (JSON-safe)."""
    result = env["result"]
    opp = result.get("opportunity") or {}
    block = env["strategies"]
    assert block["status"] == "available", block
    suite, coordination = block["suite"], block["coordination"]
    tc = suite["results"][TC]
    record = sr.decision_records(suite)[TC]
    journal = analysis_record(env)
    stored = journal["t6_evidence"]["strategies"]
    stored_tc = next(r for r in stored["results"] if r["strategy_id"] == TC)
    return {
        "t6": {
            "rule": (result.get("decision") or {}).get("rule"),
            "outcome": (result.get("decision") or {}).get("outcome"),
            "opportunity_status": opp.get("status"),
            "direction": opp.get("direction"),
            "failed_conditions": list(opp.get("failed_conditions") or []),
            "triggered_vetoes": list(opp.get("triggered_vetoes") or []),
            "checklist": [[c.get("id"), c.get("result")] for c in opp.get("checklist") or []],
            "parameters_decision": (result.get("parameters") or {}).get("decision"),
        },
        "tc": {
            "setup_status": tc["setup_status"],
            "direction": tc["direction"],
            "reason_codes": list(tc["reason_codes"]),
            "applicability": tc["applicability"],
            "selected_level": tc["selected_level"],
            "structure_reference": tc["structure_reference"],
            "evidence": [[e.get("id"), e.get("result")] for e in tc["evidence"]],
            "cautions": list(tc.get("cautions") or []),
            "invalidation_state": tc["invalidation"]["state"],
            "strategy_version": tc["strategy_version"],
            "strategy_ref": tc["strategy_ref"],
            "parameter_set": tc["parameter_set"],
            "parameter_status": tc["parameter_status"],
            "parameter_fingerprint": tc["parameter_fingerprint"],
            "parameter_source": tc["parameter_source"],
            "parameters": tc["parameters"],
            "evaluation_id": tc["evaluation_id"],
            "candidate_id": (tc.get("candidate") or {}).get("candidate_id"),
            "context_id": tc["market_context_ref"]["context_id"],
            "contract_violations": tc.get("contract_violations"),
        },
        "tc_digest": _digest(tc),
        "others": {sid: _digest(suite["results"][sid]) for sid in OTHERS},
        "others_status": {sid: suite["results"][sid]["setup_status"] for sid in OTHERS},
        "coordination": {
            "final_state": coordination["final"]["state"],
            "preferred": coordination["preferred"],
            "digest": _digest(coordination),
        },
        "record": {
            "record_id": record["record_id"],
            "strategy_version": record["strategy_version"],
            "strategy_ref": record["strategy_ref"],
            "digest": _digest(record),
        },
        "journal": {
            "analysis_fingerprint": journal["analysis_fingerprint"],
            "records_valid": stored["records_valid"],
            "tc_record_digest": _digest(stored_tc),
        },
    }


def capture_all() -> dict[str, Any]:
    return {name: summarise(envelope_for(name)) for name in SCENARIOS}


# Fields that carry last-digit float values or hashes of them. Python 3.12 made the built-in
# ``sum()`` of floats compensated, and T5 levels are ``sum(prices) / len(prices)``
# (``analysis/structure.py``), so these differ by one ulp between 3.11 and 3.12+ on the same
# code. The decision itself never does: outcome, codes, parameters and version are identical.
_FLOAT_DERIVED = {
    "tc_digest", "others", "record", "evaluation_id", "candidate_id", "context_id", "digest",
    "tc_record_digest",
}  # fmt: skip


def decision_view(value: Any) -> Any:
    """``value`` without float-derived hashes and with floats rounded (cross-version view)."""
    if isinstance(value, dict):
        return {k: decision_view(v) for k, v in value.items() if k not in _FLOAT_DERIVED}
    if isinstance(value, list):
        return [decision_view(v) for v in value]
    if isinstance(value, float):
        return round(value, 9)
    return value


def python_key() -> str:
    return "{}.{}".format(*sys.version_info[:2])


# ---------------------------------------------------------------- fixtures
@pytest.fixture(scope="module")
def baselines() -> dict[str, Any]:
    data = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert data["format"] == "johanna-tc-regression-baseline"
    for captured in data["by_python"].values():
        assert list(captured["scenarios"]) == list(SCENARIOS)
    return data["by_python"]


@pytest.fixture(scope="module")
def baseline(baselines) -> dict[str, Any]:
    """The exact baseline captured on this interpreter (pre-Day-5 code)."""
    if python_key() not in baselines:
        pytest.skip(f"no exact baseline captured on Python {python_key()}")
    return baselines[python_key()]


@pytest.fixture(scope="module")
def envelopes() -> dict[str, dict[str, Any]]:
    return {name: envelope_for(name) for name in SCENARIOS}


@pytest.fixture(scope="module")
def current(envelopes) -> dict[str, Any]:
    return {name: summarise(copy.deepcopy(env)) for name, env in envelopes.items()}


@pytest.fixture(scope="module")
def live_cycle():
    """One synthetic T6 cycle with the objects the shared context is built from."""
    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(
            snapshot(trend_bars()), analysed_at=FRESH
        )
    return evaluated["result"], cap.get("t6"), cap.get("analysis")


def suite_from(t6_result, t6, analysis):
    return evaluate_strategies(t6_result, t6, analysis)


# ================================================================ 1-3, 10: the regression set
def test_the_regression_set_covers_every_tc_outcome(baseline) -> None:
    rows = baseline["scenarios"].values()
    statuses = {r["tc"]["setup_status"] for r in rows}
    assert statuses == {"qualified", "not_qualified", "not_evaluable"}
    codes = {c for r in rows for c in r["tc"]["reason_codes"]}
    for code in ("TC1_regime", "TC2_bias", "TC4_pullback", "TC5_resumption", "TC6_clearance"):
        assert code in codes, code
    assert {"V1_ema50_structure_break", "V2_swing_context_conflict"} <= codes
    assert {r["t6"]["rule"] for r in rows} >= {"R4", "R5", "R6", "R7"}
    assert {r["tc"]["direction"] for r in rows} >= {"bullish", "bearish"}


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_outcomes_match_the_pre_integration_baseline(name, baseline, current) -> None:
    before, after = baseline["scenarios"][name], current[name]
    assert after["t6"] == before["t6"]  # the T6 engine and its parameters are unchanged
    assert after["tc"] == before["tc"]  # outcome, codes, parameters, identities, version
    assert after["tc_digest"] == before["tc_digest"]  # the complete TC result, byte for byte


# ---------------------------------------------------------------- Range Reversal v2/v3 (L-P3)
# Range Reversal v2 (L-P3, 2026-12-01: boundaries reconstructed at the reaction candle's close)
# and v3 (2026-12-02: RR5 touch tolerance from the ATR known at the reaction candle's close;
# docs/phase2-multi-timeframe-interface-design.md §18.12-§18.14) were made after this baseline was
# captured. The baseline stores only each strategy's full-result digest, so Range Reversal is
# compared field-wise by undoing EXACTLY the declared changes below -- each one first checked
# against its exact expected v2 value -- and requiring the result to hash to the baseline digest
# byte for byte. Every other field (setup status, direction, reason codes, applicability,
# selected level, structure reference, level check, invalidation, evidence ids, outcomes,
# observed values and thresholds, events, annotations, cautions, limitations, parameters and
# their fingerprint, market context, timestamps, summary, candidate) is therefore identical to
# the pre-change baseline. Breakout and Sweep keep their unmodified full-result digests.
#
# The declared changes, and why each is expected:
#   strategy_version  3 (was 1): decisions can change, so the version changes (strategy rule).
#   strategy_ref      "range_reversal@v3": derived from the version (<id>@v<version>).
#   evaluation_id     a content hash over (strategy_ref, parameter_set, parameter_fingerprint,
#                     context_id); recomputed from its inputs, never ignored.
#   dependencies      exactly RR_V3_DEPENDENCIES: entry 2 names the event-time reconstruction
#                     (levels_at, v2) and a seventh entry the reaction-time ATR for RR5 (v3).
# v3's RR5 change itself never shows here: no regression scenario reaches RR5 (Range is
# not_applicable, not_qualified at RR2, or not_evaluable), so outcomes are unchanged from v2.
#   RR2 evidence detail  new text recording the event time the boundaries were taken at; its
#                     timestamp must equal the reaction candle's close (as_of - one candle).
# Limitation: no regression scenario produces a qualified Range candidate (the set covers trend
# markets; Range is not_applicable, not_qualified or not_evaluable). A candidate carries
# strategy_ref and a candidate_id hash, which this mapping does not restore, so a candidate fails
# here explicitly. Qualified setups are compared field-wise in test_range_reversal_event_time.py
# (test_d_event_time_boundaries_change_nothing_when_the_levels_existed_at_the_reaction).
RR = "range_reversal"
RR_VERSION, RR_V1_VERSION = 3, 1
_RR_COMMON = ("T4 accepted window", "T6 market condition (trend regime = ranging)")
_RR_TAIL = (
    "ATR valid under T6's rule (H-3)",
    "tick-observed closed candles",
    "shared structural-level contract (opposite boundary)",
)
RR_V1_DEPENDENCIES = (*_RR_COMMON, "T5 support/resistance boundaries", *_RR_TAIL)
RR_V3_DEPENDENCIES = (
    *_RR_COMMON,
    "T5 support/resistance boundaries, reconstructed at the reaction candle's close (levels_at)",
    *_RR_TAIL,
    "ATR at the reaction candle's close (atr_at) for the RR5 touch tolerance",
)
RR2_V2_PASS = re.compile(r"levels as known at the reaction candle's close, (?P<t>\S+)")
RR2_V2_FAIL = re.compile(
    r"no qualifying support below and resistance above \(levels as known at the reaction "
    r"candle's close, (?P<t>[^)]+)\)"
)
RR2_V1_FAIL = "no qualifying support below and resistance above"


def _reaction_close_utc(result: dict[str, Any]) -> str:
    step = timedelta(seconds=TIMEFRAME_SECONDS[result["timeframe"]])
    return iso_utc(parse_utc(result["as_of_utc"]) - step)


def range_as_baseline(result: dict[str, Any]) -> tuple[dict[str, Any], set[str]]:
    """The v1-equivalent of a v3 Range result: only the declared changes undone, each checked
    against its exact expected v3 value first. Returns the result and the paths changed."""
    out, changed = copy.deepcopy(result), set()
    assert out["strategy_id"] == RR
    assert out["strategy_version"] == RR_VERSION, out["strategy_version"]
    assert out["strategy_ref"] == f"{RR}@v{RR_VERSION}", out["strategy_ref"]
    assert out["evaluation_id"] == si.evaluation_id(
        out["strategy_ref"], out["parameter_set"], out["parameter_fingerprint"],
        out["market_context_ref"].get("context_id"),
    )  # fmt: skip
    assert out["candidate"] is None, "a qualified Range candidate needs candidate_id mapping"
    out["strategy_version"], out["strategy_ref"] = RR_V1_VERSION, f"{RR}@v{RR_V1_VERSION}"
    out["evaluation_id"] = si.evaluation_id(
        out["strategy_ref"], out["parameter_set"], out["parameter_fingerprint"],
        out["market_context_ref"].get("context_id"),
    )  # fmt: skip
    changed |= {"strategy_version", "strategy_ref", "evaluation_id"}
    assert tuple(out["dependencies"]) == RR_V3_DEPENDENCIES, out["dependencies"]
    out["dependencies"] = list(RR_V1_DEPENDENCIES)
    changed.add("dependencies")
    for i, item in enumerate(out["evidence"]):
        if item.get("id") != "RR2_boundaries":
            continue
        detail = item.get("detail", "")
        passed = item["result"] == "pass"
        match = (RR2_V2_PASS if passed else RR2_V2_FAIL).fullmatch(detail)
        assert match, detail
        assert match["t"] == _reaction_close_utc(out), (match["t"], out["as_of_utc"])
        if passed:
            del item["detail"]  # v1 recorded no detail on a passing RR2
        else:
            item["detail"] = RR2_V1_FAIL
        changed.add(f"evidence[{i}].detail")
    return out, changed


def _changed_paths(a: Any, b: Any, path: str = "") -> set[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        out = set()
        for key in set(a) | set(b):
            sub = f"{path}.{key}" if path else key
            out |= {sub} if (key in a) != (key in b) else _changed_paths(a[key], b[key], sub)
        return out
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        pairs = enumerate(zip(a, b, strict=True))
        return set().union(*(_changed_paths(x, y, f"{path}[{i}]") for i, (x, y) in pairs))
    return set() if a == b else {path}


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_range_reversal_matches_the_baseline_except_its_declared_v2_changes(
    name, baseline, envelopes
) -> None:
    result = envelopes[name]["strategies"]["suite"]["results"][RR]
    restored, _ = range_as_baseline(result)
    assert _digest(restored) == baseline["scenarios"][name]["others"][RR]


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_the_declared_v2_changes_are_the_only_range_differences(name, envelopes) -> None:
    """The mapping touches only the declared fields (so nothing else is excluded) and every
    declared field really changed; RR2's detail is declared only where RR2 was evaluated."""
    result = envelopes[name]["strategies"]["suite"]["results"][RR]
    restored, declared = range_as_baseline(result)
    assert _changed_paths(result, restored) == declared
    evaluated_rr2 = any(e.get("id") == "RR2_boundaries" for e in result["evidence"])
    assert any(p.endswith(".detail") for p in declared) is evaluated_rr2


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_other_strategies_and_coordination_are_unaffected(
    name, baseline, current, envelopes
) -> None:
    before, after = baseline["scenarios"][name], current[name]
    assert set(after["others"]) == set(before["others"]) == set(OTHERS)
    for sid in OTHERS:
        if sid == RR:  # field-wise via the declared-change mapping (see range_as_baseline)
            restored, _ = range_as_baseline(envelopes[name]["strategies"]["suite"]["results"][RR])
            assert _digest(restored) == before["others"][RR]
        else:  # Breakout and Sweep: unchanged full-result digests, byte for byte
            assert after["others"][sid] == before["others"][sid], sid
    assert after["others_status"] == before["others_status"]
    # Coordinator v2 (K1, 2026-12-04) is a coordinator baseline change, not a TC output change:
    # final state and preferred are compared as captured; the digest through the declared
    # v2 -> v1 mapping (the baseline file itself is unchanged).
    coordination = envelopes[name]["strategies"]["coordination"]
    assert after["coordination"]["final_state"] == before["coordination"]["final_state"]
    assert after["coordination"]["preferred"] == before["coordination"]["preferred"]
    assert _digest(coordination_as_v1(coordination)) == before["coordination"]["digest"]


# D16 (2026-12-05) declared change: the coordinator's cost note is presentation-only wording that
# names the Risk Engine's actual cost source (the user-approved cost-policy registry, read
# through ProductionCostGate) instead of the module constant. The baseline was captured with
# ``COST_TERMS`` empty, so its note is the "empty" wording below.
COST_NOTE_D16 = (
    "costs are verified by Phase 4 per proposal from the user-approved cost-policy registry; "
    "without current approved terms a proposal is UNVERIFIED and cannot be approved"
)
COST_NOTE_BASELINE = (
    "production cost terms are empty: every Phase 4 proposal is UNVERIFIED and none can be approved"
)


def coordination_as_v1(coordination: dict[str, Any]) -> dict[str, Any]:
    """The v1-equivalent of a v2 coordination: exactly the declared v2 additions undone
    (``coordination_version`` 2 -> 1 and the ``evaluation_integrity`` block), each checked
    first. On the regression set every strategy is reliably evaluated (integrity complete).
    The D16 cost-note wording is mapped back to the baseline wording, checked first: the
    restriction must carry exactly the D16 note, and only that exact text is replaced."""
    out = copy.deepcopy(coordination)
    assert out["coordination_version"] == 2
    integrity = out.pop("evaluation_integrity")
    assert integrity["complete"] is True and integrity["defects"] == []
    assert [row["strategy_id"] for row in integrity["results"]] == list(STRATEGY_IDS)
    assert out["final"]["state"] != "EVALUATION_INCOMPLETE"
    out["coordination_version"] = 1
    assert out["restrictions"]["costs"] == COST_NOTE_D16
    out["restrictions"]["costs"] = COST_NOTE_BASELINE
    out["final"]["reasons"] = [
        reason.replace(COST_NOTE_D16, COST_NOTE_BASELINE) for reason in out["final"]["reasons"]
    ]
    return out


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_coordination_is_identical_for_the_current_and_the_v1_equivalent_range_result(
    name, envelopes
) -> None:
    """The coordinator's behaviour does not depend on any declared change: coordinating the
    suite with the v1-equivalent Range result gives exactly the same coordination."""
    env = envelopes[name]
    suite = copy.deepcopy(env["strategies"]["suite"])
    as_v1, _ = range_as_baseline(suite["results"][RR])
    swapped = {**suite, "results": {**suite["results"], RR: as_v1}}
    assert coordinate(swapped) == coordinate(suite) == env["strategies"]["coordination"]


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_records_and_journal_match_the_baseline(name, baseline, current) -> None:
    before, after = baseline["scenarios"][name], current[name]
    assert after["record"] == before["record"]
    assert after["journal"] == before["journal"]  # journal identity unchanged


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_tc_outcome_and_reason_codes_are_exactly_t6s(name, envelopes) -> None:
    """The T6 opportunity is the oracle: TC neither recomputes nor reinterprets it."""
    env = envelopes[name]
    opp = env["result"]["opportunity"]
    tc = env["strategies"]["suite"]["results"][TC]
    if not env["strategies"]["suite"]["context_available"]:
        assert tc["setup_status"] == "not_evaluable"
        assert tc["reason_codes"] == ["tc_input_unavailable"]
        return
    expected = {"qualified": "qualified", "not_qualified": "not_qualified"}.get(
        opp["status"], "not_evaluable"
    )
    assert tc["setup_status"] == expected
    assert tc["reason_codes"] == [*opp["failed_conditions"], *opp["triggered_vetoes"]]
    assert tc["direction"] == opp["direction"]
    checklist = [[c["id"], c["result"]] for c in opp["checklist"]]
    assert [[e["id"], e["result"]] for e in tc["evidence"][: len(checklist)]] == checklist


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_decisions_match_every_captured_baseline(name, baselines, current) -> None:
    """Across interpreters (3.11 and 3.13 baselines): identical outcome, direction, reason codes,
    evidence, parameters, version and journal identity; only last-digit floats may differ."""
    for captured in baselines.values():
        assert decision_view(current[name]) == decision_view(captured["scenarios"][name])


def test_baseline_capture_is_deterministic(current) -> None:
    again = summarise(envelope_for("default_bullish_R7"))
    assert again == current["default_bullish_R7"]


# ================================================================ 4: unavailable T6 check
def _with_check(t6_result, check_id: str, value: str):
    """A T6 result in which one TC check came back ``value`` and no veto fired, with the status
    T6's own rule (``setups.py``) gives for it: not all checks pass -> not_qualified, and
    ``failed_conditions`` lists only checks that *failed* (an unavailable check is not one)."""
    t6 = copy.deepcopy(t6_result)
    opp = t6["opportunity"]
    for c in opp["checklist"]:
        if c["id"] == check_id:
            c["result"] = value
    opp["failed_conditions"] = [c["id"] for c in opp["checklist"] if c["result"] == "fail"]
    opp["triggered_vetoes"] = [v["id"] for v in opp["vetoes"] if v["triggered"] is True]
    assert opp["status"] == "qualified" and not opp["triggered_vetoes"]
    opp["status"] = "not_qualified"
    return t6


@pytest.mark.parametrize("value", ["unavailable", "not_applicable"])
@pytest.mark.parametrize("check_id", ["TC3_long_term", "TC5_resumption", "TC6_clearance"])
def test_unavailable_t6_check_is_not_qualified_without_reason_codes(
    live_cycle, check_id, value
) -> None:
    """Known limitation, preserved deliberately: T6 reports not_qualified with no failed
    condition when a check is unavailable; TC passes that on unchanged -- no invented code, no
    promotion, no candidate, and the record is kept, never dropped."""
    t6_result, t6, analysis = live_cycle
    suite = suite_from(_with_check(t6_result, check_id, value), t6, analysis)
    tc = suite["results"][TC]
    assert tc["setup_status"] == "not_qualified"
    assert tc["reason_codes"] == []
    assert tc["candidate"] is None
    assert "contract_violations" not in tc
    assert si.validate_result(tc) == []
    assert si.spec(TC).reason_codes_required is False  # the documented limitation
    assert strategy_trend.REASON_CODES_REQUIRED is False
    record = sr.decision_records(suite)[TC]
    assert sr.validate_decision_record(record) == []
    assert record["setup_status"] == "not_qualified" and record["reason_codes"] == []
    assert coordinate(suite)["final"]["state"] != "CANDIDATE_FOR_PHASE4_REVIEW" or any(
        suite["results"][s]["setup_status"] == "qualified" for s in OTHERS
    )


# ================================================================ 5: untrusted inputs
def test_missing_shared_context_never_qualifies(live_cycle) -> None:
    t6_result, _, _ = live_cycle
    assert t6_result["opportunity"]["status"] == "qualified"
    for ctx in (
        unavailable("the T6 data gate refused this window (R1)", "R1"),
        unavailable("provisional window: diagnostic only (R2)", "R2"),
        build_context({}, None, None),
    ):
        tc = si.evaluate_strategy(TC, ctx, si.EvaluationInputs(t6_result=t6_result))
        assert tc["setup_status"] == "not_evaluable"
        assert tc["candidate"] is None


def test_a_refused_window_is_not_evaluable_end_to_end(envelopes) -> None:
    env = envelopes["stale_window_refused"]
    suite = env["strategies"]["suite"]
    assert suite["context_available"] is False
    assert {r["setup_status"] for r in suite["results"].values()} == {"not_evaluable"}
    assert env["strategies"]["coordination"]["final"]["state"] == "NOT_EVALUABLE"


@pytest.mark.parametrize(
    "forge",
    [
        "unavailable_check_claimed_qualified",
        "failed_check_claimed_qualified",
        "level_missing",
        "unknown_status",
        "no_opportunity",
    ],
)
def test_untrusted_t6_evidence_cannot_produce_a_candidate(live_cycle, forge) -> None:
    t6_result, t6, analysis = live_cycle
    bad = copy.deepcopy(t6_result)
    opp = bad["opportunity"]
    if forge == "unavailable_check_claimed_qualified":
        opp["checklist"][2]["result"] = "unavailable"  # status still says qualified
    elif forge == "failed_check_claimed_qualified":
        opp["checklist"][3]["result"] = "fail"
    elif forge == "level_missing":
        tc6 = next(c for c in opp["checklist"] if c["id"] == "TC6_clearance")
        tc6["selected_level"] = None
    elif forge == "unknown_status":
        opp["status"] = "maybe"
    else:
        bad.pop("opportunity")
    tc = suite_from(bad, t6, analysis)["results"][TC]
    assert tc["setup_status"] != "qualified"
    assert tc["candidate"] is None
    if forge in ("unavailable_check_claimed_qualified", "failed_check_claimed_qualified"):
        assert tc["setup_status"] == "not_evaluable"
        assert tc["reason_codes"] == ["contract_violation"]
    if forge == "level_missing":
        assert tc["reason_codes"][-1] == "tc_no_selected_level"


# ================================================================ 6-8: contract, version, ids
@pytest.mark.parametrize("name", list(SCENARIOS))
def test_tc_results_satisfy_the_shared_contract(name, envelopes) -> None:
    suite = envelopes[name]["strategies"]["suite"]
    tc = suite["results"][TC]
    assert si.validate_result(tc) == []
    assert tc["market_context_ref"]["context_id"] == suite["context_id"]
    assert tc["market_context"] == suite["results"][OTHERS[0]]["market_context"]  # one context
    if tc["setup_status"] == "qualified":
        typed = si.Candidate.from_mapping(tc["candidate"], tc)
        assert typed.strategy_ref == tc["strategy_ref"]
    else:
        assert tc["candidate"] is None


def test_strategy_version_is_recorded_everywhere(envelopes) -> None:
    expected_ref = f"{TC}@v{DECISION_VERSION}"
    assert strategy_trend.STRATEGY_VERSION == DECISION_VERSION == 2
    assert si.spec(TC).version == DECISION_VERSION
    assert si.spec(TC).parameter_set == "t6-decision-parameters-r2.5"
    described = next(d for d in si.describe_registry() if d["strategy_id"] == TC)
    assert (described["strategy_version"], described["strategy_ref"]) == (2, expected_ref)
    for env in envelopes.values():
        suite = env["strategies"]["suite"]
        tc = suite["results"][TC]
        assert (tc["strategy_version"], tc["strategy_ref"]) == (2, expected_ref)
        assert env["result"]["decision_version"] == 2
        if suite["context_available"]:  # an unavailable context carries no parameter block
            assert tc["parameters"]["decision_version"] == 2
        if tc["candidate"]:
            assert tc["candidate"]["strategy_ref"] == expected_ref
            assert tc["candidate"]["strategy_version"] == 2
        record = sr.decision_records(suite)[TC]
        assert (record["strategy_version"], record["strategy_ref"]) == (2, expected_ref)
        stored = analysis_record(env)["t6_evidence"]["strategies"]["results"]
        stored_tc = next(r for r in stored if r["strategy_id"] == TC)
        assert (stored_tc["strategy_version"], stored_tc["strategy_ref"]) == (2, expected_ref)


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_identities_follow_the_established_rules(name, envelopes) -> None:
    tc = envelopes[name]["strategies"]["suite"]["results"][TC]
    assert tc["evaluation_id"] == si.evaluation_id(
        tc["strategy_ref"],
        tc["parameter_set"],
        tc["parameter_fingerprint"],
        tc["market_context_ref"]["context_id"],
    )
    assert tc["evaluation_id"].startswith("eval-")
    used = envelopes[name]["result"]["parameters"]["decision"]
    assert tc["parameter_fingerprint"] == si.parameter_fingerprint(used)
    assert tc["parameter_source"] == "T6 result (parameters.decision)"
    if tc["candidate"]:
        assert tc["candidate"]["candidate_id"] == si.candidate_id(tc["candidate"])
        assert tc["candidate"]["candidate_id"].startswith("cand-")
        assert tc["candidate"]["context_id"] == tc["market_context_ref"]["context_id"]
        assert tc["candidate"]["parameter_fingerprint"] == tc["parameter_fingerprint"]


def test_different_markets_give_different_evaluation_ids(current) -> None:
    ids = [row["tc"]["evaluation_id"] for row in current.values()]
    assert len(set(ids)) == len(ids)


# ================================================================ 9: journal provenance
@pytest.mark.parametrize("name", list(SCENARIOS))
def test_journal_record_keeps_tc_provenance(name, envelopes) -> None:
    env = envelopes[name]
    suite = env["strategies"]["suite"]
    tc = suite["results"][TC]
    stored = analysis_record(env)["t6_evidence"]["strategies"]
    assert stored["records_valid"] is True
    rec = next(r for r in stored["results"] if r["strategy_id"] == TC)
    assert sr.validate_decision_record(rec) == []
    assert rec["record_id"].startswith("rec-")
    assert rec["evaluation_id"] == tc["evaluation_id"]
    assert rec["parameter_fingerprint"] == tc["parameter_fingerprint"]
    assert rec["parameter_set"] == "t6-decision-parameters-r2.5"
    assert rec["market_context_ref"]["context_id"] == suite["context_id"]
    assert rec["market_context_ref"]["snapshot_id"] == env["result"]["inputs"]["snapshot_id"]
    assert rec["evaluated_at_utc"] == env["result"]["evaluated_at_utc"]
    assert (rec["setup_status"], rec["reason_codes"]) == (tc["setup_status"], tc["reason_codes"])


# ================================================================ 11: coordination
def _as(result: dict, sid: str, **changes) -> dict:
    copy_ = copy.deepcopy(result)
    copy_.update(strategy_id=sid, **changes)
    return copy_


def test_trend_continuation_gets_no_priority_in_a_conflict(envelopes) -> None:
    suite = copy.deepcopy(envelopes["default_bullish_R7"]["strategies"]["suite"])
    tc = suite["results"][TC]
    assert tc["setup_status"] == "qualified"
    suite["results"]["breakout_retest"] = _as(tc, "breakout_retest", direction="bearish")
    out = coordinate(suite)
    assert out["final"]["state"] == "CONFLICT_NO_PREFERENCE"
    assert out["preferred"] is None


def test_identical_candidates_tie_regardless_of_strategy_identity_or_order(envelopes) -> None:
    suite = copy.deepcopy(envelopes["default_bullish_R7"]["strategies"]["suite"])
    tc = suite["results"][TC]
    twin = _as(tc, "range_reversal")
    forward = {**suite, "results": {**suite["results"], "range_reversal": twin}}
    reverse = {**forward, "results": dict(reversed(list(forward["results"].items())))}
    a, b = coordinate(forward), coordinate(reverse)
    # identical evidence under two identities: a tie with no preference -- strategy identity
    # (trend continuation included) and order never break it, and agreement is no majority vote
    for out in (a, b):
        assert out["final"]["state"] == "CANDIDATES_TIED"
        assert out["preferred"] is None
        assert set(out["duplicates"][0]["strategies"]) == {TC, "range_reversal"}
    single = coordinate(suite)
    assert single["final"]["state"] == "CANDIDATE_FOR_PHASE4_REVIEW"
    assert single["preferred"] == TC  # alone it is reviewed, not executed (see test 12)


# ================================================================ 12: no execution permission
@pytest.mark.parametrize("name", ["default_bullish_R7", "default_bearish_R7", "slow_bullish_R7"])
def test_tc_qualification_grants_no_execution_permission(name, envelopes) -> None:
    env = envelopes[name]
    suite, coordination = env["strategies"]["suite"], env["strategies"]["coordination"]
    assert suite["results"][TC]["setup_status"] == "qualified"
    decision = decide_execution(
        strategy_qualified=True,
        coordinator_state=coordination["final"]["state"],
        phase4_status="APPROVED",
    )
    assert decision.permitted is False
    assert "strategy_qualification_is_not_permission" in decision.ignored_inputs
    text = _canon(env["strategies"]).lower()
    for word in ("execution_permitted", "order_id", "place_order", 'permitted":true'):
        assert word not in text, word
