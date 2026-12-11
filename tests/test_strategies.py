"""Four-strategy suite: the three new strategies, the trend-continuation mapping, the shared
context, breakout/sweep exclusivity, provisional parameters and the coordinated assessment.

Synthetic data only (``strategy_fixtures`` and the T6 synthetic pipeline). Passing these tests
shows the code follows the provisional rules; it says nothing about trading effectiveness.
"""

from __future__ import annotations

import copy
import json
from dataclasses import replace

import pytest
from strategy_fixtures import (
    HIGHER_RESISTANCE,
    RANGE_RESISTANCE,
    RANGE_SUPPORT,
    RESISTANCE,
    SUPPORT_BELOW,
    breakout_spec,
    context,
    flat,
    level,
    range_spec,
    sweep_spec,
)
from t6_fixtures import FRESH, trend_bars
from test_window_validation import snapshot

from johanna.intelligence.analysis import strategy_breakout as br
from johanna.intelligence.analysis import strategy_range as rr
from johanna.intelligence.analysis import strategy_sweep as ls
from johanna.intelligence.analysis.decision import (
    capture_analysis,
    evaluate_market_snapshot,
    evaluate_market_snapshot_with_validation,
)
from johanna.intelligence.analysis.strategies import evaluate_strategies
from johanna.intelligence.analysis.strategy_context import (
    classify_breach,
    level_before,
    unavailable,
)
from johanna.intelligence.analysis.strategy_contract import STRATEGY_IDS
from johanna.intelligence.analysis.strategy_params import (
    DEFAULT_STRATEGY_PARAMETERS,
    PARAMETER_REGISTER,
    PARAMETER_STATUS,
    StrategyParameters,
)
from johanna.intelligence.strategy_coordination import coordinate

BANNED = ("buy", "sell", "entry", "stop_loss", "take_profit", "target", "lot", "position size")


def suite_for(bars):
    snap = snapshot(bars)
    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(snap, analysed_at=FRESH)
    return (
        snap,
        evaluated,
        evaluate_strategies(evaluated["result"], cap.get("t6"), cap.get("analysis")),
    )


@pytest.fixture(scope="module")
def bullish():
    return suite_for(trend_bars())


# ================================================================ shared architecture
def test_t6_result_is_byte_identical_with_the_strategy_hand_over(bullish) -> None:
    snap, evaluated, _ = bullish
    plain = evaluate_market_snapshot(copy.deepcopy(snap), analysed_at=FRESH)
    assert json.dumps(plain, sort_keys=True) == json.dumps(evaluated["result"], sort_keys=True)


def test_all_four_strategies_are_always_evaluated_in_order(bullish) -> None:
    _, evaluated, suite = bullish
    assert suite["order"] == list(STRATEGY_IDS) == list(suite["results"])
    assert evaluated["result"]["decision"]["rule"] == "R7"  # TC qualified ...
    assert all(r["setup_status"] for r in suite["results"].values())  # ... others still ran
    assert suite["results"]["range_reversal"]["setup_status"] == "not_applicable"
    assert suite["results"]["range_reversal"]["applicability"]["applicable"] is False


def test_trend_continuation_is_mapped_from_t6_not_recomputed(bullish) -> None:
    _, evaluated, suite = bullish
    tc, opp = suite["results"]["trend_continuation"], evaluated["result"]["opportunity"]
    assert tc["setup_status"] == opp["status"] == "qualified"
    assert tc["direction"] == opp["direction"]
    assert [e["id"] for e in tc["evidence"][: len(opp["checklist"])]] == [
        c["id"] for c in opp["checklist"]
    ]
    tc6 = next(c for c in opp["checklist"] if c["id"] == "TC6_clearance")
    assert tc["selected_level"] == tc6["selected_level"]
    assert tc["structure_reference"]["kind"] == "last_confirmed_swing"


