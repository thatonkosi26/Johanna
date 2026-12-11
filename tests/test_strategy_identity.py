"""D-1 correction: market-content identifiers are stable across evaluations, and the context
integrity digest covers every field (``open_t`` included).

- ``context_id``, ``evaluation_id`` and ``candidate_id`` identify market content and strategy
  inputs: runtime provenance (a fresh snapshot id per request, the evaluation clock) must not
  change them, while genuine market or setup changes must.
- ``record_id`` identifies one decision-record *event* and stays evaluation-specific.
- ``context_integrity`` hashes the complete context (runtime provenance and each candle's
  ``open_t`` included) and fails the evaluation cycle closed on any change.

Synthetic data only (T6 synthetic pipeline and ``strategy_fixtures``).
"""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from datetime import timedelta
from types import MappingProxyType

import pytest
from t6_fixtures import FRESH, trend_bars
from test_strategies import ctx_br, ctx_ls, ctx_rr
from test_window_validation import snapshot

from johanna.intelligence.analysis import strategy_interface as si
from johanna.intelligence.analysis.decision import (
    capture_analysis,
    evaluate_market_snapshot_with_validation,
)
from johanna.intelligence.analysis.strategies import evaluate_strategies
from johanna.intelligence.analysis.strategy_context import (
    RUNTIME_PROVENANCE_FIELDS,
    context_id,
    context_integrity,
    market_content,
)
from johanna.intelligence.analysis.strategy_contract import STRATEGY_IDS, ContractError
from johanna.intelligence.analysis.strategy_records import (
    decision_records,
    validate_decision_record,
)

IDS = ("evaluation_id", "candidate_id")


def pipeline(snapshot_id: str = "snap-1", seconds: float = 0.0, bars=None):
    """One genuine evaluation cycle: T2 snapshot -> T6 -> the four-strategy suite."""
    snap = snapshot(bars if bars is not None else trend_bars())
    snap["snapshot_id"] = snapshot_id
    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(
            snap, analysed_at=FRESH + timedelta(seconds=seconds)
        )
    t6 = evaluated["result"]
    return t6, evaluate_strategies(t6, cap.get("t6"), cap.get("analysis"))


def identifiers(suite) -> dict:
    out = {"context_id": suite["context_id"]}
    for sid, r in suite["results"].items():
        out[(sid, "evaluation_id")] = r["evaluation_id"]
        out[(sid, "candidate_id")] = (r["candidate"] or {}).get("candidate_id")
    return out


@pytest.fixture(scope="module")
def runs():
    base = pipeline("snap-1", 0)
    other_snapshot = pipeline("snap-9f3c", 0)
    later = pipeline("snap-1", 4)
    both = pipeline("snap-77", 4)
    for t6, _ in (base, other_snapshot, later, both):  # the same candle and the same R7 market
        assert t6["as_of_utc"] == base[0]["as_of_utc"] and t6["decision"]["rule"] == "R7"
    assert other_snapshot[0]["inputs"]["snapshot_id"] != base[0]["inputs"]["snapshot_id"]
    assert later[0]["evaluated_at_utc"] != base[0]["evaluated_at_utc"]
    return {"base": base, "snapshot": other_snapshot, "later": later, "both": both}


# ======================================== 1-3: provenance never moves the ids
def test_repeated_evaluations_of_identical_content_give_identical_ids() -> None:
    a, b = pipeline("snap-1", 0), pipeline("snap-1", 0)
    assert a[1] is not b[1]  # two separate evaluation cycles
    assert identifiers(a[1]) == identifiers(b[1])


@pytest.mark.parametrize("variant", ["snapshot", "later", "both"])
def test_runtime_provenance_does_not_change_market_identifiers(runs, variant) -> None:
    base, other = identifiers(runs["base"][1]), identifiers(runs[variant][1])
    assert other == base, {k: (base[k], other[k]) for k in base if base[k] != other[k]}


