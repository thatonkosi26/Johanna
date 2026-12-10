"""Phase 3 acceptance suite (roadmap 8-23 December 2026): one test group per roadmap task.

Each test name starts with the roadmap day (``d03``) and the acceptance-criterion number
(``ac1``) from the roadmap artifact. This module adds the checks the existing suites did not make
explicit; ``docs/JOHANNA_PHASE3_IMPLEMENTATION.md`` maps every criterion to these tests and to
the existing ones (``test_orchestration``, ``test_strategies``, ``test_trend_integration``,
``test_strategy_causality``, ``test_strategy_records``, ``test_strategy_integration``,
``test_range_reversal_event_time``).

Synthetic data and the fake broker only. Passing shows the code follows its documented rules; it
says nothing about trading effectiveness. No strategy rule, parameter or risk policy is changed.
"""

from __future__ import annotations

import copy
import json
import re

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
    range_spec,
    sweep_spec,
)
from test_market_analysis import FakeLive, service
from test_orchestration import _patch
from test_strategies import not_q, qualified, suite
from test_strategy_integration import (
    BUY_LEVEL,
    br_level,
    envelope,
    proposal,
    record,
    refused,
    with_breakout,
)

import johanna.intelligence.analysis.strategies as strategies_module
from johanna.intelligence.analysis import strategy_breakout as br
from johanna.intelligence.analysis import strategy_interface as si
from johanna.intelligence.analysis import strategy_range as rr
from johanna.intelligence.analysis import strategy_sweep as ls
from johanna.intelligence.analysis.strategy_contract import STATUSES, STRATEGY_IDS
from johanna.intelligence.analysis.strategy_records import decision_records
from johanna.intelligence.strategy_coordination import coordinate
from johanna.persistence.decision_journal import analysis_record

MODULES = {"breakout_retest": br, "range_reversal": rr, "liquidity_sweep_reversal": ls}
TC, BR, RR, LS = STRATEGY_IDS


# ====================================================================== mirror helpers
# A bearish example is the exact price mirror of a bullish one (and vice versa): every price p
# becomes 2M - p, highs and lows swap, support and resistance swap. Rounded to 6 decimals, so
# float noise never moves a value across a threshold.
M2 = 2.2


def _m(p: float) -> float:
    return round(M2 - p, 6)


def mirror_spec(spec):
    return [(_m(o), _m(low), _m(h), _m(c)) for o, h, low, c in spec]


def mirror_level(lvl):
    pivots = [{**p, "price": _m(p["price"])} for p in lvl["pivots"]]
    return {**lvl, "low": _m(lvl["high"]), "high": _m(lvl["low"]), "pivots": pivots}


def mirrored(spec, *, support=(), resistance=(), **kw):
    return context(
        mirror_spec(spec),
        support=[mirror_level(x) for x in resistance],
        resistance=[mirror_level(x) for x in support],
        **kw,
    )


