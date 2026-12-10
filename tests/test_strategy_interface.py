"""Shared strategy interface (roadmap Day 2): registry, identifiers and versions, the typed
candidate contract and its validation, for all four strategies.

Synthetic data only (``strategy_fixtures`` and the T6 synthetic pipeline). These tests show the
interface enforces its contract; they say nothing about trading effectiveness.
"""

from __future__ import annotations

import copy
import dataclasses
import json
from dataclasses import replace
from types import MappingProxyType

import pytest
from strategy_fixtures import (
    HIGHER_RESISTANCE,
    RESISTANCE,
    SUPPORT_BELOW,
    breakout_spec,
    context,
    sweep_spec,
)
from t6_fixtures import trend_bars
from test_strategies import BANNED, ctx_br, ctx_ls, ctx_rr, suite_for

from johanna.intelligence.analysis import (
    strategy_breakout,
    strategy_range,
    strategy_sweep,
    strategy_trend,
)
from johanna.intelligence.analysis import strategy_interface as si
from johanna.intelligence.analysis.decision import (
    capture_analysis,
    evaluate_market_snapshot_with_validation,
)
from johanna.intelligence.analysis.strategy_context import build_context, unavailable
from johanna.intelligence.analysis.strategy_contract import (
    STRATEGY_IDS,
    ContractError,
    UnknownStrategyError,
    result,
)
from johanna.intelligence.analysis.strategy_params import (
    DEFAULT_STRATEGY_PARAMETERS,
    StrategyParameters,
)
from johanna.intelligence.strategy_coordination import coordinate

MODULES = {
    "trend_continuation": strategy_trend,
    "breakout_retest": strategy_breakout,
    "range_reversal": strategy_range,
    "liquidity_sweep_reversal": strategy_sweep,
}
NO_T6 = si.EvaluationInputs(t6_result={})


def run(strategy_id, ctx, inputs=NO_T6):
    return si.evaluate_strategy(strategy_id, ctx, inputs)


@pytest.fixture(scope="module")
def live():
    """The T6 synthetic pipeline: its result, the shared context and the interface inputs."""
    from test_window_validation import snapshot  # noqa: PLC0415

    with capture_analysis() as cap:
        from t6_fixtures import FRESH  # noqa: PLC0415

        evaluated = evaluate_market_snapshot_with_validation(
            snapshot(trend_bars()), analysed_at=FRESH
        )
    t6 = evaluated["result"]
    ctx = build_context(t6, cap.get("t6"), cap.get("analysis"))
    return t6, ctx, si.EvaluationInputs(t6_result=t6)


# ================================================================ registry and identity
def test_registry_holds_the_four_independent_strategies_in_the_documented_order() -> None:
    assert tuple(si.REGISTRY) == STRATEGY_IDS
    for sid, module in MODULES.items():
        s = si.spec(sid)
        assert s.strategy_id == module.STRATEGY_ID == sid
        assert s.version == module.STRATEGY_VERSION
        assert s.parameter_set == module.PARAMETER_SET
        assert s.strategy_ref == f"{sid}@v{module.STRATEGY_VERSION}"
    assert len({s.tag for s in si.REGISTRY.values()}) == 4
    json.dumps(si.describe_registry())  # JSON-safe


def test_registry_is_read_only() -> None:
    with pytest.raises(TypeError):
        si.REGISTRY["extra"] = si.REGISTRY["breakout_retest"]  # type: ignore[index]
    with pytest.raises(dataclasses.FrozenInstanceError):
        si.REGISTRY["breakout_retest"].version = 9  # type: ignore[misc]


@pytest.mark.parametrize("bad", ["", "trend", "TREND_CONTINUATION", None, 3, "momentum"])
def test_unknown_strategy_ids_are_contract_errors(bad) -> None:
    with pytest.raises(UnknownStrategyError):
        si.spec(bad)
    with pytest.raises(UnknownStrategyError):
        si.evaluate_strategy(bad, unavailable("x"), NO_T6)
    assert issubclass(UnknownStrategyError, ContractError)
    assert issubclass(ContractError, ValueError)


