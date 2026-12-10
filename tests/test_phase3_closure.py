"""Phase 3 closure (2026-12-04): decisions K1-K12.

- K1 coordinator v2 (D-ORCH-1, Policy A): ``EVALUATION_INCOMPLETE`` and Phase 4's own,
  independent evaluation-integrity scan;
- K2 trend continuation R5 classification (explicit allowlist, no TC output change);
- K3/K4/K6 stop references and the 0.25 x ATR14 buffer; K5 gross 1:2 with a mandatory net gate;
- K8 provisional parameters; K9 Day 10 scope (no costs invented: net stays unverified);
- K10 D-BR-1: the unusable breakout breach is unreachable through trusted T4;
- K11 NT-C: the Phase 4 market-ambiguity guard for every strategy;
- K12 strategy-specific Phase 4 proposal wording.

Synthetic data and the fake broker only: no MT5, no orders, no production journal, no replay.
Passing says the rules are implemented as decided; it says nothing about trading performance.
"""

from __future__ import annotations

import copy

import pytest
from risk_fixtures import (
    BUY_LEVEL,
    BUY_SYMBOLS,
    PRODUCTION_COSTS,
    SELL_LEVEL,
    SELL_SYMBOLS,
    VERIFIED_COSTS,
    StubAnalysis,
    check_ids,
    envelope,
    make_fake,
    stack,
)
from strategy_fixtures import HIGHER_RESISTANCE, RESISTANCE, breakout_spec, context
from t6_fixtures import FRESH, trend_bars
from test_strategies import FILLER_REASON, not_q, qualified, suite
from test_strategy_integration import authorisation, record
from test_window_validation import candle, snapshot

from johanna.intelligence.analysis import strategy_breakout as br
from johanna.intelligence.analysis.decision import (
    capture_analysis,
    evaluate_market_snapshot_with_validation,
)
from johanna.intelligence.analysis.strategies import evaluate_strategies
from johanna.intelligence.analysis.strategy_contract import STRATEGY_IDS
from johanna.intelligence.analysis.strategy_params import PARAMETER_REGISTER, PARAMETER_STATUS
from johanna.intelligence.strategy_coordination import (
    COORDINATION_VERSION,
    DEFECT,
    EVALUATED,
    EVALUATION_INCOMPLETE,
    INPUT_UNAVAILABLE,
    INPUT_UNAVAILABLE_CODES,
    REASON_CODES_REQUIRED,
    REASON_VOCABULARY,
    classify_result,
    coordinate,
    evaluation_integrity,
)
from johanna.risk import risk_engine
from johanna.risk.risk_engine import COST_TERMS, RISK_POLICY

TC, BR, RR, LS = STRATEGY_IDS
OTHERS = (BR, RR, LS)
PREFIX = {TC: "tc_", BR: "br_", RR: "rr_", LS: "ls_"}
KIND = {BR: "retest_extreme", RR: "reaction_extreme", LS: "sweep_extreme"}
R5_TC_IDS = (
    "TC1_regime",
    "TC2_bias",
    "TC3_long_term",
    "TC4_pullback",
    "TC5_resumption",
    "TC6_clearance",
    "V1_ema50_structure_break",
    "V2_swing_context_conflict",
)


def ne(sid: str, *codes: str, **extra) -> dict:
    """A ``not_evaluable`` result with exactly ``codes``."""
    return {**not_q(sid, "not_evaluable"), "reason_codes": list(codes), **extra}


# ====================================================================== K1/K2 classification
@pytest.mark.parametrize(
    ("sid", "code"), [(sid, code) for sid in STRATEGY_IDS for code in INPUT_UNAVAILABLE_CODES[sid]]
)
def test_every_allowlisted_code_is_input_unavailability(sid, code) -> None:
    assert classify_result(sid, ne(sid, code))["class"] == INPUT_UNAVAILABLE


@pytest.mark.parametrize("code", R5_TC_IDS)
def test_k2_trend_continuation_r5_ids_are_recognised(code) -> None:
    # T6 R5: required setup inputs unavailable; TC carries the T6 failed-check / veto ids
    assert classify_result(TC, ne(TC, code)) == {"class": INPUT_UNAVAILABLE, "reason": code}


def test_k2_the_allowlist_is_explicit_and_adds_no_new_tc_code() -> None:
    assert INPUT_UNAVAILABLE_CODES[TC] == frozenset(
        {"tc_input_unavailable", "tc_htf_unavailable", *R5_TC_IDS}
    )
    for sid in OTHERS:
        assert INPUT_UNAVAILABLE_CODES[sid] == {
            f"{PREFIX[sid]}input_unavailable",
            f"{PREFIX[sid]}htf_unavailable",
        }


@pytest.mark.parametrize(
    ("sid", "other"), [(a, b) for a in STRATEGY_IDS for b in STRATEGY_IDS if a != b]
)
def test_another_strategys_input_code_is_a_defect(sid, other) -> None:
    got = classify_result(sid, ne(sid, f"{PREFIX[other]}input_unavailable"))
    assert got["class"] == DEFECT and "unrecognised" in got["reason"]


@pytest.mark.parametrize("sid", STRATEGY_IDS)
def test_exceptions_and_contract_violations_are_defects(sid) -> None:
    error = classify_result(sid, ne(sid, f"{PREFIX[sid]}evaluation_error"))
    violation = classify_result(sid, ne(sid, "contract_violation"))
    assert error["class"] == DEFECT and violation["class"] == DEFECT
    # a defect code is blocking even next to a recognised code
    mixed = ne(sid, next(iter(INPUT_UNAVAILABLE_CODES[sid])), "contract_violation")
    assert classify_result(sid, mixed)["class"] == DEFECT


@pytest.mark.parametrize("sid", STRATEGY_IDS)
def test_unknown_and_missing_explanations_are_defects(sid) -> None:
    assert classify_result(sid, ne(sid, "made_up_code"))["class"] == DEFECT
    missing = classify_result(sid, ne(sid))
    assert missing["class"] == DEFECT and "without any explanation" in missing["reason"]


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "text",
        42,
        {"strategy_id": TC},  # no status
        {**not_q(TC), "setup_status": "pending"},  # unknown status
        {**not_q(TC), "reason_codes": "tc_input_unavailable"},  # not a list
        {**not_q(TC), "reason_codes": [None]},
        {**not_q(TC), "reason_codes": [""]},
        {**not_q(TC), "setup_status": "qualified", "direction": None},
        {**not_q(TC), "setup_status": "qualified", "direction": "sideways"},
    ],
)
def test_malformed_records_are_defects(bad) -> None:
    assert classify_result(TC, bad)["class"] == DEFECT


def test_an_unknown_strategy_id_is_a_defect() -> None:
    assert classify_result("mystery", not_q("mystery"))["class"] == DEFECT


@pytest.mark.parametrize("status", ["qualified", "not_qualified", "not_applicable"])
def test_evaluated_results_are_evaluated(status) -> None:
    rec = qualified(BR) if status == "qualified" else not_q(BR, status)
    assert classify_result(BR, rec)["class"] == EVALUATED


def test_tc_without_codes_is_input_unavailable_only_with_unavailable_check_evidence() -> None:
    """The documented reconciliation of K1 and K2: T6 may leave the code list empty when a
    required check is unavailable; the check's own ``unavailable`` evidence is the explanation.
    Without such evidence the empty list is a missing explanation (blocking)."""
    evidence = [{"id": "TC4_pullback", "result": "unavailable"}]
    assert classify_result(TC, ne(TC, evidence=evidence))["class"] == INPUT_UNAVAILABLE
    for bad in (
        [],
        [{"id": "TC4_pullback", "result": "fail"}],
        [{"id": "not_a_tc_check", "result": "unavailable"}],
        "garbage",
    ):
        assert classify_result(TC, ne(TC, evidence=bad))["class"] == DEFECT
    # the evidence fallback is TC-only
    assert classify_result(BR, ne(BR, evidence=evidence))["class"] == DEFECT


def test_a_missing_strategy_result_is_a_defect() -> None:
    s = suite()
    del s["results"][RR]
    integrity = evaluation_integrity(s["results"])
    assert integrity["complete"] is False
    assert integrity["defects"] == [
        {"strategy_id": RR, "reason": "the strategy result is missing from the suite"}
    ]