# ====================================================================== labelled examples
# (label, strategy, context builder, expected status, expected direction or reason code)
LABELLED = [
    # breakout and retest (Day 3 / Day 4)
    ("br_bullish_break_retest_confirm", BR,
     lambda: context(breakout_spec(), resistance=[RESISTANCE, HIGHER_RESISTANCE]),
     "qualified", "bullish"),
    ("br_bearish_break_retest_confirm_mirror", BR,
     lambda: mirrored(breakout_spec(), resistance=[RESISTANCE, HIGHER_RESISTANCE]),
     "qualified", "bearish"),
    ("br_false_breakout", BR,
     lambda: context(sweep_spec(), resistance=[RESISTANCE, HIGHER_RESISTANCE]),
     "not_qualified", "br_false_breakout"),
    ("br_false_breakout_mirror", BR,
     lambda: mirrored(sweep_spec(), resistance=[RESISTANCE, HIGHER_RESISTANCE]),
     "not_qualified", "br_false_breakout"),
    ("br_failed_retest_closes_back_inside", BR,
     lambda: context(breakout_spec(hold_close=1.1040), resistance=[RESISTANCE, HIGHER_RESISTANCE]),
     "not_qualified", "br_retest_failed"),
    ("br_failed_retest_mirror", BR,
     lambda: mirrored(breakout_spec(hold_close=1.1040), resistance=[RESISTANCE, HIGHER_RESISTANCE]),
     "not_qualified", "br_retest_failed"),
    ("br_no_level_no_breakout", BR,
     lambda: context(breakout_spec(), resistance=[]),
     "not_qualified", "br_no_established_level"),
    # range reversal (Day 5 / Day 6)
    ("rr_bullish_rejection_at_support", RR,
     lambda: context(range_spec(), support=[RANGE_SUPPORT], resistance=[RANGE_RESISTANCE],
                     regime="ranging"),
     "qualified", "bullish"),
    ("rr_bearish_rejection_at_resistance_mirror", RR,
     lambda: mirrored(range_spec(), support=[RANGE_SUPPORT], resistance=[RANGE_RESISTANCE],
                      regime="ranging"),
     "qualified", "bearish"),
    ("rr_trending_sample_not_a_range", RR,
     lambda: context(range_spec(), support=[RANGE_SUPPORT], resistance=[RANGE_RESISTANCE],
                     regime="trending"),
     "not_applicable", "rr_no_range"),
    ("rr_no_confirmed_rejection", RR,
     lambda: context(range_spec(last_close=1.1011), support=[RANGE_SUPPORT],
                     resistance=[RANGE_RESISTANCE], regime="ranging"),
     "not_qualified", "rr_confirmation_missing"),
    # liquidity sweep and reversal (Day 7 / Day 8)
    ("ls_bearish_sweep_of_highs", LS,
     lambda: context(sweep_spec(), resistance=[RESISTANCE], support=[SUPPORT_BELOW]),
     "qualified", "bearish"),
    ("ls_bullish_sweep_of_lows_mirror", LS,
     lambda: mirrored(sweep_spec(), resistance=[RESISTANCE], support=[SUPPORT_BELOW]),
     "qualified", "bullish"),
    ("ls_shallow_penetration_below_threshold", LS,
     lambda: context(sweep_spec(sweep_high=1.10505), resistance=[RESISTANCE],
                     support=[SUPPORT_BELOW]),
     "not_qualified", "ls_penetration_insufficient"),
    ("ls_excessive_penetration_above_threshold", LS,
     lambda: context(sweep_spec(sweep_high=1.1070), resistance=[RESISTANCE],
                     support=[SUPPORT_BELOW]),
     "not_qualified", "ls_penetration_excessive"),
    ("ls_accepted_break_is_not_a_sweep", LS,
     lambda: context(breakout_spec(), resistance=[RESISTANCE], support=[SUPPORT_BELOW]),
     "not_qualified", "ls_accepted_beyond_level"),
]  # fmt: skip


@pytest.mark.parametrize(
    ("label", "sid", "build", "status", "expect"), LABELLED, ids=[x[0] for x in LABELLED]
)
def test_d03_d05_d07_ac3_labelled_examples(label, sid, build, status, expect) -> None:
    r = MODULES[sid].evaluate(build())
    assert r["setup_status"] == status, (label, r["reason_codes"])
    if status == "qualified":
        assert r["direction"] == expect and r["reason_codes"] == []
        assert r["evidence"] and all(e["result"] == "pass" for e in r["evidence"]), label
    else:
        assert expect in r["reason_codes"], (label, r["reason_codes"])
        assert r["direction"] is None or status != "not_applicable"


@pytest.mark.parametrize(
    ("sid", "spec", "levels"),
    [
        (BR, breakout_spec(), {"resistance": [RESISTANCE, HIGHER_RESISTANCE]}),
        (RR, range_spec(), {"support": [RANGE_SUPPORT], "resistance": [RANGE_RESISTANCE],
                            "regime": "ranging"}),
        (LS, sweep_spec(), {"resistance": [RESISTANCE], "support": [SUPPORT_BELOW]}),
    ],
)  # fmt: skip
def test_d03_d05_d07_mirror_examples_are_exact_reflections(sid, spec, levels) -> None:
    """Direction symmetry: the mirrored market gives the mirrored result (same checks, same
    outcome per check, reflected structure reference and level)."""
    up = MODULES[sid].evaluate(context(spec, **levels))
    down = MODULES[sid].evaluate(mirrored(spec, **levels))
    assert up["setup_status"] == down["setup_status"] == "qualified"
    assert {up["direction"], down["direction"]} == {"bullish", "bearish"}
    assert [(e["id"], e["result"]) for e in up["evidence"]] == [
        (e["id"], e["result"]) for e in down["evidence"]
    ]
    assert down["structure_reference"]["price"] == pytest.approx(
        _m(up["structure_reference"]["price"]), abs=1e-9
    )
    assert down["selected_level"]["low"] == pytest.approx(_m(up["selected_level"]["high"]))
    assert down["selected_level"]["high"] == pytest.approx(_m(up["selected_level"]["low"]))


