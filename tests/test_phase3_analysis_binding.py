"""Phase 3 Gate9 (2026-12-04): market-analysis binding of every strategy result.

K1 as clarified by the user: a strategy result must be consistent with its contract **and**
belong to the exact market analysis and context in which Phase 4 evaluates it. Phase 4 binds
every result in the supplied suite to the analysis -- ``symbol``, ``timeframe`` and
``as_of_utc`` against the T6 result, ``market_context_ref.context_id`` against the suite's
``context_id`` -- with exact equality (the existing timestamp semantics: one canonical
serialisation). A mismatch, a missing or malformed field, or an analysis value that cannot be
verified is a defect and refuses every strategy before construction.

Each mismatch below is a *consistent* forgery where it can be: the candidate and its content id
are rebuilt for the wrong analysis, so the strategy-result contract (Gate8) accepts it and only
the binding rejects it.

Synthetic data and the fake broker only: no MT5, no orders, no production journal, no replay.
"""

from __future__ import annotations

import copy
from datetime import timedelta

import pytest
from risk_fixtures import (
    BUY_SYMBOLS,
    REAL_BUY,
    REAL_SELL,
    StubAnalysis,
    check_ids,
    envelope,
    evidence_time,
    pinned_fake,
    stack,
    synthetic_terms,
)
from t6_fixtures import trend_bars
from test_market_analysis import RETRIEVED, FakeLive, FixedClock, service
from test_phase3_closure import _authorised, _proposal, _refused
from test_phase3_result_integrity import OTHERS, _genuine, _phase4, _results, _scenario, _utc
from test_strategy_integration import authorisation
from test_window_validation import candle, snapshot

import johanna.intelligence.strategy_coordination as sc
from johanna.intelligence.analysis import strategy_interface as si
from johanna.intelligence.analysis.strategy_contract import STRATEGY_IDS
from johanna.intelligence.analysis.strategy_interface import (
    ANALYSIS_BINDING_FIELDS,
    analysis_binding_errors,
    result_integrity_errors,
)
from johanna.intelligence.strategy_coordination import coordinate

TC, BR, RR, LS = STRATEGY_IDS
AUTHORISING = "CANDIDATE_FOR_PHASE4_REVIEW"
DELETE = object()


def _binding(env: dict) -> dict:
    """The authoritative values Phase 4 binds to: the T6 result's symbol, timeframe and
    ``as_of_utc``, and the suite's ``context_id``."""
    result, suite = env["result"], env["strategies"]["suite"]
    return {
        "symbol": result["symbol"],
        "timeframe": result["timeframe"],
        "as_of_utc": result["as_of_utc"],
        "context_id": suite["context_id"],
    }


def _shift(as_of: str, hours: int) -> str:
    return (_utc(as_of) + timedelta(hours=hours)).isoformat().replace("+00:00", "Z")


def _forge(rec: dict, field: str, value) -> None:
    """Set one binding field of ``rec`` (``DELETE`` removes it) and keep the record consistent
    with its contract where the value allows: ``timestamps`` follows ``as_of_utc``, and a
    qualified record's candidate and content id are rebuilt for the forged value."""
    if field == "context_id":
        ref = rec.get("market_context_ref")
        if value is DELETE:
            ref.pop("context_id", None)
        elif value == "<malformed-reference>":
            rec["market_context_ref"] = "not-a-reference"
        else:
            rec["market_context_ref"] = {**ref, "context_id": value}
    elif value is DELETE:
        rec.pop(field, None)
    else:
        rec[field] = value
    if field == "as_of_utc" and isinstance(rec.get("timestamps"), dict):
        rec["timestamps"] = {**rec["timestamps"], "as_of_utc": rec.get("as_of_utc")}
    if rec.get("setup_status") == "qualified":
        try:
            rec["candidate"] = si._candidate(rec)
        except Exception:  # noqa: BLE001 - a missing field: the candidate stays as it was
            pass