# ====================================================================== K1 coordinator states
def _incomplete(c: dict, *defective: str) -> None:
    assert c["coordination_version"] == COORDINATION_VERSION == 2
    assert c["final"]["state"] == EVALUATION_INCOMPLETE
    assert c["preferred"] is None
    assert [d["strategy_id"] for d in c["evaluation_integrity"]["defects"]] == list(defective)
    assert c["individual_results_preserved"] is True
    assert [row["strategy_id"] for row in c["strategies"]] == list(STRATEGY_IDS)


def test_a_defect_blocks_a_single_qualified_candidate() -> None:
    c = coordinate(
        suite(breakout_retest=qualified(BR), range_reversal=ne(RR, "rr_evaluation_error"))
    )
    _incomplete(c, RR)
    assert c["candidates"] == [BR]  # still visible, but deferred
    assert c["deferred"][0]["strategy_id"] == BR
    assert "evaluation incomplete" in c["deferred"][0]["reason"]


def test_a_defect_blocks_agreeing_candidates() -> None:
    c = coordinate(
        suite(
            breakout_retest=qualified(BR),
            liquidity_sweep_reversal=qualified(LS),
            range_reversal=ne(RR, "contract_violation"),
        )
    )
    _incomplete(c, RR)
    assert sorted(c["candidates"]) == sorted([BR, LS])


def test_a_defect_takes_priority_over_a_conflict() -> None:
    bear = dict(ref=1.1040, level_=(1.0900, 1.0905))
    c = coordinate(
        suite(
            breakout_retest=qualified(BR),
            liquidity_sweep_reversal=qualified(LS, "bearish", **bear),
            trend_continuation=ne(TC, "made_up_code"),
        )
    )
    _incomplete(c, TC)


def test_a_defect_takes_priority_over_no_candidate() -> None:
    _incomplete(coordinate(suite(trend_continuation=ne(TC))), TC)


def test_all_four_defective() -> None:
    c = coordinate(
        suite(**{sid: ne(sid, f"{PREFIX[sid]}evaluation_error") for sid in STRATEGY_IDS})
    )
    _incomplete(c, *STRATEGY_IDS)


def test_recognised_input_unavailability_is_not_blocking() -> None:
    c = coordinate(
        suite(
            breakout_retest=qualified(BR),
            trend_continuation=ne(TC, "TC4_pullback"),
            range_reversal=ne(RR, "rr_input_unavailable"),
            liquidity_sweep_reversal=ne(LS, "ls_htf_unavailable"),
        )
    )
    assert c["evaluation_integrity"]["complete"] is True
    assert c["final"]["state"] == "CANDIDATE_FOR_PHASE4_REVIEW" and c["preferred"] == BR


def test_an_unavailable_context_stays_not_evaluable_and_reports_defects() -> None:
    s = suite(trend_continuation=ne(TC, "tc_evaluation_error"))
    s["context_available"], s["context_reason"] = False, "gate refused"
    c = coordinate(s)
    assert c["final"]["state"] == "NOT_EVALUABLE"
    assert any("evaluation defect: trend_continuation" in x for x in c["final"]["reasons"])


def test_historical_v1_records_are_not_rewritten() -> None:
    """The journal stores the coordination's own version; a v1 record keeps 1."""
    from johanna.persistence.decision_journal import analysis_record

    env = envelope()
    stored = analysis_record(env)["t6_evidence"]["strategies"]["coordination"]
    assert stored["coordination_version"] == 2
    old = copy.deepcopy(env)
    old["strategies"]["coordination"]["coordination_version"] = 1
    old["strategies"]["coordination"].pop("evaluation_integrity")
    assert (
        analysis_record(old)["t6_evidence"]["strategies"]["coordination"]["coordination_version"]
        == 1
    )


# ====================================================================== K1 Phase 4 safeguard
def _proposal(env: dict, sid: str, symbols=BUY_SYMBOLS, costs=VERIFIED_COSTS) -> dict:
    _, _, risk = stack(make_fake(symbols), StubAnalysis(env), costs=costs)
    return risk.proposal("EURUSD", "H1", sid)


def _lvl(level: tuple[float, float]) -> dict:
    return {"low": level[0], "high": level[1], "level": sum(level) / 2, "strength": 3}


def _authorised(sid: str, direction: str = "bullish", reference: float | None = None) -> dict:
    """``sid`` is the only qualified strategy and the coordinator authorises it."""
    bull = direction == "bullish"
    env = envelope(direction, level=BUY_LEVEL if bull else SELL_LEVEL)
    if sid == TC:
        return env
    env = record(env, TC, "not_qualified")
    return record(
        env,
        sid,
        direction=direction,
        kind=KIND[sid],
        reference=reference if reference is not None else (1.23455 if bull else 0.96530),
        level=_lvl(BUY_LEVEL if bull else SELL_LEVEL),
    )


def _inject(env: dict, sid: str, rec: dict, *, regenerate: bool) -> dict:
    env = copy.deepcopy(env)
    results = env["strategies"]["suite"]["results"]
    results[sid] = {**results[sid], **rec}
    if regenerate:
        env["strategies"]["coordination"] = coordinate(env["strategies"]["suite"])
    return env


_INVALIDATION_FOR = {
    "not_qualified": "not_formed",
    "not_applicable": "not_applicable",
    "not_evaluable": "not_assessed",
}


def _consistent(status: str) -> dict:
    """Gate8: the status-dependent contract fields of a legitimate non-qualified result (no
    candidate; the invalidation state, and for ``not_applicable`` the applicability, that the
    shared contract requires for ``status``), for tests that change a record's status."""
    fields = {
        "candidate": None,
        "invalidation": {"state": _INVALIDATION_FOR[status], "reasons": [], "conditions": []},
    }
    if status == "not_applicable":
        fields["applicability"] = {"applicable": False, "reason": "not the market it addresses"}
    return fields


def _refused(result: dict, check: str) -> dict:
    assert result["status"] == "REJECTED", check_ids(result)
    assert check in check_ids(result) and result["proposal"] is None
    assert result["sizing"] is None and result["costs"] is None
    auth = authorisation(result)
    assert auth["authorised"] is False and auth["check"] == check
    return auth


@pytest.mark.parametrize("sid", STRATEGY_IDS)
@pytest.mark.parametrize("regenerate", [True, False], ids=["recomputed", "forged-supplied"])
def test_phase4_refuses_every_strategy_when_another_is_defective(sid, regenerate) -> None:
    env = _authorised(sid)
    assert authorisation(_proposal(env, sid))["authorised"] is True  # control
    victim = BR if sid != BR else RR
    bad = {"setup_status": "not_evaluable", "direction": None,
           "reason_codes": [f"{PREFIX[victim]}evaluation_error"]}  # fmt: skip
    # forged: the supplied coordination still claims the candidate (pre-defect metadata)
    auth = _refused(_proposal(_inject(env, victim, bad, regenerate=regenerate), sid),
                    "evaluation_integrity")  # fmt: skip
    assert "evaluation incomplete" in auth["reason"] and victim in auth["reason"]
    assert auth["preferred"] is None


def test_phase4_scans_results_even_if_the_coordinator_itself_ignored_the_defect(
    monkeypatch,
) -> None:
    """Phase 4's scan is independent of the coordination state: with a (simulated) faulty
    coordinator that still authorises, the defect alone refuses the proposal."""
    import johanna.intelligence.strategy_coordination as sc

    env = _authorised(BR)
    stale = copy.deepcopy(env["strategies"]["coordination"])
    env = _inject(env, LS, {"setup_status": "not_evaluable", "direction": None,
                            "reason_codes": ["contract_violation"]}, regenerate=False)  # fmt: skip
    monkeypatch.setattr(sc, "coordinate", lambda suite, *a, **k: copy.deepcopy(stale))
    auth = _refused(_proposal(env, BR), "evaluation_integrity")
    assert "liquidity_sweep_reversal" in auth["reason"]


