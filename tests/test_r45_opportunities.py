"""R-Phase 4: opportunity detection and ranking (pure functions, hand-built test data).

Criteria: R4-D1 (acceptance criteria), R4-D2 (deterministic ranking), R4-D3 (duplicates and
overlaps), R4-D4 (exposure-aware prioritisation), R4-D5 (Phase 4 acceptance). The real-pipeline
counterparts live in ``test_r45_pipeline``.
"""

from __future__ import annotations

import copy
import itertools
import math
import random
from datetime import UTC, datetime, timedelta

import pytest

from johanna.intelligence.opportunities import (
    ACTIONABLE,
    APPROVED_RESEARCH_ONLY,
    CANDIDATE_ONLY,
    MAX_CYCLE_MEMBERS,
    RANKING_RULE,
    REJECTED_RESEARCH,
    UNVERIFIED_RESEARCH,
    CycleRequestError,
    assess_exposure,
    classify_opportunity,
    correlation,
    cycle_id,
    cycle_scope,
    link_opportunities,
    pair_legs,
    rank,
    rank_key,
    re_consistency,
    validate_members,
)
from johanna.risk.risk_engine import APPROVED, MANDATORY_AREAS, REJECTED, UNVERIFIED

NOW = datetime(2026, 11, 18, 12, 0, 30, tzinfo=UTC)
AS_OF = "2026-11-18T12:00:00Z"
VALID_UNTIL = "2026-11-18T12:15:00Z"
SUPPORTED = ("M15", "H1", "H4", "D1")


def _norm(symbol: str):
    s = symbol.upper().removesuffix("C")
    return s if s in ("EURUSD", "GBPUSD", "USDJPY") else None


def _member(tf="M15", symbol="EURUSD"):
    return {"symbol": symbol, "timeframe": tf, "snapshot_id": "snap", "as_of_utc": AS_OF}


def _re(tf="M15", symbol="EURUSD", sid="trend_continuation", **over):
    re = {
        "status": APPROVED,
        "symbol": symbol,
        "timeframe": tf,
        "setup": {"snapshot_id": "snap", "as_of_utc": AS_OF, "setup_id": "s1"},
        "strategy_authorisation": {"strategy_id": sid, "authorised": True},
        "validations": {a: {"status": "passed", "checks": []} for a in MANDATORY_AREAS},
        "proposal": {"valid_until_utc": VALID_UNTIL},
        "gross_reward_risk": 2.6,
        "net_reward_risk": {"status": "estimated", "value": 2.4},
        "rejection_reasons": [],
        "unverified": [],
    }
    re.update(over)
    return re


def _opp(oid, *, symbol="EURUSD", tf="M15", direction="bullish", net=2.4, gross=2.6,
         cautions=0, tier=0, actionable=True, key=None):  # fmt: skip
    return {
        "opportunity_id": oid,
        "symbol": symbol,
        "timeframe": tf,
        "direction": direction,
        "strategy_id": "trend_continuation",
        "duplicate_key": key or f"{oid}-key",
        "actionable": actionable,
        "classification": ACTIONABLE if actionable else CANDIDATE_ONLY,
        "cautions": ["c"] * cautions,
        "exposure": {"tier": tier},
        "re": {"net_reward_risk": net, "gross_reward_risk": gross},
    }


# ================================================================ R4-D1 acceptance criteria
def test_only_a_consistent_bound_m15_approval_is_actionable() -> None:  # R4-D1-AC1/AC3
    assert classify_opportunity(_re(), _member(), "trend_continuation")[0] == ACTIONABLE


@pytest.mark.parametrize(
    ("status", "expected"),
    [(REJECTED, REJECTED_RESEARCH), (UNVERIFIED, UNVERIFIED_RESEARCH),
     ("FORGED", UNVERIFIED_RESEARCH), (None, UNVERIFIED_RESEARCH)],
)  # fmt: skip
def test_every_re_status_maps_to_exactly_one_classification(status, expected) -> None:
    got, reasons = classify_opportunity(_re(status=status), _member(), "trend_continuation")
    assert got == expected and reasons  # R4-D1-AC1: deterministic and always explained


@pytest.mark.parametrize("tf", ["H1", "H4", "D1"])
def test_research_approval_is_approved_research_only(tf) -> None:  # R4-D1-AC2
    got, reasons = classify_opportunity(_re(tf=tf), _member(tf), "trend_continuation")
    assert got == APPROVED_RESEARCH_ONLY and "research-only" in reasons[0]