# ====================================================================== Day 3: breakout detection
def test_d03_ac1_breakout_levels_come_from_market_structure() -> None:
    ctx = context(breakout_spec(), resistance=[RESISTANCE, HIGHER_RESISTANCE])
    r = br.evaluate(ctx)
    broken = next(a for a in r["annotations"] if a["role"] == "broken_level")
    # the broken level is the confirmed-swing resistance, not a fixed distance from price
    assert (broken["low"], broken["high"]) == pytest.approx((RESISTANCE["low"], RESISTANCE["high"]))
    assert (
        r["evidence"][0]["id"] == "BR1_established_level" and r["evidence"][0]["result"] == "pass"
    )
    # with the same candles but no swing structure there is no breakout at all
    bare = context(breakout_spec(), resistance=[], swings=())
    assert br.evaluate(bare)["setup_status"] == "not_qualified"


def test_d03_ac2_detection_uses_closed_bars_only() -> None:
    # every candle the setup uses must be closed by a server tick (tick_observed); one that is
    # not makes the strategy not evaluable rather than reading a possibly forming bar
    for unobserved in (30, 33, 34):
        ctx = context(
            breakout_spec(),
            resistance=[RESISTANCE, HIGHER_RESISTANCE],
            observed=lambda i, u=unobserved: i != u,
        )
        assert br.evaluate(ctx)["setup_status"] == "not_evaluable", unobserved


# ====================================================================== Day 5: range regime
@pytest.mark.parametrize(
    ("regime", "status", "state"),
    [
        ("ranging", "qualified", "range"),
        ("trending", "not_applicable", "not range"),
        ("transitional", "not_applicable", "not range"),
        ("undetermined", "not_evaluable", "unknown"),
        (None, "not_evaluable", "unknown"),
    ],
)
def test_d05_ac2_regime_state_is_explicit_range_not_range_unknown(regime, status, state) -> None:
    r = rr.evaluate(
        context(range_spec(), support=[RANGE_SUPPORT], resistance=[RANGE_RESISTANCE],
                regime=regime)
    )  # fmt: skip
    assert r["setup_status"] == status, state
    if state == "range":
        assert r["applicability"]["applicable"] is True
        assert r["evidence"][0]["id"] == "RR1_range_regime"
    elif state == "not range":
        assert r["applicability"]["applicable"] is False and r["reason_codes"] == ["rr_no_range"]
        assert r["evidence"][0]["observed"] == regime  # the regime is stated, not hidden
    else:
        assert r["reason_codes"] == ["rr_input_unavailable"] and r["direction"] is None


def test_d05_ac1_range_boundaries_are_reproducible() -> None:
    def ctx():
        return context(
            range_spec(), support=[RANGE_SUPPORT], resistance=[RANGE_RESISTANCE], regime="ranging"
        )

    first, second = rr.evaluate(ctx()), rr.evaluate(copy.deepcopy(ctx()))
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    zones = [(a["low"], a["high"]) for a in first["annotations"] if a["role"] == "range_boundary"]
    expected = [(RANGE_SUPPORT["low"], RANGE_SUPPORT["high"]),
                (RANGE_RESISTANCE["low"], RANGE_RESISTANCE["high"])]  # fmt: skip
    assert zones == pytest.approx(expected)  # the swing-derived boundaries, as reconstructed
    assert first["selected_level"]["low"] == RANGE_RESISTANCE["low"]


# ====================================================================== Day 6 / Day 8 invalidation
def test_d06_ac2_a_break_of_the_range_invalidates_the_candidate() -> None:
    spec = range_spec()
    spec[25] = (1.1040, 1.1060, 1.1039, 1.1056)
    r = rr.evaluate(
        context(spec, support=[RANGE_SUPPORT], resistance=[RANGE_RESISTANCE], regime="ranging")
    )
    assert r["setup_status"] == "not_qualified" and r["reason_codes"] == ["rr_range_broken"]
    # the interface records it as an invalidation (a formed setup that broke), not "not formed"
    assert "rr_range_broken" in si.REGISTRY[RR].invalidation_codes