def test_phase4_refuses_an_unrecognised_reason_and_a_missing_explanation() -> None:
    env = _authorised(BR)
    for codes in (["tc_mystery"], []):
        bad = {"setup_status": "not_evaluable", "direction": None, "reason_codes": codes}
        _refused(_proposal(_inject(env, TC, bad, regenerate=True), BR), "evaluation_integrity")


def test_phase4_still_constructs_beside_recognised_input_unavailability() -> None:
    env = _inject(_authorised(BR), RR, {"setup_status": "not_evaluable", "direction": None,
                                        "reason_codes": ["rr_input_unavailable"],
                                        **_consistent("not_evaluable")},
                  regenerate=True)  # fmt: skip
    result = _proposal(env, BR)
    assert result["status"] == "APPROVED_FOR_MANUAL_REVIEW", check_ids(result)


# ====================================================================== K11 NT-C
def _market(env: dict, state, rule: str | None = None) -> dict:
    env = copy.deepcopy(env)
    result = env["result"]
    result["market_condition"]["dimensions"]["directional_bias"]["state"] = state
    if rule:
        result["decision"].update(outcome="NO_TRADE", rule=rule)
    return env


@pytest.mark.parametrize("sid", STRATEGY_IDS)
@pytest.mark.parametrize(("state", "rule"), [("undetermined", "R3"), ("conflicting", "R4")])
def test_nt_c_an_ambiguous_market_refuses_every_strategy(sid, state, rule) -> None:
    env = _authorised(sid)
    # TC keeps its R7 decision so the guard itself (not T6) is what refuses it
    env = _market(env, state, None if sid == TC else rule)
    before = copy.deepcopy(env["strategies"]["suite"])
    result = _proposal(env, sid)
    assert result["status"] == "REJECTED" and result["proposal"] is None
    assert "market_ambiguity" in check_ids(result)
    assert authorisation(result)["authorised"] is True  # the coordinator alone would allow it
    assert result["market_ambiguity"] == {"directional_bias": state, "trusted": True}
    assert env["strategies"]["suite"] == before  # diagnostic results preserved


@pytest.mark.parametrize("sid", OTHERS)
def test_nt_c_r5_tc_input_unavailability_does_not_block_strategies_2_to_4(sid) -> None:
    env = _market(_authorised(sid), "bullish", "R5")
    env = _inject(env, TC, {"setup_status": "not_evaluable", "direction": None,
                            "reason_codes": ["TC4_pullback"], **_consistent("not_evaluable")},
                  regenerate=True)  # fmt: skip
    result = _proposal(env, sid)
    assert result["status"] == "APPROVED_FOR_MANUAL_REVIEW", check_ids(result)
    assert result["market_ambiguity"]["directional_bias"] == "bullish"


@pytest.mark.parametrize("sid", OTHERS)
def test_nt_c_the_tc_only_v2_veto_does_not_block_strategies_2_to_4(sid) -> None:
    env = _market(_authorised(sid), "bullish", "R4")
    env = _inject(env, TC, {"setup_status": "not_qualified", "direction": None,
                            "reason_codes": ["V2_swing_context_conflict"]},
                  regenerate=True)  # fmt: skip
    result = _proposal(env, sid)
    assert result["status"] == "APPROVED_FOR_MANUAL_REVIEW", check_ids(result)


def test_nt_c_a_neutral_bias_is_not_ambiguous() -> None:
    result = _proposal(_market(_authorised(BR), "neutral"), BR)
    assert result["status"] == "APPROVED_FOR_MANUAL_REVIEW", check_ids(result)


@pytest.mark.parametrize("state", [None, "sideways", 7])
def test_nt_c_fails_closed_on_a_malformed_bias(state) -> None:
    result = _proposal(_market(_authorised(BR), state), BR)
    assert "market_ambiguity" in check_ids(result) and result["proposal"] is None


@pytest.mark.parametrize(
    "mutate",
    [
        lambda mc: mc["dimensions"].pop("directional_bias"),
        lambda mc: mc.pop("dimensions"),
        lambda mc: mc["dimensions"].update(directional_bias="bullish"),
    ],
)
def test_nt_c_fails_closed_on_missing_market_data(mutate) -> None:
    env = _authorised(BR)
    mutate(env["result"]["market_condition"])
    result = _proposal(env, BR)
    assert "market_ambiguity" in check_ids(result) and result["proposal"] is None


@pytest.mark.parametrize("trusted", [False, None, "yes"])
def test_nt_c_an_untrusted_market_condition_fails_closed(trusted) -> None:
    """The guard reads only a trusted state; anything else refuses (fail closed). (In the full
    engine an untrusted market is already refused earlier, by the candidate check.)"""

    class _R:  # minimal stand-in for the engine's result accumulator
        def __init__(self):
            self.data, self.checks = {}, []

        def check(self, area, cid, status, detail):
            self.checks.append((cid, status))

    r = _R()
    dims = {"directional_bias": {"state": "bullish"}}
    result = {"market_condition": {"trusted": trusted, "dimensions": dims}}
    assert risk_engine._market_ambiguity_blocks(result, r) is True
    assert r.checks == [("market_ambiguity", "failed")]
    assert r.data["market_ambiguity"] == {"directional_bias": "bullish", "trusted": False}


# ====================================================================== construction
def _expected(direction: str, reference: float, level: tuple[float, float], symbols: dict):
    """Independent arithmetic: entry at ask/bid, stop beyond the reference by 0.25 x ATR14
    rounded away from entry, target at the near edge rounded toward entry."""
    import math

    quote = symbols["EURUSDc"]
    atr = envelope(direction)["result"]["features"]["latest"]["ATR14"]["value"]
    tick = quote["point"]
    if direction == "bullish":
        entry = quote["ask"]
        stop = math.floor(round((reference - 0.25 * atr) / tick, 6)) * tick
        target = math.floor(round(level[0] / tick, 6)) * tick
    else:
        entry = quote["bid"]
        stop = math.ceil(round((reference + 0.25 * atr) / tick, 6)) * tick
        target = math.ceil(round(level[1] / tick, 6)) * tick
    return round(entry, 5), round(stop, 5), round(target, 5)


@pytest.mark.parametrize("sid", OTHERS)
@pytest.mark.parametrize("direction", ["bullish", "bearish"])
def test_strategies_2_to_4_construct_end_to_end_on_both_sides(sid, direction) -> None:
    bull = direction == "bullish"
    symbols, level = (BUY_SYMBOLS, BUY_LEVEL) if bull else (SELL_SYMBOLS, SELL_LEVEL)
    reference = 1.23455 if bull else 0.96530
    result = _proposal(_authorised(sid, direction), sid, symbols)
    assert result["status"] == "APPROVED_FOR_MANUAL_REVIEW", check_ids(result)
    assert result["direction"] == ("BUY" if bull else "SELL")
    p = result["proposal"]
    entry, stop, target = _expected(direction, reference, level, symbols)
    assert (p["entry_price"], p["stop_loss"], p["take_profit"]) == (entry, stop, target)
    assert p["entry_side"] == ("ask" if bull else "bid")
    risk, reward = abs(entry - stop), abs(target - entry)
    assert p["gross_reward_risk"] == round(reward / risk, 3) and reward / risk >= 2.0
    # protective side: the stop is beyond the closing-side price
    quote = symbols["EURUSDc"]
    assert stop < quote["bid"] if bull else stop > quote["ask"]


@pytest.mark.parametrize("direction", ["bullish", "bearish"])
def test_stop_rounds_away_from_entry_and_target_toward_entry(direction) -> None:
    bull = direction == "bullish"
    # a reference whose buffered stop is far from any tick boundary in either direction
    reference = 1.234553 if bull else 0.965297
    symbols = BUY_SYMBOLS if bull else SELL_SYMBOLS
    level = (1.246004, 1.247) if bull else (0.953, 0.953996)
    env = _authorised(RR, direction, reference=reference)
    env = record(env, RR, direction=direction, kind=KIND[RR], reference=reference,
                 level=_lvl(level))  # fmt: skip
    p = _proposal(env, RR, symbols)["proposal"]
    atr = env["result"]["features"]["latest"]["ATR14"]["value"]
    raw_stop = reference - 0.25 * atr if bull else reference + 0.25 * atr
    if bull:
        assert p["stop_loss"] <= raw_stop and p["take_profit"] <= level[0]
    else:
        assert p["stop_loss"] >= raw_stop and p["take_profit"] >= level[1]
    assert (
        abs(p["stop_loss"] - raw_stop) < 0.00001
        and abs(p["take_profit"] - (level[0] if bull else level[1])) < 0.00001
    )


