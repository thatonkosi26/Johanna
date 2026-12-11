"""range_reversal v2 and v3 side by side (2026-12-02; design doc §18.14).

v2 (L-P3 event-time boundaries) was loaded by a running backend on 2026-12-02 17:41:36 UTC, so v2
decision records may exist (not inspected). v3 changes only RR5's touch tolerance (ATR known at the
reaction candle's close, fail closed without it). These tests show that the two versions stay
distinguishable and that historical v2 records stay interpretable:

- results, decision records, evaluation and candidate ids carry the version (never shared);
- a v2 decision journalled under the v2 registry is read back unchanged after the switch to v3 --
  still ``range_reversal@v2``, still schema-valid against v2 -- and activation refuses it under
  v3 with an explicit version reason (the existing fail-closed rule, not a new one);
- the journal's analysis fingerprint (frozen architecture §3.3) has no strategy version: the same
  candle with identical conclusions is one decision observed twice; any differing conclusion
  is a new row. This pre-existing property is pinned here, not changed;
- the coordinator's outcome does not depend on which version produced the Range result;
- Trend Continuation, Breakout and Sweep results are identical under both registries.

The "v2 registry" is the registry as v2 deployments had it: the same entries, with range_reversal
registered at version 2 with v2's dependencies and ``evaluate(..., version=2)`` (whose decisions
equal the reviewed v2 source exactly: test_range_reversal_event_time.py, group H).
Temporary journals and synthetic markets only.
"""

from __future__ import annotations

import copy
import dataclasses
import functools
from types import MappingProxyType, SimpleNamespace

import pytest
from strategy_fixtures import RANGE_RESISTANCE, RANGE_SUPPORT, context, range_spec
from test_decision_journal import journal
from test_trend_integration import envelope_for

from johanna.intelligence.analysis import strategy_interface as si
from johanna.intelligence.analysis import strategy_range as rr
from johanna.intelligence.analysis import strategy_records as sr
from johanna.intelligence.strategy_coordination import coordinate
from johanna.persistence.decision_journal import analysis_record
from johanna.risk import activation

RR = rr.STRATEGY_ID
OTHERS = ("trend_continuation", "breakout_retest", "liquidity_sweep_reversal")
SCENARIOS = ("flat_TC1_TC2_R6", "default_bullish_R7", "stale_window_refused")  # RR2 / n.a. / R1


def _v2_spec() -> si.StrategySpec:
    module_like = SimpleNamespace(
        **{
            name: getattr(rr, name)
            for name in (
                "STRATEGY_ID", "PARAMETER_SET", "PARAMETER_STATUS", "REASON_PREFIXES",
                "REASON_CODES_REQUIRED", "INVALIDATION_CODES", "INVALIDATION_CONDITIONS",
                "TIMEFRAME_REQUIREMENTS",
            )
        },
        STRATEGY_VERSION=2,
        DEPENDENCIES=rr.DEPENDENCIES_BY_VERSION[2],
        evaluate=functools.partial(rr.evaluate, version=2),
    )  # fmt: skip
    return si._spec(module_like, "RR", si._module_evaluation(module_like), si._prefixed("rr_"))


V3_REGISTRY = si.REGISTRY
V2_REGISTRY = MappingProxyType({**si.REGISTRY, RR: _v2_spec()})


@pytest.fixture
def registry(monkeypatch):
    """``registry("v2")`` / ``registry("v3")`` switches the strategy registry for this test."""

    def use(which: str) -> None:
        monkeypatch.setattr(si, "REGISTRY", V2_REGISTRY if which == "v2" else V3_REGISTRY)

    return use


def _range_ctx(**kw):
    return context(range_spec(), support=[RANGE_SUPPORT], resistance=[RANGE_RESISTANCE],
                   regime="ranging", bias="neutral", **kw)  # fmt: skip


# ================================================================ identities
def test_the_registered_version_is_v3_and_the_v2_registry_differs_only_in_range() -> None:
    assert si.spec(RR).version == 3 and si.spec(RR).dependencies == rr.DEPENDENCIES_BY_VERSION[3]
    assert V2_REGISTRY[RR].version == 2
    assert V2_REGISTRY[RR].dependencies == rr.DEPENDENCIES_BY_VERSION[2]
    for sid in OTHERS:
        assert V2_REGISTRY[sid] is V3_REGISTRY[sid]


