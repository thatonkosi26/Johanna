"""Phase 7: simultaneous allocation (``johanna.risk_allocation``) -- deterministic, idempotent,
lower-only, all-or-none for ties. Synthetic fixtures only; RE results come from the real engine
over FakeMT5 and are then re-labelled per member (allocation reads only the fields it needs)."""

from __future__ import annotations

import copy
import itertools
from datetime import UTC, datetime

import pytest
from r45_fixtures import AT, M15, StubCalendar, build, buy
from risk_fixtures import BUY_SYMBOLS, pinned_fake, propose

from johanna.risk.risk_allocation import allocate
from johanna.risk.risk_engine import APPROVED, REJECTED, UNVERIFIED, RiskPolicy

SERVER = "Exness-MT5Trial9"
NOW = datetime(2026, 11, 18, 12, 0, 30, tzinfo=UTC)
_BASE: dict = {}


def base_re() -> dict:
    if not _BASE:
        result = propose()
        assert result["status"] == APPROVED
        _BASE.update(result)
    return copy.deepcopy(_BASE)


def member(symbol: str, *, side="BUY", risk=4.0, margin=0.6, net=2.5, gross=2.6, tf="M15"):
    re = base_re()
    re.update(symbol=symbol, broker_symbol=f"{symbol}c", direction=side)
    re["sizing"].update(final_loss=risk, estimated_loss=risk)
    re["margin"].update(estimated=margin)
    re["net_reward_risk"]["value"] = net
    re["gross_reward_risk"] = gross
    return {"symbol": symbol, "timeframe": tf, "status": "complete", "re": re, "cautions": []}


def sample(positions=(), orders=(), *, at=NOW, server=SERVER) -> dict:
    return {
        "status": "available",
        "identity": {"server": server},
        "sampled_at_utc": at.isoformat().replace("+00:00", "Z"),
        "value": {"positions": list(positions), "orders": list(orders)},
    }


def rho(value: float):
    def correlate(a, b):
        return {
            "status": "estimated",
            "rho": value,
            "ci_low": value - 0.02,
            "ci_high": value + 0.02,
        }

    return correlate


def verdicts(members) -> dict:
    return {(m["symbol"], m["timeframe"]): m["re"]["status"] for m in members}


def outcome(members, symbol) -> dict:
    m = next(m for m in members if m["symbol"] == symbol)
    return m["re"]["allocation"]


# ---------------------------------------------------------------- SA-1 basic acceptance
def test_proposals_that_fit_together_are_all_allocated() -> None:
    ms = [member("EURUSD", net=2.5), member("GBPUSD", net=2.4)]
    out, summary = allocate(ms, sample(), SERVER, NOW, correlate=rho(0.9))
    assert summary["status"] == "evaluated" and summary["reason"].startswith("2 of 2")
    assert set(verdicts(out).values()) == {APPROVED}
    assert all(m["re"]["validations"]["allocation"]["status"] == "passed" for m in out)


def test_the_lower_ranked_proposal_breaching_the_currency_limit_is_rejected() -> None:  # SA-2
    ms = [
        member("EURUSD", net=2.6, risk=4.9),
        member("GBPUSD", net=2.5, risk=4.9),
        member("AUDUSD", net=2.4, risk=4.9),
        member("NZDUSD", net=2.3, risk=4.9),  # short USD 19.6 > 15
    ]
    out, summary = allocate(ms, sample(), SERVER, NOW, correlate=rho(0.1))
    v = {m["symbol"]: m["re"]["status"] for m in out}
    assert v == {"EURUSD": APPROVED, "GBPUSD": APPROVED, "AUDUSD": APPROVED, "NZDUSD": REJECTED}
    alloc = outcome(out, "NZDUSD")
    assert alloc["outcome"] == "rejected" and "short USD" in alloc["reason"]
    rejected = next(m for m in out if m["symbol"] == "NZDUSD")["re"]
    assert rejected["categories"]["rejection_reasons"] == ["ALLOCATION"]
    assert [g["outcome"] for g in summary["groups"]] == ["allocated"] * 3 + ["rejected"]


def test_daily_limit_is_checked_on_the_combined_risk() -> None:  # SA-3
    ms = [member("EURUSD", net=2.6, risk=4.9), member("USDJPY", side="SELL", net=2.5, risk=4.9)]
    for m in ms:
        m["re"]["daily_risk"].update(used=12.0)
    out, _ = allocate(ms, sample(), SERVER, NOW, correlate=rho(-0.2))
    v = {m["symbol"]: m["re"]["status"] for m in out}
    assert v == {"EURUSD": APPROVED, "USDJPY": REJECTED}
    assert "daily risk" in outcome(out, "USDJPY")["reason"]