def test_the_result_builder_refuses_an_unknown_strategy() -> None:
    with pytest.raises(UnknownStrategyError):
        result("momentum", 1, unavailable("x"), status="not_evaluable")


def test_versions_and_parameter_sets() -> None:
    from johanna.intelligence.analysis.decision import DECISION_VERSION  # noqa: PLC0415

    assert si.spec("trend_continuation").version == DECISION_VERSION
    assert si.spec("trend_continuation").parameter_set == "t6-decision-parameters-r2.5"
    # range_reversal v2: event-time boundaries (L-P3 correction); the others are unchanged
    # range_reversal v3 (2026-12-02): RR5 event-time ATR; v2 stays reproducible, never registered
    expected = {"breakout_retest": 1, "range_reversal": 3, "liquidity_sweep_reversal": 1}
    for sid in STRATEGY_IDS[1:]:
        assert si.spec(sid).version == expected[sid]
        assert si.spec(sid).parameter_set == "strategies-provisional-2026-11-21"
        assert si.spec(sid).parameter_status == "PROVISIONAL_UNVALIDATED"


# ================================================================ all four through the interface
def test_all_four_strategies_conform_on_the_t6_pipeline(live) -> None:
    _, ctx, inputs = live
    results = {sid: si.evaluate_strategy(sid, ctx, inputs) for sid in STRATEGY_IDS}
    ids = set()
    for sid, r in results.items():
        assert si.validate_result(r) == [], (sid, si.validate_result(r))
        assert r["strategy_ref"] == si.spec(sid).strategy_ref
        assert r["contract_version"] == si.CONTRACT_VERSION
        assert r["data_quality"]["status"] == "trusted"
        assert r["dependencies"] == list(si.spec(sid).dependencies)
        ids.add(r["evaluation_id"])
    assert len(ids) == 4  # one independent evaluation per strategy
    contexts = {r["market_context_ref"]["context_id"] for r in results.values()}
    assert len(contexts) == 1  # all four read the same context
    tc = results["trend_continuation"]
    assert tc["setup_status"] == "qualified" and tc["candidate"]["valid"] is True
    assert tc["parameter_source"] == "T6 result (parameters.decision)"


@pytest.mark.parametrize("sid", STRATEGY_IDS)
def test_the_interface_only_adds_contract_fields(sid, live) -> None:
    """Nothing a strategy decided is changed: the module's own result is a subset."""
    t6, ctx, inputs = live
    own = (
        strategy_trend.evaluate(t6, ctx)
        if sid == "trend_continuation"
        else MODULES[sid].evaluate(ctx, DEFAULT_STRATEGY_PARAMETERS)
    )
    out = si.evaluate_strategy(sid, ctx, inputs)
    assert {k: out[k] for k in own} == own


def test_trend_continuation_mapping_is_unchanged_by_the_move(live) -> None:
    from johanna.intelligence.analysis.strategies import trend_continuation  # noqa: PLC0415

    t6, ctx, _ = live
    assert trend_continuation is strategy_trend.evaluate
    assert trend_continuation(t6, ctx)["setup_status"] == t6["opportunity"]["status"]


# ================================================================ each status
@pytest.mark.parametrize(
    ("sid", "make"),
    [
        ("breakout_retest", lambda: ctx_br()),
        ("range_reversal", lambda: ctx_rr()),
        ("liquidity_sweep_reversal", lambda: ctx_ls()),
    ],
)
def test_qualified_results_carry_a_valid_typed_candidate(sid, make) -> None:
    r = run(sid, make())
    assert r["setup_status"] == "qualified", r["reason_codes"]
    assert si.validate_result(r) == []
    cand = si.Candidate.from_mapping(r["candidate"], r)
    assert cand.strategy_id == sid and cand.strategy_ref == r["strategy_ref"]
    assert cand.parameter_set == r["parameter_set"]
    assert cand.context_id == r["market_context_ref"]["context_id"]
    assert cand.evidence_ids and all(isinstance(e, str) for e in cand.evidence_ids)
    assert cand.valid is True and cand.invalidation_conditions
    assert r["invalidation"]["state"] == "not_invalidated"
    with pytest.raises(dataclasses.FrozenInstanceError):
        cand.valid = False  # type: ignore[misc]
    with pytest.raises(TypeError):
        cand.selected_level["low"] = 0.0  # type: ignore[index]
    assert "not a trade" in r["candidate"]["note"]