@pytest.mark.parametrize(
    "forge",
    [
        {"rejection_reasons": [{"reason": "x"}]},
        {"unverified": [{"reason": "x"}]},
        {"validations": {}},
        {"proposal": {}},
        {"gross_reward_risk": float("nan")},
        {"net_reward_risk": {"status": "unverified", "value": 2.4}},
        {"net_reward_risk": {"status": "estimated", "value": 1.5}},
    ],
)
def test_a_forged_approval_inconsistent_with_its_validations_is_never_actionable(forge) -> None:
    got, reasons = classify_opportunity(_re(**forge), _member(), "trend_continuation")
    assert got == UNVERIFIED_RESEARCH and "inconsistent" in reasons[0]


@pytest.mark.parametrize(
    ("field", "value"),
    [("symbol", "GBPUSD"), ("timeframe", "H1"),
     ("setup", {"snapshot_id": "other", "as_of_utc": AS_OF}),
     ("setup", {"snapshot_id": "snap", "as_of_utc": "2026-11-18T11:45:00Z"}),
     ("strategy_authorisation", {"strategy_id": "breakout_retest", "authorised": True}),
     ("strategy_authorisation", {"strategy_id": "trend_continuation", "authorised": False})],
)  # fmt: skip
def test_an_approval_bound_to_another_candidate_is_never_actionable(field, value) -> None:
    got, reasons = classify_opportunity(_re(**{field: value}), _member(), "trend_continuation")
    assert got == UNVERIFIED_RESEARCH and "not bound" in reasons[0]


def test_re_consistency_rejects_a_missing_result() -> None:
    assert re_consistency(None) and re_consistency("APPROVED")


# ================================================================ cycle request integrity
def test_a_cycle_needs_one_to_four_unique_supported_members() -> None:
    ok = validate_members([{"symbol": "EURUSDc", "timeframe": "m15"}], _norm, SUPPORTED)
    assert ok == [{"symbol": "EURUSD", "timeframe": "M15", "requested_symbol": "EURUSDc"}]
    bad = [
        [],
        None,
        [{"symbol": "EURUSD", "timeframe": tf} for tf in ("M15", "H1", "H4", "D1")]
        + [{"symbol": "GBPUSD", "timeframe": "M15"}],
        [{"symbol": "EURUSD", "timeframe": "M15"}, {"symbol": "EURUSDc", "timeframe": "M15"}],
        [{"symbol": "XAUUSD", "timeframe": "M15"}],
        [{"symbol": "EURUSD", "timeframe": "M5"}],
        [{"symbol": "", "timeframe": "M15"}],
        ["EURUSD"],
    ]
    for members in bad:
        with pytest.raises(CycleRequestError):
            validate_members(members, _norm, SUPPORTED)
    assert MAX_CYCLE_MEMBERS == 4


def test_more_than_four_members_is_refused_not_truncated() -> None:
    five = [{"symbol": s, "timeframe": tf} for s in ("EURUSD", "GBPUSD") for tf in SUPPORTED][:5]
    with pytest.raises(CycleRequestError, match="nothing was truncated"):
        validate_members(five, _norm, SUPPORTED)


def test_cycle_id_is_permutation_invariant_and_sensitive_to_candles() -> None:
    a = [{**_member("M15"), "status": "complete"}, {**_member("H1"), "status": "complete"}]
    assert cycle_id(a) == cycle_id(list(reversed(a)))
    later = copy.deepcopy(a)
    later[0]["as_of_utc"] = "2026-11-18T12:15:00Z"
    assert cycle_id(later) != cycle_id(a)
    failed = copy.deepcopy(a)
    failed[1] = {**failed[1], "status": "incomplete", "reason": "x"}
    assert cycle_id(failed) != cycle_id(a)
    assert cycle_scope(a) == "EURUSD:H1,EURUSD:M15"


