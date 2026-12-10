"""Shared strategy interface: registry, identifiers and versions, the typed result and candidate
contract, and its validation (roadmap Phase 1, Day 2). Pure: no I/O, no clock.

Four independent strategies -- trend continuation, breakout and retest, range reversal,
liquidity sweep and reversal -- sit behind one interface. Each keeps its own module, rules,
evidence, reason codes, version and parameter set; this module only states *how* every strategy is
called and *what* every result must contain.

Entry point: ``evaluate_strategy(strategy_id, ctx, inputs)``
1. looks the strategy up in ``REGISTRY`` (an unknown id raises ``UnknownStrategyError``);
2. calls the strategy's own evaluation on the shared, read-only context;
3. completes the contract: identity and versions, the market-context reference, timestamps,
   data quality and dependencies, the invalidation block, the evaluation id and -- only for a
   qualified result -- the typed candidate;
4. validates the completed result (``validate_result``). A result that breaks the contract is
   **never** passed on as it is: it becomes ``not_evaluable`` with ``contract_violation`` and the
   violations listed (fail closed; a broken qualified result can never become a candidate).

Outcomes keep their meaning (spec §C):
- ``qualified``: the strategy's rules are met on trusted inputs. It is a *candidate for
  coordination*, never a trade: the coordinator and Phase 4 still decide everything;
- ``not_qualified``: evaluated, rules not met (with reason codes);
- ``not_applicable``: the market is not the kind the strategy addresses -- not a failure;
- ``not_evaluable``: inputs missing or untrusted -- not a rejection of the market.

Identifiers (deterministic content hashes; no ordering, counters, clocks or random values):
- ``strategy_ref`` = ``<strategy_id>@v<strategy_version>``;
- ``parameter_fingerprint`` = ``sha256`` of the parameter values the strategy used (12 hex);
- ``context_id`` = ``sha256`` of the shared context's market content (``strategy_context``):
  runtime provenance (snapshot id, evaluation time) is excluded, so the same market gives the same
  id on every evaluation; that provenance stays in ``market_context_ref`` and the records;
- ``evaluation_id`` = ``eval-`` + hash(strategy_ref, parameter set and fingerprint, context id);
- ``candidate_id`` = ``cand-`` + hash(strategy_ref, parameters, symbol, timeframe, candle,
  direction, structure reference, selected level, context id).
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, fields
from types import MappingProxyType
from typing import Any

from johanna.intelligence.analysis import (
    strategy_breakout,
    strategy_range,
    strategy_sweep,
    strategy_trend,
)
from johanna.intelligence.analysis.features import DEFAULT_DECISION_PARAMETERS, parse_utc
from johanna.intelligence.analysis.strategy_context import (
    CONTEXT_VERSION,
    StrategyContext,
    canonical_json,
    context_reference,
)
from johanna.intelligence.analysis.strategy_contract import (
    FAIL,
    NOT_APPLICABLE,
    NOT_APPLICABLE_STATUS,
    NOT_EVALUABLE,
    NOT_QUALIFIED,
    PASS,
    QUALIFIED,
    STATUSES,
    STRATEGY_IDS,
    STRATEGY_NAMES,
    UNAVAILABLE,
    ContractError,
    UnknownStrategyError,
    context_view,
    not_evaluable,
)
from johanna.intelligence.analysis.strategy_params import (
    DEFAULT_STRATEGY_PARAMETERS,
    StrategyParameters,
)
from johanna.intelligence.analysis.timeframes import (
    GATE,
    HTF_UNAVAILABLE,
    TimeframeRequirement,
    check_requirements,
    validate_requirements,
)

INTERFACE_VERSION = 1
CONTRACT_VERSION = 1
EVIDENCE_RESULTS = (PASS, FAIL, UNAVAILABLE, NOT_APPLICABLE)
DIRECTIONS = ("bullish", "bearish")
CONTRACT_VIOLATION = "contract_violation"
# Phase 3 Day 1: suffix of ``<prefix>evaluation_error`` -- the strategy raised while evaluating
# (its own not_evaluable result; the other strategies are unaffected)
EVALUATION_ERROR = "evaluation_error"
# Phase 3 (Day 15, observation O-1): memory addresses in an exception's text (``0x7f3a...`` from
# a default ``repr``) differ between runs; they are masked so the same failure on the same inputs
# gives the same summary and record id. Exception type and message are otherwise kept verbatim.
_ADDRESS = re.compile(r"0x[0-9a-fA-F]{4,}")

# invalidation states and the setup status each one belongs to
NOT_INVALIDATED = "not_invalidated"  # qualified: still valid at the evaluated candle
INVALIDATED = "invalidated"  # not qualified because a formed setup was invalidated
NOT_FORMED = "not_formed"  # not qualified: the setup never formed
NOT_APPLICABLE_INVALIDATION = "not_applicable"  # the strategy does not apply to this market
NOT_ASSESSED = "not_assessed"  # not evaluable: nothing could be assessed
INVALIDATION_STATES = {
    QUALIFIED: (NOT_INVALIDATED,),
    NOT_QUALIFIED: (INVALIDATED, NOT_FORMED),
    NOT_APPLICABLE_STATUS: (NOT_APPLICABLE_INVALIDATION,),
    NOT_EVALUABLE: (NOT_ASSESSED,),
}


@dataclass(frozen=True)
class EvaluationInputs:
    """What every strategy evaluation receives besides the shared context."""

    t6_result: Mapping[str, Any]
    parameters: StrategyParameters = DEFAULT_STRATEGY_PARAMETERS
    # the shared context's reference, computed once per evaluation cycle by the suite
    # (``context_reference``); computed here when absent
    context_ref: Mapping[str, Any] | None = None
    # the multi-timeframe context (``analysis.timeframes.MultiTimeframeContext``); read only by
    # strategies that declare ``TIMEFRAME_REQUIREMENTS`` (none do), otherwise ignored
    mtf: Any = None


@dataclass(frozen=True)
class StrategySpec:
    """One registered strategy: identity, versions, vocabulary and its evaluation."""

    strategy_id: str
    name: str
    tag: str
    version: int
    parameter_set: str
    parameter_status: str
    reason_prefixes: tuple[str, ...]
    reason_codes_required: bool
    invalidation_codes: frozenset[str]
    invalidation_conditions: tuple[str, ...]
    dependencies: tuple[str, ...]
    evaluate: Callable[[StrategyContext, EvaluationInputs], dict[str, Any]]
    parameter_values: Callable[[EvaluationInputs], tuple[Mapping[str, Any] | None, str]]
    timeframe_requirements: tuple[TimeframeRequirement, ...] = ()

    @property
    def strategy_ref(self) -> str:
        return strategy_ref(self.strategy_id, self.version)


# ---------------------------------------------------------------- identifiers
def strategy_ref(strategy_id: str, version: int) -> str:
    return f"{strategy_id}@v{version}"


def _m(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _digest(value: Any, length: int = 24) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()[:length]


def parameter_fingerprint(values: Mapping[str, Any] | None) -> str | None:
    return None if values is None else _digest(values, 12)


def evaluation_id(
    ref: str, parameter_set: str, fingerprint: str | None, context_id: str | None
) -> str:
    return "eval-" + _digest([ref, parameter_set, fingerprint, context_id])


def candidate_id(data: Mapping[str, Any]) -> str:
    """The id of a candidate, from a qualified result or from the candidate itself (same value):
    any change to what the candidate says changes its id."""
    ref = _m(data.get("structure_reference"))
    level = _m(data.get("selected_level"))
    context = data.get("context_id") or _m(data.get("market_context_ref")).get("context_id")
    return "cand-" + _digest(
        [
            data.get("strategy_ref"),
            data.get("parameter_set"),
            data.get("parameter_fingerprint"),
            data.get("symbol"),
            data.get("timeframe"),
            data.get("as_of_utc"),
            data.get("direction"),
            [ref.get("price"), ref.get("t")],
            [level.get("low"), level.get("high"), level.get("strength")],
            context,
        ]
    )


# ---------------------------------------------------------------- registry
def _trend_parameters(inputs: EvaluationInputs) -> tuple[Mapping[str, Any] | None, str]:
    used = ((inputs.t6_result or {}).get("parameters") or {}).get("decision")
    if isinstance(used, Mapping) and used:
        return dict(used), "T6 result (parameters.decision)"
    return asdict(DEFAULT_DECISION_PARAMETERS), "T6 defaults (the T6 result carried none)"


def _prefixed(prefix: str) -> Callable[[EvaluationInputs], tuple[Mapping[str, Any], str]]:
    def values(inputs: EvaluationInputs) -> tuple[Mapping[str, Any], str]:
        everything = asdict(inputs.parameters)
        own = {k: v for k, v in everything.items() if k.startswith(prefix)}
        own["min_level_strength"] = everything["min_level_strength"]  # shared contract minimum
        return own, "StrategyParameters"

    return values


def _evaluate_trend(ctx: StrategyContext, inputs: EvaluationInputs) -> dict[str, Any]:
    return strategy_trend.evaluate(inputs.t6_result or {}, ctx)


def _module_evaluation(module: Any) -> Callable[[StrategyContext, EvaluationInputs], dict]:
    def run(ctx: StrategyContext, inputs: EvaluationInputs) -> dict[str, Any]:
        return module.evaluate(ctx, inputs.parameters)

    return run


def _requirements(module: Any) -> tuple[TimeframeRequirement, ...]:
    declared = validate_requirements(module.TIMEFRAME_REQUIREMENTS)
    if module.STRATEGY_ID == "trend_continuation" and any(r.role == GATE for r in declared):
        # Design M4: a TC gate must map to T6's R5. That T6 mapping is not implemented, so a TC
        # gate would let T6 still report a candidate: refused at import (fail closed).
        raise ContractError("a trend-continuation HTF gate needs the T6 R5 mapping (not built)")
    return declared


def _spec(module: Any, tag: str, evaluate: Callable, values: Callable) -> StrategySpec:
    return StrategySpec(
        strategy_id=module.STRATEGY_ID,
        name=STRATEGY_NAMES[module.STRATEGY_ID],
        tag=tag,
        version=module.STRATEGY_VERSION,
        parameter_set=module.PARAMETER_SET,
        parameter_status=module.PARAMETER_STATUS,
        reason_prefixes=module.REASON_PREFIXES,
        reason_codes_required=module.REASON_CODES_REQUIRED,
        invalidation_codes=module.INVALIDATION_CODES,
        invalidation_conditions=module.INVALIDATION_CONDITIONS,
        dependencies=module.DEPENDENCIES,
        evaluate=evaluate,
        parameter_values=values,
        timeframe_requirements=_requirements(module),
    )


REGISTRY: Mapping[str, StrategySpec] = MappingProxyType(
    {
        "trend_continuation": _spec(strategy_trend, "TC", _evaluate_trend, _trend_parameters),
        "breakout_retest": _spec(
            strategy_breakout, "BR", _module_evaluation(strategy_breakout), _prefixed("br_")
        ),
        "range_reversal": _spec(
            strategy_range, "RR", _module_evaluation(strategy_range), _prefixed("rr_")
        ),
        "liquidity_sweep_reversal": _spec(
            strategy_sweep, "LS", _module_evaluation(strategy_sweep), _prefixed("ls_")
        ),
    }
)
assert tuple(REGISTRY) == STRATEGY_IDS  # one fixed, documented order (never a priority)


def spec(strategy_id: Any) -> StrategySpec:
    if not isinstance(strategy_id, str) or strategy_id not in REGISTRY:
        raise UnknownStrategyError(f"unknown strategy id {strategy_id!r}")
    return REGISTRY[strategy_id]


def describe_registry() -> list[dict[str, Any]]:
    """The identity and version scheme of every registered strategy (JSON-safe)."""
    return [
        {
            "strategy_id": s.strategy_id,
            "name": s.name,
            "tag": s.tag,
            "strategy_version": s.version,
            "strategy_ref": s.strategy_ref,
            "parameter_set": s.parameter_set,
            "parameter_status": s.parameter_status,
            "reason_prefixes": list(s.reason_prefixes),
            "invalidation_codes": sorted(s.invalidation_codes),
            "dependencies": list(s.dependencies),
            "timeframe_requirements": [r.to_dict() for r in s.timeframe_requirements],
        }
        for s in REGISTRY.values()
    ]


# ---------------------------------------------------------------- contract completion
def _data_quality(ctx: StrategyContext) -> dict[str, Any]:
    trusted = bool(ctx.available)
    return {
        "status": "trusted" if trusted else "untrusted",
        "context_available": trusted,
        "context_reason": ctx.reason,
        "gate_rule": ctx.gate_rule,
        "atr_valid": ctx.atr is not None if trusted else False,
        "levels_usable": bool(ctx.levels_usable) if trusted else False,
        "market_states_complete": trusted
        and all(
            isinstance(getattr(ctx, name), str) and getattr(ctx, name)
            for name in (
                "regime",
                "bias",
                "swing_state",
                "volatility",
                "momentum",
                "trend_strength",
            )
        ),
        "decision_candle_tick_observed": bool(ctx.last.observed) if trusted and ctx.last else False,
    }


def _invalidation(core: Mapping[str, Any], s: StrategySpec) -> dict[str, Any]:
    status = core.get("setup_status")
    codes = [c for c in core.get("reason_codes") or [] if isinstance(c, str)]
    if status == QUALIFIED:
        return {
            "state": NOT_INVALIDATED,
            "reasons": [],
            "conditions": list(s.invalidation_conditions),
        }
    if status == NOT_QUALIFIED:
        hit = [c for c in codes if c in s.invalidation_codes]
        return {
            "state": INVALIDATED if hit else NOT_FORMED,
            "reasons": hit,
            "conditions": list(s.invalidation_conditions),
        }
    if status == NOT_APPLICABLE_STATUS:
        return {"state": NOT_APPLICABLE_INVALIDATION, "reasons": [], "conditions": []}
    return {"state": NOT_ASSESSED, "reasons": [], "conditions": []}


def _candidate(result: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "candidate_id": candidate_id(result),
        "strategy_id": result["strategy_id"],
        "strategy_version": result["strategy_version"],
        "strategy_ref": result["strategy_ref"],
        "parameter_set": result["parameter_set"],
        "parameter_fingerprint": result["parameter_fingerprint"],
        "symbol": result["symbol"],
        "timeframe": result["timeframe"],
        "as_of_utc": result["as_of_utc"],
        "direction": result["direction"],
        "structure_reference": dict(result["structure_reference"]),
        "selected_level": dict(result["selected_level"]),
        "context_id": (result.get("market_context_ref") or {}).get("context_id"),
        "evidence_ids": [e["id"] for e in result["evidence"] if e.get("result") == PASS],
        "valid": True,
        "invalidation_conditions": list(result["invalidation"]["conditions"]),
        "note": "a candidate for coordination and Phase 4 review; not a trade or an order",
    }


def complete(
    core: Mapping[str, Any], s: StrategySpec, ctx: StrategyContext, inputs: EvaluationInputs
) -> dict[str, Any]:
    """The strategy's own result plus the shared contract fields (additive; nothing the strategy
    decided is changed)."""
    values, source = s.parameter_values(inputs)
    if s.timeframe_requirements:  # a declared requirement is part of the parameter identity
        values = {
            **(values or {}),
            "timeframe_requirements": [r.to_dict() for r in s.timeframe_requirements],
        }
    reference = dict(inputs.context_ref or context_reference(ctx, inputs.t6_result))
    t6 = inputs.t6_result or {}
    out = dict(core)
    out["contract_version"] = CONTRACT_VERSION
    out["strategy_ref"] = strategy_ref(core.get("strategy_id"), core.get("strategy_version"))
    out["parameter_fingerprint"] = parameter_fingerprint(values)
    out["parameter_source"] = source
    out["market_context_ref"] = reference
    out["timestamps"] = {
        "as_of_utc": core.get("as_of_utc"),
        "market_as_of_utc": ctx.market_as_of_utc,
        "evaluated_at_utc": t6.get("evaluated_at_utc"),
    }
    out["data_quality"] = _data_quality(ctx)
    out["dependencies"] = list(s.dependencies)
    out["invalidation"] = _invalidation(core, s)
    out["evaluation_id"] = evaluation_id(
        out["strategy_ref"], core.get("parameter_set"), out["parameter_fingerprint"],
        reference.get("context_id"),
    )  # fmt: skip
    out["candidate"] = _candidate(out) if core.get("setup_status") == QUALIFIED else None
    return out


def evaluate_strategy(
    strategy_id: str, ctx: StrategyContext, inputs: EvaluationInputs
) -> dict[str, Any]:
    """Evaluate one registered strategy and return its validated contract result (fail closed).

    Each strategy has its own failure boundary (Phase 3 Day 1): an exception raised while the
    strategy evaluates (or while its result is completed) becomes that strategy's own
    ``not_evaluable`` result with ``<prefix>evaluation_error`` -- never a rejection, never a
    candidate -- and the other strategies are unaffected. An unknown strategy id is still a
    programming error (``UnknownStrategyError``), not a strategy failure."""
    s = spec(strategy_id)
    try:
        core = _evaluate_with_requirements(s, ctx, inputs)
        out = complete(core, s, ctx, inputs)
    except Exception as exc:  # noqa: BLE001 - isolated per strategy, reported in its result
        detail = _ADDRESS.sub("0x...", f"{type(exc).__name__}: {exc}")[:300]
        return complete(
            not_evaluable(
                s.strategy_id,
                s.version,
                ctx,
                f"the strategy evaluation failed ({detail})",
                f"{s.reason_prefixes[0]}{EVALUATION_ERROR}",
            ),
            s,
            ctx,
            inputs,
        )
    errors = _foreign_context(core, ctx) + validate_result(out)
    if not errors:
        return out
    fallback = complete(
        not_evaluable(
            s.strategy_id,
            s.version,
            ctx,
            "the strategy result broke the shared contract: " + "; ".join(errors[:5]),
            CONTRACT_VIOLATION,
        ),
        s,
        ctx,
        inputs,
    )
    fallback["contract_violations"] = errors
    return fallback


def _evaluate_with_requirements(
    s: StrategySpec, ctx: StrategyContext, inputs: EvaluationInputs
) -> dict[str, Any]:
    """Design M1-M5. No requirement for this base timeframe: the strategy runs exactly as
    before. An unavailable gate: ``not_evaluable`` with ``<prefix>htf_unavailable`` (never a
    rejection, never ``not_applicable``). An unavailable context requirement: the base
    evaluation unchanged, plus a caution. An unavailable base context: the strategy's own
    handling, unchanged (M5)."""
    relevant = [r for r in s.timeframe_requirements if r.base == ctx.timeframe]
    if not relevant or not ctx.available:
        return s.evaluate(ctx, inputs)
    check = check_requirements(inputs.mtf, s.strategy_id, relevant, ctx)
    if check.blocking:
        return not_evaluable(
            s.strategy_id,
            s.version,
            ctx,
            "required higher-timeframe data unavailable: " + "; ".join(check.blocking),
            f"{s.reason_prefixes[0]}{HTF_UNAVAILABLE}",
        )
    core = dict(s.evaluate(ctx, inputs))
    if check.cautions:
        core["cautions"] = [
            *core.get("cautions", []),
            *(f"htf_context_unavailable: {c}" for c in check.cautions),
        ]
    return core


def _foreign_context(core: Mapping[str, Any], ctx: StrategyContext) -> list[str]:
    """A strategy must evaluate the shared context it was given, never a substitute of its own:
    its result's market view, instrument and candle must be exactly the shared context's."""
    expected = context_view(ctx) if ctx.available else None
    same = (
        core.get("symbol") == ctx.symbol
        and core.get("timeframe") == ctx.timeframe
        and core.get("as_of_utc") == ctx.as_of_utc
        and core.get("market_context") == expected
    )
    return [] if same else ["the result was not produced from the shared context"]


# ---------------------------------------------------------------- validation
def _finite(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _is_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def _check_level(level: Any, errors: list[str]) -> None:
    if not isinstance(level, Mapping):
        errors.append("selected_level must be an object")
        return
    low, high, strength = level.get("low"), level.get("high"), level.get("strength")
    if not (_finite(low) and _finite(high)) or low > high:
        errors.append("selected_level needs finite low <= high")
    if isinstance(strength, bool) or not isinstance(strength, int) or strength < 1:
        errors.append("selected_level.strength must be a positive integer")


def _check_reference(ref: Any, errors: list[str]) -> None:
    if not isinstance(ref, Mapping) or not _finite(ref.get("price")) or not _is_str(ref.get("t")):
        errors.append("structure_reference needs a finite price and a candle time t")


def validate_result(result: Any) -> list[str]:
    """Every contract violation of a completed strategy result (empty list: valid)."""
    if not isinstance(result, Mapping):
        return ["the result must be an object"]
    errors: list[str] = []
    sid = result.get("strategy_id")
    try:
        s = spec(sid)
    except UnknownStrategyError as exc:
        return [str(exc)]
    status = result.get("setup_status")
    if status not in STATUSES:
        return [f"unknown setup_status {status!r}"]
    # identity and versions
    if result.get("strategy_name") != s.name:
        errors.append("strategy_name does not match the registry")
    version = result.get("strategy_version")
    if isinstance(version, bool) or not isinstance(version, int):
        errors.append("strategy_version must be an integer")
    elif version != s.version:
        errors.append(f"strategy_version {version} does not match the registry ({s.version})")
    if result.get("strategy_ref") != strategy_ref(sid, version):
        errors.append("strategy_ref does not match strategy_id and strategy_version")
    if result.get("parameter_set") != s.parameter_set:
        errors.append(
            f"parameter_set {result.get('parameter_set')!r} does not match the registry "
            f"({s.parameter_set!r})"
        )
    if result.get("parameter_status") != s.parameter_status:
        errors.append("parameter_status does not match the registry")
    if not _is_str(result.get("parameter_fingerprint")):
        errors.append("parameter_fingerprint is required")
    if result.get("contract_version") != CONTRACT_VERSION:
        errors.append(f"contract_version must be {CONTRACT_VERSION}")
    # traceability
    reference = result.get("market_context_ref")
    if not isinstance(reference, Mapping):
        errors.append("market_context_ref is required")
        reference = {}
    elif reference.get("context_version") != CONTEXT_VERSION:
        errors.append("market_context_ref.context_version does not match")
    if not _is_str(result.get("evaluation_id")):
        errors.append("evaluation_id is required")
    timestamps = result.get("timestamps")
    if not isinstance(timestamps, Mapping) or timestamps.get("as_of_utc") != result.get(
        "as_of_utc"
    ):
        errors.append("timestamps.as_of_utc must equal as_of_utc")
    quality = result.get("data_quality")
    if not isinstance(quality, Mapping) or quality.get("status") not in ("trusted", "untrusted"):
        errors.append("data_quality.status must be trusted or untrusted")
        quality = {}
    if not isinstance(result.get("dependencies"), Sequence) or not result.get("dependencies"):
        errors.append("dependencies are required")
    # evidence
    evidence = result.get("evidence")
    if not isinstance(evidence, list):
        errors.append("evidence must be a list")
        evidence = []
    for i, item in enumerate(evidence):
        if not isinstance(item, Mapping):
            errors.append(f"evidence[{i}] must be an object")
        elif not _is_str(item.get("id")):
            errors.append(f"evidence[{i}] has no id")
        elif item.get("result") not in EVIDENCE_RESULTS:
            errors.append(f"evidence[{i}] ({item.get('id')}) has result {item.get('result')!r}")
    # reason codes: strategy-specific vocabulary (or the shared contract violation code)
    codes = result.get("reason_codes")
    if not isinstance(codes, list) or not all(isinstance(c, str) for c in codes):
        errors.append("reason_codes must be a list of strings")
        codes = []
    foreign = [c for c in codes if c != CONTRACT_VIOLATION and not c.startswith(s.reason_prefixes)]
    if foreign:
        errors.append(f"reason codes outside {sid}'s vocabulary: {', '.join(foreign)}")
    # invalidation
    invalidation = result.get("invalidation")
    if not isinstance(invalidation, Mapping):
        errors.append("invalidation is required")
        invalidation = {}
    elif invalidation.get("state") not in INVALIDATION_STATES[status]:
        errors.append(f"invalidation.state {invalidation.get('state')!r} contradicts {status}")
    elif invalidation.get("state") == INVALIDATED and not invalidation.get("reasons"):
        errors.append("an invalidated result must give its invalidation reasons")
    # status-specific rules
    candidate = result.get("candidate")
    if status == QUALIFIED:
        if result.get("direction") not in DIRECTIONS:
            errors.append("a qualified result needs a direction")
        _check_level(result.get("selected_level"), errors)
        _check_reference(result.get("structure_reference"), errors)
        if quality.get("status") != "trusted":
            errors.append("a qualified result needs trusted data")
        if not _is_str(reference.get("context_id")):
            errors.append("a qualified result needs a market context id")
        if not evidence or not any(
            isinstance(e, Mapping) and e.get("result") == PASS for e in evidence
        ):
            errors.append("a qualified result needs passing evidence")
        bad = [
            e.get("id")
            for e in evidence
            if isinstance(e, Mapping) and e.get("result") in (FAIL, UNAVAILABLE)
        ]
        if bad:
            errors.append(f"a qualified result has failed or unavailable evidence: {bad}")
        if codes:
            errors.append("a qualified result carries reason codes")
        errors.extend(validate_candidate(candidate, result))
    else:
        if candidate is not None:
            errors.append(f"a {status} result must not carry a candidate")
        if not codes and s.reason_codes_required:
            errors.append(f"a {status} result needs at least one reason code")
    if status == NOT_APPLICABLE_STATUS:
        applicability = result.get("applicability") or {}
        if applicability.get("applicable") is not False or not _is_str(applicability.get("reason")):
            errors.append("a not_applicable result needs applicable=False and a reason")
    return errors


def result_integrity_errors(strategy_id: Any, result: Any) -> list[str]:
    """Every contract contradiction of a completed result found under ``strategy_id`` in a
    strategy suite (empty list: consistent). Pure; never raises.

    Gate8 (K1 as clarified by the user, 2026-12-04): the check the coordinator's classification
    and Phase 4's independent integrity scan apply to results taken from a supplied analysis,
    without trusting that this interface ran. It is ``validate_result`` (identity and registry
    versions, ``strategy_ref``, parameter set, invalidation state against the status, evidence,
    reason codes, the candidate and its consistency with the result) plus two contradictions a
    single result cannot reveal on its own: a ``strategy_id`` that differs from the suite key it
    is filed under, and a ``qualified`` result whose applicability is not ``True`` (every
    strategy qualifies only on a market it applies to)."""
    if not isinstance(result, Mapping):
        return ["the result must be an object"]
    errors: list[str] = []
    if result.get("strategy_id") != strategy_id:
        errors.append(
            f"strategy_id {result.get('strategy_id')!r} does not match its suite key "
            f"{strategy_id!r}"
        )
    try:
        errors.extend(validate_result(result))
    except Exception as exc:  # noqa: BLE001 - a malformed result must never raise here
        errors.append(f"the result could not be validated ({type(exc).__name__})")
    applicability = result.get("applicability")
    if result.get("setup_status") == QUALIFIED and (
        not isinstance(applicability, Mapping) or applicability.get("applicable") is not True
    ):
        errors.append("a qualified result must be applicable (applicability.applicable is True)")
    return errors


# The fields that bind a strategy result to the market analysis it is filed in (Gate9).
ANALYSIS_BINDING_FIELDS = ("symbol", "timeframe", "as_of_utc", "context_id")


def analysis_binding_errors(result: Any, analysis: Any) -> list[str]:
    """Every contradiction between a strategy result and the market analysis it is evaluated in
    (empty list: bound). Pure; never raises.

    Gate9 (K1 as clarified by the user, 2026-12-04): a result must belong to the exact analysis
    and context. ``analysis`` holds the authoritative ``symbol``, ``timeframe``, ``as_of_utc``
    and ``context_id``; the result's ``symbol``, ``timeframe``, ``as_of_utc`` and
    ``market_context_ref.context_id`` must equal them exactly. Exact equality is the existing
    timestamp semantics: every ``as_of_utc`` comparison in the contract and in Phase 4 compares
    the one canonical serialisation (``YYYY-MM-DDTHH:MM:SSZ``), so another serialisation of the
    same instant is not accepted. An authoritative value that is missing or malformed (not a
    non-empty string; for ``as_of_utc``, not a UTC instant) cannot be verified and fails closed;
    so does a result whose context was unavailable (it records no symbol, timeframe or time)."""
    try:
        if not isinstance(result, Mapping):
            return ["the result must be an object"]
        if not isinstance(analysis, Mapping):
            return ["the analysis binding is unavailable: the result cannot be verified"]
        reference = result.get("market_context_ref")
        observed = {
            "symbol": result.get("symbol"),
            "timeframe": result.get("timeframe"),
            "as_of_utc": result.get("as_of_utc"),
            "context_id": reference.get("context_id") if isinstance(reference, Mapping) else None,
        }
        errors: list[str] = []
        for name in ANALYSIS_BINDING_FIELDS:
            expected = analysis.get(name)
            label = "market_context_ref.context_id" if name == "context_id" else name
            if not _is_str(expected) or (name == "as_of_utc" and parse_utc(expected) is None):
                errors.append(
                    f"analysis binding: the analysis {name} is missing or malformed "
                    f"({expected!r}), so {label} cannot be verified"
                )
            elif not (isinstance(observed[name], str) and observed[name] == expected):
                errors.append(
                    f"analysis binding: {label} {observed[name]!r} does not match the analysis "
                    f"{name} {expected!r}"
                )
        return errors
    except Exception as exc:  # noqa: BLE001 - a malformed result must never raise here
        return [f"analysis binding: the result could not be verified ({type(exc).__name__})"]


def validate_candidate(candidate: Any, result: Mapping[str, Any] | None = None) -> list[str]:
    """Contract violations of a candidate; with ``result``, also its consistency with it."""
    if not isinstance(candidate, Mapping):
        return ["a qualified result needs a candidate"]
    errors: list[str] = []
    for key in (
        "candidate_id",
        "strategy_id",
        "strategy_ref",
        "parameter_set",
        "parameter_fingerprint",
        "context_id",
        "symbol",
        "timeframe",
        "as_of_utc",
    ):
        if not _is_str(candidate.get(key)):
            errors.append(f"candidate.{key} is required")
    if candidate.get("strategy_id") not in REGISTRY:
        errors.append(f"candidate.strategy_id {candidate.get('strategy_id')!r} is unknown")
    version = candidate.get("strategy_version")
    if isinstance(version, bool) or not isinstance(version, int):
        errors.append("candidate.strategy_version must be an integer")
    if candidate.get("direction") not in DIRECTIONS:
        errors.append("candidate.direction must be bullish or bearish")
    _check_level(candidate.get("selected_level"), errors)
    _check_reference(candidate.get("structure_reference"), errors)
    if not candidate.get("evidence_ids"):
        errors.append("candidate.evidence_ids must name the supporting evidence")
    if candidate.get("valid") is not True:
        errors.append("candidate.valid must be true when it is issued")
    if candidate.get("candidate_id") != candidate_id(candidate):
        errors.append("candidate_id does not match the candidate content (altered?)")
    if result is not None:
        for key in (
            "strategy_id",
            "strategy_version",
            "strategy_ref",
            "parameter_set",
            "parameter_fingerprint",
            "symbol",
            "timeframe",
            "as_of_utc",
            "direction",
            "structure_reference",
            "selected_level",
        ):
            if candidate.get(key) != result.get(key):
                errors.append(f"candidate.{key} does not match the result")
        if candidate.get("context_id") != _m(result.get("market_context_ref")).get("context_id"):
            errors.append("candidate.context_id does not match the result")
        if candidate.get("candidate_id") != candidate_id(result):
            errors.append("candidate_id does not match the result it belongs to")
    return errors


@dataclass(frozen=True)
class Candidate:
    """The typed candidate contract (one field per contract field, with its type).

    Built only from a mapping that passes ``validate_candidate``; read-only once built. A
    candidate is a strategy's qualified setup offered for coordination and Phase 4 review -- not
    a trade, not an order, and it bypasses nothing."""

    candidate_id: str
    strategy_id: str
    strategy_version: int
    strategy_ref: str
    parameter_set: str
    parameter_fingerprint: str
    symbol: str
    timeframe: str
    as_of_utc: str
    direction: str
    structure_reference: Mapping[str, Any]
    selected_level: Mapping[str, Any]
    context_id: str
    evidence_ids: tuple[str, ...]
    valid: bool
    invalidation_conditions: tuple[str, ...]

    @classmethod
    def from_mapping(
        cls, data: Mapping[str, Any], result: Mapping[str, Any] | None = None
    ) -> Candidate:
        errors = validate_candidate(data, result)
        if errors:
            raise ContractError("; ".join(errors))
        values: dict[str, Any] = {}
        for f in fields(cls):
            value = data.get(f.name)
            if f.name in ("evidence_ids", "invalidation_conditions"):
                value = tuple(value or ())
            elif f.name in ("structure_reference", "selected_level"):
                value = MappingProxyType(dict(value))
            values[f.name] = value
        return cls(**values)


CANDIDATE_FIELDS = {f.name: str(f.type) for f in fields(Candidate)}


def require_valid(result: Mapping[str, Any]) -> Mapping[str, Any]:
    """``result`` when it satisfies the contract; otherwise ``ContractError``."""
    errors = validate_result(result)
    if errors:
        raise ContractError("; ".join(errors))
    return result