def test_d08_ac2_a_failed_reclaim_invalidates_the_candidate() -> None:
    spec = sweep_spec() + [(1.1030, 1.1056, 1.1029, 1.1055)]  # back above the swept level
    r = ls.evaluate(context(spec, resistance=[RESISTANCE], support=[SUPPORT_BELOW]))
    # not qualified, never a candidate (the direction is kept only to explain the progress)
    assert r["setup_status"] == "not_qualified"
    assert set(r["reason_codes"]) & {"ls_reclaim_lost", "ls_accepted_beyond_level"}


def test_d08_sweep_reclaim_and_qualified_reversal_are_distinct() -> None:
    # sweep only (no confirmation yet): not qualified; sweep + reclaim + confirmation: qualified
    swept = ls.evaluate(
        context(sweep_spec(confirm_close=1.1038), resistance=[RESISTANCE], support=[SUPPORT_BELOW])
    )
    full = ls.evaluate(context(sweep_spec(), resistance=[RESISTANCE], support=[SUPPORT_BELOW]))
    assert swept["setup_status"] == "not_qualified"
    assert "ls_confirmation_missing" in swept["reason_codes"]
    assert [e["kind"] for e in full["events"]] == ["sweep", "reclaim", "confirmation"]


# ====================================================================== Day 10: stops and targets
def test_d10_ac2_each_strategy_keeps_its_own_structure_reference() -> None:
    kinds = {
        BR: br.evaluate(context(breakout_spec(), resistance=[RESISTANCE, HIGHER_RESISTANCE])),
        RR: rr.evaluate(context(range_spec(), support=[RANGE_SUPPORT],
                                resistance=[RANGE_RESISTANCE], regime="ranging")),
        LS: ls.evaluate(context(sweep_spec(), resistance=[RESISTANCE], support=[SUPPORT_BELOW])),
    }  # fmt: skip
    refs = {sid: r["structure_reference"]["kind"] for sid, r in kinds.items()}
    assert refs == {BR: "retest_extreme", RR: "reaction_extreme", LS: "sweep_extreme"}
    assert all(r["selected_level"] for r in kinds.values())


def test_d10_ac1_ac3_reward_to_risk_is_recorded_for_every_candidate() -> None:
    s = suite(
        breakout_retest=qualified(BR, ref=1.1000),
        range_reversal=qualified(RR, ref=1.1005),
        liquidity_sweep_reversal=qualified(LS, ref=1.1010),
    )
    c = coordinate(s)
    for sid in c["candidates"]:
        est = c["estimates"][sid]
        assert est["available"] is True and isinstance(est["ratio"], float), sid
        # structural: the protective level is derived from the strategy's own reference
        assert est["protective_level"] < s["results"][sid]["structure_reference"]["price"]
    assert {row["strategy_id"] for row in c["ranking"]} == set(c["candidates"])
    # Phase 4 records the gross ratio of the constructed proposal
    result = proposal(with_breakout(envelope(level=BUY_LEVEL)), BR)
    assert isinstance(result["gross_reward_risk"], float) and result["gross_reward_risk"] >= 2.0


def test_d10_a_candidate_without_an_estimable_ratio_says_so() -> None:
    broken = qualified(BR)
    broken["structure_reference"] = {"kind": "retest_extreme", "price": None}
    c = coordinate(suite(breakout_retest=broken))
    assert c["estimates"][BR]["available"] is False and c["estimates"][BR]["reason"]
    assert c["final"]["state"] == "BELOW_ESTIMATED_MINIMUM"  # never silently a candidate


# ====================================================================== Day 11: shared context
def test_d11_ac1_shared_context_is_computed_once_per_cycle(monkeypatch) -> None:
    calls = []
    real = strategies_module.build_context

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(strategies_module, "build_context", counting)
    env = service(FakeLive()).analyse("EURUSD", "H1")
    assert env["strategies"]["status"] == "available"
    assert len(calls) == 1  # one analysis cycle, one shared context, four strategies
    assert len(env["strategies"]["suite"]["results"]) == 4