@pytest.mark.parametrize("name", SCENARIOS)
def test_v2_and_v3_results_and_records_are_distinguishable(name, registry) -> None:
    registry("v2")
    v2_env = envelope_for(name)
    registry("v3")
    v3_env = envelope_for(name)
    v2_rr = v2_env["strategies"]["suite"]["results"][RR]
    v3_rr = v3_env["strategies"]["suite"]["results"][RR]
    assert (v2_rr["strategy_ref"], v3_rr["strategy_ref"]) == (f"{RR}@v2", f"{RR}@v3")
    assert v2_rr["evaluation_id"] != v3_rr["evaluation_id"]
    registry("v2")
    v2_record = sr.decision_records(v2_env["strategies"]["suite"])[RR]
    assert sr.validate_decision_record(v2_record) == []  # valid in its own registry
    registry("v3")
    v3_record = sr.decision_records(v3_env["strategies"]["suite"])[RR]
    assert sr.validate_decision_record(v3_record) == []
    assert v2_record["record_id"] != v3_record["record_id"]
    assert (v2_record["strategy_ref"], v3_record["strategy_ref"]) == (f"{RR}@v2", f"{RR}@v3")


def test_qualified_candidates_carry_their_own_version_and_id(registry) -> None:
    inputs = si.EvaluationInputs(t6_result=None)
    registry("v2")
    v2 = si.evaluate_strategy(RR, _range_ctx(), inputs)
    registry("v3")
    v3 = si.evaluate_strategy(RR, _range_ctx(), inputs)
    assert v2["setup_status"] == v3["setup_status"] == "qualified"
    assert (v2["candidate"]["strategy_ref"], v3["candidate"]["strategy_ref"]) == (
        f"{RR}@v2",
        f"{RR}@v3",
    )
    assert v2["candidate"]["candidate_id"] != v3["candidate"]["candidate_id"]
    identity = {"strategy_ref", "strategy_version", "evaluation_id", "candidate_id"}
    for key in set(v2["candidate"]) - identity:  # the same trade idea, apart from identity
        assert v2["candidate"][key] == v3["candidate"][key], key


@pytest.mark.parametrize("name", SCENARIOS)
def test_other_strategies_are_identical_under_both_registries(name, registry) -> None:
    registry("v2")
    v2_results = envelope_for(name)["strategies"]["suite"]["results"]
    registry("v3")
    v3_results = envelope_for(name)["strategies"]["suite"]["results"]
    for sid in OTHERS:
        assert v2_results[sid] == v3_results[sid], sid


# ================================================================ historical v2 records
def test_a_journalled_v2_decision_is_read_back_unchanged_after_the_switch_to_v3(
    tmp_path, registry
) -> None:
    j = journal(tmp_path)
    registry("v2")
    env = envelope_for("flat_TC1_TC2_R6")
    decision_id = j.record_analysis(env, "analysis_request")
    stored_before = copy.deepcopy(j.get(decision_id))
    registry("v3")  # a later backend running v3 reads the same journal
    stored = j.get(decision_id)
    assert stored == stored_before  # nothing re-evaluated, rewritten or re-labelled
    strategies = stored["decision"]["t6_evidence"]["strategies"]
    assert strategies["records_valid"] is True
    record = next(r for r in strategies["results"] if r["strategy_id"] == RR)
    assert record["strategy_ref"] == f"{RR}@v2" and record["strategy_version"] == 2
    assert "record_error" not in record
    listed = j.list()
    assert any(item.get("id") == decision_id for item in listed.get("decisions", listed))
    # interpretable as v2: valid against the v2 registry; against v3 only the version differs
    registry("v2")
    assert sr.validate_decision_record(record) == []
    registry("v3")
    assert sr.validate_decision_record(record) == [
        "strategy_version does not match the registry (3)"
    ]


def test_activation_refuses_a_v2_record_under_v3_with_an_explicit_version_reason(
    registry,
) -> None:
    registry("v2")
    env = envelope_for("flat_TC1_TC2_R6")
    record = sr.decision_records(env["strategies"]["suite"])[RR]
    registry("v3")
    findings = activation._Findings()
    activation._check_record(record, RR, None, findings)
    details = [b["detail"] for b in findings.blocking]
    assert "recorded 'range_reversal@v2', the registry is 'range_reversal@v3'" in details
    assert all(b["code"] == activation.STRATEGY_RECORD_INVALID for b in findings.blocking)


def test_the_fingerprint_has_no_strategy_version_pinned_pre_existing_property(
    tmp_path, registry
) -> None:
    """Frozen architecture §3.3: the same candle with identical conclusions under v2 and v3 is
    one decision observed twice (the stored v2 evidence is kept); a differing conclusion would be
    a new, linked row. Documented in design doc §18.14; not changed here."""
    j = journal(tmp_path)
    registry("v2")
    v2_env = envelope_for("flat_TC1_TC2_R6")
    registry("v3")
    v3_env = envelope_for("flat_TC1_TC2_R6")
    assert (
        analysis_record(v2_env)["analysis_fingerprint"]
        == (analysis_record(v3_env)["analysis_fingerprint"])
    )
    registry("v2")
    first = j.record_analysis(v2_env, "analysis_request")
    registry("v3")
    second = j.record_analysis(v3_env, "analysis_request")
    assert second == first
    stored = j.get(first)
    results = stored["decision"]["t6_evidence"]["strategies"]["results"]
    record = next(r for r in results if r["strategy_id"] == RR)
    assert record["strategy_ref"] == f"{RR}@v2"  # the first occurrence's evidence is kept


