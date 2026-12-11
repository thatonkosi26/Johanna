"""Phase 3 Day 1: integrated four-strategy orchestration -- independence, failure isolation and
coordination without voting or priority.

SYNTHETIC DATA ONLY (the T6 synthetic pipeline of ``t6_fixtures`` and hand-built coordinator
suites). These tests prove orchestration behaviour, not strategy performance.

Acceptance criteria (roadmap 8 Dec):
1. each strategy is evaluated independently;
2. one strategy failing does not stop the others;
3. no majority voting or fixed strategy priority.
"""

from __future__ import annotations

import copy
import itertools
from dataclasses import replace
from types import MappingProxyType

import pytest
from t6_fixtures import FRESH, trend_bars
from test_strategies import not_q, qualified, suite
from test_window_validation import snapshot

import johanna.intelligence.analysis.strategies as strategies_module
from johanna.intelligence import market_analysis
from johanna.intelligence.analysis import strategy_interface as si
from johanna.intelligence.analysis.decision import (
    capture_analysis,
    evaluate_market_snapshot_with_validation,
)
from johanna.intelligence.analysis.strategies import evaluate_strategies
from johanna.intelligence.analysis.strategy_contract import STRATEGY_IDS, ContractError
from johanna.intelligence.analysis.strategy_records import decision_records
from johanna.intelligence.strategy_coordination import coordinate

PREFIX = {sid: si.REGISTRY[sid].reason_prefixes[0] for sid in STRATEGY_IDS}


@pytest.fixture(scope="module")
def t6():
    """One real T6 evaluation (trend continuation qualifies, R7) and its capture."""
    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(
            snapshot(trend_bars()), analysed_at=FRESH
        )
    return evaluated["result"], cap.get("t6"), cap.get("analysis")


@pytest.fixture(scope="module")
def baseline(t6):
    return evaluate_strategies(*t6)


def _patch(monkeypatch, sid, evaluate):
    patched = dict(si.REGISTRY)
    patched[sid] = replace(si.REGISTRY[sid], evaluate=evaluate)
    monkeypatch.setattr(si, "REGISTRY", MappingProxyType(patched))


def _spy(monkeypatch):
    """Wrap every strategy's evaluation, recording what it received (registry order)."""
    calls = []
    patched = {}
    for sid, spec in si.REGISTRY.items():

        def wrapped(ctx, inputs, _sid=sid, _real=spec.evaluate):
            calls.append((_sid, ctx, inputs))
            return _real(ctx, inputs)

        patched[sid] = replace(spec, evaluate=wrapped)
    monkeypatch.setattr(si, "REGISTRY", MappingProxyType(patched))
    return calls


# ====================================================================== criterion 1
def test_c1_every_strategy_is_evaluated_exactly_once_on_the_same_context(
    monkeypatch, t6, baseline
) -> None:
    calls = _spy(monkeypatch)
    out = evaluate_strategies(*t6)
    assert [sid for sid, _, _ in calls] == list(STRATEGY_IDS)  # once each, none skipped
    contexts = {id(ctx) for _, ctx, _ in calls}
    assert len(contexts) == 1  # the same shared, read-only context object
    refs = {inputs.context_ref["context_id"] for _, _, inputs in calls}
    assert refs == {out["context_id"]}
    t6_copies = [inputs.t6_result for _, _, inputs in calls]
    assert all(c == t6[0] for c in t6_copies)  # equal inputs ...
    assert len({id(c) for c in t6_copies} | {id(t6[0])}) == 5  # ... each its own copy
    assert out == baseline  # the spy changed nothing


def test_c1_results_keep_their_own_identity_and_version(baseline) -> None:
    for sid, r in baseline["results"].items():
        spec = si.REGISTRY[sid]
        assert r["strategy_id"] == sid
        assert r["strategy_version"] == spec.version
        assert r["strategy_ref"] == f"{sid}@v{spec.version}"
        assert si.validate_result(r) == []
    assert {sid: r["strategy_version"] for sid, r in baseline["results"].items()} == {
        "trend_continuation": 2,
        "breakout_retest": 1,
        "range_reversal": 3,
        "liquidity_sweep_reversal": 1,
    }
    assert set(decision_records(baseline)) == set(STRATEGY_IDS)  # one record per strategy