def test_combined_margin_breach_is_rejected() -> None:
    ms = [member("EURUSD", net=2.6, margin=600.0), member("USDJPY", side="SELL", margin=600.0)]
    out, _ = allocate(ms, sample(), SERVER, NOW, correlate=rho(-0.2))
    assert outcome(out, "USDJPY")["outcome"] == "rejected"
    assert "free margin" in outcome(out, "USDJPY")["reason"]


def test_open_position_limit_counts_existing_exposure() -> None:
    existing = [
        {"symbol": "USDJPYc", "side": "buy", "risk_to_stop": {"status": "verified", "amount": 0.1}}
    ] * 3
    ms = [member("EURUSD", net=2.6), member("GBPUSD", net=2.5)]
    for m in ms:
        m["re"]["daily_risk"].update(
            positions=3, pending_orders=0, open_position_risk=0.3, pending_order_risk=0.0
        )
    out, _ = allocate(ms, sample(existing), SERVER, NOW, correlate=rho(0.1))
    assert outcome(out, "EURUSD")["outcome"] == "allocated"
    assert outcome(out, "GBPUSD")["outcome"] == "rejected"
    assert "exceeds the limit of 4" in outcome(out, "GBPUSD")["reason"]


# ---------------------------------------------------------------- SA-4 ties and determinism
def test_a_tied_group_is_decided_all_or_none() -> None:
    ms = [member("EURUSD", risk=8.0), member("GBPUSD", risk=8.0)]  # equal keys; USD 16 > 15
    out, summary = allocate(ms, sample(), SERVER, NOW, correlate=rho(0.1))
    assert set(verdicts(out).values()) == {REJECTED}  # never one picked arbitrarily
    assert (
        summary["groups"][0]["tied"] is True and "tied group of 2" in summary["groups"][0]["reason"]
    )


def test_allocation_is_permutation_invariant_and_idempotent() -> None:  # SA-5
    ms = [
        member("EURUSD", net=2.6, risk=4.9),
        member("GBPUSD", net=2.5, risk=4.9),
        member("AUDUSD", net=2.4, risk=4.9),
        member("NZDUSD", net=2.3, risk=4.9),
    ]
    reference = None
    for order in itertools.permutations(ms):
        snapshot = copy.deepcopy(list(order))
        out, summary = allocate(list(order), sample(), SERVER, NOW, correlate=rho(0.1))
        assert list(order) == snapshot  # inputs never modified
        result = (verdicts(out), summary["groups"])
        reference = reference or result
        assert result == reference
    again, _ = allocate(ms, sample(), SERVER, NOW, correlate=rho(0.1))
    assert verdicts(again) == reference[0]


# ---------------------------------------------------------------- SA-6 fail-closed inputs
def test_unknown_correlation_that_could_breach_is_unverified() -> None:
    ms = [member("EURUSD", net=2.6, risk=8.0), member("USDJPY", net=2.5, risk=8.0)]
    out, _ = allocate(ms, sample(), SERVER, NOW, correlate=None)
    assert outcome(out, "EURUSD")["outcome"] == "allocated"
    usdjpy = next(m for m in out if m["symbol"] == "USDJPY")["re"]
    assert usdjpy["status"] == UNVERIFIED and usdjpy["allocation"]["category"] == "CORRELATION"
    known, _ = allocate(ms, sample(), SERVER, NOW, correlate=rho(0.1))
    assert set(verdicts(known).values()) == {APPROVED}


def test_server_mismatch_leaves_every_candidate_unverified() -> None:
    ms = [member("EURUSD"), member("GBPUSD", net=2.4)]
    out, summary = allocate(ms, sample(server="Other"), "Other", NOW, correlate=rho(0.1))
    assert summary["status"] == "unverified" and set(verdicts(out).values()) == {UNVERIFIED}
    assert out[0]["re"]["allocation"]["category"] == "INPUT_UNAVAILABLE"


def test_untrusted_exposure_is_not_evaluated_and_changes_nothing() -> None:
    ms = [member("EURUSD")]
    stale = sample(at=datetime(2026, 11, 18, 11, 0, tzinfo=UTC))
    out, summary = allocate(ms, stale, SERVER, NOW, correlate=rho(0.1))
    assert summary["status"] == "not_evaluated" and "WAIT" in summary["reason"]
    assert out[0]["re"] == ms[0]["re"]  # the resolver's WAIT applies; nothing allocated


def test_research_timeframes_are_never_allocated() -> None:
    ms = [member("EURUSD", tf="H1"), member("GBPUSD", tf="D1")]
    out, summary = allocate(ms, sample(), SERVER, NOW, correlate=rho(0.1))
    assert summary["status"] == "no_candidates"
    assert all("allocation" not in m["re"] or m["re"]["allocation"] is None for m in out)