def test_every_strategy_shares_one_context(bullish) -> None:
    _, _, suite = bullish
    contexts = [json.dumps(r["market_context"], sort_keys=True) for r in suite["results"].values()]
    assert len(set(contexts)) == 1
    assert {r["as_of_utc"] for r in suite["results"].values()} == {suite["as_of_utc"]}


def test_refused_window_makes_every_strategy_not_evaluable() -> None:
    snap = snapshot(trend_bars())
    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(snap, analysed_at=None)
    suite = evaluate_strategies(evaluated["result"], cap.get("t6"), cap.get("analysis"))
    assert {r["setup_status"] for r in suite["results"].values()} == {"not_evaluable"}
    assert coordinate(suite)["final"]["state"] == "NOT_EVALUABLE"


def test_suite_and_coordination_use_signal_free_vocabulary(bullish) -> None:
    _, _, suite = bullish
    for payload in (suite, coordinate(suite)):
        text = json.dumps(payload).lower()
        for word in BANNED:
            assert word not in text, word


def test_suite_is_deterministic(bullish) -> None:
    snap, _, suite = bullish
    assert suite_for(trend_bars())[2] == suite


# ================================================================ shared breach classifier
def test_breach_classifier_is_exclusive() -> None:
    accepted = classify_breach(
        context(breakout_spec()).candles,
        15,
        1.1050,
        "above",
        break_close_atr=0.25,
        reclaim_window=2,
        acceptance_closes=2,
    )
    rejected = classify_breach(
        context(sweep_spec()).candles,
        15,
        1.1050,
        "above",
        break_close_atr=0.25,
        reclaim_window=2,
        acceptance_closes=2,
    )
    none = classify_breach(
        context(flat(20)).candles,
        0,
        1.1050,
        "above",
        break_close_atr=0.25,
        reclaim_window=2,
        acceptance_closes=2,
    )
    assert (accepted.kind, rejected.kind, none.kind) == (
        "accepted_break",
        "rejected_breach",
        "none",
    )
    assert accepted.break_index == 30 and rejected.reclaim_index == 30


def test_breach_awaiting_its_reclaim_window_is_pending() -> None:
    spec = flat(30) + [(1.1035, 1.1070, 1.1033, 1.1065)]  # only the breaking candle exists
    b = classify_breach(
        context(spec).candles,
        15,
        1.1050,
        "above",
        break_close_atr=0.25,
        reclaim_window=2,
        acceptance_closes=2,
    )
    assert b.kind == "pending"


def test_breakout_and_sweep_never_qualify_on_the_same_event() -> None:
    for spec in (breakout_spec(), sweep_spec()):
        ctx = context(spec, resistance=[RESISTANCE, HIGHER_RESISTANCE], support=[SUPPORT_BELOW])
        statuses = (br.evaluate(ctx)["setup_status"], ls.evaluate(ctx)["setup_status"])
        assert statuses.count("qualified") == 1, statuses


def test_level_before_never_uses_later_pivots() -> None:
    lvl = level(1.1045, 1.1050, [2, 20])  # second pivot confirmed at candle 23
    early = level_before(lvl, context(flat(30)).candles[10].open_t)
    assert early["strength"] == 1 and level_before(lvl, context(flat(30)).candles[2].open_t) is None


# ================================================================ breakout and retest
def ctx_br(**kw):
    return context(breakout_spec(**kw), resistance=[RESISTANCE, HIGHER_RESISTANCE])


def test_breakout_retest_valid_setup() -> None:
    r = br.evaluate(ctx_br())
    assert r["setup_status"] == "qualified" and r["direction"] == "bullish"
    assert [e["id"] for e in r["evidence"]] == [
        "BR1_established_level",
        "BR2_break",
        "BR4_hold",
        "BR3_retest",
        "BR5_confirmation",
        "BR6_opposing_level",
    ]
    assert r["structure_reference"] == {
        "kind": "retest_extreme",
        "price": 1.1052,
        "t": r["events"][1]["t"],
        "detail": "lowest low since the retest",
    }
    assert r["selected_level"]["low"] == HIGHER_RESISTANCE["low"]
    assert r["parameter_status"] == PARAMETER_STATUS
    assert {a["role"] for a in r["annotations"]} >= {
        "broken_level",
        "break",
        "retest",
        "confirmation",
        "structure_reference",
        "selected_level",
        "invalidation",
    }
    assert all(a["strategies"] == ["breakout_retest"] for a in r["annotations"])