# ================================================================ R4-D2 deterministic ranking
def test_ranking_order_is_net_then_gross_then_cautions() -> None:  # R4-D2-AC1/AC2
    opps = [
        _opp("a", net=2.1, gross=3.0),
        _opp("b", net=2.4, gross=2.5, symbol="GBPUSD"),
        _opp("c", net=2.4, gross=2.8, symbol="USDJPY"),
        _opp("d", net=2.4, gross=2.8, cautions=1, symbol="EURUSD", direction="bearish"),
    ]
    order = [g["opportunity_ids"] for g in rank(opps)]
    assert order == [["c"], ["d"], ["b"], ["a"]]


def test_a_remaining_tie_stays_a_tie_with_no_strategy_or_symbol_priority() -> None:  # R4-D2-AC2
    opps = [_opp("z", symbol="USDJPY"), _opp("a", symbol="EURUSD")]
    for o, sid in zip(opps, ("liquidity_sweep_reversal", "trend_continuation"), strict=True):
        o["strategy_id"] = sid
    groups = rank(opps)
    assert len(groups) == 1 and groups[0]["tied"] is True and groups[0]["rank"] == 1
    assert groups[0]["opportunity_ids"] == ["a", "z"]  # sorted for display only
    assert "a remaining tie stays a tie" in RANKING_RULE[-1]


def test_ranking_is_identical_across_reruns_and_permutations() -> None:  # R4-D5-AC1
    opps = [_opp(str(i), net=2 + (i % 3) / 10, gross=3 - (i % 2) / 10, cautions=i % 2,
                 symbol=("EURUSD", "GBPUSD", "USDJPY")[i % 3]) for i in range(7)]  # fmt: skip
    expected = rank(opps)
    rng = random.Random(7)
    for _ in range(25):
        shuffled = opps[:]
        rng.shuffle(shuffled)
        assert rank(copy.deepcopy(shuffled)) == expected


def test_only_actionable_records_are_ranked() -> None:
    groups = rank([_opp("a"), _opp("r", tf="H1", actionable=False)])
    assert [g["opportunity_ids"] for g in groups] == [["a"]]


def test_missing_ratios_rank_last_never_as_zero() -> None:
    assert rank_key(_opp("x", net=None, gross=None))[1:3] == (math.inf, math.inf)
    order = [g["opportunity_ids"] for g in rank([_opp("x", net=None), _opp("y", net=2.0)])]
    assert order == [["y"], ["x"]]


def test_rank_positions_skip_after_a_tie() -> None:
    groups = rank([_opp("a"), _opp("b", symbol="GBPUSD"), _opp("c", net=2.0, symbol="USDJPY")])
    assert [(g["rank"], g["tied"]) for g in groups] == [(1, True), (3, False)]


# ================================================================ R4-D3 duplicates and overlaps
def test_duplicates_from_different_strategies_are_linked_and_kept() -> None:  # R4-D3-AC1/2
    a, b = _opp("a", key="K"), _opp("b", key="K")
    b["strategy_id"] = "breakout_retest"
    links = link_opportunities([a, b])
    assert [d["opportunity_ids"] for d in links["duplicates"]] == [["a", "b"]]
    assert links["overlaps"] == []  # one duplicate group is not also an overlap


def test_cross_timeframe_same_direction_is_an_overlap_not_a_duplicate() -> None:  # R4-D3-AC2
    links = link_opportunities([_opp("m"), _opp("h", tf="H1", actionable=False)])
    assert links["duplicates"] == []
    assert links["overlaps"][0]["timeframes"] == ["H1", "M15"]
    assert "not a duplicate" in links["overlaps"][0]["note"]


def test_conflicts_are_actionable_only_when_both_sides_are_actionable() -> None:
    research = link_opportunities(
        [_opp("m"), _opp("h", tf="H1", direction="bearish", actionable=False)]
    )
    assert research["conflicts"][0]["actionable_conflict"] is False
    both = link_opportunities([_opp("m"), _opp("n", direction="bearish")])
    assert both["conflicts"][0]["actionable_conflict"] is True


def test_linking_never_removes_or_alters_records() -> None:  # R4-D5-AC2
    opps = [_opp("a", key="K"), _opp("b", key="K"), _opp("c", direction="bearish")]
    before = copy.deepcopy(opps)
    link_opportunities(opps)
    assert opps == before


# ================================================================ R4-D4 exposure
def _sample(positions=(), orders=(), *, server="Srv", at=NOW):
    return {
        "status": "available",
        "identity": {"server": server},
        "sampled_at_utc": at.isoformat().replace("+00:00", "Z"),
        "value": {"positions": [{"symbol": s} for s in positions],
                  "orders": [{"symbol": s} for s in orders]},
    }  # fmt: skip