# ================================================================ coordination
@pytest.mark.parametrize("name", SCENARIOS)
def test_coordination_does_not_depend_on_the_range_version(name, registry) -> None:
    registry("v2")
    v2_suite = envelope_for(name)["strategies"]["suite"]
    registry("v3")
    v3_env = envelope_for(name)
    v3_suite = v3_env["strategies"]["suite"]
    mixed = {**v3_suite, "results": {**v3_suite["results"], RR: v2_suite["results"][RR]}}
    assert coordinate(mixed) == coordinate(v3_suite) == v3_env["strategies"]["coordination"]


def test_coordination_of_a_qualified_range_candidate_is_the_same_for_v2_and_v3(registry) -> None:
    inputs = si.EvaluationInputs(t6_result=None)
    base = copy.deepcopy(envelope_for("default_bullish_R7")["strategies"]["suite"])
    outcomes = {}
    for which in ("v2", "v3"):
        registry(which)
        result = si.evaluate_strategy(RR, _range_ctx(), inputs)
        suite = {**base, "results": {**base["results"], RR: result}}
        out = coordinate(suite)
        outcomes[which] = (out["final"]["state"], out["preferred"])
    assert outcomes["v2"] == outcomes["v3"]


# ================================================================ review condition A (2026-12-03)
# A reproducible synthetic setup where RR5's ATR timing changes the conclusion: reaction low
# 1.10028 is a touch at the decision candle's ATR (0.0012 -> tolerance edge 1.10030; v2) but not
# at the ATR known at the reaction candle's close (0.0010 -> 1.10025; v3).
NEAR_TOUCH = range_spec(reaction=(1.1005, 1.1012, 1.10028, 1.1010))


def _near_touch_ctx():
    base = _range_ctx()
    ctx = context(NEAR_TOUCH, support=[RANGE_SUPPORT], resistance=[RANGE_RESISTANCE],
                  regime="ranging", bias="neutral")  # fmt: skip
    candles = list(ctx.candles)
    candles[-1] = dataclasses.replace(candles[-1], atr=0.0012)  # decision candle's ATR
    assert base.as_of_utc == ctx.as_of_utc
    return dataclasses.replace(ctx, candles=tuple(candles), atr=0.0012)


def _envelope_for_context(ctx, base_env) -> dict:
    """``base_env``'s T6 block re-stamped for ``ctx``'s candle, with the four strategies evaluated
    on ``ctx`` by the registry currently in force and coordinated as the service does."""
    env = copy.deepcopy(base_env)
    env["result"]["as_of_utc"] = ctx.as_of_utc
    inputs = si.EvaluationInputs(t6_result=None)
    order = list(env["strategies"]["suite"]["order"])
    results = {sid: si.evaluate_strategy(sid, ctx, inputs) for sid in order}
    ref = results[RR]["market_context_ref"]
    suite = {**env["strategies"]["suite"], "results": results, "as_of_utc": ctx.as_of_utc,
             "context_id": ref["context_id"], "snapshot_id": ref.get("snapshot_id")}  # fmt: skip
    env["strategies"] = {"status": "available", "suite": suite, "coordination": coordinate(suite)}
    return env


def _range_record(stored):
    results = stored["decision"]["t6_evidence"]["strategies"]["results"]
    return next(r for r in results if r["strategy_id"] == RR)


