"""Shared, validated market context for all four strategies (pure; one computation).

Built **once per evaluation** from the very objects T6 used (window candles, T5 analysis,
features and market conditions handed over by ``decision._evaluate``), so every strategy reads
the same validated market: no strategy recomputes indicators, swings, levels or regimes.

Only information available at the decision candle is used:
- confirmed pivots whose ``confirmed_at_utc`` is at or before the evaluated close;
- levels **reconstructed as they stood at the event time** (``levels_at``, D-2): T5's own
  clustering applied to the pivots confirmed by then, with the tolerance from the ATR known
  then -- a later pivot can never change a historical level's membership, strength, edges or
  eligibility (filtering today's clusters would let later pivots regroup earlier ones);
- closed window candles; a candle that is not ``tick_observed`` makes an event unusable.

``context_at`` gives an explicit historical evaluation time (D-4): the context as it stood at
an earlier candle close, from the candles closed and pivots confirmed by then, and the T6
market-condition states of that candle, which the caller must supply (H-2).

``classify_breach`` is the single breach classifier shared by breakout-and-retest and
liquidity-sweep (RQ-LS-3): one event is either an accepted break, a rejected breach or neither,
never both.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields, is_dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from johanna.intelligence.analysis.continuity import TIMEFRAME_SECONDS
from johanna.intelligence.analysis.engine import DEFAULT_PARAMETERS as T5_PARAMETERS
from johanna.intelligence.analysis.features import atr_validity, iso_utc, parse_utc
from johanna.intelligence.analysis.indicators import atr_series
from johanna.intelligence.analysis.market_states import MARKET_STATE_VOCABULARIES
from johanna.intelligence.analysis.structure import cluster_levels


# ---------------------------------------------------------------- read-only containers (Day 3)
class FrozenMap(dict):
    """A read-only mapping: every mutating method raises ``TypeError``.

    A ``dict`` subclass so the shared context stays JSON-serialisable and comparable with plain
    dicts. Copies (``copy.copy`` / ``copy.deepcopy``) are plain, mutable dicts that belong to the
    caller -- copying never hands out a writable view of the shared context."""

    __slots__ = ()

    def _refuse(self, *_args: Any, **_kwargs: Any) -> None:
        raise TypeError("the shared market context is read-only")

    __setitem__ = __delitem__ = _refuse
    clear = pop = popitem = setdefault = update = _refuse

    def __ior__(self, other: Any) -> FrozenMap:
        self._refuse()
        return self  # pragma: no cover

    def __copy__(self) -> dict[str, Any]:
        return dict(self)

    def __deepcopy__(self, memo: dict[int, Any]) -> dict[str, Any]:
        return {k: _thaw(v) for k, v in self.items()}

    def __reduce__(self) -> tuple[Any, ...]:
        return (dict, ({k: _thaw(v) for k, v in self.items()},))


def freeze(value: Any) -> Any:
    """A deep read-only copy: mappings become ``FrozenMap``, lists and tuples become tuples.
    Already-frozen values are returned as they are (idempotent)."""
    if isinstance(value, FrozenMap):
        return value
    if isinstance(value, Mapping):
        return FrozenMap({k: freeze(v) for k, v in value.items()})
    if isinstance(value, list | tuple):
        items = tuple(freeze(v) for v in value)
        if isinstance(value, tuple) and all(a is b for a, b in zip(items, value, strict=True)):
            return value
        return items
    if isinstance(value, set):
        return frozenset(value)
    return value


def _thaw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _thaw(v) for k, v in value.items()}
    if isinstance(value, tuple | list):
        return [_thaw(v) for v in value]
    return value


@dataclass(frozen=True)
class Candle:
    index: int
    t: str
    open_t: datetime
    o: float
    h: float
    low: float
    c: float
    observed: bool  # closure == tick_observed
    atr: float | None  # ATR14 at this candle; None unless valid under T6's rule (H-3)


@dataclass(frozen=True)
class StrategyContext:
    """The shared market context: everything a strategy may read, **read-only**.

    One instance is built per evaluation cycle (``build_context``) and handed to all four
    strategies. Attributes cannot be reassigned (frozen dataclass) and every nested container is
    frozen on construction (``FrozenMap`` / tuples, ``__post_init__``), so no strategy can change
    what another strategy reads. ``available`` False: strategies are not evaluable."""

    available: bool
    reason: str | None
    as_of: datetime | None = None
    as_of_utc: str | None = None
    symbol: str | None = None
    timeframe: str | None = None
    candles: tuple[Candle, ...] = ()
    price: float | None = None
    atr: float | None = None
    regime: str | None = None
    bias: str | None = None
    swing_state: str | None = None
    volatility: str | None = None
    momentum: str | None = None
    trend_strength: str | None = None
    levels_usable: bool = False
    levels: Mapping[str, Sequence[Mapping[str, Any]]] = field(default_factory=dict)
    swings: tuple[Mapping[str, Any], ...] = ()  # confirmed, confirmed_at <= as_of
    last_pivots: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # H_last/L_last
    gate_rule: str | None = None  # the T6 rule when the gate refused (R1/R2)
    step_seconds: int | None = None  # the timeframe's candle length (candle close = open + step)
    sr_tolerance_atr: float = T5_PARAMETERS.sr_tolerance_atr  # T5's clustering tolerance (x ATR)
    market_as_of_utc: str | None = None  # the candle the market-condition states belong to
    # where the context came from (T6 result: snapshot, window verdict, rule, versions)
    provenance: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "candles", tuple(self.candles))
        for name in ("levels", "swings", "last_pivots", "provenance"):
            object.__setattr__(self, name, freeze(getattr(self, name)))

    @property
    def last(self) -> Candle | None:
        return self.candles[-1] if self.candles else None


def _finite(value: Any) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and value == value
        and (abs(value) != float("inf"))
    )


MarketContext = StrategyContext  # the shared, read-only market-context object (roadmap Day 3)


def unavailable(
    reason: str, gate_rule: str | None = None, provenance: Mapping[str, Any] | None = None
) -> StrategyContext:
    return StrategyContext(
        available=False, reason=reason, gate_rule=gate_rule, provenance=provenance or {}
    )


def context_provenance(result: Mapping[str, Any]) -> dict[str, Any]:
    """The T6 result's own provenance of the evaluated window (nothing derived or invented)."""
    inputs = result.get("inputs") or {}
    decision = result.get("decision") or {}
    return {
        "context_version": CONTEXT_VERSION,
        "source": "T6 result",
        "decision_version": result.get("decision_version"),
        "snapshot_id": inputs.get("snapshot_id"),
        "analysis_version": inputs.get("analysis_version"),
        "analysis_status": inputs.get("analysis_status"),
        "validation_verdict": inputs.get("validation_verdict"),
        "window": inputs.get("window"),
        "provenance_mode": inputs.get("provenance"),
        "gate_passed": (result.get("gate") or {}).get("passed"),
        "t6_rule": decision.get("rule"),
        "t6_outcome": decision.get("outcome"),
        "evaluated_at_utc": result.get("evaluated_at_utc"),
    }