def test_a_stop_not_beyond_the_closing_price_is_refused() -> None:
    """SELL: the ask has moved above the stop (stop 0.96553) -> no protection, refused."""
    moved = copy.deepcopy(SELL_SYMBOLS)
    moved["EURUSDc"].update(bid=0.96560, ask=0.96568)
    result = _proposal(_authorised(LS, "bearish"), LS, moved)
    assert "stop_direction" in check_ids(result) and result["status"] == "REJECTED"
    assert "sweep extreme" in next(
        r["reason"] for r in result["rejection_reasons"] if r["id"] == "stop_direction"
    )


@pytest.mark.parametrize("direction", ["bullish", "bearish"])
def test_gross_1_to_2_is_enforced_at_phase4(direction) -> None:
    """The coordinator's estimate (close, no spread) meets 2.0; Phase 4's exact ratio (ask/bid,
    tick rounding) does not: rejected."""
    bull = direction == "bullish"
    reference = 1.23417 if bull else 0.96580
    env = _authorised(BR, direction, reference=reference)
    assert env["strategies"]["coordination"]["preferred"] == BR
    result = _proposal(env, BR, BUY_SYMBOLS if bull else SELL_SYMBOLS)
    assert "reward_risk" in check_ids(result) and result["status"] == "REJECTED"
    assert result["gross_reward_risk"] < RISK_POLICY.min_reward_risk


@pytest.mark.parametrize("sid", STRATEGY_IDS)
def test_k5_k9_net_reward_risk_stays_unverified_with_empty_production_costs(sid) -> None:
    assert COST_TERMS.configured is False
    result = _proposal(_authorised(sid), sid, costs=PRODUCTION_COSTS)
    assert result["status"] == "UNVERIFIED", check_ids(result)
    assert result["net_reward_risk"]["status"] == "unverified"
    assert result["net_reward_risk"]["value"] is None  # no costs invented (K9)
    assert result["proposal"] is not None and result["gross_reward_risk"] >= 2.0


# ====================================================================== K12 wording
@pytest.mark.parametrize(
    ("sid", "stop", "target"),
    [
        (BR, "retest extreme", "opposing level"),
        (RR, "reaction extreme", "opposite range boundary"),
        (LS, "sweep extreme", "opposing level"),
    ],
)
@pytest.mark.parametrize("direction", ["bullish", "bearish"])
def test_k12_proposal_wording_names_the_strategys_own_references(
    sid, stop, target, direction
) -> None:
    bull = direction == "bullish"
    result = _proposal(_authorised(sid, direction), sid, BUY_SYMBOLS if bull else SELL_SYMBOLS)
    p = result["proposal"]
    assert p["stop_loss_basis"].startswith(f"{stop} ")
    assert f" {'-' if bull else '+'} 0.25 x ATR14 " in p["stop_loss_basis"]
    assert p["take_profit_basis"].startswith(f"{target} ")
    text = " ".join(
        [
            p["stop_loss_basis"],
            p["take_profit_basis"],
            *(c["detail"] for v in result["validations"].values() for c in v["checks"]),
        ]
    )
    assert "swing" not in text and "TC6" not in text


def test_k12_trend_continuation_wording_is_unchanged() -> None:
    p = _proposal(_authorised(TC), TC)["proposal"]
    assert p["stop_loss_basis"].startswith("L_last swing 1.23455 - 0.25 x ATR14 (")
    assert p["take_profit_basis"].startswith("TC6 level 1.246-1.247 (strength 3), near edge")


# ====================================================================== K3/K4/K6/K8 decisions
def test_k4_k5_the_provisional_buffer_and_the_minimum_are_unchanged() -> None:
    assert RISK_POLICY.stop_buffer_atr == 0.25
    assert RISK_POLICY.min_reward_risk == 2.0


def test_k6_stop_references_per_strategy() -> None:
    tc = envelope()["strategies"]["suite"]["results"][TC]["structure_reference"]
    assert tc["kind"] == "last_confirmed_swing" and tc["detail"].startswith("L_last")
    assert (
        br.evaluate(context(breakout_spec(), resistance=[RESISTANCE, HIGHER_RESISTANCE]))[
            "structure_reference"
        ]["kind"]
        == "retest_extreme"
    )
    import inspect

    from johanna.intelligence.analysis import strategy_range, strategy_sweep

    assert '"reaction_extreme"' in inspect.getsource(strategy_range)
    sweep_source = inspect.getsource(strategy_sweep)
    assert '"sweep_extreme"' in sweep_source  # K3 (Day 9): LS1 sweep_extreme
    assert '"swept_level"' not in sweep_source and '"last_confirmed_swing"' not in sweep_source


def test_k8_parameters_remain_provisional_unvalidated() -> None:
    assert PARAMETER_STATUS == "PROVISIONAL_UNVALIDATED"
    ids = set(PARAMETER_REGISTER)
    assert {f"BR-P{i}" for i in range(1, 9)} | {f"RR-P{i}" for i in range(1, 8)} | {
        f"LS-P{i}" for i in range(1, 7)
    } <= ids


# ====================================================================== K10 D-BR-1
@pytest.mark.parametrize(
    ("offset", "closure", "rule"),
    [
        (1, "clock_only", "R2"),  # newest candle closed by clock only: provisional window
        (5, "unknown", "R2"),  # closure evidence unknown inside the window: provisional
        (5, "clock_only", "R1"),  # clock-only before later candles: T1-inconsistent, refused
    ],
)
def test_k10_an_unusable_breakout_breach_is_unreachable_through_trusted_t4(
    offset, closure, rule
) -> None:
    """Any candle that is not tick_observed makes the T4 window provisional (T6 R2) or refused
    (R1) -> no shared strategy context: Breakout is not evaluable on input grounds and never
    reaches its breach classification."""
    bars = trend_bars()
    i = len(bars) - offset  # inside the recent breach search span
    b = bars[i]
    bars[i] = candle(b["t"], o=b["o"], h=b["h"], low=b["l"], c=b["c"], closure=closure)
    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(snapshot(bars), analysed_at=FRESH)
    assert evaluated["result"]["decision"]["rule"] == rule
    out = evaluate_strategies(evaluated["result"], cap.get("t6"), cap.get("analysis"))
    assert out["context_available"] is False
    breakout = out["results"][BR]
    assert breakout["setup_status"] == "not_evaluable"
    assert breakout["reason_codes"] == ["br_input_unavailable"]
    assert not any(e.get("id") == "BR2_break" for e in breakout.get("evidence") or [])
    assert coordinate(out)["final"]["state"] == "NOT_EVALUABLE"


def test_k10_a_hand_built_context_still_reaches_the_d_br_1_correction() -> None:
    """The documented limitation: only a hand-built context (tests) can carry a
    non-tick_observed breach candle; BR1 then returns not evaluable, an allowlisted input code."""
    ctx = context(
        breakout_spec(), resistance=[RESISTANCE, HIGHER_RESISTANCE], observed=lambda i: i != 33
    )
    r = br.evaluate(ctx)
    assert r["setup_status"] == "not_evaluable" and r["reason_codes"] == ["br_input_unavailable"]
    assert classify_result(BR, r)["class"] == INPUT_UNAVAILABLE


# ====================================================================== final integrity correction
# Independent source review (2026-12-04), then the exact-vocabulary correction (2026-12-04):
# defect codes are inspected before the status; a reason code must be in the strategy's exact
# vocabulary (a matching prefix is not enough); a qualified result carries no reason code.
ADVERSARIAL = (
    "br_unknown_reason",
    "rr_unknown_reason",
    "ls_unknown_reason",
    "tc_unknown_reason",
    "V_UNKNOWN_REASON",
    "Vanilla",
    "TCxyz",
)
OWNER = {"br": BR, "rr": RR, "ls": LS}  # an invented code's prefix owner (else TC)
STATUSES = ("qualified", "not_qualified", "not_applicable", "not_evaluable")
INTERFACE_SUFFIXES = ("evaluation_error", "htf_unavailable")