@pytest.mark.parametrize(
    ("sid", "make", "code"),
    [
        ("breakout_retest", lambda: ctx_br(confirm_close=1.1060), "br_confirmation_missing"),
        ("liquidity_sweep_reversal", lambda: ctx_ls(confirm_close=1.1038),
         "ls_confirmation_missing"),
    ],
)  # fmt: skip
def test_not_qualified_is_not_formed_without_a_candidate(sid, make, code) -> None:
    r = run(sid, make())
    assert r["setup_status"] == "not_qualified" and code in r["reason_codes"]
    assert r["candidate"] is None and si.validate_result(r) == []
    assert r["invalidation"]["state"] == "not_formed" and r["invalidation"]["reasons"] == []


@pytest.mark.parametrize(
    ("sid", "make", "code"),
    [
        ("breakout_retest", lambda: ctx_br(hold_close=1.1040), "br_retest_failed"),
        (
            "breakout_retest",
            lambda: context(sweep_spec(), resistance=[RESISTANCE, HIGHER_RESISTANCE]),
            "br_false_breakout",
        ),
        (
            "liquidity_sweep_reversal",
            lambda: context(breakout_spec(), resistance=[RESISTANCE], support=[SUPPORT_BELOW]),
            "ls_accepted_beyond_level",
        ),
    ],
)
def test_invalidated_setups_name_their_invalidation_reasons(sid, make, code) -> None:
    r = run(sid, make())
    assert r["setup_status"] == "not_qualified" and code in r["reason_codes"], r["reason_codes"]
    assert r["invalidation"]["state"] == "invalidated"
    assert code in r["invalidation"]["reasons"]
    assert si.validate_result(r) == []


def test_a_broken_range_is_an_invalidation() -> None:
    from strategy_fixtures import range_spec  # noqa: PLC0415

    spec = range_spec()
    spec[25] = (1.1040, 1.1060, 1.1039, 1.1056)
    r = run("range_reversal", ctx_rr(spec))
    assert r["invalidation"] == {
        "state": "invalidated",
        "reasons": ["rr_range_broken"],
        "conditions": list(strategy_range.INVALIDATION_CONDITIONS),
    }


def test_not_applicable_is_not_a_failure() -> None:
    r = run("range_reversal", ctx_rr(regime="trending"))
    assert r["setup_status"] == "not_applicable"
    assert r["invalidation"]["state"] == "not_applicable" and r["candidate"] is None
    assert r["data_quality"]["status"] == "trusted"  # the market was evaluated, not refused
    assert si.validate_result(r) == []


@pytest.mark.parametrize("sid", STRATEGY_IDS)
def test_not_evaluable_is_not_a_rejection(sid) -> None:
    for gate in (unavailable("the T6 data gate refused this window (R1)", "R1"),
                 unavailable("provisional window: diagnostic only (R2)", "R2")):  # fmt: skip
        r = run(sid, gate)
        assert r["setup_status"] == "not_evaluable" and r["candidate"] is None
        assert r["invalidation"]["state"] == "not_assessed"
        assert r["data_quality"]["status"] == "untrusted"
        assert r["data_quality"]["gate_rule"] == gate.gate_rule
        assert si.validate_result(r) == []