# ---------------------------------------------------------------- identity (roadmap Day 2/3)
CONTEXT_VERSION = 1  # the shape of the shared context; bump when its fields change


_SCALARS = (str, int, bool, type(None))  # bool is an int; listed for clarity


def _plain(value: Any) -> Any:
    """A JSON-ready, order-independent copy (dataclasses, mappings, sequences, datetimes).

    Fast paths first (scalars, dicts -- ``FrozenMap`` included --, sequences, candles): the whole
    context is serialised for its ``context_id`` on every evaluation cycle."""
    if isinstance(value, _SCALARS):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else repr(value)
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    if isinstance(value, Candle):  # every field, open_t included (integrity covers it too)
        return [value.index, value.t, value.open_t.timestamp(), value.o, value.h, value.low,
                value.c, value.observed, _plain(value.atr)]  # fmt: skip
    if isinstance(value, datetime):
        return iso_utc(value)
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: _plain(getattr(value, f.name)) for f in fields(value)}
    return repr(value)


def canonical_json(value: Any) -> str:
    """Deterministic JSON (sorted keys, no whitespace): the input of every content id."""
    return json.dumps(
        _plain(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


# Provenance fields that describe *this run*, not the market: a fresh snapshot id per request and
# the evaluation clock (T6's provenance-check texts also quote the snapshot id; see
# ``_structured_checks``). They are kept in the context, its reference and every decision record
# (audit), but they never enter the market-content identity.
RUNTIME_PROVENANCE_FIELDS = frozenset({"snapshot_id", "evaluated_at_utc"})


def _structured_checks(block: Any) -> Any:
    """T6's provenance verification block with its outcomes only: the mode, the overall result,
    the content binding and each check's id and pass/fail. The checks' free-text ``detail`` is
    left out: it quotes run-specific values (P1 quotes the snapshot id)."""
    if not isinstance(block, dict):
        return block
    out = {k: v for k, v in block.items() if k != "checks"}
    checks = block.get("checks")
    if isinstance(checks, list):
        out["checks"] = [
            {k: c.get(k) for k in ("id", "passed")} if isinstance(c, dict) else c for c in checks
        ]
    return out


def _market_view(plain: dict[str, Any]) -> dict[str, Any]:
    """The market-content view of an already serialised context (``_plain(ctx)``)."""
    provenance = {
        k: v for k, v in plain["provenance"].items() if k not in RUNTIME_PROVENANCE_FIELDS
    }
    if "provenance_mode" in provenance:
        provenance["provenance_mode"] = _structured_checks(provenance["provenance_mode"])
    return {**plain, "provenance": provenance}


def market_content(ctx: StrategyContext) -> dict[str, Any]:
    """The context as market content: every field, with the run-specific provenance fields
    (``RUNTIME_PROVENANCE_FIELDS``) left out of ``provenance`` and T6's provenance checks reduced
    to their outcomes (``_structured_checks``). Nothing is removed from the context itself."""
    return _market_view(_plain(ctx))


def _sha256_json(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)  # fmt: skip
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _digests(plain: dict[str, Any]) -> tuple[str, str]:
    """``(context_id, context_integrity)`` of a serialised context. The large part (everything but
    ``provenance``) is encoded and hashed once; the id combines it with the market view of the
    provenance, the integrity digest with the complete provenance."""
    core = _sha256_json({k: v for k, v in plain.items() if k != "provenance"})
    market = _market_view(plain)["provenance"]
    return _sha256_json([core, market]), _sha256_json([core, plain["provenance"]])


def context_identity(ctx: StrategyContext) -> tuple[str, str]:
    """``(context_id, context_integrity)`` from one serialisation of the context."""
    return _digests(_plain(ctx))


def context_id(ctx: StrategyContext) -> str:
    """Market-content identity of the shared context: the same candles (``open_t`` included),
    ATR values, levels, swings, states and market provenance give the same id, whichever snapshot
    or evaluation time produced them. Runtime provenance never changes it (D-1)."""
    return context_identity(ctx)[0]


def context_integrity(ctx: StrategyContext) -> str:
    """Integrity digest of the **complete** context -- every field, runtime provenance and each
    candle's ``open_t`` included. Used to prove the context was not changed during an evaluation
    cycle; it is not an identifier."""
    return context_identity(ctx)[1]


def context_reference(
    ctx: StrategyContext,
    t6_result: Mapping[str, Any] | None = None,
    *,
    known_id: str | None = None,
) -> dict[str, Any]:
    """What a strategy result records about the context it read (traceability). ``known_id``:
    the ``context_id`` already computed for this very context (``context_identity``)."""
    inputs = (t6_result or {}).get("inputs") or {}
    return {
        "context_id": known_id or context_id(ctx),
        "context_version": CONTEXT_VERSION,
        "available": bool(ctx.available),
        "symbol": ctx.symbol,
        "timeframe": ctx.timeframe,
        "as_of_utc": ctx.as_of_utc,
        "market_as_of_utc": ctx.market_as_of_utc,
        "snapshot_id": inputs.get("snapshot_id"),
        "candles": len(ctx.candles),
    }


def window_candles(raw: Sequence[Mapping[str, Any]]) -> tuple[Candle, ...]:
    """The window's candles with their per-candle ATR14 (T5 function and period).

    H-3: a candle's ATR is kept only when it is valid under **T6's own per-candle rule**
    (``features.atr_validity``: present, finite, converged at that candle, positive); otherwise
    it is ``None``. Wilder ATR depends on where the window starts until it has converged, so an
    unconverged value would let two windows over the same candles disagree on a level's
    tolerance. A ``None`` ATR makes every dependent step fail closed (levels cannot be
    reconstructed; a breach window is unusable): the strategy is ``not_evaluable``."""
    highs = [float(c["h"]) for c in raw]
    lows = [float(c["l"]) for c in raw]
    closes = [float(c["c"]) for c in raw]
    atr = atr_series(highs, lows, closes, T5_PARAMETERS.atr_period)
    return tuple(
        Candle(
            index=i,
            t=c["t"],
            open_t=parse_utc(c["t"]),
            o=float(c["o"]),
            h=highs[i],
            low=lows[i],
            c=closes[i],
            observed=c.get("closure") == "tick_observed",
            atr=atr[i] if atr_validity(atr, i)[0] else None,
        )
        for i, c in enumerate(raw)
    )


def build_context(
    result: Mapping[str, Any],
    t6: Mapping[str, Any] | None,
    analysis: Mapping[str, Any] | None,
) -> StrategyContext:
    """The shared context from the T6 result and the objects T6 itself used (``t6``:
    ``candles``, ``features``, ``market``). Fails closed with a reason."""
    decision = result.get("decision") or {}
    rule = decision.get("rule")
    origin = context_provenance(result)
    if not (result.get("gate") or {}).get("passed"):
        return unavailable("the T6 data gate refused this window (R1)", "R1", origin)
    if rule == "R2":
        return unavailable("provisional window: diagnostic only (R2)", "R2", origin)
    if not t6 or "candles" not in t6 or "features" not in t6 or "market" not in t6:
        return unavailable("the validated T6 inputs were not handed over", None, origin)
    features, market, raw = t6["features"], t6["market"], t6["candles"]
    as_of = parse_utc(features.get("as_of_utc"))
    if as_of is None or not raw:
        return unavailable("evaluated candle time unavailable", None, origin)
    candles = window_candles(raw)
    closes = [c.c for c in candles]
    dims = market.get("dimensions") or {}
    latest_atr = (features.get("latest") or {}).get("ATR14") or {}
    swings_t5 = ((analysis or {}).get("structure") or {}).get("swings") or {}
    confirmed = tuple(
        p
        for p in swings_t5.get("confirmed") or []
        if parse_utc(p.get("confirmed_at_utc")) is not None
        and parse_utc(p.get("confirmed_at_utc")) <= as_of
    )
    levels = features.get("levels") or {}
    pivots = {p["role"]: p for p in (features.get("swings") or {}).get("pivots") or []}
    sr_t5 = ((analysis or {}).get("structure") or {}).get("support_resistance") or {}
    multiple = sr_t5.get("tolerance_atr_multiple")
    return StrategyContext(
        available=True,
        reason=None,
        as_of=as_of,
        as_of_utc=features.get("as_of_utc"),
        symbol=result.get("symbol"),
        timeframe=result.get("timeframe"),
        candles=candles,
        price=closes[-1],
        atr=latest_atr.get("value") if latest_atr.get("usable") else None,
        regime=(dims.get("trend_regime") or {}).get("state"),
        bias=(dims.get("directional_bias") or {}).get("state"),
        swing_state=(dims.get("swing_structure") or {}).get("state"),
        volatility=(dims.get("volatility") or {}).get("state"),
        momentum=(dims.get("momentum") or {}).get("state"),
        trend_strength=(dims.get("trend_strength") or {}).get("state"),
        levels_usable=bool(levels.get("usable")),
        levels={
            "support": tuple(levels.get("support") or ()),
            "resistance": tuple(levels.get("resistance") or ()),
        },
        swings=confirmed,
        last_pivots=pivots,
        market_as_of_utc=features.get("as_of_utc"),
        step_seconds=TIMEFRAME_SECONDS.get(result.get("timeframe")),
        sr_tolerance_atr=multiple
        if _finite(multiple) and multiple > 0
        else (T5_PARAMETERS.sr_tolerance_atr),
        provenance=origin,
    )


# ---------------------------------------------------------------- causal reconstruction (D-2)
def _confirmed_at(pivot: Mapping[str, Any]) -> datetime | None:
    return parse_utc(pivot.get("confirmed_at_utc")) if isinstance(pivot, Mapping) else None


def closed_by(ctx: StrategyContext, moment: datetime) -> tuple[Candle, ...] | None:
    """The window candles closed at or before ``moment`` (``None`` without a known step)."""
    if not ctx.step_seconds:
        return None
    step = timedelta(seconds=ctx.step_seconds)
    return tuple(c for c in ctx.candles if c.open_t + step <= moment)


def atr_at(ctx: StrategyContext, moment: datetime) -> float | None:
    """ATR14 of the last candle closed at or before ``moment`` (what T5 would have used as
    its ATR reference then); ``None`` when unknown."""
    known = closed_by(ctx, moment)
    return known[-1].atr if known else None


def levels_at(ctx: StrategyContext, side: str, moment: datetime) -> list[dict[str, Any]] | None:
    """One side's T5 levels **as they stood at** ``moment`` (D-2).

    T5's own ``cluster_levels`` applied to the confirmed pivots of that side whose
    ``confirmed_at_utc`` is at or before ``moment``, with tolerance ``sr_tolerance_atr`` x the
    ATR known at ``moment``. Nothing confirmed or closed later can change the result.
    ``None`` (fail closed) when the ATR at ``moment`` is unknown or a pivot record is invalid."""
    kind = {"support": "low", "resistance": "high"}.get(side)
    atr = atr_at(ctx, moment)
    if kind is None or atr is None:
        return None
    members = []
    for p in ctx.swings:
        if not isinstance(p, Mapping) or p.get("type") not in ("low", "high"):
            return None
        confirmed = _confirmed_at(p)
        if confirmed is None or not _finite(p.get("price")) or parse_utc(p.get("pivot_t")) is None:
            return None
        if p["type"] == kind and confirmed <= moment:
            members.append(p)
    tolerance = ctx.sr_tolerance_atr * atr
    out = []
    for lvl in cluster_levels(members, tolerance):
        lvl["first_pivot_t"] = lvl["pivots"][0]["pivot_t"]
        lvl["known_at_utc"] = iso_utc(moment)
        lvl["tolerance"] = tolerance
        out.append(lvl)
    return out


def last_swing_at(ctx: StrategyContext, kind: str, moment: datetime) -> dict[str, Any] | None:
    """The most recent confirmed swing of ``kind`` ("low"/"high") known at ``moment`` --
    ``L_last``/``H_last`` as they stood then."""
    known = [
        p
        for p in ctx.swings
        if isinstance(p, Mapping)
        and p.get("type") == kind
        and _confirmed_at(p) is not None
        and _confirmed_at(p) <= moment
        and _finite(p.get("price"))
    ]
    if not known:
        return None
    latest = max(known, key=lambda p: parse_utc(p["pivot_t"]))
    return {
        "role": "L_last" if kind == "low" else "H_last",
        "type": kind,
        "price": latest["price"],
        "pivot_t": latest["pivot_t"],
        "confirmed_at_utc": latest["confirmed_at_utc"],
    }


# T6 market-condition dimension -> StrategyContext field (all six are required historically)
MARKET_DIMENSIONS = {
    "trend_regime": "regime",
    "directional_bias": "bias",
    "swing_structure": "swing_state",
    "volatility": "volatility",
    "momentum": "momentum",
    "trend_strength": "trend_strength",
}


def historical_market(t6_result: Mapping[str, Any]) -> dict[str, Any]:
    """The market-condition states of a T6 result, stamped with that result's own evaluated
    candle (``as_of_utc``) -- the only accepted form of historical states for ``context_at``."""
    return {
        "as_of_utc": t6_result.get("as_of_utc"),
        "dimensions": (t6_result.get("market_condition") or {}).get("dimensions"),
    }


def _market_states(market: Any, moment: datetime) -> tuple[dict[str, Any] | None, str | None]:
    """(fields, None) for complete, consistent historical states at ``moment`` whose every
    value is in its dimension's authoritative vocabulary (``market_states``); else
    (None, reason)."""
    if not isinstance(market, Mapping):
        return None, "historical T6 market-condition states are malformed"
    stamped = parse_utc(market.get("as_of_utc"))
    if stamped is None:
        return None, "historical T6 market-condition states carry no evaluated candle time"
    if stamped != moment:
        return None, (
            f"historical T6 market-condition states are for {iso_utc(stamped)}, not for the "
            f"evaluation time {iso_utc(moment)}"
        )
    dims = market.get("dimensions")
    if not isinstance(dims, Mapping):
        return None, "historical T6 market-condition states are malformed"
    fields, missing, unknown = {}, [], []
    for dimension, name in MARKET_DIMENSIONS.items():
        state = (
            (dims.get(dimension) or {}).get("state")
            if isinstance(dims.get(dimension), Mapping)
            else None
        )
        if not isinstance(state, str) or not state:
            missing.append(dimension)
        elif state not in MARKET_STATE_VOCABULARIES[dimension]:
            unknown.append(f"{dimension}={state!r}")
        else:
            fields[name] = state
    if missing:
        return None, f"historical T6 market-condition states incomplete: {', '.join(missing)}"
    if unknown:
        return None, (
            "historical T6 market-condition states contain values outside their dimension's "
            f"vocabulary: {', '.join(unknown)}"
        )
    return fields, None


def context_at(
    ctx: StrategyContext, moment: datetime, market: Mapping[str, Any] | None = None
) -> StrategyContext:
    """The context **as it stood at** the candle close ``moment`` (D-4): only the candles
    closed and the pivots confirmed by then; levels reconstructed with ``levels_at``; last
    swings, price and ATR as of then.

    Market-condition states (regime, bias, swing structure, volatility, momentum, trend
    strength) are T6 outputs for the evaluated candle and cannot be derived here (H-2):
    - at the context's own decision candle (``moment == ctx.as_of``) the current states are
      used unless ``market`` is given;
    - at an **earlier** candle close, ``market`` is **required**: T6's states for that candle,
      as built by ``historical_market(t6_result_at_moment)``. Current states are never reused.
    Missing, incomplete or inconsistent states (stamped for another candle), or a ``moment``
    that is not a candle close in the window, give an unavailable context -- every strategy is
    then ``not_evaluable``."""
    if not ctx.available:
        return ctx
    known = closed_by(ctx, moment)
    if not known or known[-1].open_t + timedelta(seconds=ctx.step_seconds) != moment:
        return unavailable("the evaluation time is not a candle close in this window")
    if market is None:
        if moment != ctx.as_of:
            return unavailable(
                f"historical T6 market-condition states required for {iso_utc(moment)}: the "
                "current states belong to a later candle and are never reused"
            )
        states = {name: getattr(ctx, name) for name in MARKET_DIMENSIONS.values()}
        market_as_of = ctx.market_as_of_utc
    else:
        states, why = _market_states(market, moment)
        if states is None:
            return unavailable(why)
        market_as_of = iso_utc(moment)
    swings = tuple(p for p in ctx.swings if (_confirmed_at(p) or moment) <= moment)
    view = replace(ctx, candles=known, swings=swings)
    support, resistance = levels_at(view, "support", moment), levels_at(view, "resistance", moment)
    pivots = {
        role: pivot
        for role, kind in (("L_last", "low"), ("H_last", "high"))
        if (pivot := last_swing_at(view, kind, moment)) is not None
    }
    return replace(
        view,
        as_of=moment,
        as_of_utc=iso_utc(moment),
        price=known[-1].c,
        atr=known[-1].atr,
        levels_usable=ctx.levels_usable and support is not None and resistance is not None,
        levels={"support": tuple(support or ()), "resistance": tuple(resistance or ())},
        last_pivots=pivots,
        market_as_of_utc=market_as_of,
        **states,
    )


def level_before(level: Mapping[str, Any], moment: datetime) -> dict[str, Any] | None:
    """A level's members confirmed at or before ``moment``. **Not causal composition** (D-2):
    the cluster itself was formed with later pivots, which can regroup earlier ones; strategies
    use ``levels_at`` instead. Kept only as a diagnostic of that difference."""
    members = [
        p
        for p in level.get("pivots") or []
        if parse_utc(p.get("confirmed_at_utc")) is not None
        and parse_utc(p.get("confirmed_at_utc")) <= moment
    ]
    if not members:
        return None
    prices = [p["price"] for p in members]
    return {
        "low": min(prices),
        "high": max(prices),
        "strength": len(members),
        "first_pivot_t": members[0]["pivot_t"],
        "latest_confirmed_at_utc": max(p["confirmed_at_utc"] for p in members),
    }


@dataclass(frozen=True)
class Breach:
    """One breach of a reference edge by the window's candles (classified once, shared)."""

    kind: str  # "accepted_break" | "rejected_breach" | "none" | "unusable"
    side: str  # "above" | "below": which way price went beyond the edge
    edge: float
    first_index: int | None = None  # first candle beyond (wick or close)
    extreme_index: int | None = None  # candle with the furthest excursion
    extreme: float | None = None
    reclaim_index: int | None = None  # first close back inside (rejected breach)
    break_index: int | None = None  # qualifying close beyond (accepted break)
    reason: str | None = None


def classify_breach(
    candles: Sequence[Candle],
    start: int,
    edge: float,
    side: str,
    *,
    break_close_atr: float,
    reclaim_window: int,
    acceptance_closes: int,
) -> Breach:
    """Classify the first breach of ``edge`` (going ``side``) at or after candle ``start``.

    - **rejected_breach** (sweep domain): price trades beyond the edge, and the breaching candle
      or one of the next ``reclaim_window`` candles closes back inside, before
      ``acceptance_closes`` consecutive closes beyond occur;
    - **accepted_break** (breakout domain): a close beyond the edge by ``break_close_atr`` x
      ATR, with no close back inside within ``reclaim_window`` candles of the breach;
    - **none**: no candle traded beyond the edge; **unusable**: a needed candle is not
      ``tick_observed`` or lacks ATR.
    Deterministic and exclusive: one breach has exactly one classification.
    """
    above = side == "above"

    def beyond_wick(c: Candle) -> bool:
        return c.h > edge if above else c.low < edge

    def beyond_close(c: Candle) -> bool:
        return c.c > edge if above else c.c < edge

    first = next((c.index for c in candles[start:] if beyond_wick(c)), None)
    if first is None:
        return Breach("none", side, edge)
    window = candles[first : first + reclaim_window + 1]
    if any(not c.observed or c.atr is None for c in window):
        return Breach("unusable", side, edge, first, reason="a breach candle is not tick_observed")
    extreme_c = max(window, key=lambda c: c.h) if above else min(window, key=lambda c: c.low)
    extreme = extreme_c.h if above else extreme_c.low
    streak = 0
    for c in window:
        if beyond_close(c):
            streak += 1
            if streak >= acceptance_closes:
                break
        else:
            return Breach(
                "rejected_breach",
                side,
                edge,
                first,
                extreme_c.index,
                extreme,
                reclaim_index=c.index,
            )
    if streak < acceptance_closes and len(window) < reclaim_window + 1:
        return Breach(
            "pending",
            side,
            edge,
            first,
            extreme_c.index,
            extreme,
            reason="the reclaim window has not completed: not yet classifiable",
        )
    qualifying = next(
        (c.index for c in window if beyond_close(c) and abs(c.c - edge) >= break_close_atr * c.atr),
        None,
    )
    if qualifying is None:
        return Breach(
            "none",
            side,
            edge,
            first,
            extreme_c.index,
            extreme,
            reason="closes beyond the edge did not reach the break distance",
        )
    return Breach(
        "accepted_break", side, edge, first, extreme_c.index, extreme, break_index=qualifying
    )