def test_false_breakout_is_not_a_breakout() -> None:
    r = br.evaluate(context(sweep_spec(), resistance=[RESISTANCE, HIGHER_RESISTANCE]))
    assert r["setup_status"] == "not_qualified" and "br_false_breakout" in r["reason_codes"]


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"hold_close": 1.1040}, "br_retest_failed"),  # closed back inside the level
        ({"confirm_close": 1.1060}, "br_confirmation_missing"),
        ({"retest_low": 1.1058}, "br_retest_pending"),  # no retest yet, window still open
    ],
)
def test_breakout_invalidations(kwargs, code) -> None:
    r = br.evaluate(ctx_br(**kwargs))
    assert r["setup_status"] == "not_qualified" and code in r["reason_codes"], r["reason_codes"]


def test_breakout_without_an_opposing_level_is_not_qualified() -> None:
    r = br.evaluate(context(breakout_spec(), resistance=[RESISTANCE]))
    assert r["setup_status"] == "not_qualified" and "br_no_selected_level" in r["reason_codes"]
    assert r["level_check"]["code"] == "no_opposing_level"


def test_breakout_needs_a_level_established_before_the_window() -> None:
    late = level(1.1048, 1.1050, [16, 20])  # confirmed after the search window opened
    r = br.evaluate(context(breakout_spec(), resistance=[late, HIGHER_RESISTANCE]))
    assert "br_no_established_level" in r["reason_codes"]


def test_breakout_input_failures_are_not_evaluable() -> None:
    assert (
        br.evaluate(context(breakout_spec(), levels_usable=False))["setup_status"]
        == "not_evaluable"
    )
    assert (
        br.evaluate(context(breakout_spec(), regime="undetermined", resistance=[RESISTANCE]))[
            "setup_status"
        ]
        == "not_evaluable"
    )
    stale = context(
        breakout_spec(), resistance=[RESISTANCE, HIGHER_RESISTANCE], observed=lambda i: i != 33
    )
    assert br.evaluate(stale)["setup_status"] == "not_evaluable"
    assert br.evaluate(unavailable("gate refused"))["setup_status"] == "not_evaluable"


# ================================================================ range reversal
def ctx_rr(spec=None, **kw):
    kw.setdefault("regime", "ranging")
    return context(
        spec or range_spec(), support=[RANGE_SUPPORT], resistance=[RANGE_RESISTANCE], **kw
    )


def test_range_reversal_valid_setup() -> None:
    r = rr.evaluate(ctx_rr())
    assert r["setup_status"] == "qualified" and r["direction"] == "bullish"
    assert r["selected_level"]["low"] == RANGE_RESISTANCE["low"]
    assert r["structure_reference"]["kind"] == "reaction_extreme"
    assert any("cost viability not assessed" in x for x in r["limitations"])


def test_range_reversal_is_not_applicable_in_a_trend() -> None:
    for regime in ("trending", "transitional"):
        r = rr.evaluate(ctx_rr(regime=regime))
        assert r["setup_status"] == "not_applicable" and r["reason_codes"] == ["rr_no_range"]


@pytest.mark.parametrize(
    ("spec_kwargs", "levels", "code"),
    [
        ({"last_close": 1.1011}, None, "rr_confirmation_missing"),
        ({"reaction": (1.1020, 1.1025, 1.1015, 1.1018)}, None, "rr_no_reversal_evidence"),
        ({}, (RANGE_SUPPORT, level(1.1020, 1.1022, [6, 16])), "rr_range_too_narrow"),
    ],
)
def test_range_reversal_rejections(spec_kwargs, levels, code) -> None:
    support, resistance = levels or (RANGE_SUPPORT, RANGE_RESISTANCE)
    ctx = context(
        range_spec(**spec_kwargs), support=[support], resistance=[resistance], regime="ranging"
    )
    r = rr.evaluate(ctx)
    assert r["setup_status"] == "not_qualified" and code in r["reason_codes"], r["reason_codes"]