@pytest.mark.parametrize("culprit", STRATEGY_IDS)
def test_c1_a_strategy_altering_its_t6_input_cannot_alter_anothers(
    monkeypatch, t6, baseline, culprit
) -> None:
    real = si.REGISTRY[culprit].evaluate

    def vandal(ctx, inputs):
        out = real(ctx, inputs)
        inputs.t6_result["opportunity"]["status"] = "qualified"  # tamper with its input
        inputs.t6_result["opportunity"]["direction"] = "bearish"
        inputs.t6_result["decision"]["outcome"] = "TRADE_CANDIDATE"
        return out

    _patch(monkeypatch, culprit, vandal)
    before = copy.deepcopy(t6[0])
    out = evaluate_strategies(*t6)
    assert t6[0] == before  # the caller's T6 result is untouched
    for sid in STRATEGY_IDS:
        assert out["results"][sid] == baseline["results"][sid], sid


@pytest.mark.parametrize("culprit", STRATEGY_IDS)
def test_c1_a_strategy_modifying_the_shared_context_fails_the_cycle_closed(
    monkeypatch, t6, culprit
) -> None:
    real = si.REGISTRY[culprit].evaluate

    def vandal(ctx, inputs):
        out = real(ctx, inputs)
        object.__setattr__(ctx, "price", (ctx.price or 1.0) * 2)  # bypass the frozen dataclass
        return out

    _patch(monkeypatch, culprit, vandal)
    with pytest.raises(
        ContractError, match=f"modified during the evaluation cycle \\(by {culprit}\\)"
    ):
        evaluate_strategies(*t6)


def test_c1_evaluation_order_gives_no_advantage(monkeypatch, t6, baseline) -> None:
    """The four results and the coordination outcome are the same whatever the order."""
    want = coordinate(baseline)
    for order in itertools.permutations(STRATEGY_IDS):
        monkeypatch.setattr(strategies_module, "STRATEGY_IDS", tuple(order))
        out = evaluate_strategies(*t6)
        assert list(out["results"]) == list(order)
        for sid in STRATEGY_IDS:
            assert out["results"][sid] == baseline["results"][sid]
        got = coordinate(out)
        assert got["final"]["state"] == want["final"]["state"]
        assert got["preferred"] == want["preferred"]
        assert sorted(got["candidates"]) == sorted(want["candidates"])


# ====================================================================== criterion 2
@pytest.mark.parametrize("failing", STRATEGY_IDS)
def test_c2_one_strategy_raising_does_not_stop_the_others(
    monkeypatch, t6, baseline, failing
) -> None:
    def broken(ctx, inputs):
        raise RuntimeError("synthetic strategy failure")

    _patch(monkeypatch, failing, broken)
    out = evaluate_strategies(*t6)
    assert list(out["results"]) == list(STRATEGY_IDS)  # the complete set
    r = out["results"][failing]
    assert r["setup_status"] == "not_evaluable"  # not a rejection, not a candidate
    assert r["reason_codes"] == [f"{PREFIX[failing]}{si.EVALUATION_ERROR}"]
    assert r["candidate"] is None and r["direction"] is None
    assert "RuntimeError: synthetic strategy failure" in r["summary"]
    assert r["strategy_version"] == si.REGISTRY[failing].version
    assert si.validate_result(r) == []  # the established result contract
    for sid in STRATEGY_IDS:
        if sid != failing:
            assert out["results"][sid] == baseline["results"][sid], sid  # preserved
    c = coordinate(out)
    assert [row["strategy_id"] for row in c["strategies"]] == list(STRATEGY_IDS)
    assert failing not in c["candidates"]
    assert c["final"]["state"] == "EVALUATION_INCOMPLETE"  # K1: no preference over a defect
    assert c["preferred"] is None
    assert decision_records(out)[failing]["setup_status"] == "not_evaluable"


