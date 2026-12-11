"""Independent per-strategy decision records and the shared read-only market context (roadmap
Day 3), checked against all four strategies.

Synthetic data only (``strategy_fixtures`` and the T6 synthetic pipeline). These tests show the
records and the context behave as specified; they say nothing about trading effectiveness.
"""

from __future__ import annotations

import copy
import dataclasses
import json
from dataclasses import replace
from types import MappingProxyType

import pytest
from risk_fixtures import REAL_BUY
from strategy_fixtures import RESISTANCE, breakout_spec, context
from t6_fixtures import trend_bars
from test_strategies import ctx_br, ctx_ls, ctx_rr, suite_for

from johanna.intelligence.analysis import strategy_interface as si
from johanna.intelligence.analysis import strategy_records as sr
from johanna.intelligence.analysis.strategies import evaluate_strategies
from johanna.intelligence.analysis.strategy_context import (
    CONTEXT_VERSION,
    FrozenMap,
    MarketContext,
    StrategyContext,
    build_context,
    context_at,
    context_id,
    freeze,
    historical_market,
    unavailable,
)
from johanna.intelligence.analysis.strategy_contract import STRATEGY_IDS, ContractError
from johanna.persistence.decision_journal import analysis_record

NO_T6 = si.EvaluationInputs(t6_result={})


def envelope():
    """A genuine pipeline envelope (synthetic market), not re-timed."""
    return copy.deepcopy(REAL_BUY)


def run(sid, ctx, inputs=NO_T6):
    return si.evaluate_strategy(sid, ctx, inputs)


@pytest.fixture(scope="module")
def cycle():
    """One evaluation cycle of the synthetic T6 pipeline: (T6 result, suite)."""
    _, evaluated, suite = suite_for(trend_bars())
    return evaluated["result"], suite


# ================================================================ read-only shared context
def test_market_context_is_the_shared_strategy_context() -> None:
    assert MarketContext is StrategyContext
    assert CONTEXT_VERSION == 1


def test_context_attributes_cannot_be_reassigned() -> None:
    ctx = ctx_br()
    for name, value in (("price", 0.0), ("atr", 1.0), ("regime", "ranging"), ("levels", {})):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(ctx, name, value)


def test_nested_context_content_is_read_only() -> None:
    ctx = ctx_ls()
    with pytest.raises(TypeError):
        ctx.levels["support"] = ()
    with pytest.raises(TypeError):
        ctx.levels["resistance"][0]["low"] = 0.0
    with pytest.raises(TypeError):
        ctx.swings[0]["price"] = 0.0
    with pytest.raises((TypeError, AttributeError)):
        ctx.levels["resistance"].append({})  # a tuple, not a list
    with pytest.raises(TypeError):
        ctx.levels["resistance"][0]["pivots"][0]["price"] = 0.0
    for mutate in (
        lambda m: m.update(x=1),
        lambda m: m.setdefault("x", 1),
        lambda m: m.pop("support"),
        lambda m: m.popitem(),
        lambda m: m.clear(),
        lambda m: m.__delitem__("support"),
        lambda m: m.__ior__({"x": 1}),
    ):
        with pytest.raises(TypeError):
            mutate(ctx.levels)


def test_read_only_context_stays_json_safe_and_copies_are_the_callers_own() -> None:
    ctx = ctx_br()
    json.dumps(ctx.levels)  # a dict subclass: JSON-serialisable
    copied = copy.deepcopy(ctx.levels)
    copied["support"] = ()  # a deep copy is a plain, independent dict
    assert ctx.levels["support"] != () or not ctx.levels["support"]
    assert type(copy.copy(ctx.levels)) is dict
    assert isinstance(freeze({"a": [1, {"b": 2}]}), FrozenMap)
    assert freeze({"a": [1, {"b": 2}]})["a"][1]["b"] == 2


def test_replace_and_context_at_keep_the_context_read_only() -> None:
    ctx = ctx_br()
    moved = replace(ctx, price=ctx.price)
    assert isinstance(moved.levels, FrozenMap)
    earlier = context_at(ctx, ctx.as_of)
    assert isinstance(earlier.levels, FrozenMap)
    with pytest.raises(TypeError):
        earlier.levels["support"] = ()


