"""G9R-I1 (later hardening of Gate9): Phase 4 binds the analysis to the request.

Gate9 (2026-12-04) binds every strategy result to the T6 result it is filed in. The Gate9
independent review recorded a residual gap, G9R-I1: Phase 4 never compared the analysis's own
``symbol`` and ``timeframe`` with the requested ones. ``RiskService.proposal`` asks the analysis
service for exactly the requested market, but ``RiskService.assess`` (the shadow and decision
cycles) receives an analysis from its caller, so an internally consistent analysis of another
market could be constructed under the requested one.

Phase 4 now refuses construction (check ``analysis_identity``, area ``data``) unless the
envelope's **and** the T6 result's ``symbol`` and ``timeframe`` equal the requested internal pair
and timeframe exactly. A contradiction is ``failed``; a missing or malformed identity cannot be
verified and is ``unverified`` (fail closed). A request whose own timeframe has no candle length
is still refused first by ``analysis_timeframe`` (``test_m15``).

Each forgery below is consistent with Gate8/Gate9: the suite and every strategy record are
re-bound to the forged market, so only the new identity check can reject it. A mutation test
shows that without the check the forged analysis reaches APPROVED.

Synthetic data and the fake broker only: no MT5, no orders, no production journal.
"""

from __future__ import annotations

import pytest
from risk_fixtures import (
    BUY_LEVEL,
    StubAnalysis,
    bind_record,
    check_ids,
    envelope,
    make_fake,
    propose,
    stack,
)

from johanna.intelligence.analysis.strategy_contract import STRATEGY_IDS
from johanna.risk import risk_engine
from johanna.risk.risk_engine import APPROVED

TC, BR, RR, LS = STRATEGY_IDS
DELETE = object()


def _relabel(env: dict, *, symbol: str | None = None, timeframe: str | None = None) -> dict:
    """Re-label a genuine envelope as an internally consistent analysis of another market: the
    envelope, the T6 result, the suite and every strategy record (Gate8/Gate9 accept it)."""
    result = env["result"]
    suite = env["strategies"]["suite"]
    for holder in (env, result, suite):
        if symbol is not None:
            holder["symbol"] = symbol
        if timeframe is not None and "timeframe" in holder:
            holder["timeframe"] = timeframe
    for record in suite["results"].values():
        bind_record(record, as_of_utc=result["as_of_utc"], symbol=symbol, timeframe=timeframe)
    return env


def _set(holder: dict, name: str, value) -> None:
    if value is DELETE:
        holder.pop(name, None)
    else:
        holder[name] = value


def _remove_identity_check(monkeypatch) -> None:
    """The mutation: G9R-I1 removed entirely (the blocking check and the setup withholding)."""
    monkeypatch.setattr(risk_engine, "_analysis_identity_blocks", lambda *a, **k: False)
    monkeypatch.setattr(risk_engine, "_identity_findings", lambda *a, **k: ([], []))


def _identity_checks(out: dict) -> list[dict]:
    return [
        check
        for check in out["validations"]["data"]["checks"]
        if check["id"] == "analysis_identity"
    ]


def _assess(env: dict, symbol: str = "EURUSD", timeframe: str = "H1", strategy_id: str = TC):
    """The caller-supplied-analysis path (shadow / decision cycle)."""
    _, _, risk = stack(make_fake(), StubAnalysis(None))
    return risk.assess(symbol, timeframe, env, strategy_id=strategy_id)


# ------------------------------------------------------------------- the genuine path
def test_the_requested_analysis_passes_the_identity_check() -> None:
    out = propose()
    checks = _identity_checks(out)
    assert [c["outcome"] for c in checks] == ["passed"]
    assert checks[0]["detail"] == "analysis is for the requested EURUSD H1"
    assert out["status"] == APPROVED


def test_a_broker_symbol_request_binds_to_its_pair() -> None:
    """``EURUSDc`` resolves to the pair ``EURUSD``: the analysis is bound to the pair."""
    out = propose(symbol="EURUSDc")
    assert [c["outcome"] for c in _identity_checks(out)] == ["passed"]
    assert out["status"] == APPROVED