@pytest.mark.parametrize("failing", STRATEGY_IDS)
@pytest.mark.parametrize("garbage", [None, "text", {"setup_status": "qualified"}, 42])
def test_c2_an_invalid_result_is_a_contract_violation_for_that_strategy_only(
    monkeypatch, t6, baseline, failing, garbage
) -> None:
    _patch(monkeypatch, failing, lambda ctx, inputs: copy.deepcopy(garbage))
    out = evaluate_strategies(*t6)
    r = out["results"][failing]
    assert r["setup_status"] == "not_evaluable" and r["candidate"] is None
    assert r["reason_codes"][0] in ("contract_violation", f"{PREFIX[failing]}evaluation_error")
    assert si.validate_result(r) == []
    for sid in STRATEGY_IDS:
        if sid != failing:
            assert out["results"][sid] == baseline["results"][sid], sid


def test_c2_a_failing_strategy_never_becomes_the_candidate(monkeypatch, t6, baseline) -> None:
    """Trend continuation is the only qualified strategy in this fixture: when it fails, the
    coordination has no candidate (it is not replaced by anything).

    Coordinator v2 (K1, D-ORCH-1, decided 2026-12-04): an evaluation error is a defect, so the
    final state is ``EVALUATION_INCOMPLETE`` (v1 reported ``NO_CANDIDATE``)."""
    assert coordinate(baseline)["candidates"] == ["trend_continuation"]

    def broken(ctx, inputs):
        raise ValueError("boom")

    _patch(monkeypatch, "trend_continuation", broken)
    c = coordinate(evaluate_strategies(*t6))
    assert c["candidates"] == [] and c["preferred"] is None
    assert c["final"]["state"] == "EVALUATION_INCOMPLETE"
    assert c["coordination_version"] == 2
    assert c["evaluation_integrity"]["complete"] is False
    assert [d["strategy_id"] for d in c["evaluation_integrity"]["defects"]] == [
        "trend_continuation"
    ]
    assert any(
        "trend_continuation: not_evaluable (tc_evaluation_error)" in x
        for x in c["final"]["reasons"]
    )


def test_c2_all_four_failing_still_gives_four_explicit_results(monkeypatch, t6) -> None:
    for sid in STRATEGY_IDS:
        patched = dict(si.REGISTRY)
        patched[sid] = replace(si.REGISTRY[sid], evaluate=lambda c, i: 1 / 0)
        monkeypatch.setattr(si, "REGISTRY", MappingProxyType(patched))
    out = evaluate_strategies(*t6)
    assert {r["setup_status"] for r in out["results"].values()} == {"not_evaluable"}
    c = coordinate(out)  # coordinator v2 (K1): four evaluation errors are four defects
    assert c["final"]["state"] == "EVALUATION_INCOMPLETE"
    assert c["candidates"] == [] and c["preferred"] is None
    assert sorted(d["strategy_id"] for d in c["evaluation_integrity"]["defects"]) == sorted(
        STRATEGY_IDS
    )


def test_c2_an_invalid_shared_context_fails_closed_at_suite_level() -> None:
    """A refused market (no shared context): one suite-level NOT_EVALUABLE, every strategy's
    own input handling -- not four evaluation errors."""
    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(
            snapshot(trend_bars()), analysed_at=None
        )
    out = evaluate_strategies(evaluated["result"], cap.get("t6"), cap.get("analysis"))
    assert out["context_available"] is False and out["context_reason"]
    codes = [r["reason_codes"][0] for r in out["results"].values()]
    assert not any(c.endswith(si.EVALUATION_ERROR) for c in codes)
    c = coordinate(out)
    assert c["final"]["state"] == "NOT_EVALUABLE" and c["candidates"] == []
    assert c["restrictions"]["data_quality"] == "refused"