def test_hand_built_contexts_are_frozen_too() -> None:
    raw_level = {"low": 1.0, "high": 1.1, "strength": 2, "pivots": [{"price": 1.0}]}
    ctx = StrategyContext(available=True, reason=None, levels={"support": [raw_level]})
    raw_level["low"] = 9.9  # the caller's own dict changes...
    assert ctx.levels["support"][0]["low"] == 1.0  # ...the context does not


def test_all_four_strategies_consume_the_same_context_snapshot(monkeypatch, cycle) -> None:
    t6, _ = cycle
    seen = []
    patched = {}
    for sid, s in si.REGISTRY.items():

        def spy(ctx, inputs, _real=s.evaluate, _sid=sid):
            seen.append((_sid, id(ctx), context_id(ctx)))
            return _real(ctx, inputs)

        patched[sid] = replace(s, evaluate=spy)
    monkeypatch.setattr(si, "REGISTRY", MappingProxyType(patched))
    from t6_fixtures import FRESH  # noqa: PLC0415
    from test_strategies import capture_analysis, evaluate_market_snapshot_with_validation  # noqa: PLC0415
    from test_window_validation import snapshot  # noqa: PLC0415

    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(
            snapshot(trend_bars()), analysed_at=FRESH
        )
    suite = evaluate_strategies(evaluated["result"], cap.get("t6"), cap.get("analysis"))
    assert [s for s, _, _ in seen] == list(STRATEGY_IDS)
    assert len({i for _, i, _ in seen}) == 1  # the very same object
    assert len({c for _, _, c in seen}) == 1  # with the same content
    assert {r["market_context_ref"]["context_id"] for r in suite["results"].values()} == {
        suite["context_id"]
    }


def test_a_strategy_cannot_substitute_its_own_context(monkeypatch) -> None:
    real = si.REGISTRY["breakout_retest"]

    def substitute(ctx, inputs):
        return real.evaluate(replace(ctx, regime="ranging"), inputs)

    patched = dict(si.REGISTRY)
    patched["breakout_retest"] = replace(real, evaluate=substitute)
    monkeypatch.setattr(si, "REGISTRY", MappingProxyType(patched))
    r = run("breakout_retest", ctx_br())
    assert r["setup_status"] == "not_evaluable" and r["reason_codes"] == ["contract_violation"]
    assert any("shared context" in e for e in r["contract_violations"])


def test_bypassing_immutability_is_detected_and_fails_the_cycle(monkeypatch, cycle) -> None:
    real = si.REGISTRY["range_reversal"]

    def tamper(ctx, inputs):
        object.__setattr__(ctx, "price", -1.0)  # deliberate bypass of the frozen dataclass
        return real.evaluate(ctx, inputs)

    patched = dict(si.REGISTRY)
    patched["range_reversal"] = replace(real, evaluate=tamper)
    monkeypatch.setattr(si, "REGISTRY", MappingProxyType(patched))
    from t6_fixtures import FRESH  # noqa: PLC0415
    from test_strategies import capture_analysis, evaluate_market_snapshot_with_validation  # noqa: PLC0415
    from test_window_validation import snapshot  # noqa: PLC0415

    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(
            snapshot(trend_bars()), analysed_at=FRESH
        )
    with pytest.raises(ContractError, match="modified during"):
        evaluate_strategies(evaluated["result"], cap.get("t6"), cap.get("analysis"))