@pytest.mark.parametrize(
    ("sid", "ctx"),
    [
        ("breakout_retest", lambda: replace(ctx_br(), atr=None)),
        ("liquidity_sweep_reversal", lambda: context(sweep_spec(), resistance=[RESISTANCE],
                                                     levels_usable=False)),
        ("breakout_retest", lambda: context(breakout_spec(), resistance=[RESISTANCE],
                                            observed=False)),
    ],
)  # fmt: skip
def test_missing_or_untrusted_evidence_never_qualifies(sid, ctx) -> None:
    r = run(sid, ctx())
    assert r["setup_status"] != "qualified" and r["candidate"] is None
    assert si.validate_result(r) == []


# ================================================================ identifiers
def test_identifiers_are_deterministic_content_hashes() -> None:
    a, b = run("breakout_retest", ctx_br()), run("breakout_retest", ctx_br())
    assert a["evaluation_id"] == b["evaluation_id"] and a["evaluation_id"].startswith("eval-")
    assert a["candidate"]["candidate_id"] == b["candidate"]["candidate_id"]
    assert a["candidate"]["candidate_id"].startswith("cand-")
    other = run("breakout_retest", ctx_br(confirm_close=1.1069))
    assert other["candidate"]["candidate_id"] != a["candidate"]["candidate_id"]


def test_parameter_fingerprints_are_per_strategy() -> None:
    changed = StrategyParameters(br_clearance_atr=1.5)
    base = {sid: run(sid, ctx_br()) for sid in STRATEGY_IDS[1:]}
    moved = {
        sid: run(sid, ctx_br(), si.EvaluationInputs(t6_result={}, parameters=changed))
        for sid in STRATEGY_IDS[1:]
    }
    assert (
        moved["breakout_retest"]["parameter_fingerprint"]
        != (base["breakout_retest"]["parameter_fingerprint"])
    )
    for sid in ("range_reversal", "liquidity_sweep_reversal"):
        assert moved[sid]["parameter_fingerprint"] == base[sid]["parameter_fingerprint"]


# ================================================================ contract validation
def valid_qualified():
    r = run("breakout_retest", ctx_br())
    assert si.validate_result(r) == []
    return r


@pytest.mark.parametrize(
    "field",
    [
        "strategy_ref",
        "parameter_fingerprint",
        "market_context_ref",
        "evaluation_id",
        "timestamps",
        "data_quality",
        "dependencies",
        "invalidation",
        "candidate",
        "contract_version",
    ],
)
def test_missing_required_fields_are_violations(field) -> None:
    r = valid_qualified()
    del r[field]
    assert si.validate_result(r)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("strategy_version", "1"),
        ("strategy_version", True),
        ("evidence", "pass"),
        ("reason_codes", "br_x"),
        ("setup_status", "QUALIFIED"),
        ("market_context_ref", "ctx"),
        ("selected_level", {"low": "a", "high": 1.0, "strength": 2}),
        ("structure_reference", {"price": float("nan"), "t": "2026-01-01T00:00:00Z"}),
        ("direction", "up"),
    ],
)
def test_invalid_types_are_violations(field, value) -> None:
    r = valid_qualified()
    r[field] = value
    assert si.validate_result(r)


def test_version_and_parameter_mismatches_are_violations() -> None:
    r = valid_qualified()
    assert any("does not match the registry" in e for e in si.validate_result(
        {**r, "strategy_version": 2, "strategy_ref": "breakout_retest@v2"}))  # fmt: skip
    assert any("parameter_set" in e for e in si.validate_result({**r, "parameter_set": "other"}))
    assert si.validate_result({**r, "strategy_ref": "breakout_retest@v9"})
    assert si.validate_result({**r, "contract_version": 99})
    assert si.validate_result({**r, "strategy_name": "Breakout"})


def test_evidence_requirements() -> None:
    r = valid_qualified()
    for broken in (
        [],
        [{"result": "pass"}],
        [{"id": "BR1", "result": "maybe"}],
        [*r["evidence"], {"id": "BR9", "result": "fail"}],
        [*r["evidence"], {"id": "BR9", "result": "unavailable"}],
        [{"id": e["id"], "result": "not_applicable"} for e in r["evidence"]],
    ):
        assert si.validate_result({**r, "evidence": broken}), broken