def _owner(code: str) -> str:
    return OWNER.get(code[:2], TC)


def _with(sid: str, status: str, codes) -> dict:
    base = qualified(sid) if status == "qualified" else not_q(sid, status)
    return {**base, "reason_codes": list(codes)}


def _other(sid: str) -> str:
    return BR if sid != BR else RR


def _defect_cases(sid: str) -> dict[str, dict]:
    p, own, foreign = PREFIX[sid], FILLER_REASON[sid], FILLER_REASON[_other(sid)]
    unavailable = sorted(INPUT_UNAVAILABLE_CODES[sid])[0]
    return {
        "1-qualified+contract_violation": _with(sid, "qualified", ["contract_violation"]),
        "2-qualified+evaluation_error": _with(sid, "qualified", [f"{p}evaluation_error"]),
        "3-qualified+in-prefix-unknown": _with(sid, "qualified", [f"{p}unknown_reason"]),
        "3b-qualified+off-prefix-unknown": _with(sid, "qualified", ["zz_unknown_reason"]),
        "q-qualified+registered-code": _with(sid, "qualified", [own]),
        "q-qualified+input-unavailability-code": _with(sid, "qualified", [unavailable]),
        "q-qualified+multiple-registered-codes": _with(sid, "qualified", [own, unavailable]),
        "4-not_qualified+contract_violation": _with(sid, "not_qualified",
                                                    [own, "contract_violation"]),
        "4b-not_qualified+in-prefix-unknown": _with(sid, "not_qualified",
                                                    [own, f"{p}unknown_reason"]),
        "5-not_applicable+in-prefix-unknown": _with(sid, "not_applicable", [f"{p}unknown_reason"]),
        "6-not_evaluable+allowlisted+defect": ne(sid, unavailable, "contract_violation"),
        "8-malformed+defect-like": {**not_q(sid), "reason_codes": "contract_violation"},
        "x-not_qualified+evaluation_error": _with(sid, "not_qualified", [f"{p}evaluation_error"]),
        "x-not_applicable+other-strategys-real-code": _with(sid, "not_applicable", [foreign]),
        "x-not_evaluable+allowlisted+error": ne(sid, unavailable, f"{p}evaluation_error"),
        "x-not_evaluable+allowlisted+in-prefix-unknown": ne(sid, unavailable, f"{p}unknown_reason"),
    }  # fmt: skip


DEFECT_CASES = [
    (sid, name) for sid in STRATEGY_IDS for name in _defect_cases(sid)
]  # fmt: skip


@pytest.mark.parametrize(("sid", "case"), DEFECT_CASES)
def test_a_defect_code_is_never_hidden_by_the_status(sid, case) -> None:
    got = classify_result(sid, _defect_cases(sid)[case])
    assert got["class"] == DEFECT, got


@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("code", ADVERSARIAL)
@pytest.mark.parametrize("sid", STRATEGY_IDS)
def test_an_invented_identifier_is_a_defect_for_every_strategy_and_status(
    sid, code, status
) -> None:
    """A prefix alone never makes a code legitimate: on its own strategy (in-prefix) and on any
    other strategy, an unregistered identifier is a defect whatever the status."""
    got = classify_result(sid, _with(sid, status, [code]))
    assert got["class"] == DEFECT and "unrecognised" in got["reason"], got
    # a recognised input-unavailability code beside it never overrides the defect
    mixed = _with(sid, status, [sorted(INPUT_UNAVAILABLE_CODES[sid])[0], code])
    assert classify_result(sid, mixed)["class"] == DEFECT


@pytest.mark.parametrize("sid", STRATEGY_IDS)
def test_a_qualified_result_carrying_any_reason_code_is_a_defect(sid) -> None:
    # the shared contract (strategy_interface.validate_result): "a qualified result carries
    # reason codes" is a contract violation; every registered code, alone, is refused
    for code in REASON_VOCABULARY[sid]:
        assert classify_result(sid, _with(sid, "qualified", [code]))["class"] == DEFECT, code
    assert classify_result(sid, qualified(sid)) == {"class": EVALUATED, "reason": "qualified"}


@pytest.mark.parametrize("sid", STRATEGY_IDS)
def test_valid_results_keep_their_classification(sid) -> None:
    # only recognised input-unavailability codes (allowlist unchanged)
    for code in INPUT_UNAVAILABLE_CODES[sid]:
        assert classify_result(sid, ne(sid, code))["class"] == INPUT_UNAVAILABLE
    # every registered non-defect code on a not_qualified result stays evaluated
    for code in REASON_VOCABULARY[sid]:
        if not code.endswith("evaluation_error"):
            got = classify_result(sid, _with(sid, "not_qualified", [code]))
            assert got == {"class": EVALUATED, "reason": "not_qualified"}, code
    # the fixtures' real non-qualified results (RR: rr_no_range is its not_applicable code)
    assert classify_result(sid, not_q(sid))["class"] == EVALUATED
    na = classify_result(sid, not_q(sid, "not_applicable"))
    assert na == {"class": EVALUATED, "reason": "not_applicable"}


def test_results_without_reason_codes_where_the_contract_allows_them() -> None:
    # trend continuation does not require reason codes (REASON_CODES_REQUIRED = False)
    for status in ("not_qualified", "not_applicable"):
        assert classify_result(TC, _with(TC, status, []))["class"] == EVALUATED
    for sid in STRATEGY_IDS:  # a qualified result never carries one
        assert classify_result(sid, qualified(sid))["class"] == EVALUATED


def test_trend_continuation_t6_ids_stay_evaluated() -> None:
    # TC carries T6 failed-check and triggered-veto ids on not_qualified (e.g. the V2 veto)
    for codes in (
        ["TC4_pullback"],
        ["V2_swing_context_conflict"],
        ["TC2_bias", "V1_ema50_structure_break"],
        list(R5_TC_IDS),
        ["TC1_regime", "tc_no_selected_level"],
    ):
        assert classify_result(TC, _with(TC, "not_qualified", codes))["class"] == EVALUATED


# ---------------------------------------------------------------------- vocabulary consistency
def test_vocabulary_ownership_and_the_allowlist() -> None:
    from johanna.intelligence.analysis.strategy_interface import REGISTRY

    assert set(REASON_VOCABULARY) == set(STRATEGY_IDS) == set(INPUT_UNAVAILABLE_CODES)
    seen: dict[str, str] = {}
    for sid in STRATEGY_IDS:
        vocab = REASON_VOCABULARY[sid]
        assert "contract_violation" not in vocab  # always a defect, never a reason
        # every code is inside the strategy's registered prefixes (necessary, not sufficient)
        assert all(c.startswith(REGISTRY[sid].reason_prefixes) for c in vocab)
        assert INPUT_UNAVAILABLE_CODES[sid] <= vocab  # the (unchanged) allowlist is registered
        for code in vocab:
            assert seen.setdefault(code, sid) == sid, f"{code} owned by two strategies"


def _module_codes(module, prefixes: tuple[str, ...]) -> set[str]:
    """Static: every prefixed identifier literal in the module's AST (bare prefixes excluded);
    and proof that the module builds no prefixed code dynamically (f-string or concatenation)."""
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(module))
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr) and node.values:
            first = node.values[0]
            assert not (isinstance(first, ast.Constant) and str(first.value).startswith(prefixes))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            for side in (node.left, node.right):
                assert not (
                    isinstance(side, ast.Constant)
                    and isinstance(side.value, str)
                    and side.value.startswith(prefixes)
                )
    return {
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant)
        and isinstance(n.value, str)
        and n.value.startswith(prefixes)
        and n.value not in prefixes
        and n.value.isidentifier()
    }


@pytest.mark.parametrize("sid", STRATEGY_IDS)
def test_vocabulary_equals_module_literals_plus_interface_and_t6_codes(sid) -> None:
    from johanna.intelligence.analysis import (
        strategy_breakout,
        strategy_range,
        strategy_sweep,
        strategy_trend,
    )

    module = {TC: strategy_trend, BR: strategy_breakout, RR: strategy_range,
              LS: strategy_sweep}[sid]  # fmt: skip
    literals = _module_codes(module, module.REASON_PREFIXES)
    first = module.REASON_PREFIXES[0]
    interface = {f"{first}{s}" for s in INTERFACE_SUFFIXES}
    t6 = set(R5_TC_IDS) if sid == TC else set()
    assert REASON_VOCABULARY[sid] == literals | interface | t6
    assert literals <= REASON_VOCABULARY[sid]
    # the invalidation codes the module declares are registered too
    assert module.INVALIDATION_CODES <= REASON_VOCABULARY[sid]