# (field, case) -> value, or a function of the genuine value. "consistent" cases are strings a
# forger can rebuild a whole valid record around (the contract accepts the result).
CASES = {
    ("symbol", "another-symbol"): "GBPUSD",
    ("symbol", "lower-case"): "eurusd",
    ("symbol", "broker-symbol"): "EURUSDc",
    ("symbol", "missing"): DELETE,
    ("symbol", "none"): None,
    ("symbol", "number"): 5,
    ("timeframe", "another-timeframe"): "M15",
    ("timeframe", "higher-timeframe"): "H4",
    ("timeframe", "missing"): DELETE,
    ("timeframe", "none"): None,
    ("as_of_utc", "another-instant"): lambda v: _shift(v, -1),
    ("as_of_utc", "same-instant-other-serialisation"): lambda v: v.replace("Z", "+00:00"),
    ("as_of_utc", "missing"): DELETE,
    ("as_of_utc", "malformed"): "not-a-time",
    ("as_of_utc", "naive"): lambda v: v.replace("Z", ""),
    ("context_id", "foreign"): "0" * 64,
    ("context_id", "missing"): DELETE,
    ("context_id", "number"): 7,
    ("context_id", "malformed-reference"): "<malformed-reference>",
}
CONSISTENT = {
    ("symbol", "another-symbol"),
    ("symbol", "lower-case"),
    ("symbol", "broker-symbol"),
    ("timeframe", "another-timeframe"),
    ("timeframe", "higher-timeframe"),
    ("as_of_utc", "another-instant"),
    ("as_of_utc", "same-instant-other-serialisation"),
    ("context_id", "foreign"),
}
CASE_IDS = [f"{f}:{c}" for f, c in CASES]
LABEL = {"context_id": "market_context_ref.context_id"}


def _apply(rec: dict, key: tuple[str, str]) -> None:
    field, _ = key
    value = CASES[key]
    if callable(value):
        current = rec.get("as_of_utc") if field == "as_of_utc" else rec.get(field)
        value = value(current)
    _forge(rec, field, value)


def _assert_binding_names(errors: list[str], field: str) -> None:
    assert any(LABEL.get(field, field) in e and "analysis binding" in e for e in errors), errors


def _refused_before_construction(result: dict) -> str:
    """Refused, nothing built: returns the refusing check."""
    assert result["status"] == "REJECTED", check_ids(result)
    assert result["proposal"] is None and result["sizing"] is None and result["costs"] is None
    return authorisation(result).get("check") or check_ids(result)[0]


# ====================================================================== the binding itself
GENUINE_ENVS = {
    "REAL_BUY": lambda: REAL_BUY,
    "REAL_SELL": lambda: REAL_SELL,
    "envelope-bullish": lambda: envelope("bullish"),
    "envelope-bearish": lambda: envelope("bearish"),
    "envelope-usdjpy": lambda: envelope("bullish", symbol="USDJPY"),
    **{f"end-to-end-{sid}": (lambda s=sid: _genuine(s)[1]) for sid in OTHERS},
}


@pytest.mark.parametrize("name", GENUINE_ENVS)
def test_every_genuine_record_is_bound_to_its_analysis(name) -> None:
    env = GENUINE_ENVS[name]()
    for sid, rec in _results(env).items():
        assert analysis_binding_errors(rec, _binding(env)) == [], (sid, rec["setup_status"])
        assert result_integrity_errors(sid, rec) == []


def test_the_binding_fields_are_the_four_the_user_named() -> None:
    assert ANALYSIS_BINDING_FIELDS == ("symbol", "timeframe", "as_of_utc", "context_id")


@pytest.mark.parametrize(("sid", "key"), [(s, k) for s in STRATEGY_IDS for k in CASES],
                         ids=[f"{s}-{i}" for s in STRATEGY_IDS for i in CASE_IDS])  # fmt: skip