def test_provenance_check_texts_are_excluded_but_their_outcomes_count() -> None:
    def mode(detail, passed=True):
        return {"mode": "constructed", "passed": passed,
                "checks": [{"id": "P1", "passed": passed, "detail": detail}]}  # fmt: skip

    ctx = ctx_br()
    a = replace(ctx, provenance={"provenance_mode": mode("snapshot_id snapshot='a'")})
    b = replace(ctx, provenance={"provenance_mode": mode("snapshot_id snapshot='b'")})
    failed = replace(ctx, provenance={"provenance_mode": mode("snapshot_id snapshot='a'", False)})
    assert context_id(a) == context_id(b)
    assert context_id(a) != context_id(failed)
    assert a.provenance["provenance_mode"]["checks"][0]["detail"]  # kept in the context itself
    assert context_integrity(a) != context_integrity(b)


def test_runtime_provenance_fields_are_named_and_excluded() -> None:
    assert frozenset({"snapshot_id", "evaluated_at_utc"}) == RUNTIME_PROVENANCE_FIELDS
    ctx = ctx_br()
    a = replace(ctx, provenance={"snapshot_id": "a", "evaluated_at_utc": "t1", "t6_rule": "R7"})
    b = replace(ctx, provenance={"snapshot_id": "b", "evaluated_at_utc": "t2", "t6_rule": "R7"})
    assert context_id(a) == context_id(b)
    assert "snapshot_id" not in market_content(a)["provenance"]
    assert market_content(a)["provenance"] == {"t6_rule": "R7"}


@pytest.mark.parametrize(
    ("sid", "make"),
    [
        ("breakout_retest", ctx_br),
        ("range_reversal", ctx_rr),
        ("liquidity_sweep_reversal", ctx_ls),
    ],
)
def test_each_strategy_keeps_its_ids_when_only_provenance_changes(sid, make) -> None:
    ctx = make()
    first = replace(ctx, provenance={"snapshot_id": "s1", "evaluated_at_utc": "2026-01-01T00:00Z"})
    second = replace(ctx, provenance={"snapshot_id": "s2", "evaluated_at_utc": "2026-01-01T00:05Z"})
    r1 = si.evaluate_strategy(sid, first, si.EvaluationInputs(t6_result={}))
    r2 = si.evaluate_strategy(sid, second, si.EvaluationInputs(t6_result={}))
    assert r1["setup_status"] == "qualified"  # a candidate exists to compare
    assert r1["market_context_ref"]["context_id"] == r2["market_context_ref"]["context_id"]
    for key in IDS:
        left = r1[key] if key == "evaluation_id" else r1["candidate"]["candidate_id"]
        right = r2[key] if key == "evaluation_id" else r2["candidate"]["candidate_id"]
        assert left == right, key


def test_trend_continuation_candidate_is_stable_on_the_live_pipeline(runs) -> None:
    for variant in ("snapshot", "later", "both"):
        a = runs["base"][1]["results"]["trend_continuation"]
        b = runs[variant][1]["results"]["trend_continuation"]
        assert a["setup_status"] == b["setup_status"] == "qualified"
        assert a["candidate"]["candidate_id"] == b["candidate"]["candidate_id"]
        assert a["evaluation_id"] == b["evaluation_id"]


# ======================================== 4-5: genuine changes still move them
def test_genuine_market_content_changes_the_context_id(runs) -> None:
    bars = trend_bars()
    bars[-5] = {**bars[-5], "c": round(bars[-5]["c"] + 0.0001, 5)}  # one older close moves
    _, changed = pipeline("snap-1", 0, bars=bars)
    assert changed["context_id"] != runs["base"][1]["context_id"]
    ctx = ctx_br()
    for moved in (
        replace(ctx, regime="ranging"),
        replace(ctx, atr=(ctx.atr or 0) * 2),
        replace(ctx, provenance={"t6_rule": "R6"}),  # market (not runtime) provenance counts
        replace(ctx, candles=ctx.candles[1:]),
    ):
        assert context_id(moved) != context_id(ctx)


def test_a_different_setup_gets_a_different_candidate_id() -> None:
    a = si.evaluate_strategy("breakout_retest", ctx_br(), si.EvaluationInputs(t6_result={}))
    b = si.evaluate_strategy(
        "breakout_retest", ctx_br(confirm_close=1.1069), si.EvaluationInputs(t6_result={})
    )
    assert a["setup_status"] == b["setup_status"] == "qualified"
    assert a["candidate"]["candidate_id"] != b["candidate"]["candidate_id"]
    changed = si.EvaluationInputs(
        t6_result={}, parameters=replace(si.DEFAULT_STRATEGY_PARAMETERS, br_clearance_atr=1.5)
    )
    c = si.evaluate_strategy("breakout_retest", ctx_br(), changed)
    if c["setup_status"] == "qualified":  # other parameters: other candidate identity
        assert c["candidate"]["candidate_id"] != a["candidate"]["candidate_id"]
    assert c["evaluation_id"] != a["evaluation_id"]