def test_context_provenance_comes_from_the_t6_result(cycle) -> None:
    t6, suite = cycle
    from t6_fixtures import FRESH  # noqa: PLC0415
    from test_strategies import capture_analysis, evaluate_market_snapshot_with_validation  # noqa: PLC0415
    from test_window_validation import snapshot  # noqa: PLC0415

    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(
            snapshot(trend_bars()), analysed_at=FRESH
        )
    ctx = build_context(evaluated["result"], cap.get("t6"), cap.get("analysis"))
    p = ctx.provenance
    inputs = evaluated["result"]["inputs"]
    assert p["snapshot_id"] == inputs["snapshot_id"]
    assert p["validation_verdict"] == inputs["validation_verdict"]
    assert p["t6_rule"] == evaluated["result"]["decision"]["rule"]
    assert p["decision_version"] == evaluated["result"]["decision_version"]
    assert p["context_version"] == CONTEXT_VERSION
    with pytest.raises(TypeError):
        p["snapshot_id"] = "x"


# ================================================================ invalid or incomplete context
@pytest.mark.parametrize(
    "make",
    [
        lambda t6: build_context(t6, None, None),  # validated T6 inputs not handed over
        lambda t6: build_context({**t6, "gate": {"passed": False}}, None, None),  # R1
        lambda t6: build_context(
            {**t6, "decision": {**t6["decision"], "rule": "R2"}}, None, None
        ),  # provisional
    ],
)
def test_invalid_or_incomplete_context_fails_closed_for_every_strategy(make, cycle) -> None:
    t6, _ = cycle
    ctx = make(t6)
    assert ctx.available is False
    records = []
    for sid in STRATEGY_IDS:
        r = run(sid, ctx, si.EvaluationInputs(t6_result=t6))
        assert r["setup_status"] == "not_evaluable" and r["candidate"] is None
        records.append(sr.decision_record(r))
    for rec in records:
        assert sr.validate_decision_record(rec) == []
        assert rec["invalidation"]["state"] == "not_assessed"
        assert rec["data_quality"]["status"] == "untrusted"


def test_historical_context_with_mismatched_states_is_unavailable() -> None:
    ctx = ctx_br()
    earlier = ctx.candles[-3].open_t + (ctx.candles[1].open_t - ctx.candles[0].open_t)
    stale = historical_market({"as_of_utc": ctx.as_of_utc, "market_condition": {"dimensions": {}}})
    assert context_at(ctx, earlier, stale).available is False
    assert context_at(ctx, earlier).available is False  # current states never reused


# ================================================================ independent decision records
def test_each_strategy_writes_its_own_record(cycle) -> None:
    _, suite = cycle
    records = sr.decision_records(suite)
    assert list(records) == list(STRATEGY_IDS)
    assert len({r["record_id"] for r in records.values()}) == 4
    for sid, rec in records.items():
        result = suite["results"][sid]
        assert sr.validate_decision_record(rec) == [], (sid, sr.validate_decision_record(rec))
        assert rec["strategy_id"] == sid
        assert rec["evaluation_id"] == result["evaluation_id"]
        assert [e["id"] for e in rec["evidence"]] == [e["id"] for e in result["evidence"]]
        assert rec["reason_codes"] == result["reason_codes"]
        json.dumps(rec, allow_nan=False)


SCHEMA_CASES = [
    ("breakout_retest", lambda: ctx_br(), "qualified"),
    ("breakout_retest", lambda: ctx_br(confirm_close=1.1060), "not_qualified"),
    ("breakout_retest", lambda: ctx_br(hold_close=1.1040), "not_qualified"),
    ("breakout_retest", lambda: unavailable("stale"), "not_evaluable"),
    ("range_reversal", lambda: ctx_rr(), "qualified"),
    ("range_reversal", lambda: ctx_rr(regime="trending"), "not_applicable"),
    ("range_reversal", lambda: unavailable("stale"), "not_evaluable"),
    ("liquidity_sweep_reversal", lambda: ctx_ls(), "qualified"),
    ("liquidity_sweep_reversal", lambda: ctx_ls(confirm_close=1.1038), "not_qualified"),
    (
        "liquidity_sweep_reversal",
        lambda: context(breakout_spec(), resistance=[RESISTANCE]),
        "not_qualified",
    ),
    ("liquidity_sweep_reversal", lambda: unavailable("stale"), "not_evaluable"),
    ("trend_continuation", lambda: unavailable("stale"), "not_evaluable"),
]