def test_d11_ac2_results_are_not_merged_or_overwritten() -> None:
    env = service(FakeLive()).analyse("EURUSD", "H1")
    results = env["strategies"]["suite"]["results"]
    assert [r["strategy_id"] for r in results.values()] == list(STRATEGY_IDS)
    assert len({id(r) for r in results.values()}) == 4
    assert len({r["record_id"] for r in decision_records(env["strategies"]["suite"]).values()}) == 4
    coordinated = copy.deepcopy(results)
    coordinate(env["strategies"]["suite"])
    assert env["strategies"]["suite"]["results"] == coordinated


# ====================================================================== Day 12: overlap, conflicts
def test_d12_ac1_overlapping_candidates_are_all_recorded() -> None:
    env = with_breakout(envelope(level=BUY_LEVEL))
    env = record(env, RR, direction="bullish", kind="reaction_extreme", reference=1.23440,
                 level=br_level())  # fmt: skip
    c = env["strategies"]["coordination"]
    assert set(c["candidates"]) >= {BR, RR}  # with_breakout leaves TC not qualified
    assert {row["strategy_id"] for row in c["ranking"]} == set(c["candidates"])
    accounted = {c["preferred"]} | {d["strategy_id"] for d in c["deferred"]}
    assert accounted == set(c["candidates"])  # every candidate preferred or deferred with reason
    assert all(d["reason"] for d in c["deferred"])
    journal = analysis_record(env)["t6_evidence"]["strategies"]
    assert [r["strategy_id"] for r in journal["results"]] == list(STRATEGY_IDS)
    assert set(journal["coordination"]["candidates"]) == set(c["candidates"])


def test_d12_ac2_false_breakout_is_handled_per_strategy() -> None:
    ctx = context(sweep_spec(), resistance=[RESISTANCE, HIGHER_RESISTANCE], support=[SUPPORT_BELOW])
    b, s = br.evaluate(ctx), ls.evaluate(ctx)
    assert b["setup_status"] == "not_qualified" and "br_false_breakout" in b["reason_codes"]
    assert s["setup_status"] == "qualified"  # the same event is the sweep strategy's setup


def test_d12_ac3_conflicts_are_surfaced_not_hidden() -> None:
    c = coordinate(suite(breakout_retest=qualified(BR), liquidity_sweep_reversal=qualified(
        LS, "bearish", ref=1.1040, level_=(1.0900, 1.0905))))  # fmt: skip
    assert c["final"]["state"] == "CONFLICT_NO_PREFERENCE" and c["agreement"] == "conflicting"
    assert c["directions"] == {"bullish": [BR], "bearish": [LS]}
    assert c["preferred"] is None and {d["strategy_id"] for d in c["deferred"]} == {BR, LS}
    assert "bullish: breakout_retest; bearish: liquidity_sweep_reversal" in c["final"]["reasons"]


@pytest.mark.parametrize(
    ("bulls", "bears"),
    [((TC, BR), (RR, LS)), ((TC, RR), (BR, LS)), ((TC, LS), (BR, RR))],
)
def test_d12_d14_two_versus_two_is_never_resolved_by_a_tie_break(bulls, bears) -> None:
    results = {sid: qualified(sid, "bullish") for sid in bulls}
    results |= {sid: qualified(sid, "bearish", ref=1.1040, level_=(1.0900, 1.0905))
                for sid in bears}  # fmt: skip
    c = coordinate(suite(**results))
    assert c["final"]["state"] == "CONFLICT_NO_PREFERENCE" and c["preferred"] is None
    assert c["ranking"] == []  # no score is computed across a disagreement


# ====================================================================== Day 13: range vs trend
def test_d13_range_and_trend_cannot_both_qualify_on_one_candle() -> None:
    # TC1 requires the regime 'trending'; RR1 requires 'ranging': on one candle and timeframe
    # at most one of the two can qualify, so live disagreement appears as visible statuses
    for regime in ("trending", "ranging", "transitional"):
        r = rr.evaluate(context(range_spec(), support=[RANGE_SUPPORT],
                                resistance=[RANGE_RESISTANCE], regime=regime))  # fmt: skip
        assert (r["setup_status"] == "qualified") == (regime == "ranging")