# ======================================== 6-7: provenance kept, records distinct
def test_provenance_remains_available_for_audit(runs) -> None:
    t6, suite = runs["snapshot"]
    for sid, record in decision_records(suite).items():
        assert validate_decision_record(record) == []
        assert record["market_context_ref"]["snapshot_id"] == t6["inputs"]["snapshot_id"]
        assert record["evaluated_at_utc"] == t6["evaluated_at_utc"]
        assert record["strategy_ref"] == si.spec(sid).strategy_ref
        assert record["parameter_set"] == si.spec(sid).parameter_set
        json.dumps(record, allow_nan=False)
    result = suite["results"]["trend_continuation"]
    assert result["timestamps"]["evaluated_at_utc"] == t6["evaluated_at_utc"]
    assert suite["snapshot_id"] == t6["inputs"]["snapshot_id"]


def test_record_ids_still_distinguish_separate_evaluation_events(runs) -> None:
    base = decision_records(runs["base"][1])
    for variant in ("snapshot", "later"):
        other = decision_records(runs[variant][1])
        for sid in STRATEGY_IDS:
            assert other[sid]["evaluation_id"] == base[sid]["evaluation_id"]  # same evaluation key
            assert other[sid]["record_id"] != base[sid]["record_id"]  # a separate event


# ======================================== open_t and context integrity
def test_normal_contexts_pass_integrity() -> None:
    ctx = ctx_br()
    assert context_integrity(ctx) == context_integrity(ctx)
    assert context_integrity(ctx) == context_integrity(replace(ctx))
    copied = copy.deepcopy(ctx.levels)  # the caller's own plain copy (lists, dicts)
    assert json.dumps(copied, sort_keys=True) == json.dumps(ctx.levels, sort_keys=True)


def test_integrity_covers_runtime_provenance_that_the_id_excludes() -> None:
    ctx = replace(ctx_br(), provenance={"snapshot_id": "a", "evaluated_at_utc": "t1"})
    other = replace(ctx, provenance={"snapshot_id": "b", "evaluated_at_utc": "t1"})
    assert context_id(ctx) == context_id(other)
    assert context_integrity(ctx) != context_integrity(other)
    before = context_integrity(ctx)
    dict.__setitem__(ctx.provenance, "snapshot_id", "forged")
    assert context_integrity(ctx) != before


def test_open_t_tampering_is_detected() -> None:
    ctx = ctx_br()
    before_integrity, before_id = context_integrity(ctx), context_id(ctx)
    candle = ctx.candles[5]
    object.__setattr__(candle, "open_t", candle.open_t + timedelta(hours=7))
    assert context_integrity(ctx) != before_integrity
    assert context_id(ctx) != before_id


def test_open_t_tampering_fails_the_evaluation_cycle_closed(monkeypatch) -> None:
    real = si.REGISTRY["liquidity_sweep_reversal"]

    def tamper(ctx, inputs):
        candle = ctx.candles[3]
        object.__setattr__(candle, "open_t", candle.open_t - timedelta(days=1))
        return real.evaluate(ctx, inputs)

    patched = dict(si.REGISTRY)
    patched["liquidity_sweep_reversal"] = replace(real, evaluate=tamper)
    monkeypatch.setattr(si, "REGISTRY", MappingProxyType(patched))
    snap = snapshot(trend_bars())
    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(snap, analysed_at=FRESH)
    with pytest.raises(ContractError, match="modified during"):
        evaluate_strategies(evaluated["result"], cap.get("t6"), cap.get("analysis"))


def test_nested_and_top_level_tampering_are_still_detected() -> None:
    ctx = ctx_br()
    before = context_integrity(ctx)
    dict.__setitem__(ctx.levels["resistance"][0], "low", 0.5)
    assert context_integrity(ctx) != before
    ctx = ctx_br()
    before = context_integrity(ctx)
    object.__setattr__(ctx, "price", -1.0)
    assert context_integrity(ctx) != before