def test_each_mismatch_is_a_binding_error(sid, key) -> None:
    env, _ = _scenario(sid)
    rec = _results(env)[sid]
    _apply(rec, key)
    _assert_binding_names(analysis_binding_errors(rec, _binding(env)), key[0])
    if key in CONSISTENT:  # the forgery is valid on its own: only the binding reveals it
        assert result_integrity_errors(sid, rec) == []


@pytest.mark.parametrize("field", ANALYSIS_BINDING_FIELDS)
@pytest.mark.parametrize("bad", [None, "", 5, ["EURUSD"]], ids=["none", "empty", "int", "list"])
def test_an_unverifiable_analysis_value_fails_closed(field, bad) -> None:
    env = _genuine(BR)[1]
    rec = _results(env)[BR]
    binding = {**_binding(env), field: bad}
    errors = analysis_binding_errors(rec, binding)
    assert any("cannot be verified" in e and field in e for e in errors), errors


@pytest.mark.parametrize("bad", ["not-a-time", "2026-13-01T00:00:00Z", "2026-03-03T11:00:00"])
def test_a_malformed_analysis_timestamp_fails_closed_even_if_the_result_repeats_it(bad) -> None:
    env = _genuine(BR)[1]
    rec = {**_results(env)[BR], "as_of_utc": bad}
    errors = analysis_binding_errors(rec, {**_binding(env), "as_of_utc": bad})
    assert any("as_of_utc" in e and "cannot be verified" in e for e in errors), errors


GARBAGE = [None, 1, "x", [], {}, {"symbol": ("EURUSD",)}, {"market_context_ref": 5}]


@pytest.mark.parametrize("garbage", GARBAGE, ids=range(len(GARBAGE)))
def test_the_binding_never_raises_and_does_not_modify_its_inputs(garbage) -> None:
    binding = _binding(REAL_BUY)
    before, binding_before = copy.deepcopy(garbage), copy.deepcopy(binding)
    errors = analysis_binding_errors(garbage, binding)
    assert errors and all(isinstance(e, str) for e in errors)
    assert garbage == before and binding == binding_before
    assert analysis_binding_errors(_results(REAL_BUY)[TC], None)  # no binding: fails closed


def test_a_hostile_result_object_fails_closed() -> None:
    class Hostile(dict):
        def get(self, *_args, **_kwargs):
            raise RuntimeError("hostile")

    errors = analysis_binding_errors(Hostile(), _binding(REAL_BUY))
    assert errors == ["analysis binding: the result could not be verified (RuntimeError)"]


# ====================================================================== Phase 4
PHASE4_CASES = [(s, k) for s in STRATEGY_IDS for k in CASES]
PHASE4_IDS = [f"{s}-{i}" for s in STRATEGY_IDS for i in CASE_IDS]


@pytest.mark.parametrize(("sid", "key"), PHASE4_CASES, ids=PHASE4_IDS)
def test_phase4_refuses_a_result_from_another_analysis(sid, key) -> None:
    """In the requested strategy's own result; the supplied (genuine) coordination still claims
    a complete evaluation and authorises the candidate."""
    env, propose = _scenario(sid)
    supplied = env["strategies"]["coordination"]
    assert supplied["final"]["state"] == AUTHORISING and supplied["preferred"] == sid
    assert supplied["evaluation_integrity"]["complete"] is True
    _apply(_results(env)[sid], key)
    result = propose(env)
    check = _refused_before_construction(result)
    if key[0] == "as_of_utc" and sid != TC:
        # Phase 4's existing same-candle rule for the requested strategy refuses first
        assert check in ("strategy_candidate", "evaluation_integrity")
    else:
        auth = _refused(result, "evaluation_integrity")
        assert sid in auth["reason"] and "analysis binding" in auth["reason"]
        assert LABEL.get(key[0], key[0]) in auth["reason"]


