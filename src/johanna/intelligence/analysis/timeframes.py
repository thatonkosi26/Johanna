"""Higher-timeframe (HTF) context (Phase 2 Day 3).

Design: ``docs/phase2-multi-timeframe-interface-design.md``.

Pure and deterministic: no clock reads, no MT5, no filesystem. It adds **no** candle or
indicator model: every timeframe runs the existing, unchanged pipeline
(``evaluate_market_snapshot_with_validation``: T2 freshness, T3/T4 window validation, T5, T6)
and the existing ``strategy_context.build_context``; this module only

- relates timeframes (``is_higher`` / ``nests`` / ``check_relation``),
- validates per-strategy requirements (``TimeframeRequirement``),
- aligns an HTF window to a decision time (rules A1-A12) and annotates session coverage,
- freezes the result (``TimeframeView``, ``MultiTimeframeContext``), and
- exposes accessors -- the only way a strategy reads HTF data -- that return a value or an
  explicit ``Unavailable(reasons)``, never a default (rules M1-M5).

Decision time ``D`` is the base candle's close (T6 ``as_of_utc``). An HTF candle is usable only
when it closed at or before ``D`` inside a T4-**accepted** window (T4 accepted implies every
window candle is ``tick_observed``: ``clock_only``/``unknown`` make it provisional, a forming
candle inside it rejects it). A window holding any candle that closes after ``D`` is refused
(``htf_alignment_invalid``): later information is never filtered out of a computation, it must
be removed **before** T4/T5 run (``historical_snapshot``, A12). The newest usable HTF candle must
be the one the session calendar expects; a lag beyond the requirement's ``max_lag_candles`` is
``htf_stale`` -- an older candle is never substituted (A8/A9).

Deliberately NOT decided here (Day 2 §13; the caller must supply them, no defaults): the HTF
window length (``required_count``), each requirement's ``max_lag_candles``, any strategy's
timeframe pairing. Non-UTC server clocks fail closed. Sunday/partial-session candles are
annotated; one is refused as the *selected* candle unless the requirement allows it
(``allow_partial_session``, default False per the design); their effect on indicator inputs is
unchanged and unresolved.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from johanna.intelligence.analysis.continuity import TIMEFRAME_SECONDS, slot_required
from johanna.intelligence.analysis.decision import (
    capture_analysis,
    evaluate_market_snapshot_with_validation,
)
from johanna.intelligence.analysis.engine import SUPPORTED_TIMEFRAMES
from johanna.intelligence.analysis.features import DEFAULT_DECISION_PARAMETERS, DecisionParameters
from johanna.intelligence.analysis.market_states import SWING_UNAVAILABLE, UNDETERMINED
from johanna.intelligence.analysis.sessions import (
    EXNESS_T0_PROVISIONAL,
    SessionConfig,
    closures_overlapping,
)
from johanna.intelligence.analysis.snapshot import build_snapshot
from johanna.intelligence.analysis.strategy_context import (
    Candle,
    StrategyContext,
    build_context,
    canonical_json,
    closed_by,
    context_id,
    freeze,
    last_swing_at,
    levels_at,
)

TIMEFRAMES_VERSION = 1

# ---------------------------------------------------------------- reason codes (design §8)
HTF_STALE = "htf_stale"
HTF_ALIGNMENT_INVALID = "htf_alignment_invalid"
HTF_NOT_DECLARED = "htf_not_declared"
HTF_PARTIAL_SESSION = "htf_partial_session"
HTF_VIEW_MISSING = "htf_view_missing"  # required, but no view was built (cannot be verified)
HTF_NO_SNAPSHOT = "htf_no_snapshot"  # no HTF data was supplied at all
HTF_STATE_UNDETERMINED = "htf_state_undetermined"
HTF_LEVELS_UNRECONSTRUCTABLE = "htf_levels_unreconstructable"
HTF_ANALYSIS_REFUSED = "htf_analysis_refused"  # T6 gate refused (R1) or provisional (R2)
HTF_UNAVAILABLE = "htf_unavailable"  # strategy-level suffix: "<prefix>htf_unavailable"

GATE, CONTEXT = "gate", "context"
ROLES = (GATE, CONTEXT)
STATE_NEEDS = (
    "conditions.trend_regime",
    "conditions.directional_bias",
    "conditions.swing_structure",
    "conditions.trend_strength",
    "conditions.volatility",
    "conditions.momentum",
)
NEEDS = (*STATE_NEEDS, "levels", "swings", "candles")  # no "location" (no consumer, Day 1 U-2)
_STATE_FIELD = {  # need -> StrategyContext field (the existing T6 states)
    "conditions.trend_regime": "regime",
    "conditions.directional_bias": "bias",
    "conditions.swing_structure": "swing_state",
    "conditions.trend_strength": "trend_strength",
    "conditions.volatility": "volatility",
    "conditions.momentum": "momentum",
}
_EXPECTED_LOOKBACK = timedelta(days=16)  # longer than any configured closure run


class TimeframeRelationError(ValueError):
    """An unsupported or invalid timeframe relationship (a contract error, fail closed)."""


class TimeframeContractError(ValueError):
    """A misuse of the HTF contract (e.g. reading after the decision time)."""


@dataclass(frozen=True)
class Unavailable:
    """An explicit unknown: the value is not available, and why. Never a default value."""

    reasons: tuple[str, ...]
    available: bool = field(default=False, init=False)

    def __bool__(self) -> bool:  # an Unavailable can never pass a truthiness test as a value
        return False


def is_unavailable(value: Any) -> bool:
    return isinstance(value, Unavailable)


# ---------------------------------------------------------------- 5.1 timeframe relation
def _step(timeframe: Any) -> int:
    if not isinstance(timeframe, str) or timeframe not in TIMEFRAME_SECONDS:
        raise TimeframeRelationError(f"unknown timeframe {timeframe!r}")
    return TIMEFRAME_SECONDS[timeframe]


def is_higher(htf: str, base: str) -> bool:
    """``htf`` is strictly longer than ``base`` (unknown timeframes raise)."""
    return _step(htf) > _step(base)


def nests(htf: str, base: str, server_clock: Any) -> bool:
    """Every ``base`` candle lies inside exactly one ``htf`` candle. Proven only for a UTC
    server clock (fixed-length candles on the UTC epoch grid; D1 opens 00:00 UTC, the observed
    Exness convention); any other clock fails closed (Day 2 §5.1, unresolved #8)."""
    if not getattr(server_clock, "is_utc", False):
        return False
    return is_higher(htf, base) and _step(htf) % _step(base) == 0


def check_relation(htf: str, base: str, server_clock: Any) -> None:
    """Raise ``TimeframeRelationError`` unless ``htf`` is a supported higher timeframe of
    ``base``: both analysable by T5 (H1/H4/D1), strictly higher, and nested."""
    for tf in (htf, base):
        _step(tf)
        if tf not in SUPPORTED_TIMEFRAMES:
            raise TimeframeRelationError(f"timeframe {tf} is not supported by the analysis (T5)")
    if not is_higher(htf, base):
        raise TimeframeRelationError(f"{htf} is not higher than {base}")
    if not nests(htf, base, server_clock):
        raise TimeframeRelationError(
            f"{htf} candles are not proven to nest {base} candles on this server clock"
        )


# ---------------------------------------------------------------- 5.2 strategy requirements
@dataclass(frozen=True)
class TimeframeRequirement:
    """One HTF need of one strategy at one base timeframe (absence = not requested).

    ``max_lag_candles`` has **no default** (Day 2 unresolved #4); ``allow_partial_session``
    defaults to False (Day 2 §9 rule)."""

    base: str
    timeframe: str
    role: str
    needs: tuple[str, ...]
    max_lag_candles: int
    allow_partial_session: bool = False

    def __post_init__(self) -> None:
        if self.base not in SUPPORTED_TIMEFRAMES or self.timeframe not in SUPPORTED_TIMEFRAMES:
            raise TimeframeRelationError("requirement timeframes must be H1, H4 or D1")
        if not is_higher(self.timeframe, self.base):
            raise TimeframeRelationError(f"{self.timeframe} is not higher than {self.base}")
        if _step(self.timeframe) % _step(self.base):
            raise TimeframeRelationError(f"{self.timeframe} does not nest {self.base}")
        if self.role not in ROLES:
            raise ValueError(f"role must be one of {ROLES}")
        if not isinstance(self.needs, tuple) or not self.needs:
            raise ValueError("needs must be a non-empty tuple")
        unknown = [n for n in self.needs if n not in NEEDS]
        if unknown:
            raise ValueError(f"unknown needs {unknown}")
        lag = self.max_lag_candles
        if isinstance(lag, bool) or not isinstance(lag, int) or lag < 0:
            raise ValueError("max_lag_candles must be a non-negative integer")
        if not isinstance(self.allow_partial_session, bool):
            raise ValueError("allow_partial_session must be a bool")

    def to_dict(self) -> dict[str, Any]:
        return {
            "base": self.base,
            "timeframe": self.timeframe,
            "role": self.role,
            "needs": list(self.needs),
            "max_lag_candles": self.max_lag_candles,
            "allow_partial_session": self.allow_partial_session,
        }


def validate_requirements(requirements: Any) -> tuple[TimeframeRequirement, ...]:
    """A strategy's declaration: a tuple of distinct ``TimeframeRequirement`` (may be empty)."""
    if not isinstance(requirements, tuple):
        raise ValueError("TIMEFRAME_REQUIREMENTS must be a tuple")
    keys = set()
    for r in requirements:
        if not isinstance(r, TimeframeRequirement):
            raise ValueError("every requirement must be a TimeframeRequirement")
        if (r.base, r.timeframe) in keys:
            raise ValueError(f"duplicate requirement {r.base}->{r.timeframe}")
        keys.add((r.base, r.timeframe))
    return requirements


# ---------------------------------------------------------------- time helpers
def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo is not None else None


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _aware_utc(value: Any, name: str) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise TimeframeContractError(f"{name} must be a timezone-aware datetime (A2)")
    return value.astimezone(UTC)


def _on_grid(moment: datetime, step: int) -> bool:
    return moment.timestamp() % step == 0


# ---------------------------------------------------------------- A12 historical truncation
def historical_snapshot(
    bars: Sequence[Mapping[str, Any]],
    *,
    symbol: str,
    timeframe: str,
    decision_time: datetime,
    broker_symbol: str | None = None,
    digits: int | None = None,
    point: float | None = None,
) -> tuple[dict[str, Any], datetime]:
    """The T2 snapshot of a read just after ``decision_time``, holding **only** the candles
    that closed at or before it (A12: truncation happens before T4/T5, never afterwards).

    Same construction as ``replay.runner.replay_snapshot`` (tick 0.5 s after the decision time,
    closure by construction). Bars are plain dicts with ``t`` (UTC open), o/h/l/c, optional v.
    Returns ``(snapshot, analysed_at)``."""
    d = _aware_utc(decision_time, "decision_time")
    step = timedelta(seconds=_step(timeframe))
    kept = []
    for b in bars:
        opened = _parse(b.get("t"))
        if opened is not None and opened + step <= d:  # closed at or before D; later dropped
            kept.append(b)
    kept.sort(key=lambda b: _parse(b["t"]))
    tick_time = d + timedelta(seconds=0.5)
    read = tick_time + timedelta(seconds=1)
    bid = kept[-1]["c"] if kept else None
    items = [
        {
            "t": b["t"],
            "o": b["o"],
            "h": b["h"],
            "l": b["l"],
            "c": b["c"],
            "v": b.get("v"),
            "spread_points": b.get("spread_points"),
            "close_t": None,
            "complete": True,
            "closure": "tick_observed",
            "valid": True,
            "issues": [],
        }
        for b in kept
    ]
    payload = {
        "symbol": symbol,
        "broker_symbol": broker_symbol,
        "timeframe": timeframe,
        "digits": digits,
        "point": point,
        "pip_size": point * 10 if point else None,
        "bars": items,
        "rejected_bars": [],
        "quality": {
            "bars_received": len(items),
            "bars_returned": len(items),
            "invalid_bars": 0,
            "duplicates_rejected": 0,
            "out_of_order": 0,
        },
        "latest_tick_utc": _iso(tick_time),
        "tick": {
            "bid": bid,
            "ask": bid,
            "time_utc": _iso(tick_time),
            "retrieved_at_utc": _iso(read),
        },
        "retrieved_at_utc": _iso(read + timedelta(seconds=0.2)),
        "requested_at_utc": _iso(read + timedelta(seconds=0.3)),
        "served_from_cache": False,
        "source": "mt5",
        "time_basis": "utc",
        "status": "LIVE",
        "reason": None,
        "message": None,
    }
    snapshot = build_snapshot(
        payload,
        snapshot_id=f"historical-{symbol}-{timeframe}-{_iso(d)}",
        assembled_at=read + timedelta(seconds=0.5),
    )
    return snapshot, read + timedelta(seconds=0.6)


# ---------------------------------------------------------------- 5.3 the per-timeframe view
@dataclass(frozen=True)
class TimeframeView:
    """One validated timeframe as of the decision time (frozen; see module docstring).

    ``status`` is ``available`` or ``unavailable`` (no degraded state). ``context`` is the
    existing single-timeframe ``StrategyContext`` of this timeframe (built by the existing
    ``build_context``), present only when available. ``alignment`` and ``session`` are
    requirement-independent facts; requirement-specific checks (lag, partial session) are
    applied by the accessors."""

    timeframe: str
    base_timeframe: str
    status: str
    reasons: tuple[str, ...]
    decision_time: datetime
    analysed_at: datetime
    snapshot_ref: Mapping[str, Any]
    validation: Mapping[str, Any]
    alignment: Mapping[str, Any]
    session: Mapping[str, Any]
    context: StrategyContext | None

    @property
    def available(self) -> bool:
        return self.status == "available"


def _t4_state(validation: Mapping[str, Any] | None) -> str | None:
    verdict = (validation or {}).get("verdict")
    return verdict.get("state") if isinstance(verdict, Mapping) else None


def _t4_reason_codes(validation: Mapping[str, Any] | None) -> list[str]:
    codes = []
    for dim in ((validation or {}).get("dimensions") or {}).values():
        for r in (dim or {}).get("reasons") or []:
            code = (r or {}).get("code")
            if code and code not in codes:
                codes.append(code)
    return codes


def _session_fractions(
    opens: Sequence[datetime], step: timedelta, config: SessionConfig
) -> dict[str, float]:
    """Fraction of each candle the schedule has open, from configured closures only (no
    rollover): a normal candle is 1.0, a Sunday D1 about 0.08 (design §9)."""
    if not opens:
        return {}
    closures = closures_overlapping(opens[0], opens[-1] + step, config)
    out = {}
    for start in opens:
        end = start + step
        spans = sorted(
            (max(c.start, start), min(c.end, end))
            for c in closures
            if c.start < end and c.end > start
        )
        covered, cursor = 0.0, start
        for low, high in spans:
            low = max(low, cursor)
            if high > low:
                covered += (high - low).total_seconds()
                cursor = high
        out[_iso(start)] = round(1.0 - covered / step.total_seconds(), 6)
    return out


def _expected_open(d: datetime, step: timedelta, config: SessionConfig) -> datetime | None:
    """A7: open of the newest HTF slot closing at or before ``d`` that the schedule requires."""
    closures = closures_overlapping(d - _EXPECTED_LOOKBACK, d, config)
    seconds = int(step.total_seconds())
    close = datetime.fromtimestamp(int(d.timestamp()) // seconds * seconds, tz=UTC)
    slot = close - step
    while slot >= d - _EXPECTED_LOOKBACK:
        if slot_required(slot, step, closures):
            return slot
        slot -= step
    return None


def _lag(selected: datetime, expected: datetime, step: timedelta, config: SessionConfig) -> int:
    """A8: required HTF slots after the selected candle up to the expected one."""
    if expected <= selected:
        return 0
    closures = closures_overlapping(selected, expected + step, config)
    count, slot = 0, selected + step
    while slot <= expected:
        if slot_required(slot, step, closures):
            count += 1
        slot += step
    return count


def build_timeframe_view(
    snapshot: Mapping[str, Any] | None,
    *,
    base_timeframe: str,
    decision_time: datetime,
    analysed_at: datetime,
    required_count: int,
    server_clock: Any,
    sessions: SessionConfig = EXNESS_T0_PROVISIONAL,
    parameters: DecisionParameters = DEFAULT_DECISION_PARAMETERS,
) -> TimeframeView:
    """The HTF view of ``snapshot`` aligned to ``decision_time`` (A1-A12).

    Runs the existing pipeline once on the HTF snapshot at the shared ``analysed_at`` (A1) with
    the caller's ``required_count`` (no default: the HTF window length is undecided). Raises
    ``TimeframeRelationError`` for an unsupported relation; every data problem instead gives an
    ``unavailable`` view with explicit reasons."""
    d = _aware_utc(decision_time, "decision_time")
    at = _aware_utc(analysed_at, "analysed_at")
    if isinstance(required_count, bool) or not isinstance(required_count, int):
        raise TimeframeContractError("required_count must be an integer (no default)")
    if required_count < 1:
        raise TimeframeContractError("required_count must be positive")
    timeframe = (snapshot or {}).get("timeframe") if isinstance(snapshot, Mapping) else None
    reasons: list[str] = []
    base_step = timedelta(seconds=_step(base_timeframe))
    if not _on_grid(d, int(base_step.total_seconds())):
        reasons.append(HTF_ALIGNMENT_INVALID)  # D is not a base candle close (A4)

    def view(status, validation, alignment, session, context, snapshot_ref) -> TimeframeView:
        return TimeframeView(
            timeframe=timeframe,
            base_timeframe=base_timeframe,
            status=status,
            reasons=tuple(dict.fromkeys(reasons)),
            decision_time=d,
            analysed_at=at,
            snapshot_ref=freeze(snapshot_ref),
            validation=freeze(validation),
            alignment=freeze(alignment),
            session=freeze(session),
            context=context,
        )

    if not isinstance(snapshot, Mapping):
        reasons.append(HTF_NO_SNAPSHOT)
        return view("unavailable", {}, {}, {}, None, {})
    check_relation(timeframe, base_timeframe, server_clock)  # contract error, not data
    step = timedelta(seconds=_step(timeframe))
    seconds = int(step.total_seconds())

    with capture_analysis() as captured:
        evaluated = evaluate_market_snapshot_with_validation(
            snapshot, analysed_at=at, required_count=required_count, parameters=parameters
        )
    result, validation = evaluated["result"] or {}, evaluated["validation"] or {}
    bars = (snapshot.get("bars") or {}).get("items") or []
    by_t = {}
    for item in bars:
        by_t.setdefault(item.get("t"), item)
    window_ts = list(((validation.get("window") or {}).get("candles")) or [])
    opens = [_parse(t) for t in window_ts]
    snapshot_ref = {
        "snapshot_id": snapshot.get("snapshot_id"),
        "bars_retrieved_at_utc": (snapshot.get("bars") or {}).get("retrieved_at_utc"),
        "eligibility": ((snapshot.get("eligibility") or {}).get("status")),
    }
    validation_summary = {
        "verdict": _t4_state(validation),
        "reason_codes": _t4_reason_codes(validation),
        "window_first_t": window_ts[0] if window_ts else None,  # window start (L-P2 record)
        "window_last_t": window_ts[-1] if window_ts else None,
        "window_count": len(window_ts),
        "t6_rule": (result.get("decision") or {}).get("rule"),
    }

    # T4 must accept the window (A10: no clock_only / unknown / forming candle survives that)
    if _t4_state(validation) != "accepted":
        reasons.extend(validation_summary["reason_codes"] or ["window_not_accepted"])
    if any(o is None for o in opens):
        reasons.append(HTF_ALIGNMENT_INVALID)
        opens = [o for o in opens if o is not None]
    # A3/A11: every HTF candle on the UTC grid of its timeframe
    if any(not _on_grid(o, seconds) for o in opens):
        reasons.append(HTF_ALIGNMENT_INVALID)
    # A5/A12: no window candle may close after D (never filtered afterwards)
    if any(o + step > d for o in opens):
        reasons.append(HTF_ALIGNMENT_INVALID)
    # A10 (explicit as well): only tick-observed candles count as closed evidence
    closures = {(by_t.get(t) or {}).get("closure") for t in window_ts}
    if closures - {"tick_observed"}:
        reasons.append("closure_not_tick_observed")

    selected = opens[-1] if opens else None
    expected = _expected_open(d, step, sessions)
    alignment: dict[str, Any] = {
        "decision_time": _iso(d),
        "selected_open_t": _iso(selected) if selected else None,
        "selected_close_t": _iso(selected + step) if selected else None,
        "as_of_utc": _iso(selected + step) if selected else None,
        "expected_open_t": _iso(expected) if expected else None,
        "lag_candles": None,
    }
    if expected is None:
        reasons.append(HTF_ALIGNMENT_INVALID)
    elif selected is not None and selected + step <= d:
        alignment["lag_candles"] = _lag(selected, expected, step, sessions)
    fractions = _session_fractions(opens, step, sessions)
    session = {
        "config": sessions.name,
        "selected_fraction": fractions.get(_iso(selected)) if selected else None,
        "partial_candles": [t for t, f in fractions.items() if f < 1.0],
        "fractions": fractions,
    }

    context = None
    if not reasons:
        ctx = build_context(result, captured.get("t6"), captured.get("analysis"))
        if not ctx.available:
            reasons.append(HTF_ANALYSIS_REFUSED)
        elif ctx.as_of != selected + step:
            reasons.append(HTF_ALIGNMENT_INVALID)
        else:
            context = ctx
    status = "available" if not reasons and context is not None else "unavailable"
    return view(status, validation_summary, alignment, session, context, snapshot_ref)


# ---------------------------------------------------------------- 5.4 the combined context
@dataclass(frozen=True)
class MultiTimeframeContext:
    """The base context plus the HTF views some strategy declared (frozen; built once)."""

    base: StrategyContext
    decision_time: datetime
    analysed_at: datetime
    views: Mapping[str, TimeframeView]
    requirements: Mapping[str, tuple[TimeframeRequirement, ...]]


def build_multi_timeframe_context(
    base: StrategyContext,
    views: Sequence[TimeframeView],
    requirements: Mapping[str, tuple[TimeframeRequirement, ...]],
    *,
    analysed_at: datetime,
) -> MultiTimeframeContext:
    """Bind HTF views to the base context. One decision time (the base close) and one analysis
    clock for every view (A1/A4); a mismatch is a contract error."""
    at = _aware_utc(analysed_at, "analysed_at")
    if not base.available or base.as_of is None:
        raise TimeframeContractError("the base context is unavailable (M5: no HTF is used)")
    d = base.as_of.astimezone(UTC)
    by_tf: dict[str, TimeframeView] = {}
    for v in views:
        if v.decision_time != d:
            raise TimeframeContractError("view decision time differs from the base close (A4)")
        if v.analysed_at != at:
            raise TimeframeContractError("views must share one analysis clock (A1)")
        if v.base_timeframe != base.timeframe:
            raise TimeframeContractError("view built for another base timeframe")
        if v.timeframe in by_tf:
            raise TimeframeContractError(f"duplicate view {v.timeframe}")
        by_tf[v.timeframe] = v
    reqs = {}
    for sid, declared in requirements.items():
        valid = validate_requirements(tuple(declared))
        reqs[sid] = tuple(r for r in valid if r.base == base.timeframe)
    return MultiTimeframeContext(
        base=base,
        decision_time=d,
        analysed_at=at,
        views=freeze(by_tf),
        requirements=freeze(reqs),
    )


def _view_digest(v: TimeframeView) -> dict[str, Any]:
    return {
        "timeframe": v.timeframe,
        "status": v.status,
        "reasons": list(v.reasons),
        "validation": dict(v.validation),
        "alignment": dict(v.alignment),
        "session": {k: v.session[k] for k in ("config", "selected_fraction", "partial_candles")},
        "context_id": context_id(v.context) if v.context is not None else None,
    }


def multi_timeframe_context_id(mctx: MultiTimeframeContext) -> str:
    """Content id over the base market content and every view (runtime provenance excluded,
    as ``context_id`` does): equal market content gives an equal id."""
    content = {
        "version": TIMEFRAMES_VERSION,
        "base": context_id(mctx.base),
        "decision_time": _iso(mctx.decision_time),
        "views": {tf: _view_digest(v) for tf, v in sorted(mctx.views.items())},
    }
    return hashlib.sha256(canonical_json(content).encode("utf-8")).hexdigest()[:24]


# ---------------------------------------------------------------- 5.5 accessors
def _requirement(mctx: MultiTimeframeContext, strategy_id: str, timeframe: str):
    for r in mctx.requirements.get(strategy_id, ()):
        if r.timeframe == timeframe:
            return r
    return None


def _usable_view(
    mctx: MultiTimeframeContext, strategy_id: str, timeframe: str, need: str
) -> TimeframeView | Unavailable:
    req = _requirement(mctx, strategy_id, timeframe)
    if req is None or need not in req.needs:
        return Unavailable((HTF_NOT_DECLARED,))
    v = mctx.views.get(timeframe)
    if v is None:
        return Unavailable((HTF_VIEW_MISSING,))
    if not v.available:
        return Unavailable(tuple(v.reasons) or ("htf_view_unavailable",))
    reasons = []
    lag = v.alignment.get("lag_candles")
    if lag is None or lag > req.max_lag_candles:
        reasons.append(HTF_STALE)
    if not req.allow_partial_session and (v.session.get("selected_fraction") or 0.0) < 1.0:
        reasons.append(HTF_PARTIAL_SESSION)
    return Unavailable(tuple(reasons)) if reasons else v


def _check_moment(mctx: MultiTimeframeContext, moment: datetime) -> datetime:
    m = _aware_utc(moment, "moment")
    if m > mctx.decision_time:
        raise TimeframeContractError("an HTF read after the decision time is not allowed")
    return m


def htf_state(mctx: MultiTimeframeContext, strategy_id: str, timeframe: str, need: str):
    """A T6 market-condition state of the HTF as of its selected candle, or ``Unavailable``.
    ``undetermined`` (and the swing ``unavailable`` state) are unknowns, never values (M1)."""
    if need not in STATE_NEEDS:
        raise TimeframeContractError(f"{need!r} is not a state need")
    v = _usable_view(mctx, strategy_id, timeframe, need)
    if is_unavailable(v):
        return v
    value = getattr(v.context, _STATE_FIELD[need])
    if value in (None, UNDETERMINED, SWING_UNAVAILABLE):
        return Unavailable((HTF_STATE_UNDETERMINED,))
    return value


def htf_closed_by(
    mctx: MultiTimeframeContext, strategy_id: str, timeframe: str, moment: datetime
) -> tuple[Candle, ...] | Unavailable:
    """HTF candles closed at or before ``moment`` (``moment`` <= decision time)."""
    m = _check_moment(mctx, moment)
    v = _usable_view(mctx, strategy_id, timeframe, "candles")
    if is_unavailable(v):
        return v
    known = closed_by(v.context, m)
    return Unavailable((HTF_LEVELS_UNRECONSTRUCTABLE,)) if known is None else known


def htf_levels_at(
    mctx: MultiTimeframeContext, strategy_id: str, timeframe: str, side: str, moment: datetime
) -> list[dict[str, Any]] | Unavailable:
    """HTF levels **as they stood at** ``moment`` (event time, D-2): only pivots confirmed and
    the ATR known by then. There is no accessor for raw HTF clusters (L-P4)."""
    m = _check_moment(mctx, moment)
    v = _usable_view(mctx, strategy_id, timeframe, "levels")
    if is_unavailable(v):
        return v
    levels = levels_at(v.context, side, m)
    return Unavailable((HTF_LEVELS_UNRECONSTRUCTABLE,)) if levels is None else levels


def htf_last_swing_at(
    mctx: MultiTimeframeContext, strategy_id: str, timeframe: str, kind: str, moment: datetime
) -> dict[str, Any] | Unavailable:
    """The most recent HTF swing of ``kind`` confirmed at or before ``moment``."""
    m = _check_moment(mctx, moment)
    v = _usable_view(mctx, strategy_id, timeframe, "swings")
    if is_unavailable(v):
        return v
    swing = last_swing_at(v.context, kind, m)
    return Unavailable(("htf_no_confirmed_swing",)) if swing is None else swing


# ---------------------------------------------------------------- gate / context (M1-M5)
@dataclass(frozen=True)
class RequirementCheck:
    blocking: tuple[str, ...]  # gate requirements that are unavailable (-> not_evaluable)
    cautions: tuple[str, ...]  # context requirements that are unavailable (-> caution only)


def check_requirements(
    mctx: MultiTimeframeContext | None,
    strategy_id: str,
    requirements: Sequence[TimeframeRequirement],
    base: StrategyContext,
) -> RequirementCheck:
    """Evaluate a strategy's requirements for the base timeframe it is evaluated on.

    A gate whose data is unavailable blocks (the strategy becomes ``not_evaluable``); a context
    requirement only adds a caution. Every need is checked; ``Unavailable`` never counts as a
    value. A missing or foreign multi-timeframe context makes every requirement unavailable."""
    relevant = [r for r in requirements if r.base == base.timeframe]
    blocking, cautions = [], []
    for r in relevant:
        if mctx is None:
            reasons: tuple[str, ...] = (HTF_VIEW_MISSING,)
        elif mctx.base is not base:
            reasons = (HTF_ALIGNMENT_INVALID,)
        else:
            reasons = ()
            for need in r.needs:
                if need in STATE_NEEDS:
                    got = htf_state(mctx, strategy_id, r.timeframe, need)
                else:
                    got = _usable_view(mctx, strategy_id, r.timeframe, need)
                if is_unavailable(got):
                    reasons = tuple(dict.fromkeys((*reasons, *got.reasons)))
        if reasons:
            text = f"{r.timeframe} ({', '.join(reasons)})"
            (blocking if r.role == GATE else cautions).append(text)
    return RequirementCheck(tuple(blocking), tuple(cautions))