def test_a_qualified_result_needs_trusted_data_and_no_reason_codes() -> None:
    r = valid_qualified()
    assert si.validate_result({**r, "data_quality": {**r["data_quality"], "status": "untrusted"}})
    assert si.validate_result({**r, "reason_codes": ["br_retest_failed"]})


def test_candidate_traceability_and_tampering() -> None:
    r = valid_qualified()
    for key, value in (
        ("selected_level", {**r["candidate"]["selected_level"], "low": 1.0}),
        ("strategy_id", "range_reversal"),
        ("context_id", "0" * 64),
        ("parameter_set", "x"),
        ("valid", False),
        ("evidence_ids", []),
        ("candidate_id", "cand-forged"),
    ):
        broken = copy.deepcopy(r)
        broken["candidate"][key] = value
        assert si.validate_result(broken), key
    with pytest.raises(ContractError):
        si.Candidate.from_mapping({**r["candidate"], "direction": "sideways"})


def test_status_specific_rules() -> None:
    nq = run("breakout_retest", ctx_br(confirm_close=1.1060))
    assert si.validate_result({**nq, "candidate": valid_qualified()["candidate"]})
    assert si.validate_result({**nq, "reason_codes": []})  # 2-4 must say why
    assert si.validate_result({**nq, "reason_codes": ["rr_no_range"]})  # foreign vocabulary
    assert si.validate_result({**nq, "invalidation": {**nq["invalidation"], "state": "x"}})
    assert si.validate_result(
        {**nq, "invalidation": {"state": "invalidated", "reasons": [], "conditions": []}}
    )
    na = run("range_reversal", ctx_rr(regime="trending"))
    assert si.validate_result({**na, "applicability": {"applicable": True, "reason": "x"}})
    assert si.validate_result("not a result") == ["the result must be an object"]
    with pytest.raises(ContractError):
        si.require_valid({**nq, "reason_codes": []})


# ================================================================ fail closed
def test_a_strategy_breaking_the_contract_never_reaches_coordination(monkeypatch) -> None:
    real = si.REGISTRY["breakout_retest"]

    def forged(ctx, inputs):
        out = real.evaluate(ctx, inputs)
        out["evidence"] = [*out["evidence"], {"id": "BR9_forged", "result": "unavailable"}]
        return out

    patched = dict(si.REGISTRY)
    patched["breakout_retest"] = replace(real, evaluate=forged)
    monkeypatch.setattr(si, "REGISTRY", MappingProxyType(patched))
    r = run("breakout_retest", ctx_br())
    assert r["setup_status"] == "not_evaluable" and r["candidate"] is None
    assert r["reason_codes"] == ["contract_violation"]
    assert any("BR9_forged" in e for e in r["contract_violations"])
    assert si.validate_result(r) == []


def test_qualification_is_not_a_trade() -> None:
    """A qualified result is a candidate for coordination; the coordinator decides separately and
    Phase 4 remains the only risk authority. No trade vocabulary in the contract fields."""
    _, _, suite = suite_for(trend_bars())
    coordination = coordinate(suite)
    assert coordination["final"]["state"] in (
        "NOT_EVALUABLE",
        "NO_CANDIDATE",
        "CONFLICT_NO_PREFERENCE",
        "CANDIDATES_TIED",
        "BELOW_ESTIMATED_MINIMUM",
        "CANDIDATE_FOR_PHASE4_REVIEW",
    )  # every coordinator state is non-actionable
    added = {
        (sid, k): v
        for sid, r in suite["results"].items()
        for k, v in r.items()
        if k in ("candidate", "invalidation", "data_quality", "market_context_ref", "dependencies")
    }
    text = json.dumps([[list(k), v] for k, v in added.items()]).lower()
    assert not [w for w in BANNED if w in text]