@pytest.mark.parametrize(("sid", "make", "status"), SCHEMA_CASES)
def test_schema_holds_for_every_strategy_and_status(sid, make, status) -> None:
    r = run(sid, make())
    assert r["setup_status"] == status, r["reason_codes"]
    rec = sr.decision_record(r)
    assert sr.validate_decision_record(rec) == []
    assert rec["setup_status"] == status and rec["qualified"] == (status == "qualified")
    assert rec["invalidation"] == r["invalidation"]  # status and invalidation preserved
    assert rec["data_quality"] == r["data_quality"]
    assert (rec["candidate_id"] is not None) == (status == "qualified")
    assert rec["strategy_ref"] == si.spec(sid).strategy_ref


def test_trend_continuation_record_on_the_live_pipeline(cycle) -> None:
    t6, suite = cycle
    rec = sr.decision_records(suite)["trend_continuation"]
    assert rec["setup_status"] == t6["opportunity"]["status"]
    assert rec["parameter_set"] == "t6-decision-parameters-r2.5"
    assert any(e.get("kind") == "veto" for e in rec["evidence"])  # vetoes keep their marker
    assert rec["market_context_ref"]["snapshot_id"] == t6["inputs"]["snapshot_id"]


def test_records_are_independent_copies(cycle) -> None:
    _, suite = cycle
    before = copy.deepcopy(suite)
    records = sr.decision_records(suite)
    records["breakout_retest"]["evidence"].clear()
    records["breakout_retest"]["reason_codes"].append("br_x")
    assert suite == before  # the strategy results are untouched
    again = sr.decision_records(suite)
    assert again["breakout_retest"]["evidence"]  # a fresh, complete record
    assert records["range_reversal"]["evidence"] == again["range_reversal"]["evidence"]


def test_negative_and_unavailable_evaluations_are_never_discarded(cycle) -> None:
    _, suite = cycle
    records = sr.decision_records(suite)
    statuses = {r["setup_status"] for r in records.values()}
    assert len(records) == 4
    assert statuses - {"qualified"}  # the non-qualified ones are recorded as well


def test_version_and_provenance_traceability(cycle) -> None:
    t6, suite = cycle
    for sid, rec in sr.decision_records(suite).items():
        s = si.spec(sid)
        assert (rec["strategy_version"], rec["parameter_set"]) == (s.version, s.parameter_set)
        assert rec["parameter_fingerprint"] == suite["results"][sid]["parameter_fingerprint"]
        assert rec["market_context_ref"]["context_id"] == suite["context_id"]
        assert rec["market_context_ref"]["snapshot_id"] == t6["inputs"]["snapshot_id"]
        assert rec["evaluated_at_utc"] == t6["evaluated_at_utc"]
        assert rec["contract_version"] == si.CONTRACT_VERSION


# ================================================================ schema violations
def a_record():
    rec = sr.decision_record(run("breakout_retest", ctx_br()))
    assert sr.validate_decision_record(rec) == []
    return rec


@pytest.mark.parametrize(
    "field",
    [
        "record_id",
        "strategy_ref",
        "evidence",
        "invalidation",
        "market_context_ref",
        "data_quality",
        "parameter_fingerprint",
    ],
)
def test_missing_fields_are_violations(field) -> None:
    rec = a_record()
    del rec[field]
    assert sr.validate_decision_record(rec)


@pytest.mark.parametrize(
    "evidence",
    [
        [{"result": "pass"}],
        [{"id": "", "result": "pass"}],
        [{"id": "BR1", "result": "passed"}],
        [{"id": "BR1", "result": "pass", "observed": float("nan")}],
        ["BR1"],
    ],
)
def test_missing_and_malformed_evidence_is_refused(evidence) -> None:
    rec = a_record()
    rec["evidence"] = evidence
    assert sr.validate_decision_record(rec)