def test_trusted_exposure_with_no_positions() -> None:
    e = assess_exposure(_sample(), "Srv", NOW)
    assert e["status"] == "trusted" and e["reason"] == "no open positions or pending orders"
    # Phase 7 (justified change): the limits are enforced now; the record names the enforced
    # fixed values instead of "saved, not enforced"
    assert "unenforced_preferences" not in e
    assert e["enforced_limits"] == {"max_open_positions": 4, "max_currency_risk_pct": 1.5,
                                    "max_correlated_risk_pct": 1.5,
                                    "correlation_threshold": 0.7}  # fmt: skip


@pytest.mark.parametrize(
    ("sample", "server", "status"),
    [
        ({"status": "unavailable", "reason": "terminal down"}, "Srv", "unavailable"),
        (None, "Srv", "unavailable"),
        (_sample(server="Other"), "Srv", "untrusted"),
        (_sample(at=NOW - timedelta(hours=2)), "Srv", "untrusted"),
        ({**_sample(), "value": None}, "Srv", "untrusted"),
        ({**_sample(), "value": {"positions": [{"symbol": ""}], "orders": []}}, "Srv", "untrusted"),
        ({**_sample(), "value": {"positions": None, "orders": []}}, "Srv", "untrusted"),
        ({**_sample(), "sampled_at_utc": "yesterday"}, "Srv", "untrusted"),
    ],
)
def test_uncertain_exposure_is_never_treated_as_zero(sample, server, status) -> None:
    assert assess_exposure(sample, server, NOW)["status"] == status


@pytest.mark.parametrize(
    ("held", "symbol", "correlated"),
    [("EURUSDc", "EURUSD", True), ("EURGBP", "GBPUSD", True), ("USDJPY", "EURUSD", True),
     ("AUDNZD", "EURUSD", False)],
)  # fmt: skip
def test_structural_correlation_lowers_the_tier_with_reasons(held, symbol, correlated) -> None:
    exposure = assess_exposure(_sample([held]), "Srv", NOW)  # R4-D4-AC1/AC2
    c = correlation({"symbol": symbol}, exposure)
    assert c["correlated"] is correlated and c["tier"] == (1 if correlated else 0)
    if correlated:
        assert any(held in r for r in c["reasons"]) and "not rejected" in c["reasons"][-1]


def test_a_correlated_opportunity_ranks_below_an_uncorrelated_one() -> None:  # R4-D4-AC1
    better_but_correlated = _opp("a", net=3.0, tier=1)
    worse_but_free = _opp("b", net=2.1, symbol="USDJPY")
    assert [g["opportunity_ids"] for g in rank([better_but_correlated, worse_but_free])] == [
        ["b"],
        ["a"],
    ]


def test_unclassifiable_exposure_is_reported() -> None:
    exposure = assess_exposure(_sample(["XAUUSD", "US30"]), "Srv", NOW)
    assert exposure["status"] == "trusted"
    assert exposure["unclassified_symbols"] == ["US30", "XAUUSD"]
    assert correlation({"symbol": "EURUSD"}, exposure)["unclassified"]


def test_untrusted_exposure_cannot_assess_correlation() -> None:
    c = correlation({"symbol": "EURUSD"}, {"status": "untrusted"})
    assert c["tier"] == 0 and "not trusted" in c["reasons"][0]


@pytest.mark.parametrize(
    ("symbol", "legs"),
    [("EURUSDc", ("EUR", "USD")), ("eurusd", None), ("EUREUR", None), ("XAUUSD", None),
     ("US30", None), (None, None)],
)  # fmt: skip
def test_pair_legs_never_guesses(symbol, legs) -> None:
    assert pair_legs(symbol) == legs


def test_ranking_rule_covers_every_permutation_of_three_keys() -> None:
    opps = [_opp("a", net=2.5), _opp("b", net=2.5, gross=2.9, symbol="GBPUSD"),
            _opp("c", net=2.2, symbol="USDJPY")]  # fmt: skip
    results = {
        tuple(tuple(g["opportunity_ids"]) for g in rank(p)) for p in itertools.permutations(opps)
    }
    assert results == {(("b",), ("a",), ("c",))}