def test_a_broken_range_is_breakout_territory() -> None:
    spec = range_spec()
    spec[25] = (1.1040, 1.1060, 1.1039, 1.1056)  # a recent close beyond the resistance edge
    r = rr.evaluate(ctx_rr(spec))
    assert r["setup_status"] == "not_qualified" and r["reason_codes"] == ["rr_range_broken"]


def test_range_reversal_input_failures() -> None:
    assert rr.evaluate(ctx_rr(levels_usable=False))["setup_status"] == "not_evaluable"
    assert rr.evaluate(ctx_rr(regime="undetermined"))["setup_status"] == "not_evaluable"


# ================================================================ liquidity sweep
def ctx_ls(**kw):
    return context(sweep_spec(**kw), resistance=[RESISTANCE], support=[SUPPORT_BELOW])


def test_liquidity_sweep_valid_setup_and_rq_ls_6_reference() -> None:
    r = ls.evaluate(ctx_ls())
    assert r["setup_status"] == "qualified" and r["direction"] == "bearish"
    ref = r["structure_reference"]
    assert ref["kind"] == "sweep_extreme" and ref["price"] == 1.1060  # the sweep extreme
    assert "RQ-LS-6" in ref["detail"]
    assert [e["kind"] for e in r["events"]] == ["sweep", "reclaim", "confirmation"]
    assert r["selected_level"]["high"] == SUPPORT_BELOW["high"]


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"sweep_high": 1.10505}, "ls_penetration_insufficient"),
        ({"sweep_high": 1.1070}, "ls_penetration_excessive"),
        ({"confirm_close": 1.1038}, "ls_confirmation_missing"),
    ],
)
def test_liquidity_sweep_rejections(kwargs, code) -> None:
    r = ls.evaluate(ctx_ls(**kwargs))
    assert r["setup_status"] == "not_qualified" and code in r["reason_codes"], r["reason_codes"]


def test_accepted_break_is_not_a_sweep() -> None:
    r = ls.evaluate(context(breakout_spec(), resistance=[RESISTANCE], support=[SUPPORT_BELOW]))
    assert "ls_accepted_beyond_level" in r["reason_codes"]


def test_lost_reclaim_invalidates_the_sweep() -> None:
    spec = sweep_spec() + [(1.1030, 1.1056, 1.1029, 1.1055)]  # closes back above the reference
    r = ls.evaluate(context(spec, resistance=[RESISTANCE], support=[SUPPORT_BELOW]))
    assert r["setup_status"] == "not_qualified"
    assert set(r["reason_codes"]) & {"ls_reclaim_lost", "ls_accepted_beyond_level"}


def test_liquidity_sweep_input_failures() -> None:
    unusable = context(sweep_spec(), resistance=[RESISTANCE], levels_usable=False)
    assert ls.evaluate(unusable)["setup_status"] == "not_evaluable"
    assert ls.evaluate(unavailable("stale"))["setup_status"] == "not_evaluable"


# ================================================================ provisional parameters
def test_parameters_are_labelled_provisional_and_registered() -> None:
    d = DEFAULT_STRATEGY_PARAMETERS.describe()
    assert d["status"] == "PROVISIONAL_UNVALIDATED" and d["parameter_set"].startswith("strategies-")
    ids = set(PARAMETER_REGISTER)
    assert {f"BR-P{i}" for i in range(1, 9)} <= ids
    assert {f"RR-P{i}" for i in range(1, 8)} <= ids
    assert {f"LS-P{i}" for i in range(1, 7)} <= ids
    assert {"RQ-LS-6", "RQ-LS-3", "RQ-X-2", "RQ-X-3"} <= ids