# ------------------------------------------------------- consistent foreign analyses
@pytest.mark.parametrize(
    ("relabel", "fragment"),
    [
        ({"symbol": "GBPUSD"}, "symbol 'GBPUSD' (requested 'EURUSD')"),
        ({"timeframe": "H4"}, "timeframe 'H4' (requested 'H1')"),
        ({"symbol": "GBPUSD", "timeframe": "M15"}, "timeframe 'M15' (requested 'H1')"),
    ],
)
def test_a_consistent_analysis_of_another_market_is_refused(relabel, fragment) -> None:
    env = _relabel(envelope(level=BUY_LEVEL), **relabel)
    out = propose(env=env)
    assert out["status"] == "REJECTED"
    assert check_ids(out) == ["analysis_identity"]
    reason = out["rejection_reasons"][0]
    assert reason["category"] == "INPUT_UNAVAILABLE"
    assert "the analysis is not for the requested market" in reason["reason"]
    assert fragment in reason["reason"]
    # refused before coordination, construction and sizing
    assert "strategy_authorisation" not in out
    assert out["proposal"] is None and out["sizing"] is None
    # review F1: no evidence from the foreign analysis is recorded under the requested market
    assert out.get("setup") is None


def test_without_the_check_the_foreign_analysis_would_be_approved(monkeypatch) -> None:
    """Mutation evidence that the gap was real: Gate8/Gate9 accept the consistent forgery, so
    the identity check is the only barrier."""
    _remove_identity_check(monkeypatch)
    out = propose(env=_relabel(envelope(level=BUY_LEVEL), symbol="GBPUSD"))
    assert out["status"] == APPROVED


def test_without_the_check_a_timeframe_only_forgery_would_be_approved(monkeypatch) -> None:
    """Review F4: mutation evidence for a forgery that relabels only the timeframe."""
    env = _relabel(envelope(level=BUY_LEVEL), timeframe="H4")
    assert propose(env=env)["status"] == "REJECTED"
    _remove_identity_check(monkeypatch)
    assert propose(env=env)["status"] == APPROVED


def test_without_the_check_assess_would_not_refuse_the_foreign_analysis(monkeypatch) -> None:
    """Review F4: mutation evidence on the assess path, for every strategy. Without the check
    no strategy reports an analysis_identity refusal (each then falls to its own rules)."""
    env = _relabel(envelope(level=BUY_LEVEL), symbol="USDJPY")
    _remove_identity_check(monkeypatch)
    for strategy_id in STRATEGY_IDS:
        assert "analysis_identity" not in check_ids(_assess(env, strategy_id=strategy_id))


@pytest.mark.parametrize("value", [" EURUSD", "EURUSD ", "eurusd"])
def test_whitespace_or_case_variants_are_not_normalised(value) -> None:
    """Review F4: the comparison is exact; a padded or lower-case label is a contradiction."""
    out = propose(env=_relabel(envelope(level=BUY_LEVEL), symbol=value))
    assert out["status"] == "REJECTED"
    assert check_ids(out) == ["analysis_identity"]


@pytest.mark.parametrize("strategy_id", list(STRATEGY_IDS))
def test_assess_refuses_a_supplied_analysis_of_another_pair_for_every_strategy(
    strategy_id,
) -> None:
    env = _relabel(envelope(level=BUY_LEVEL), symbol="USDJPY")
    out = _assess(env, strategy_id=strategy_id)
    assert out["status"] == "REJECTED"
    assert check_ids(out) == ["analysis_identity"]


def test_assess_accepts_the_matching_supplied_analysis() -> None:
    out = _assess(envelope(level=BUY_LEVEL))
    assert [c["outcome"] for c in _identity_checks(out)] == ["passed"]
    assert "analysis_identity" not in check_ids(out)


# ------------------------------------------------- inconsistent or partial identities
@pytest.mark.parametrize("where", ["envelope", "result"])
@pytest.mark.parametrize(("name", "value"), [("symbol", "GBPUSD"), ("timeframe", "D1")])
def test_a_single_contradicting_identity_field_is_refused(where, name, value) -> None:
    env = envelope(level=BUY_LEVEL)
    _set(env if where == "envelope" else env["result"], name, value)
    out = propose(env=env)
    assert out["status"] == "REJECTED"
    assert check_ids(out) == ["analysis_identity"]
    label = "envelope" if where == "envelope" else "T6 result"
    assert f"{label} {name} {value!r}" in out["rejection_reasons"][0]["reason"]


def test_identity_comparison_is_exact() -> None:
    """No case folding: the requested pair is the service's resolved, canonical pair."""
    env = envelope(level=BUY_LEVEL)
    env["symbol"] = env["result"]["symbol"] = "eurusd"
    out = propose(env=env)
    assert out["status"] == "REJECTED"
    assert check_ids(out) == ["analysis_identity"]