def test_d13_ac1_ac2_both_results_visible_and_neither_suppresses_the_other() -> None:
    env = envelope(level=BUY_LEVEL)  # trend continuation qualified (T6 R7)
    tc = env["strategies"]["suite"]["results"][TC]
    assert tc["setup_status"] == "qualified"
    rr_result = env["strategies"]["suite"]["results"][RR]
    assert rr_result["setup_status"] == "not_applicable" and rr_result["reason_codes"]
    rows = {row["strategy_id"]: row for row in env["strategies"]["coordination"]["strategies"]}
    assert rows[RR]["setup_status"] == "not_applicable" and rows[TC]["setup_status"] == "qualified"
    # a qualified range result next to trend continuation removes neither record
    both = record(env, RR, direction="bullish", kind="reaction_extreme", reference=1.23440,
                  level=br_level())  # fmt: skip
    after = both["strategies"]["suite"]["results"]
    assert after[TC]["setup_status"] == after[RR]["setup_status"] == "qualified"
    assert set(both["strategies"]["coordination"]["candidates"]) >= {TC, RR}


def test_d13_ac3_range_versus_trend_conflict_is_passed_to_the_decision_layer() -> None:
    bearish = {"low": 1.2300, "high": 1.2302, "level": 1.2301, "strength": 3}
    env = record(envelope(level=BUY_LEVEL), RR, direction="bearish", kind="reaction_extreme",
                 reference=1.2400, level=bearish)  # fmt: skip
    c = env["strategies"]["coordination"]
    assert c["final"]["state"] == "CONFLICT_NO_PREFERENCE" and c["preferred"] is None
    assert c["directions"]["bullish"] == [TC] and c["directions"]["bearish"] == [RR]
    for sid in (TC, RR):  # Phase 4 receives the conflict and refuses both, naming it
        auth = refused(proposal(env, sid), "strategy_conflict")
        assert auth["coordinator_state"] == "CONFLICT_NO_PREFERENCE"


# ====================================================================== Day 14: comparison
def test_d14_ac1_agreement_is_computed_per_instrument_and_time() -> None:
    a = qualified(BR)
    b = {**qualified(LS), "symbol": "GBPUSD"}  # same edges, another instrument
    c = {**qualified(RR), "as_of_utc": "2026-03-02T11:00:00Z"}  # same edges, another candle
    out = coordinate(suite(breakout_retest=a, liquidity_sweep_reversal=b, range_reversal=c))
    assert out["duplicates"] == []  # identity includes instrument, timeframe and candle
    same = coordinate(suite(breakout_retest=a, liquidity_sweep_reversal=qualified(LS)))
    assert same["duplicates"] and set(same["duplicates"][0]["strategies"]) == {BR, LS}
    # the journal stores each coordination with the analysis it belongs to
    env = envelope(level=BUY_LEVEL)
    rec = analysis_record(env)
    block = rec["t6_evidence"]["strategies"]
    assert (rec["symbol"], rec["timeframe"]) == (env["symbol"], env["timeframe"])
    assert block["as_of_utc"] == rec["as_of_utc"] and block["snapshot_id"] and block["context_id"]


@pytest.mark.parametrize("n_bulls", [2, 3])
def test_d14_ac2_no_simple_majority_voting(n_bulls) -> None:
    bulls = list(STRATEGY_IDS[:n_bulls])
    results = {sid: qualified(sid) for sid in bulls}
    results[LS] = qualified(LS, "bearish", ref=1.1040, level_=(1.0900, 1.0905))
    c = coordinate(suite(**results))
    assert c["final"]["state"] == "CONFLICT_NO_PREFERENCE"  # one dissent blocks any majority


CASES = {
    "NOT_EVALUABLE": {"context_available": False, "context_reason": "gate refused",
                      "results": {sid: not_q(sid, "not_evaluable") for sid in STRATEGY_IDS}},
    "NO_CANDIDATE": suite(),
    "CONFLICT_NO_PREFERENCE": suite(breakout_retest=qualified(BR), liquidity_sweep_reversal=(
        qualified(LS, "bearish", ref=1.1040, level_=(1.0900, 1.0905)))),
    "CANDIDATES_TIED": suite(breakout_retest=qualified(BR), range_reversal=qualified(RR)),
    "BELOW_ESTIMATED_MINIMUM": suite(breakout_retest=qualified(BR, level_=(1.1025, 1.1030))),
    "CANDIDATE_FOR_PHASE4_REVIEW": suite(breakout_retest=qualified(BR)),
    # coordinator v2 (K1, 2026-12-04): a contract violation is an evaluation defect
    "EVALUATION_INCOMPLETE": suite(breakout_retest=qualified(BR), range_reversal={
        **not_q(RR, "not_evaluable"), "reason_codes": ["contract_violation"]}),
}  # fmt: skip