def test_different_v2_and_v3_conclusions_for_one_candle_are_distinct_linked_journal_rows(
    tmp_path, registry
) -> None:
    base_env = envelope_for("flat_TC1_TC2_R6")
    ctx = _near_touch_ctx()
    registry("v2")
    v2_env = _envelope_for_context(ctx, base_env)
    registry("v3")
    v3_env = _envelope_for_context(ctx, base_env)
    v2_rr = v2_env["strategies"]["suite"]["results"][RR]
    v3_rr = v3_env["strategies"]["suite"]["results"][RR]
    # the same candle and context; only RR5's ATR timing differs
    assert v2_rr["as_of_utc"] == v3_rr["as_of_utc"] == ctx.as_of_utc
    assert v2_rr["market_context_ref"]["context_id"] == v3_rr["market_context_ref"]["context_id"]
    assert (v2_rr["setup_status"], v2_rr["direction"]) == ("qualified", "bullish")
    assert (v3_rr["setup_status"], v3_rr["reason_codes"]) == (
        "not_qualified",
        ["rr_no_reversal_evidence"],
    )
    # the different Range conclusion changes the coordinated assessment too (v2's candidate is
    # below the estimated 1:2 minimum, so no strategy is preferred under either version).
    # Coordinator v2 (K1/K2, decided 2026-12-04): this hand-built suite runs trend continuation
    # without T6 input -- not_evaluable with no reason code and no evidence, a missing
    # explanation and therefore an evaluation defect -- so both states are EVALUATION_INCOMPLETE
    # (v1: BELOW_ESTIMATED_MINIMUM / NO_CANDIDATE). The Range difference stays visible.
    v2_coord = v2_env["strategies"]["coordination"]
    v3_coord = v3_env["strategies"]["coordination"]
    for coord in (v2_coord, v3_coord):
        assert coord["final"]["state"] == "EVALUATION_INCOMPLETE"
        assert coord["preferred"] is None
        assert coord["evaluation_integrity"]["defects"] == [
            {"strategy_id": "trend_continuation", "reason": "not evaluable without any explanation"}
        ]
    assert v2_coord["candidates"] == [RR] and v3_coord["candidates"] == []
    assert v2_coord["estimates"][RR]["meets_minimum"] is False  # still below the 1:2 estimate
    registry("v2")
    v2_fingerprint = analysis_record(v2_env)["analysis_fingerprint"]
    registry("v3")
    v3_fingerprint = analysis_record(v3_env)["analysis_fingerprint"]
    assert v2_fingerprint != v3_fingerprint

    j = journal(tmp_path)
    registry("v2")
    v2_id = j.record_analysis(v2_env, "analysis_request")
    v2_stored_before = copy.deepcopy(j.get(v2_id))
    registry("v3")
    v3_id = j.record_analysis(v3_env, "analysis_request")

    # distinct: the v3 result is a new row, not an observation of the v2 row
    assert v3_id != v2_id
    v2_stored, v3_stored = j.get(v2_id), j.get(v3_id)
    assert v2_stored["decision"]["observations"] == v3_stored["decision"]["observations"] == 1
    # linked exactly as the journal contract defines: previous_decision_id -> the earlier row,
    # which is then reported SUPERSEDED; its stored evidence is untouched
    assert v3_stored["decision"]["previous_decision_id"] == v2_id
    assert v3_stored["decision"]["supersession_chain"] == [v2_id]
    assert v2_stored["decision"]["state"] == "SUPERSEDED"
    assert v2_stored["decision"]["t6_evidence"] == v2_stored_before["decision"]["t6_evidence"]
    # both rows keep their own version, identities and decision content
    v2_rec, v3_rec = _range_record(v2_stored), _range_record(v3_stored)
    assert (v2_rec["strategy_ref"], v2_rec["strategy_version"]) == (f"{RR}@v2", 2)
    assert (v3_rec["strategy_ref"], v3_rec["strategy_version"]) == (f"{RR}@v3", 3)
    assert (v2_rec["setup_status"], v2_rec["direction"]) == ("qualified", "bullish")
    assert (v3_rec["setup_status"], v3_rec["reason_codes"]) == (
        "not_qualified",
        ["rr_no_reversal_evidence"],
    )
    assert v2_rec["record_id"] != v3_rec["record_id"]
    assert v2_rec["evaluation_id"] == v2_rr["evaluation_id"]
    assert v3_rec["evaluation_id"] == v3_rr["evaluation_id"]
    assert v2_rec["evaluation_id"] != v3_rec["evaluation_id"]
    for stored in (v2_stored, v3_stored):
        assert stored["decision"]["t6_evidence"]["strategies"]["records_valid"] is True
    listed = [item["id"] for item in j.list()["decisions"]]
    assert listed[:2] == [v3_id, v2_id]  # newest first; neither row lost


def test_journal_deduplication_is_against_the_latest_row_only(tmp_path, registry) -> None:
    """The actual contract around a version switch: an identical repeat of the latest row is an
    observation (identical-conclusion deduplication preserved); returning to an earlier
    conclusion after a different one is a new linked row, because only the latest row for the
    symbol and timeframe is compared."""
    base_env = envelope_for("flat_TC1_TC2_R6")
    ctx = _near_touch_ctx()
    registry("v2")
    v2_env = _envelope_for_context(ctx, base_env)
    registry("v3")
    v3_env = _envelope_for_context(ctx, base_env)
    j = journal(tmp_path)
    registry("v2")
    first = j.record_analysis(v2_env, "analysis_request")
    registry("v3")
    second = j.record_analysis(v3_env, "analysis_request")
    again = j.record_analysis(copy.deepcopy(v3_env), "analysis_request")
    assert again == second and j.get(second)["decision"]["observations"] == 2
    registry("v2")
    third = j.record_analysis(copy.deepcopy(v2_env), "analysis_request")
    assert third not in (first, second)
    assert j.get(third)["decision"]["previous_decision_id"] == second
    assert _range_record(j.get(third))["strategy_ref"] == f"{RR}@v2"