@pytest.mark.parametrize(
    "change",
    [
        {"br_break_lookback": 0},
        {"br_break_close_atr": -0.1},
        {"rr_min_width_atr": float("nan")},
        {"ls_min_penetration_atr": 2.0},
        {"br_retest_window": 30},
        {"ls_reference_strength": 1},
        {"br_min_level_strength": True},
    ],
)
def test_invalid_parameters_are_refused(change) -> None:
    with pytest.raises(ValueError):
        replace(DEFAULT_STRATEGY_PARAMETERS, **change)


def test_parameters_change_the_result_only_through_their_rules() -> None:
    strict = StrategyParameters(br_break_close_atr=3.0)  # no close reaches 3 ATR beyond
    assert br.evaluate(ctx_br(), strict)["setup_status"] == "not_qualified"


# ================================================================ coordination
def qualified(sid, direction="bullish", *, ref=1.1000, level_=(1.1100, 1.1105), cautions=()):
    return {
        "strategy_id": sid,
        "setup_status": "qualified",
        "direction": direction,
        "symbol": "EURUSD",
        "timeframe": "H1",
        "as_of_utc": "2026-03-02T10:00:00Z",
        "applicability": {"applicable": True},
        "reason_codes": [],
        "cautions": list(cautions),
        "summary": "q",
        "structure_reference": {"kind": "x", "price": ref},
        "selected_level": {"low": level_[0], "high": level_[1], "strength": 2},
        "market_context": {"price_reference": 1.1020, "atr": 0.0010},
    }


# A real "no setup formed" reason code that each strategy module emits on a non-qualified result
# (exact-vocabulary correction, 2026-12-04: an unregistered code is an evaluation defect):
# TC  TC4_pullback            -- T6 check TC4 failed (setups.py), carried by strategy_trend;
# BR  br_no_established_level -- strategy_breakout BR1, no level established before the window;
# RR  rr_boundary_not_validated -- strategy_range, boundaries not validated (not_qualified);
#     rr_no_range               -- strategy_range RR1, the only code it emits as not_applicable;
# LS  ls_no_sweep             -- strategy_sweep, no sweep of any reference.
FILLER_REASON = {
    "trend_continuation": "TC4_pullback",
    "breakout_retest": "br_no_established_level",
    "range_reversal": "rr_boundary_not_validated",
    "liquidity_sweep_reversal": "ls_no_sweep",
}


def not_q(sid, status="not_qualified"):
    if sid == "range_reversal" and status == "not_applicable":
        codes = ["rr_no_range"]
    else:
        codes = [FILLER_REASON[sid]] if sid in FILLER_REASON else []  # unknown id: no code
    return {
        "strategy_id": sid,
        "setup_status": status,
        "direction": None,
        "applicability": {"applicable": True},
        "reason_codes": codes,
        "summary": "n",
    }


def suite(**results):
    full = {sid: results.get(sid, not_q(sid)) for sid in STRATEGY_IDS}
    return {"context_available": True, "results": full, "order": list(STRATEGY_IDS)}


def test_no_candidate_is_a_normal_outcome() -> None:
    c = coordinate(suite())
    assert c["final"]["state"] == "NO_CANDIDATE" and c["preferred"] is None
    assert len(c["strategies"]) == 4


def test_single_candidate_is_preferred_but_still_needs_phase4() -> None:
    c = coordinate(suite(breakout_retest=qualified("breakout_retest")))
    assert (
        c["final"]["state"] == "CANDIDATE_FOR_PHASE4_REVIEW" and c["preferred"] == "breakout_retest"
    )
    assert "Phase 4 must still" in c["final"]["reasons"][1]
    assert "UNVERIFIED" in c["restrictions"]["costs"]  # agreement never bypasses the cost gate