@pytest.mark.parametrize("state", list(CASES))
def test_d14_ac3_plain_language_explanation_for_every_outcome(state) -> None:
    c = coordinate(CASES[state])
    assert c["final"]["state"] == state
    reasons = c["final"]["reasons"]
    assert reasons and all(isinstance(x, str) and x for x in reasons)

    # at least one full plain-language sentence, not only codes or identifiers
    # a reason in words, not only identifiers or codes: at least three plain alphabetic words
    # (identifiers such as breakout_retest or x_code do not count)
    def plain_words(text):
        return [w for w in re.split(r"[ ,;:()]+", text) if w.isalpha()]

    assert any(len(plain_words(x)) >= 3 for x in reasons), reasons
    banned = ("buy", "sell", "stop_loss", "take_profit", "lot size")
    assert not any(w in json.dumps(c["final"]).lower() for w in banned)


# ====================================================================== Day 15: evidence, journal
def test_d15_ac1_every_candidate_has_evidence_attached() -> None:
    env = with_breakout(envelope(level=BUY_LEVEL))
    results = env["strategies"]["suite"]["results"]
    for sid in env["strategies"]["coordination"]["candidates"]:
        assert results[sid]["evidence"], sid
    journal = analysis_record(env)["t6_evidence"]["strategies"]
    for r in journal["results"]:
        if r["setup_status"] == "qualified":
            assert r["evidence"] and all({"id", "result"} <= set(e) for e in r["evidence"])


def test_d15_ac2_journal_entries_are_reproducible_from_inputs() -> None:
    env = envelope(level=BUY_LEVEL)
    a, b = analysis_record(env), analysis_record(copy.deepcopy(env))
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    # two analysis cycles on the same market give the same decision identity
    first = service(FakeLive()).analyse("EURUSD", "H1")
    second = service(FakeLive()).analyse("EURUSD", "H1")
    assert (
        analysis_record(first)["analysis_fingerprint"]
        == (analysis_record(second)["analysis_fingerprint"])
    )


def test_d15_ac2_o1_a_failure_text_with_an_address_is_reproducible(monkeypatch) -> None:
    class Opaque:  # default repr carries a run-dependent memory address
        pass

    def broken(ctx, inputs):
        raise ValueError(f"cannot read {Opaque()}")

    _patch(monkeypatch, RR, broken)
    one = service(FakeLive()).analyse("EURUSD", "H1")["strategies"]["suite"]
    two = service(FakeLive()).analyse("EURUSD", "H1")["strategies"]["suite"]
    r1, r2 = one["results"][RR], two["results"][RR]
    assert r1["setup_status"] == "not_evaluable" and "ValueError: cannot read" in r1["summary"]
    assert "0x..." in r1["summary"] and not re.search(r"0x[0-9a-fA-F]{4,}", r1["summary"])
    assert r1["summary"] == r2["summary"]
    assert decision_records(one)[RR]["summary"] == decision_records(two)[RR]["summary"]


def test_d15_ac3_strategy_version_present_in_every_record() -> None:
    env = service(FakeLive()).analyse("EURUSD", "H1")  # a genuine pipeline envelope
    records = decision_records(env["strategies"]["suite"])
    for sid in STRATEGY_IDS:
        assert records[sid]["strategy_version"] == si.REGISTRY[sid].version, sid
    journal = analysis_record(env)["t6_evidence"]["strategies"]
    assert all(isinstance(r["strategy_version"], int) for r in journal["results"])


# ====================================================================== Day 16: engine-level
def test_d16_ac1_all_four_strategies_run_in_one_engine() -> None:
    env = service(FakeLive()).analyse("EURUSD", "H1")
    block = env["strategies"]
    assert block["status"] == "available"
    assert block["suite"]["order"] == list(STRATEGY_IDS) == list(block["suite"]["results"])
    assert block["coordination"]["individual_results_preserved"] is True
    statuses = {r["setup_status"] for r in block["suite"]["results"].values()}
    assert statuses <= set(STATUSES)


def test_d16_flat_market_is_a_valid_no_trade_outcome() -> None:
    ctx = context(flat(40), support=[SUPPORT_BELOW], resistance=[RESISTANCE])
    for sid, module in MODULES.items():
        assert module.evaluate(ctx)["setup_status"] != "qualified", sid