@pytest.mark.parametrize("sid", STRATEGY_IDS)
def test_vocabulary_holds_the_interfaces_runtime_codes(sid, monkeypatch) -> None:
    """Runtime: the shared interface's own failure boundary and higher-timeframe gate are driven
    for real; the codes they emit are registered (and evaluation_error is still a defect)."""
    import dataclasses
    from types import MappingProxyType

    from test_htf_context import req

    from johanna.intelligence.analysis import strategy_interface as si
    from johanna.intelligence.analysis.timeframes import HTF_UNAVAILABLE

    ctx = context(breakout_spec(), resistance=[RESISTANCE])
    inputs = si.EvaluationInputs(t6_result={})
    original = si.spec
    gated = dataclasses.replace(original(sid), timeframe_requirements=(req(),))
    monkeypatch.setattr(si, "spec", lambda s: gated if s == sid else original(s))
    htf = si.evaluate_strategy(sid, ctx, inputs)["reason_codes"]
    monkeypatch.setattr(si, "spec", original)
    patched = dict(si.REGISTRY)
    patched[sid] = dataclasses.replace(si.REGISTRY[sid], evaluate=lambda c, i: 1 / 0)
    monkeypatch.setattr(si, "REGISTRY", MappingProxyType(patched))
    error = si.evaluate_strategy(sid, ctx, inputs)["reason_codes"]
    first = si.REGISTRY[sid].reason_prefixes[0]
    assert htf == [f"{first}{HTF_UNAVAILABLE}"] and error == [f"{first}{si.EVALUATION_ERROR}"]
    assert set(htf) | set(error) <= REASON_VOCABULARY[sid]
    assert classify_result(sid, ne(sid, *htf))["class"] == INPUT_UNAVAILABLE
    assert classify_result(sid, ne(sid, *error))["class"] == DEFECT


def test_tc_t6_identifiers_are_exactly_t6s_checks_and_vetoes() -> None:
    """Static (T6's own source) and runtime (a real T6 evaluation): TC's T6 codes are exactly
    T6's six check ids and two veto ids."""
    import ast
    import inspect
    import re

    from johanna.intelligence.analysis import setups

    shape = re.compile(r"^(TC[1-6]|V[0-9])_[a-z0-9_]+$")
    tree = ast.parse(inspect.getsource(setups))
    static = {
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and shape.match(n.value)
    }
    assert static == set(R5_TC_IDS)
    with capture_analysis() as cap:
        evaluated = evaluate_market_snapshot_with_validation(snapshot(trend_bars()),
                                                             analysed_at=FRESH)  # fmt: skip
    out = evaluate_strategies(evaluated["result"], cap.get("t6"), cap.get("analysis"))
    runtime = {e["id"] for e in out["results"][TC]["evidence"] if shape.match(str(e.get("id")))}
    assert runtime == set(R5_TC_IDS)
    assert {c for c in REASON_VOCABULARY[TC] if shape.match(c)} == set(R5_TC_IDS)


def test_every_code_the_strategies_emit_is_registered() -> None:
    """Runtime: all four strategies on the live pipeline (trusted and provisional windows) and
    BR/RR/LS on every labelled Phase 3 context; every emitted code is registered."""
    from test_phase3_acceptance import LABELLED

    from johanna.intelligence.analysis import strategy_range, strategy_sweep

    emitted: dict[str, set[str]] = {sid: set() for sid in STRATEGY_IDS}
    bars = trend_bars()
    variants = [bars, [*bars[:-1], candle(bars[-1]["t"], o=bars[-1]["o"], h=bars[-1]["h"],
                                          low=bars[-1]["l"], c=bars[-1]["c"],
                                          closure="clock_only")]]  # fmt: skip
    for b in variants:
        with capture_analysis() as cap:
            evaluated = evaluate_market_snapshot_with_validation(snapshot(b), analysed_at=FRESH)
        out = evaluate_strategies(evaluated["result"], cap.get("t6"), cap.get("analysis"))
        for sid, r in out["results"].items():
            emitted[sid] |= set(r["reason_codes"])
    for _label, _sid, build, _status, _expect in LABELLED:
        ctx = build()
        for sid, module in ((BR, br), (RR, strategy_range), (LS, strategy_sweep)):
            emitted[sid] |= set(module.evaluate(ctx)["reason_codes"])
    for sid in STRATEGY_IDS:
        assert emitted[sid] <= REASON_VOCABULARY[sid], (sid, emitted[sid] - REASON_VOCABULARY[sid])
    assert all(emitted[sid] for sid in (BR, RR, LS))  # the runtime sample is not empty


# ---------------------------------------------------------------------- coordinator outcome
def _assert_incomplete_with_deferred(c: dict, sid: str, other: str) -> None:
    integrity = c["evaluation_integrity"]
    assert integrity["complete"] is False
    assert [d["strategy_id"] for d in integrity["defects"]] == [sid]
    assert c["final"]["state"] == EVALUATION_INCOMPLETE and c["preferred"] is None
    # the otherwise qualified candidate stays visible but deferred
    assert other in c["candidates"]
    assert [d["strategy_id"] for d in c["deferred"]] == [other]
    assert "evaluation incomplete" in c["deferred"][0]["reason"]
    assert [row["strategy_id"] for row in c["strategies"]] == list(STRATEGY_IDS)


@pytest.mark.parametrize(("sid", "case"), DEFECT_CASES)
def test_a_hidden_defect_gives_evaluation_incomplete(sid, case) -> None:
    other = BR if sid != BR else LS
    s = suite(**{other: qualified(other)})
    s["results"][sid] = _defect_cases(sid)[case]
    _assert_incomplete_with_deferred(coordinate(s), sid, other)


@pytest.mark.parametrize("code", ADVERSARIAL)
def test_an_invented_in_prefix_identifier_gives_evaluation_incomplete(code) -> None:
    sid = _owner(code)
    other = BR if sid != BR else LS
    s = suite(**{other: qualified(other)})
    s["results"][sid] = _with(sid, "not_qualified", [code])
    _assert_incomplete_with_deferred(coordinate(s), sid, other)


# ---------------------------------------------------------------------- Phase 4 independence
PHASE4_HIDDEN = {
    "qualified+contract_violation": lambda sid: ["contract_violation"],
    "qualified+evaluation_error": lambda sid: [f"{PREFIX[sid]}evaluation_error"],
    "qualified+in-prefix-unknown": lambda sid: [f"{PREFIX[sid]}unknown_reason"],
    "qualified+registered-code": lambda sid: [FILLER_REASON[sid]],
    "qualified+input-unavailability-code": lambda sid: [sorted(INPUT_UNAVAILABLE_CODES[sid])[0]],
}


@pytest.mark.parametrize("sid", STRATEGY_IDS)
@pytest.mark.parametrize("case", list(PHASE4_HIDDEN))
@pytest.mark.parametrize("regenerate", [True, False], ids=["recomputed", "forged-supplied"])
def test_phase4_refuses_an_authorised_candidate_carrying_a_defect_code(
    sid, case, regenerate
) -> None:
    env = _authorised(sid)
    assert authorisation(_proposal(env, sid))["authorised"] is True  # control
    # the authorised strategy itself keeps status qualified and its direction
    bad = {"reason_codes": PHASE4_HIDDEN[case](sid)}
    auth = _refused(_proposal(_inject(env, sid, bad, regenerate=regenerate), sid),
                    "evaluation_integrity")  # fmt: skip
    assert sid in auth["reason"] and auth["preferred"] is None