def test_custom_policy_limits_are_respected() -> None:
    ms = [member("EURUSD", net=2.6), member("GBPUSD", net=2.5)]
    policy = RiskPolicy(max_open_positions=1)
    out, summary = allocate(ms, sample(), SERVER, NOW, policy=policy, correlate=rho(0.1))
    assert summary["limits"]["max_open_positions"] == 1
    assert outcome(out, "GBPUSD")["outcome"] == "rejected"


# ---------------------------------------------------------------- integration with the cycle
def test_the_decision_cycle_reports_allocation() -> None:
    out = build({("EURUSD", "M15"): buy("M15")})[0].run(M15)
    allocation = out["opportunity_set"]["allocation"]
    assert allocation["status"] == "evaluated", allocation
    assert allocation["groups"][0]["outcome"] == "allocated"
    assert out["final_decision"]["state"] == "REVIEW_MANUAL"


def test_the_cycle_keeps_wait_when_exposure_is_untrusted() -> None:
    fake = pinned_fake(copy.deepcopy(BUY_SYMBOLS), at=AT)
    service, _, _ = build({("EURUSD", "M15"): buy("M15")}, fake=fake, calendar=StubCalendar())
    service._exposure = lambda: ({"status": "unavailable", "reason": "test"}, SERVER)
    out = service.run(M15)
    assert out["opportunity_set"]["allocation"]["status"] == "not_evaluated"
    assert out["final_decision"]["state"] == "WAIT"


@pytest.mark.parametrize("value", [None, {"status": "insufficient"}, {"status": "estimated"}])
def test_malformed_estimates_are_unknown(value) -> None:
    ms = [member("EURUSD", net=2.6, risk=8.0), member("USDJPY", net=2.5, risk=8.0)]
    out, _ = allocate(ms, sample(), SERVER, NOW, correlate=lambda a, b: value)
    assert outcome(out, "USDJPY")["outcome"] == "unverified"


# ---------------------------------------------------------------- independent review corrections
def test_review_m1_unbounded_open_exposure_rejects_every_candidate() -> None:
    unbounded = {"symbol": "EURJPYc", "side": "buy", "risk_to_stop": {"status": "unbounded"}}
    ms = [member("EURUSD")]
    ms[0]["re"]["daily_risk"].update(positions=1, pending_orders=0)
    out, _ = allocate(ms, sample([unbounded]), SERVER, NOW, correlate=rho(0.1))
    assert out[0]["re"]["status"] == REJECTED
    assert "unbounded" in outcome(out, "EURUSD")["reason"]


def test_review_m1_unverified_or_changed_open_risk_is_unverified() -> None:
    unknown = {"symbol": "EURJPYc", "side": "buy", "risk_to_stop": {"status": "unverified"}}
    ms = [member("EURUSD")]
    ms[0]["re"]["daily_risk"].update(positions=1, pending_orders=0)
    out, _ = allocate(ms, sample([unknown]), SERVER, NOW, correlate=rho(0.1))
    assert out[0]["re"]["status"] == UNVERIFIED
    changed = {"symbol": "EURJPYc", "side": "buy",
               "risk_to_stop": {"status": "verified", "amount": 7.0}}  # fmt: skip
    out, _ = allocate(ms, sample([changed]), SERVER, NOW, correlate=rho(0.1))
    assert out[0]["re"]["status"] == UNVERIFIED  # RE read 0 open risk; the sample has 7
    assert "differs from the cycle's exposure sample" in outcome(out, "EURUSD")["reason"]


def test_review_m2_an_unrelated_currency_breach_does_not_reject() -> None:
    gbp = {
        "symbol": "GBPJPYc",
        "side": "buy",
        "risk_to_stop": {"status": "verified", "amount": 16.0},
    }
    ms = [member("EURUSD")]
    ms[0]["re"]["daily_risk"].update(
        positions=1, pending_orders=0, open_position_risk=16.0, pending_order_risk=0.0, used=16.0
    )
    out, _ = allocate(ms, sample([gbp]), SERVER, NOW, correlate=rho(0.1))
    assert outcome(out, "EURUSD")["outcome"] == "allocated"


def test_review_l4_reason_text_is_permutation_invariant() -> None:
    a, b = member("EURUSD", risk=9.0), member("GBPJPY", risk=9.0)
    first = allocate([a, b], sample(), SERVER, NOW, correlate=rho(0.9))[1]
    second = allocate([b, a], sample(), SERVER, NOW, correlate=rho(0.9))[1]
    assert first == second


def test_review_l7_a_proposal_sized_exactly_to_the_limit_is_not_rejected_on_rounding() -> None:
    ms = [member("EURUSD", risk=5.0)]
    ms[0]["re"]["daily_risk"].update(used=15.004, limit=20.0)
    out, _ = allocate(ms, sample(), SERVER, NOW, correlate=rho(0.1))
    assert outcome(out, "EURUSD")["outcome"] == "allocated"