@pytest.mark.parametrize(("sid", "key"), PHASE4_CASES, ids=PHASE4_IDS)
def test_phase4_refuses_when_another_strategys_result_is_from_another_analysis(sid, key) -> None:
    """The requested result is genuine and authorised; a different strategy's (non-qualified)
    result belongs to another analysis."""
    env, propose = _scenario(sid)
    victim = TC if sid != TC else BR
    assert _results(env)[victim]["setup_status"] != "qualified"
    _apply(_results(env)[victim], key)
    auth = _refused(propose(env), "evaluation_integrity")
    assert victim in auth["reason"] and "analysis binding" in auth["reason"]
    assert LABEL.get(key[0], key[0]) in auth["reason"]


# One consistent forgery per binding field, in a different strategy's result (so the binding is
# what refuses, for every strategy), under each kind of forged coordination evidence.
REPRESENTATIVE = [
    ("symbol", "another-symbol"),
    ("timeframe", "another-timeframe"),
    ("as_of_utc", "another-instant"),
    ("context_id", "foreign"),
]
VARIANT_CASES = [(s, k) for s in STRATEGY_IDS for k in REPRESENTATIVE]
VARIANT_IDS = [f"{s}-{f}:{c}" for s in STRATEGY_IDS for f, c in REPRESENTATIVE]


def _forged_victim(sid: str, key):
    env, propose = _scenario(sid)
    victim = TC if sid != TC else BR
    _apply(_results(env)[victim], key)
    return env, propose, victim


@pytest.mark.parametrize(("sid", "key"), VARIANT_CASES, ids=VARIANT_IDS)
def test_phase4_refuses_with_a_regenerated_coordination(sid, key) -> None:
    env, propose, victim = _forged_victim(sid, key)
    regenerated = coordinate(env["strategies"]["suite"])
    assert regenerated["final"]["state"] == AUTHORISING and regenerated["preferred"] == sid
    assert regenerated["evaluation_integrity"]["complete"] is True
    env["strategies"]["coordination"] = regenerated
    assert victim in _refused(propose(env), "evaluation_integrity")["reason"]


@pytest.mark.parametrize(("sid", "key"), VARIANT_CASES, ids=VARIANT_IDS)
def test_phase4_refuses_with_an_altered_integrity_block(sid, key) -> None:
    env, propose, victim = _forged_victim(sid, key)
    block = env["strategies"]["coordination"]
    block["evaluation_integrity"] = {"complete": True, "defects": [], "input_unavailable": []}
    block["final"] = {"state": AUTHORISING, "reasons": [f"preferred: {sid}"]}
    block["preferred"] = sid
    assert victim in _refused(propose(env), "evaluation_integrity")["reason"]


@pytest.mark.parametrize(("sid", "key"), VARIANT_CASES, ids=VARIANT_IDS)
def test_phase4_refuses_with_a_monkeypatched_coordinator(sid, key, monkeypatch) -> None:
    env, propose, victim = _forged_victim(sid, key)
    genuine = copy.deepcopy(env["strategies"]["coordination"])
    monkeypatch.setattr(sc, "coordinate", lambda suite, *a, **k: copy.deepcopy(genuine))
    assert victim in _refused(propose(env), "evaluation_integrity")["reason"]


@pytest.mark.parametrize("sid", OTHERS)
def test_a_wholly_consistent_result_from_another_analysis_is_refused(sid) -> None:
    """A genuine qualified result of the same strategy from a *different* analysis (its own
    context id), consistently re-labelled to this analysis's symbol, timeframe and candle: the
    contract accepts it; the context-id binding refuses it."""
    from risk_fixtures import bind_record

    ctx, env, _, _ = _genuine(sid)
    donor = copy.deepcopy(_results(_genuine(sid)[1])[sid])
    donor["market_context_ref"] = {**donor["market_context_ref"], "context_id": "f" * 64}
    bind_record(donor, as_of_utc=env["result"]["as_of_utc"], symbol="EURUSD", timeframe="H1")
    donor["candidate"] = si._candidate(donor)  # rebuilt around the donor's own context id
    assert result_integrity_errors(sid, donor) == []
    _results(env)[sid] = donor
    env["strategies"]["coordination"] = coordinate(env["strategies"]["suite"])
    auth = _refused(_phase4(env, sid, ctx), "evaluation_integrity")
    assert "market_context_ref.context_id" in auth["reason"]