@pytest.mark.parametrize("code", ["V_UNKNOWN_REASON", "Vanilla", "TCxyz", "tc_unknown_reason"])
@pytest.mark.parametrize("regenerate", [True, False], ids=["recomputed", "forged-supplied"])
def test_phase4_refuses_tcs_invented_identifiers(code, regenerate) -> None:
    env = _authorised(TC)
    auth = _refused(_proposal(_inject(env, TC, {"reason_codes": [code]}, regenerate=regenerate),
                              TC), "evaluation_integrity")  # fmt: skip
    assert "trend_continuation" in auth["reason"]
    # and on a non-qualified TC result, the authorised breakout candidate is refused too
    env = _authorised(BR)
    bad = {"setup_status": "not_qualified", "direction": None, "reason_codes": [code]}
    _refused(_proposal(_inject(env, TC, bad, regenerate=regenerate), BR), "evaluation_integrity")


@pytest.mark.parametrize("sid", STRATEGY_IDS)
@pytest.mark.parametrize("regenerate", [True, False], ids=["recomputed", "forged-supplied"])
def test_phase4_refuses_an_in_prefix_unknown_on_another_strategy(sid, regenerate) -> None:
    env = _authorised(sid)
    victim = _other(sid)
    bad = {"setup_status": "not_qualified", "direction": None,
           "reason_codes": [f"{PREFIX[victim]}unknown_reason"]}  # fmt: skip
    auth = _refused(_proposal(_inject(env, victim, bad, regenerate=regenerate), sid),
                    "evaluation_integrity")  # fmt: skip
    assert victim in auth["reason"]


@pytest.mark.parametrize("sid", STRATEGY_IDS)
@pytest.mark.parametrize("regenerate", [True, False], ids=["recomputed", "forged-supplied"])
def test_phase4_refuses_mixed_recognised_and_defect_codes(sid, regenerate) -> None:
    env = _authorised(sid)
    victim = BR if sid != BR else RR
    unavailable = next(iter(sorted(INPUT_UNAVAILABLE_CODES[victim])))
    bad = {"setup_status": "not_evaluable", "direction": None,
           "reason_codes": [unavailable, "contract_violation"]}  # fmt: skip
    auth = _refused(_proposal(_inject(env, victim, bad, regenerate=regenerate), sid),
                    "evaluation_integrity")  # fmt: skip
    assert victim in auth["reason"]


@pytest.mark.parametrize("case", list(PHASE4_HIDDEN))
def test_phase4_refuses_a_hidden_defect_even_if_the_coordinator_ignores_it(
    case, monkeypatch
) -> None:
    """A (simulated) faulty coordinator that still authorises: Phase 4's own scan refuses."""
    import johanna.intelligence.strategy_coordination as sc

    env = _authorised(BR)
    stale = copy.deepcopy(env["strategies"]["coordination"])
    env = _inject(env, BR, {"reason_codes": PHASE4_HIDDEN[case](BR)}, regenerate=False)
    monkeypatch.setattr(sc, "coordinate", lambda suite, *a, **k: copy.deepcopy(stale))
    auth = _refused(_proposal(env, BR), "evaluation_integrity")
    assert "breakout_retest" in auth["reason"]


# ====================================================================== Gate7: finding E1
# Final independent review, finding E1: a non-qualified BR/RR/LS result with no reason code was
# classed "evaluated" when it bypassed the interface (which turns that shape into
# contract_violation). The shared contract requires a reason code on every non-qualified result
# of a strategy whose REASON_CODES_REQUIRED is set (BR, RR, LS). Trend continuation does not
# require one (T6 can leave a not-qualified opportunity without failed conditions), so its
# no-code results stay valid: a no-code result is not invalid as such.
NO_CODE_STATUSES = ("not_qualified", "not_applicable")


def _missing(sid: str, status: str) -> str:
    return f"a {status} result without any explanation: {sid} requires at least one reason code"


def test_reason_codes_required_mirrors_the_interface_and_the_modules() -> None:
    from johanna.intelligence.analysis import (
        strategy_breakout,
        strategy_range,
        strategy_sweep,
        strategy_trend,
    )
    from johanna.intelligence.analysis.strategy_interface import REGISTRY

    registry = {sid: REGISTRY[sid].reason_codes_required for sid in STRATEGY_IDS}
    modules = {TC: strategy_trend, BR: strategy_breakout, RR: strategy_range, LS: strategy_sweep}
    assert REASON_CODES_REQUIRED == registry
    assert REASON_CODES_REQUIRED == {sid: m.REASON_CODES_REQUIRED for sid, m in modules.items()}
    assert REASON_CODES_REQUIRED == {TC: False, BR: True, RR: True, LS: True}


@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("sid", STRATEGY_IDS)
def test_each_strategy_and_status_without_reason_codes(sid, status) -> None:
    """The verified contract for every strategy and status with an empty reason-code list."""
    got = classify_result(sid, _with(sid, status, []))
    if status == "qualified":  # a qualified result never carries a reason code
        assert got == {"class": EVALUATED, "reason": "qualified"}
    elif status == "not_evaluable":  # unchanged: a code (or TC's unavailable-check evidence)
        assert got == {"class": DEFECT, "reason": "not evaluable without any explanation"}
    elif sid == TC:  # legitimate: reason codes are not required for trend continuation
        assert got == {"class": EVALUATED, "reason": status}
    else:  # E1: a missing explanation is a defect
        assert got == {"class": DEFECT, "reason": _missing(sid, status)}


@pytest.mark.parametrize("sid", OTHERS)
def test_a_missing_reason_code_is_not_rescued_by_other_fields(sid) -> None:
    """For BR/RR/LS only reason codes carry the required explanation: an applicability reason,
    evidence (including TC's unavailable-check fallback), an invalidation block or a summary do
    not replace it."""
    for status in NO_CODE_STATUSES:
        rec = {
            **_with(sid, status, []),
            "applicability": {"applicable": False, "reason": "explained elsewhere"},
            "evidence": [{"id": "TC4_pullback", "result": "unavailable"},
                         {"id": "check", "result": "fail"}],
            "invalidation": {"state": "invalidated", "reasons": ["explained elsewhere"]},
            "summary": "explained only in the summary",
        }  # fmt: skip
        assert classify_result(sid, rec) == {"class": DEFECT, "reason": _missing(sid, status)}


@pytest.mark.parametrize("status", NO_CODE_STATUSES)
@pytest.mark.parametrize("sid", STRATEGY_IDS)
def test_missing_or_malformed_reason_code_fields_are_defects(sid, status) -> None:
    base = _with(sid, status, [])
    absent = {k: v for k, v in base.items() if k != "reason_codes"}
    for bad in (absent, *({**base, "reason_codes": v} for v in (None, "", (), {}, [None], [""]))):
        got = classify_result(sid, bad)
        assert got == {"class": DEFECT, "reason": "the reason codes are missing or malformed"}


@pytest.mark.parametrize("sid", STRATEGY_IDS)
def test_registered_explanations_keep_non_qualified_results_evaluated(sid) -> None:
    for status in NO_CODE_STATUSES:
        for code in sorted(REASON_VOCABULARY[sid] - INPUT_UNAVAILABLE_CODES[sid]):
            if not code.endswith("evaluation_error"):
                got = classify_result(sid, _with(sid, status, [code]))
                assert got == {"class": EVALUATED, "reason": status}, code
        assert classify_result(sid, not_q(sid, status)) == {"class": EVALUATED, "reason": status}


@pytest.mark.parametrize("sid", STRATEGY_IDS)
def test_e1_preserves_the_earlier_defect_rules(sid) -> None:
    """The exact vocabulary, contract_violation, evaluation errors, the qualified-carries-codes
    rule, the allowlist and mixed codes (defect wins) are unchanged by the E1 rule."""
    p, unavailable = PREFIX[sid], sorted(INPUT_UNAVAILABLE_CODES[sid])[0]
    for status in NO_CODE_STATUSES:
        for codes in (
            ["contract_violation"],
            [f"{p}evaluation_error"],
            [f"{p}unknown_reason"],
            [unavailable, "contract_violation"],
            [unavailable, f"{p}unknown_reason"],
        ):
            assert classify_result(sid, _with(sid, status, codes))["class"] == DEFECT, codes
    assert classify_result(sid, _with(sid, "qualified", [unavailable]))["class"] == DEFECT
    assert classify_result(sid, ne(sid, unavailable))["class"] == INPUT_UNAVAILABLE
    assert classify_result(sid, ne(sid, unavailable, "contract_violation"))["class"] == DEFECT
    assert classify_result(sid, ne(sid, f"{p}unknown_reason"))["class"] == DEFECT