@pytest.mark.parametrize("where", ["envelope", "result"])
@pytest.mark.parametrize("name", ["symbol", "timeframe"])
@pytest.mark.parametrize("value", [DELETE, None, "", 15, ["EURUSD"]])
def test_a_missing_or_malformed_identity_is_unverified(where, name, value) -> None:
    env = envelope(level=BUY_LEVEL)
    _set(env if where == "envelope" else env["result"], name, value)
    out = propose(env=env)
    assert out["status"] == "UNVERIFIED"
    assert check_ids(out, "unverified") == ["analysis_identity"]
    assert check_ids(out) == []
    label = "envelope" if where == "envelope" else "T6 result"
    assert f"missing: {label} {name}" in out["unverified"][0]["reason"]


def test_a_contradiction_outranks_a_missing_field() -> None:
    """Both present: the definite contradiction is reported (failed), not the unknown."""
    env = envelope(level=BUY_LEVEL)
    env.pop("timeframe")
    env["result"]["symbol"] = "GBPUSD"
    out = propose(env=env)
    assert out["status"] == "REJECTED"
    assert check_ids(out) == ["analysis_identity"]
    assert check_ids(out, "unverified") == []


def test_an_unavailable_analysis_is_still_reported_as_unavailable() -> None:
    """The identity check runs only on an analysis that exists."""
    _, _, risk = stack(make_fake(), StubAnalysis(error=RuntimeError("down")))
    out = risk.proposal("EURUSD", "H1")
    assert "analysis_identity" not in check_ids(out, "unverified") + check_ids(out)
    assert "analysis" in check_ids(out, "unverified")


# ====================================================================== F3 consistency (2026-12-09)
def test_an_envelope_snapshot_other_than_the_analysed_one_is_refused() -> None:
    env = envelope(level=BUY_LEVEL)
    env["snapshot"]["snapshot_id"] = "snap-other"
    out = propose(env=env)
    assert out["status"] == "REJECTED" and check_ids(out) == ["analysis_identity"]
    assert "is not the analysed snapshot" in out["rejection_reasons"][0]["reason"]
    assert out.get("setup") is None  # no displayed snapshot from either source


def test_a_foreign_broker_symbol_in_the_t6_result_is_refused() -> None:
    env = envelope(level=BUY_LEVEL)
    env["result"]["broker_symbol"] = "GBPUSDc"
    out = propose(env=env)
    assert out["status"] == "REJECTED" and check_ids(out) == ["analysis_identity"]
    assert "broker symbol 'GBPUSDc'" in out["rejection_reasons"][0]["reason"]


def test_absent_snapshot_and_broker_identities_are_not_compared() -> None:
    env = envelope(level=BUY_LEVEL)
    env["snapshot"].pop("snapshot_id", None)
    env["result"].pop("broker_symbol", None)
    out = propose(env=env)
    assert "analysis_identity" not in check_ids(out)
    assert [c["outcome"] for c in _identity_checks(out)] == ["passed"]


def test_the_genuine_snapshot_and_broker_identities_pass() -> None:
    env = envelope(level=BUY_LEVEL)
    assert env["snapshot"]["snapshot_id"] == env["result"]["inputs"]["snapshot_id"]
    assert env["result"]["broker_symbol"] == "EURUSDc"
    assert propose(env=env)["status"] == APPROVED


def test_a_stale_foreign_analysis_carries_no_setup_evidence() -> None:
    """Final review G9R-1: freshness refuses first, but the foreign analysis's direction,
    snapshot and T6 outcome are withheld on that path too (F1 holds on every refusal)."""
    env = _relabel(envelope(level=BUY_LEVEL), symbol="GBPUSD")
    env["result"]["evaluated_at_utc"] = "2000-01-01T00:00:00Z"
    out = propose(env=env)
    assert out["status"] != APPROVED
    assert out.get("setup") is None


def test_a_stale_own_analysis_keeps_its_setup_evidence() -> None:
    env = envelope(level=BUY_LEVEL)
    env["result"]["evaluated_at_utc"] = "2000-01-01T00:00:00Z"
    out = propose(env=env)
    assert out["status"] != APPROVED
    assert out["setup"]["direction"] == "bullish"  # unchanged behaviour for its own market