# ====================================================================== legitimate controls
@pytest.mark.parametrize("sid", STRATEGY_IDS)
def test_control_phase4_binds_every_genuine_result_and_constructs(sid, monkeypatch) -> None:
    """The genuine authorised path for each strategy: Phase 4's binding is observed running on
    all four results with no error, and the proposal is constructed."""
    env, propose = _scenario(sid)
    observed: list[tuple[str, list[str]]] = []
    real = si.analysis_binding_errors

    def spy(record, binding):
        errors = real(record, binding)
        observed.append((record.get("strategy_id"), list(errors)))
        return errors

    monkeypatch.setattr(si, "analysis_binding_errors", spy)
    result = propose(env)
    assert result["status"] == "APPROVED_FOR_MANUAL_REVIEW", check_ids(result)
    assert sorted(observed) == sorted((s, []) for s in STRATEGY_IDS)


@pytest.mark.parametrize("symbol", ["GBPUSD", "USDJPY"])
def test_control_a_correctly_bound_analysis_for_another_symbol_still_constructs(symbol) -> None:
    """Binding is to the analysis, not to EURUSD: a re-labelled envelope whose records are bound
    to it passes (the fixtures' existing GBPUSD / USDJPY paths)."""
    env = envelope("bullish", symbol=symbol)
    for sid, rec in _results(env).items():
        assert rec["symbol"] == symbol and analysis_binding_errors(rec, _binding(env)) == [], sid


def test_control_an_unavailable_context_is_refused_before_the_scan_as_before() -> None:
    """A genuine provisional (R2) analysis: the context is unavailable, so its results record no
    symbol, timeframe or time and their binding cannot be verified (fail closed). Phase 4 never
    reaches the scan for such an analysis: trend continuation is refused by the T6 decision and
    the other strategies by their own not-evaluable status -- the same refusals as before."""
    bars = trend_bars()
    last = bars[-1]
    prov = [*bars[:-1], candle(last["t"], o=last["o"], h=last["h"], low=last["l"], c=last["c"],
                               closure="clock_only")]  # fmt: skip
    live = FakeLive(lambda s, t, c, n: snapshot(prov))
    env = service(live, FixedClock(RETRIEVED + timedelta(seconds=0.8))).analyse("EURUSD", "H1")
    assert env["result"]["decision"]["rule"] == "R2"
    assert env["strategies"]["suite"]["context_available"] is False
    for rec in _results(env).values():
        assert rec["setup_status"] == "not_evaluable"
        assert analysis_binding_errors(rec, _binding(env))  # unverifiable: fails closed
    at = _utc(env["result"]["evaluated_at_utc"]) + timedelta(seconds=1)
    for sid, expected in ((TC, "t6_candidate"), (BR, "strategy_candidate"),
                          (RR, "strategy_candidate"), (LS, "strategy_candidate")):  # fmt: skip
        _, _, risk = stack(pinned_fake(BUY_SYMBOLS, at=at), StubAnalysis(env),
                           costs=synthetic_terms(when=evidence_time(at)),
                           clock=FixedClock(at))  # fmt: skip
        result = risk.proposal("EURUSD", "H1", sid)
        assert _refused_before_construction(result) == expected, check_ids(result)
        assert "evaluation_integrity" not in check_ids(result)


def test_control_the_existing_tc_proposal_path_is_unchanged() -> None:
    result = _proposal(_authorised(TC), TC)
    assert result["status"] == "APPROVED_FOR_MANUAL_REVIEW", check_ids(result)