def test_e1_preserves_the_tc_allowlist_and_evidence_fallback() -> None:
    for code in R5_TC_IDS:
        assert classify_result(TC, ne(TC, code)) == {"class": INPUT_UNAVAILABLE, "reason": code}
    evidence = [{"id": "TC4_pullback", "result": "unavailable"}]
    assert classify_result(TC, ne(TC, evidence=evidence))["class"] == INPUT_UNAVAILABLE
    assert classify_result(TC, ne(TC))["class"] == DEFECT
    for code in ("tc_unknown_reason", "V_UNKNOWN_REASON", "TC7_extra"):
        assert classify_result(TC, ne(TC, code))["class"] == DEFECT


@pytest.mark.parametrize("sid", OTHERS)
def test_the_interface_and_the_coordinator_agree_on_a_no_code_result(sid, monkeypatch) -> None:
    """Runtime, through the real interface on every labelled non-qualified context of the
    strategy: its genuine result is evaluated; the interface converts the same result without
    codes into contract_violation; the same result bypassing the interface is now a defect."""
    import dataclasses
    from types import MappingProxyType

    from test_phase3_acceptance import LABELLED

    from johanna.intelligence.analysis import strategy_interface as si

    rows = [row for row in LABELLED if row[1] == sid and row[3] != "qualified"]
    assert rows
    original = si.REGISTRY
    spec = original[sid]
    inputs = si.EvaluationInputs(t6_result={})
    for label, _sid, build, status, _expect in rows:
        ctx = build()
        real = si.evaluate_strategy(sid, ctx, inputs)
        assert real["setup_status"] == status and real["reason_codes"], label  # control
        assert classify_result(sid, real) == {"class": EVALUATED, "reason": status}, label
        bypass = {**real, "reason_codes": []}
        assert classify_result(sid, bypass) == {"class": DEFECT, "reason": _missing(sid, status)}
        patched = dict(original)
        patched[sid] = dataclasses.replace(
            spec, evaluate=lambda c, i: {**spec.evaluate(c, i), "reason_codes": []}
        )
        monkeypatch.setattr(si, "REGISTRY", MappingProxyType(patched))
        out = si.evaluate_strategy(sid, ctx, inputs)
        monkeypatch.setattr(si, "REGISTRY", original)
        assert out["reason_codes"] == ["contract_violation"], label
        assert any("needs at least one reason code" in e for e in out["contract_violations"])
        assert classify_result(sid, out)["class"] == DEFECT


# ---------------------------------------------------------------------- E1 coordinator outcome
@pytest.mark.parametrize("status", NO_CODE_STATUSES)
@pytest.mark.parametrize("sid", OTHERS)
def test_a_missing_explanation_gives_evaluation_incomplete(sid, status) -> None:
    other = BR if sid != BR else LS
    s = suite(**{other: qualified(other)})
    s["results"][sid] = _with(sid, status, [])
    _assert_incomplete_with_deferred(coordinate(s), sid, other)
    assert coordinate(s)["evaluation_integrity"]["defects"][0]["reason"] == _missing(sid, status)


@pytest.mark.parametrize("sid", OTHERS)
def test_a_missing_explanation_overrides_no_candidate_and_conflict(sid) -> None:
    for status in NO_CODE_STATUSES:
        _incomplete(coordinate(suite(**{sid: _with(sid, status, [])})), sid)
        bull, bear = [x for x in STRATEGY_IDS if x != sid][:2]
        conflict = suite(
            **{
                bull: qualified(bull),
                bear: qualified(bear, "bearish", ref=1.1040, level_=(1.09, 1.0905)),
            }
        )
        assert coordinate(conflict)["final"]["state"] == "CONFLICT_NO_PREFERENCE"  # control
        conflict["results"][sid] = _with(sid, status, [])
        _incomplete(coordinate(conflict), sid)


def test_a_tc_result_without_codes_does_not_block_another_candidate() -> None:
    for status in NO_CODE_STATUSES:
        c = coordinate(suite(trend_continuation=_with(TC, status, []),
                             breakout_retest=qualified(BR)))  # fmt: skip
        assert c["evaluation_integrity"]["complete"] is True
        assert c["final"]["state"] == "CANDIDATE_FOR_PHASE4_REVIEW" and c["preferred"] == BR


def test_a_missing_explanation_inserted_after_real_strategy_construction() -> None:
    """The live pipeline's genuine suite, then one BR/RR/LS result replaced after construction."""
    from test_strategies import suite_for

    _, _, real = suite_for(trend_bars())
    assert evaluation_integrity(real["results"])["complete"] is True  # control
    for sid in OTHERS:
        for status in NO_CODE_STATUSES:
            s = copy.deepcopy(real)
            s["results"][sid] = {**s["results"][sid], "setup_status": status, "direction": None,
                                 "candidate": None, "reason_codes": []}  # fmt: skip
            c = coordinate(s)
            assert c["final"]["state"] == EVALUATION_INCOMPLETE and c["preferred"] is None
            assert c["evaluation_integrity"]["defects"] == [
                {"strategy_id": sid, "reason": _missing(sid, status)}
            ]


# ---------------------------------------------------------------------- E1 Phase 4 independence
@pytest.mark.parametrize("sid", STRATEGY_IDS)
@pytest.mark.parametrize("status", NO_CODE_STATUSES)
@pytest.mark.parametrize("regenerate", [True, False], ids=["recomputed", "forged-supplied"])
def test_phase4_refuses_beside_a_forged_result_without_an_explanation(
    sid, status, regenerate
) -> None:
    """The forged result bypasses the interface and is inserted into the analysis's genuine
    suite; forged-supplied: the supplied coordination still claims a complete evaluation and
    the authorised candidate. No proposal, sizing or costs in either case."""
    env = _authorised(sid)
    assert authorisation(_proposal(env, sid))["authorised"] is True  # control
    victim = _other(sid)
    bad = {"setup_status": status, "direction": None, "reason_codes": []}
    forged = _inject(env, victim, bad, regenerate=regenerate)
    supplied = forged["strategies"]["coordination"]
    if not regenerate:
        assert supplied["evaluation_integrity"]["complete"] is True
        assert supplied["preferred"] == sid
    auth = _refused(_proposal(forged, sid), "evaluation_integrity")
    assert victim in auth["reason"] and "without any explanation" in auth["reason"]
    assert auth["preferred"] is None


@pytest.mark.parametrize("status", NO_CODE_STATUSES)
def test_phase4_refuses_a_missing_explanation_even_if_the_coordinator_ignores_it(
    status, monkeypatch
) -> None:
    """A monkeypatched coordinator that returns the earlier, benign authorisation, plus a
    supplied coordination altered to claim a complete evaluation: Phase 4's own scan refuses."""
    import johanna.intelligence.strategy_coordination as sc

    env = _authorised(BR)
    benign = copy.deepcopy(env["strategies"]["coordination"])
    env = _inject(env, LS, {"setup_status": status, "direction": None, "reason_codes": []},
                  regenerate=False)  # fmt: skip
    env["strategies"]["coordination"]["evaluation_integrity"] = {
        **benign["evaluation_integrity"],
        "complete": True,
        "defects": [],
    }
    monkeypatch.setattr(sc, "coordinate", lambda suite, *a, **k: copy.deepcopy(benign))
    auth = _refused(_proposal(env, BR), "evaluation_integrity")
    assert "liquidity_sweep_reversal" in auth["reason"]


@pytest.mark.parametrize("status", NO_CODE_STATUSES)
def test_phase4_still_constructs_beside_a_legitimate_tc_result_without_codes(status) -> None:
    env = _inject(_authorised(BR), TC, {"setup_status": status, "direction": None,
                                        "reason_codes": [], **_consistent(status)},
                  regenerate=True)  # fmt: skip
    result = _proposal(env, BR)
    assert result["status"] == "APPROVED_FOR_MANUAL_REVIEW", check_ids(result)
    assert authorisation(result)["authorised"] is True