def test_unequal_duplicates_prefer_the_better_record_and_defer_the_duplicate() -> None:
    s = suite(
        trend_continuation=qualified("trend_continuation", ref=1.1000),
        breakout_retest=qualified("breakout_retest", ref=1.1005),
    )
    c = coordinate(s)
    assert c["duplicates"] and c["preferred"] == "breakout_retest"  # tighter reference
    assert c["deferred"][0]["reason"].startswith("same underlying opportunity")


def test_agreeing_duplicates_keep_every_record() -> None:
    s = suite(
        trend_continuation=qualified("trend_continuation"),
        breakout_retest=qualified("breakout_retest"),
    )
    before = copy.deepcopy(s)
    c = coordinate(s)
    assert s == before  # individual results untouched
    assert c["agreement"] == "agreeing" and c["duplicates"][0]["strategies"] == [
        "trend_continuation",
        "breakout_retest",
    ]
    assert c["final"]["state"] == "CANDIDATES_TIED"  # equal on every criterion: no preference


def test_better_estimate_is_preferred_and_the_other_deferred() -> None:
    s = suite(
        trend_continuation=qualified("trend_continuation", ref=1.1000),
        liquidity_sweep_reversal=qualified(
            "liquidity_sweep_reversal", ref=1.1010, level_=(1.1090, 1.1095)
        ),
    )
    c = coordinate(s)
    assert c["preferred"] == "liquidity_sweep_reversal"
    assert c["deferred"] == [
        {
            "strategy_id": "trend_continuation",
            "reason": "competing for the same risk budget on this candle",
        }
    ]
    assert c["ranking"][0]["estimate"]["ratio"] > c["ranking"][1]["estimate"]["ratio"]


def test_conflicting_directions_get_no_preference() -> None:
    s = suite(
        trend_continuation=qualified("trend_continuation", "bullish"),
        range_reversal=qualified("range_reversal", "bearish", ref=1.1040, level_=(1.0900, 1.0905)),
    )
    c = coordinate(s)
    assert c["agreement"] == "conflicting" and c["final"]["state"] == "CONFLICT_NO_PREFERENCE"
    assert c["preferred"] is None and len(c["deferred"]) == 2


def test_estimate_below_the_minimum_defers_everything() -> None:
    c = coordinate(suite(breakout_retest=qualified("breakout_retest", level_=(1.1030, 1.1031))))
    assert c["final"]["state"] == "BELOW_ESTIMATED_MINIMUM" and c["preferred"] is None


def test_incomplete_evidence_is_never_a_candidate() -> None:
    # a recognised input-unavailability code (coordinator v2, K1): non-blocking
    unavailable = {
        **not_q("breakout_retest", "not_evaluable"),
        "reason_codes": ["br_input_unavailable"],
    }
    s = suite(
        breakout_retest=unavailable,
        range_reversal=not_q("range_reversal", "not_applicable"),
    )
    c = coordinate(s)
    assert c["candidates"] == [] and c["final"]["state"] == "NO_CANDIDATE"
    assert any("not_evaluable" in r for r in c["final"]["reasons"])


def test_an_unrecognised_not_evaluable_reason_is_an_evaluation_defect() -> None:
    # K1/K2: the fixture's generic code is not on the allowlist -> EVALUATION_INCOMPLETE
    s = suite(
        breakout_retest=not_q("breakout_retest", "not_evaluable"),
        range_reversal=not_q("range_reversal", "not_applicable"),
    )
    c = coordinate(s)
    assert c["candidates"] == [] and c["final"]["state"] == "EVALUATION_INCOMPLETE"
    assert c["evaluation_integrity"]["defects"][0]["strategy_id"] == "breakout_retest"


def test_one_rejection_never_suppresses_another_result() -> None:
    s = suite(
        range_reversal=not_q("range_reversal"),
        liquidity_sweep_reversal=qualified("liquidity_sweep_reversal"),
    )
    c = coordinate(s)
    assert c["preferred"] == "liquidity_sweep_reversal"
    assert (
        next(r for r in c["strategies"] if r["strategy_id"] == "range_reversal")["setup_status"]
        == "not_qualified"
    )