def test_c2_a_malformed_t6_input_fails_the_whole_suite_closed() -> None:
    """When the shared context itself cannot be built, the service reports one suite error;
    nothing is fabricated for any strategy."""
    got = market_analysis._strategies({"symbol": "EURUSD", "inputs": "not a mapping"}, {})
    assert got["status"] == "error" and "suite" not in got and "coordination" not in got


# ====================================================================== criterion 3
BULL = dict(ref=1.1000, level_=(1.1100, 1.1105))
BEAR = dict(ref=1.1040, level_=(1.0900, 1.0905))


def _permuted(s):
    for order in itertools.permutations(s["results"]):
        yield {**s, "results": {sid: s["results"][sid] for sid in order}}


@pytest.mark.parametrize(
    ("bulls", "bears"),
    [
        (("trend_continuation", "breakout_retest"), ("range_reversal", "liquidity_sweep_reversal")),
        (
            ("trend_continuation", "breakout_retest", "liquidity_sweep_reversal"),
            ("range_reversal",),
        ),
        (
            ("breakout_retest",),
            ("trend_continuation", "range_reversal", "liquidity_sweep_reversal"),
        ),
    ],
    ids=["2v2", "3v1", "1v3"],
)
def test_c3_agreement_never_outvotes_disagreement(bulls, bears) -> None:
    s = suite(
        **{sid: qualified(sid, "bullish", **BULL) for sid in bulls},
        **{sid: qualified(sid, "bearish", **BEAR) for sid in bears},
    )
    for p in _permuted(s):
        c = coordinate(p)
        assert c["final"]["state"] == "CONFLICT_NO_PREFERENCE" and c["preferred"] is None
        assert sorted(c["directions"]["bullish"]) == sorted(bulls)  # both sides represented
        assert sorted(c["directions"]["bearish"]) == sorted(bears)
        assert sorted(c["candidates"]) == sorted(STRATEGY_IDS)  # nothing silently removed


@pytest.mark.parametrize("position", STRATEGY_IDS)
def test_c3_a_single_candidate_wins_on_evidence_not_position(position) -> None:
    s = suite(**{position: qualified(position)})
    for p in _permuted(s):
        c = coordinate(p)
        assert c["preferred"] == position and c["final"]["state"] == "CANDIDATE_FOR_PHASE4_REVIEW"


@pytest.mark.parametrize("pair", list(itertools.combinations(STRATEGY_IDS, 2)))
def test_c3_equal_candidates_tie_whatever_their_identity_or_order(pair) -> None:
    s = suite(**{sid: qualified(sid) for sid in pair})
    for p in _permuted(s):
        c = coordinate(p)
        assert c["final"]["state"] == "CANDIDATES_TIED" and c["preferred"] is None


def test_c3_the_better_estimate_is_preferred_in_every_order() -> None:
    s = suite(
        trend_continuation=qualified("trend_continuation", ref=1.1000),
        liquidity_sweep_reversal=qualified("liquidity_sweep_reversal", ref=1.1010),
        breakout_retest=qualified("breakout_retest", ref=1.0990),
    )
    outcomes = {(coordinate(p)["preferred"], coordinate(p)["final"]["state"]) for p in _permuted(s)}
    assert outcomes == {("liquidity_sweep_reversal", "CANDIDATE_FOR_PHASE4_REVIEW")}


def test_c3_no_trade_remains_valid() -> None:
    s = suite(range_reversal=not_q("range_reversal", "not_applicable"))
    for p in _permuted(s):
        c = coordinate(p)
        assert c["final"]["state"] == "NO_CANDIDATE" and c["candidates"] == []


def test_c3_the_coordinator_never_alters_or_drops_a_result() -> None:
    s = suite(
        trend_continuation=qualified("trend_continuation", "bullish", **BULL),
        range_reversal=qualified("range_reversal", "bearish", **BEAR),
    )
    before = copy.deepcopy(s)
    c = coordinate(s)
    assert s == before and c["individual_results_preserved"] is True
    assert len(c["strategies"]) == 4