def test_altered_records_and_wrong_versions_are_refused() -> None:
    rec = a_record()
    assert sr.validate_decision_record({**rec, "setup_status": "not_qualified"})  # id mismatch
    assert sr.validate_decision_record({**rec, "strategy_version": 7})
    assert sr.validate_decision_record({**rec, "strategy_id": "momentum"})
    assert sr.validate_decision_record({**rec, "qualified": False})
    assert sr.validate_decision_record({**rec, "candidate_id": None})
    assert sr.validate_decision_record({**rec, "extra": 1})
    assert sr.validate_decision_record({**rec, "record_version": 2})
    assert sr.validate_decision_record("record") == ["a decision record must be an object"]


def test_a_contract_breaking_result_is_never_recorded_as_valid() -> None:
    r = run("breakout_retest", ctx_br())
    broken = {**r, "evidence": [*r["evidence"], {"id": "BR9", "result": "unavailable"}]}
    with pytest.raises(ContractError):
        sr.decision_record(broken)


# ================================================================ no cross-strategy overwriting
def test_one_strategys_result_cannot_overwrite_anothers(cycle) -> None:
    _, suite = cycle
    forged = copy.deepcopy(suite)
    forged["results"]["range_reversal"] = copy.deepcopy(suite["results"]["breakout_retest"])
    with pytest.raises(ContractError, match="belongs to another strategy"):
        sr.decision_records(forged)
    missing = copy.deepcopy(suite)
    del missing["results"]["range_reversal"]
    with pytest.raises(ContractError):
        sr.decision_records(missing)


def test_records_must_share_one_context(cycle) -> None:
    _, suite = cycle
    mixed = copy.deepcopy(suite)
    other = run("breakout_retest", ctx_br())
    mixed["results"]["breakout_retest"] = other
    with pytest.raises(ContractError, match="one shared context"):
        sr.decision_records(mixed)


# ================================================================ journal persistence
def test_the_journal_persists_four_independent_records() -> None:
    env = envelope()
    stored = analysis_record(env)["t6_evidence"]["strategies"]
    assert stored["record_version"] == sr.DECISION_RECORD_VERSION
    results = stored["results"]
    assert [r["strategy_id"] for r in results] == list(STRATEGY_IDS)
    for rec in results:
        assert sr.validate_decision_record(rec) == [], sr.validate_decision_record(rec)
    assert len({r["record_id"] for r in results}) == 4
    assert stored["records_valid"] is True
    json.dumps(stored, allow_nan=False)


def test_journal_identity_is_unchanged_by_the_richer_records() -> None:
    from johanna.persistence.decision_journal import _sha256  # noqa: PLC0415

    env = envelope()
    rec = analysis_record(env)
    results = env["strategies"]["suite"]["results"]
    identity_rows = [
        [r["strategy_id"], r["setup_status"], r["direction"], sorted(r["reason_codes"])]
        for r in results.values()
    ]
    assert rec["analysis_fingerprint"] == _sha256(
        {
            **_identity_without_strategies(env),
            "strategies": identity_rows
            + [["coordination", env["strategies"]["coordination"]["final"]["state"]]],
        }
    )


def _identity_without_strategies(env):
    result, decision = env["result"], env["result"]["decision"]
    states = {
        name: dim.get("state")
        for name, dim in sorted((result["market_condition"]["dimensions"]).items())
    }
    direction = {"bullish": "BUY", "bearish": "SELL"}.get(
        result["opportunity"]["direction"], "NONE"
    )
    return {
        "symbol": env["symbol"],
        "timeframe": env["timeframe"],
        "as_of_utc": result["as_of_utc"],
        "outcome": decision["outcome"],
        "rule": decision["rule"],
        "direction": direction,
        "reasons": sorted(decision["reasons"]),
        "verdict": result["inputs"]["validation_verdict"],
        "states": states,
    }


def test_legacy_results_without_the_contract_are_still_journalled() -> None:
    env = envelope()
    for r in env["strategies"]["suite"]["results"].values():
        for key in ("evaluation_id", "contract_version", "candidate", "invalidation"):
            r.pop(key, None)
    stored = analysis_record(env)["t6_evidence"]["strategies"]
    assert len(stored["results"]) == 4
    assert stored["records_valid"] is False
    assert all(r.get("record_error") for r in stored["results"])
