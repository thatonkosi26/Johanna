"""Continuity classification (T3): what the missing candles between observed candles mean.

Pure and deterministic. Input: candles of ONE symbol and ONE timeframe (the ``t`` open times
of a ``LiveMarketService`` bars response), a ``SessionConfig``, and optionally the open times of
other symbols (``peers``) for cross-symbol comparison.

For every pair of consecutive candles, the candle slots between them are *missing*. A slot is
*required* when the schedule says the market was open during it (outside closures and the
reopen tolerance). Each gap gets exactly one classification:

- ``configured_closure``: no required slot is missing; the gap is a configured weekly/holiday
  closure, or a reopen within tolerance (``closure_kinds`` says which).
- ``expected_no_tick``: M1/M5 only; a short gap starting inside the configured daily rollover
  window and no longer than its maximum: the expected break.
- ``analytical_exclusion``: the only missing required slots are open times the caller
  deliberately excluded (``excluded_opens``), e.g. a future analysis policy; not a data gap.
- ``market_wide_unverified``: required slots are missing here and in every informative peer.
  Possibly a holiday or broker pause, possibly a shared feed problem: NOT treated as a
  legitimate closure.
- ``symbol_missing``: required slots are missing here while at least one peer has candles in
  them.
- ``unknown``: required slots are missing and no peer can inform the judgement.

Unexplained gaps carry ``possible_causes``. On M1/M5 a quiet market can produce no candle
("no_tick_interval") and that cannot be told apart from a feed interruption, so both are listed
and ``certainty`` is "uncertain".

What this does NOT do: prove continuity. Adjacent candles and positive tick volume do not show
that the feed covered every candle, so the summary never says "continuous"; the best verdict
is ``no_unexplained_gaps_detected``.

Peer evidence (Phase 2 Day 4). ``peers`` maps a symbol to its candle open times (the original,
unvalidated form, kept for compatibility) or to a ``peer_evidence`` record: a peer snapshot
validated **independently** -- same timeframe, another symbol, T2 ``live`` at the evaluation
time, and only ``tick_observed``, valid, grid-aligned candles that closed by the evaluation
time count as data; any other candle of the peer is *unusable* (neither data nor absence). A
peer informs a gap only if its usable data span the gap's required slots and none of those
slots is unusable. Peers never make a gap a closure: only the session calendar does
(``configured_closure``). Every non-closure gap records ``peer_status`` (``none_supplied`` /
``none_valid`` / ``not_covering`` / ``informative``), which peers were rejected and why, and
``peer_agreement`` (``conflicting`` when informative peers disagree).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from johanna.intelligence.analysis.sessions import (
    EXNESS_T0_PROVISIONAL,
    Closure,
    SessionConfig,
    closures_overlapping,
    in_rollover_window,
)
from johanna.intelligence.analysis.snapshot import evaluate_snapshot

TIMEFRAME_SECONDS = {
    "M1": 60,
    "M5": 300,
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H4": 14400,
    "D1": 86400,
}
NO_TICK_TIMEFRAMES = frozenset({"M1", "M5"})  # quiet markets can leave such slots empty

CONFIGURED_CLOSURE = "configured_closure"
EXPECTED_NO_TICK = "expected_no_tick"
ANALYTICAL_EXCLUSION = "analytical_exclusion"
MARKET_WIDE_UNVERIFIED = "market_wide_unverified"
SYMBOL_MISSING = "symbol_missing"
UNKNOWN = "unknown"
UNEXPLAINED = frozenset({MARKET_WIDE_UNVERIFIED, SYMBOL_MISSING, UNKNOWN})


def _parse(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo is not None else None
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo is not None else None


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _covered(start: datetime, end: datetime, spans: Sequence[tuple[datetime, datetime]]) -> bool:
    """Whether [start, end) is entirely inside the union of ``spans``."""
    cursor = start
    for span_start, span_end in sorted(spans):
        if span_start > cursor:
            break
        cursor = max(cursor, span_end)
        if cursor >= end:
            return True
    return cursor >= end


def _required(slot: datetime, step: timedelta, closures: Sequence[Closure]) -> bool:
    """A slot is required if the market was scheduled open during it, outside the closures
    and the reopen tolerance that follows each closure."""
    spans = [(c.start, c.reopen_deadline) for c in closures]
    return not _covered(slot, slot + step, spans)


def slot_required(slot: datetime, step: timedelta, closures: Sequence[Closure]) -> bool:
    """Public form of the required-slot rule (E1 recency uses T3's exact definition).

    ``closures`` must include every closure overlapping ``[slot, slot + step)`` (e.g. from
    ``closures_overlapping`` over a range containing the slot)."""
    return _required(slot, step, closures)


def _merged(spans: Iterable[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    merged: list[list[datetime]] = []
    for low, high in sorted(spans):
        if merged and low <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], high)
        else:
            merged.append([low, high])
    return [(low, high) for low, high in merged]


def rollover_spans(
    start: datetime, end: datetime, config: SessionConfig = EXNESS_T0_PROVISIONAL
) -> list[tuple[datetime, datetime]]:
    """The configured daily rollover windows (UTC) overlapping ``[start, end)``."""
    tz = config.tz
    day = start.astimezone(tz).date() - timedelta(days=1)
    last = end.astimezone(tz).date() + timedelta(days=1)
    spans = []
    while day <= last:
        low = datetime.combine(day, config.rollover_start, tzinfo=tz).astimezone(UTC)
        high = datetime.combine(day, config.rollover_end, tzinfo=tz).astimezone(UTC)
        if low < end and high > start:
            spans.append((low, high))
        day += timedelta(days=1)
    return spans


def scheduled_open_seconds(
    start: datetime, end: datetime, config: SessionConfig = EXNESS_T0_PROVISIONAL
) -> float:
    """Seconds of ``(start, end]`` the schedule expects ticks in: outside configured closures,
    their reopen tolerance and the daily rollover window. 0 when ``end <= start``."""
    if end <= start:
        return 0.0
    quiet = [(c.start, c.reopen_deadline) for c in closures_overlapping(start, end, config)]
    quiet += rollover_spans(start, end, config)
    open_seconds = (end - start).total_seconds()
    for low, high in _merged(quiet):
        low, high = max(low, start), min(high, end)
        if high > low:
            open_seconds -= (high - low).total_seconds()
    return max(open_seconds, 0.0)


PEER_EVIDENCE_VERSION = 1


def peer_evidence(
    snapshot: Any,
    *,
    symbol: str,
    timeframe: str,
    analysed_at: datetime,
    evaluated_symbol: str | None,
) -> dict[str, Any]:
    """One peer's continuity evidence, validated independently (pure; see module docstring).

    ``usable`` is False (the peer is ignored) when the snapshot is missing, names another symbol
    or timeframe, is the evaluated symbol itself, or is not T2 ``live`` at ``analysed_at``
    (stale, provisional or refused). Otherwise ``times`` are the open times of the candles that
    are closed (``tick_observed``), valid, on the timeframe grid and closed by ``analysed_at``;
    ``unusable`` are the peer's other candles (forming, clock-only, unknown closure, invalid,
    duplicated): they are neither data nor evidence of absence. Candles after ``analysed_at``
    are dropped (no future evidence)."""
    record: dict[str, Any] = {
        "version": PEER_EVIDENCE_VERSION,
        "symbol": symbol,
        "timeframe": timeframe,
        "usable": False,
        "reasons": [],
        "times": [],
        "unusable": [],
        "dropped_future": 0,
    }
    reasons = record["reasons"]
    if timeframe not in TIMEFRAME_SECONDS:
        raise ValueError(f"unsupported timeframe {timeframe!r}")
    if not isinstance(analysed_at, datetime) or analysed_at.utcoffset() is None:
        raise ValueError("analysed_at must be a timezone-aware datetime")
    if not isinstance(snapshot, Mapping):
        reasons.append("peer_unavailable")
        return record
    if evaluated_symbol is not None and symbol == evaluated_symbol:
        reasons.append("peer_is_evaluated_symbol")
    if snapshot.get("symbol") != symbol:
        reasons.append("peer_identity_mismatch")
    if snapshot.get("timeframe") != timeframe:
        reasons.append("peer_timeframe_mismatch")
    if reasons:
        return record
    state = (evaluate_snapshot(snapshot, analysed_at=analysed_at) or {}).get("state")
    if state != "live":
        reasons.append(f"peer_snapshot_{state or 'unknown'}")
        return record
    seconds = TIMEFRAME_SECONDS[timeframe]
    step = timedelta(seconds=seconds)
    bars = snapshot.get("bars") or {}
    good, bad = set(), set()
    for item in bars.get("items") or []:
        moment = _parse(item.get("t")) if isinstance(item, Mapping) else None
        if moment is None or int(moment.timestamp()) % seconds:
            reasons.append("peer_candle_timestamp_invalid")
            continue
        if moment + step > analysed_at:
            record["dropped_future"] += 1
            continue
        closed = item.get("closure") == "tick_observed"
        valid = item.get("valid") is True and not item.get("issues")
        (good if closed and valid else bad).add(moment)
    for item in bars.get("rejected") or []:  # T1 duplicates set aside: not clean evidence
        moment = _parse(item.get("t")) if isinstance(item, Mapping) else None
        if moment is not None:
            bad.add(moment)
    good -= bad
    record["times"] = [_iso(t) for t in sorted(good)]
    record["unusable"] = [_iso(t) for t in sorted(bad)]
    record["reasons"] = sorted(set(reasons))
    record["usable"] = bool(good)
    if not good:
        record["reasons"].append("peer_no_usable_candles")
    return record


def _peer_times(
    peers: Mapping[str, Any] | None,
) -> tuple[dict[str, tuple[set, datetime, datetime, set]], dict[str, list[str]]]:
    """Usable peer data ``{name: (times, first, last, unusable)}`` and rejected peers with
    their reasons. A plain iterable is the original, unvalidated form (times only)."""
    informative: dict[str, tuple[set, datetime, datetime, set]] = {}
    rejected: dict[str, list[str]] = {}
    for name, value in (peers or {}).items():
        if isinstance(value, Mapping):  # a peer_evidence record
            if not value.get("usable"):
                rejected[name] = list(value.get("reasons") or ["peer_not_usable"])
                continue
            times = value.get("times") or []
            unusable = {t for t in (_parse(v) for v in value.get("unusable") or []) if t}
        else:
            times, unusable = value, set()
        parsed = {t for t in (_parse(v) for v in times) if t is not None}
        if parsed:
            informative[name] = (parsed, min(parsed), max(parsed), unusable)
        else:
            rejected[name] = ["peer_no_usable_candles"]
    return informative, rejected


def analyse_continuity(
    bars: Sequence[Mapping[str, Any]],
    timeframe: str,
    *,
    symbol: str | None = None,
    config: SessionConfig = EXNESS_T0_PROVISIONAL,
    peers: Mapping[str, Iterable[Any]] | None = None,
    excluded_opens: Iterable[Any] = (),
) -> dict[str, Any]:
    """Classify the gaps between consecutive candles of one symbol and timeframe.

    ``bars``: candles with an ISO-8601 UTC ``t`` (open time) and optionally ``v``.
    ``peers``: other symbols' candle open times on the same timeframe (cross-symbol evidence).
    ``excluded_opens``: open times the caller deliberately removed from ``bars``.
    """
    if timeframe not in TIMEFRAME_SECONDS:
        raise ValueError(f"unsupported timeframe {timeframe!r}")
    step = timedelta(seconds=TIMEFRAME_SECONDS[timeframe])
    input_errors: list[dict[str, Any]] = []
    observed: dict[datetime, Mapping[str, Any]] = {}
    previous: datetime | None = None
    for index, bar in enumerate(bars):
        moment = _parse(bar.get("t") if isinstance(bar, Mapping) else None)
        if moment is None:
            raw = bar.get("t") if isinstance(bar, Mapping) else bar
            input_errors.append(
                {"index": index, "error": "missing_or_malformed_timestamp", "value": repr(raw)}
            )
            continue
        if int(moment.timestamp()) % TIMEFRAME_SECONDS[timeframe]:
            input_errors.append(
                {"index": index, "error": "not_aligned_to_timeframe", "value": _iso(moment)}
            )
            continue
        if moment in observed:
            input_errors.append(
                {"index": index, "error": "duplicate_timestamp", "value": _iso(moment)}
            )
            continue
        if previous is not None and moment < previous:
            input_errors.append({"index": index, "error": "out_of_order", "value": _iso(moment)})
        observed[moment] = bar
        previous = moment if previous is None else max(previous, moment)

    times = sorted(observed)
    excluded = {t for t in (_parse(v) for v in excluded_opens) if t is not None}
    informative_peers, rejected_peers = _peer_times(peers)
    supplied = bool(peers)
    gaps: list[dict[str, Any]] = []
    gap_before: dict[datetime, dict[str, Any]] = {}
    for earlier, later in zip(times, times[1:], strict=False):
        gap_start = earlier + step
        if later <= gap_start:
            continue
        gap = _classify_gap(
            gap_start, later, step, timeframe, config, excluded, informative_peers,
            rejected_peers, supplied,
        )  # fmt: skip
        gaps.append(gap)
        gap_before[later] = gap

    candles = []
    for position, moment in enumerate(times):
        bar = observed[moment]
        notes = []
        if position == 0:
            notes.append("first_in_window")  # nothing is known about what preceded it
        if timeframe == "D1" and moment.weekday() == 6:
            notes.append("sunday_partial_day")  # Exness Sunday D1: reopen to 00:00 UTC only
        if bar.get("v") == 0:
            notes.append("zero_tick_volume")
        gap = gap_before.get(moment)
        candles.append(
            {
                "t": _iso(moment),
                "gap_before": gap["classification"] if gap else None,
                "notes": notes,
            }
        )

    by_class: dict[str, int] = {}
    for gap in gaps:
        by_class[gap["classification"]] = by_class.get(gap["classification"], 0) + 1
    confirmed_missing = by_class.get(SYMBOL_MISSING, 0) + by_class.get(MARKET_WIDE_UNVERIFIED, 0)
    if confirmed_missing:
        verdict = "unexplained_gaps"
    elif by_class.get(UNKNOWN) or input_errors:
        verdict = "unknown"
    else:
        verdict = "no_unexplained_gaps_detected"
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "session_config": config.name,
        "bars_considered": len(times),
        "first_t": _iso(times[0]) if times else None,
        "last_t": _iso(times[-1]) if times else None,
        "input_errors": input_errors,
        "gaps": gaps,
        "candles": candles,
        "summary": {
            "verdict": verdict,
            "gaps_by_class": by_class,
            "unexplained_gaps": sum(by_class.get(name, 0) for name in UNEXPLAINED),
            "peers_considered": sorted(informative_peers),
            "peers_rejected": {k: rejected_peers[k] for k in sorted(rejected_peers)},
            "note": "Absence of detected gaps is not proof of continuous feed coverage.",
        },
    }


def _classify_gap(
    gap_start: datetime,
    gap_end: datetime,
    step: timedelta,
    timeframe: str,
    config: SessionConfig,
    excluded: set[datetime],
    peers: dict[str, tuple[set, datetime, datetime, set]],
    rejected: Mapping[str, list[str]] | None = None,
    supplied: bool = False,
) -> dict[str, Any]:
    closures = closures_overlapping(gap_start, gap_end, config)
    slots = []
    slot = gap_start
    while slot < gap_end:
        slots.append(slot)
        slot += step
    required = [s for s in slots if _required(s, step, closures)]
    required_missing = [s for s in required if s not in excluded]
    excluded_slots = [s for s in slots if s in excluded]
    kinds = {c.kind for c in closures if c.start < gap_end and c.end > gap_start}
    spanned = [c for c in closures if c.start < gap_end and gap_start < c.reopen_deadline]
    if spanned:
        # Judged against the last scheduled reopen the gap reaches (a Monday holiday extends
        # the weekend closure, so the weekend's own reopen is not the relevant one).
        last = max(spanned, key=lambda c: c.end)
        if gap_end > last.end:
            kinds.add("reopen_delay")  # the first candle came after the scheduled reopen
    closure_kinds = sorted(kinds)
    duration = gap_end - gap_start
    record: dict[str, Any] = {
        "start_utc": _iso(gap_start),
        "end_utc": _iso(gap_end),
        "duration_minutes": round(duration.total_seconds() / 60, 3),
        "missing_slots": len(slots),
        "required_missing_slots": len(required_missing),
        "excluded_slots": len(excluded_slots),
        "closure_kinds": closure_kinds,
        "possible_causes": [],
        "certainty": "configured",
        "peers_with_data": [],
        "peers_without_data": [],
    }
    if not required_missing:
        if excluded_slots and any(s in excluded for s in required):
            record["classification"] = ANALYTICAL_EXCLUSION
            record["certainty"] = "intentional"
        else:
            record["classification"] = CONFIGURED_CLOSURE
        return record
    if (
        timeframe in NO_TICK_TIMEFRAMES
        and in_rollover_window(gap_start, config)
        and duration <= config.rollover_max
        and not closures
    ):
        record["classification"] = EXPECTED_NO_TICK
        record["closure_kinds"] = ["daily_rollover"]
        record["possible_causes"] = ["daily_rollover_break"]
        return record

    causes = (
        ["no_tick_interval", "feed_interruption"]
        if timeframe in NO_TICK_TIMEFRAMES
        else ["feed_interruption", "missing_history"]
    )
    record["possible_causes"] = causes
    record["certainty"] = "uncertain"
    covering = {
        name: data
        for name, data in peers.items()
        if data[1] <= required_missing[0] and data[2] >= required_missing[-1]
    }
    # a peer whose own candle in a missing slot is unusable can say nothing about that slot
    informative = {
        name: data
        for name, data in covering.items()
        if not any(s in data[3] for s in required_missing)
    }
    with_data = sorted(
        name
        for name, (times, _, _, _) in informative.items()
        if any(s in times for s in required_missing)
    )
    record["peers_with_data"] = with_data
    record["peers_without_data"] = sorted(set(informative) - set(with_data))
    record["peers_rejected"] = {k: list(v) for k, v in sorted((rejected or {}).items())}
    record["peers_not_informative"] = sorted(set(peers) - set(informative))
    if informative:
        record["peer_status"] = "informative"
    elif peers:
        record["peer_status"] = "not_covering"
    elif supplied:
        record["peer_status"] = "none_valid"
    else:
        record["peer_status"] = "none_supplied"
    record["peer_agreement"] = (
        "conflicting"
        if with_data and record["peers_without_data"]
        else "consistent"
        if informative
        else None
    )
    if not informative:
        record["classification"] = UNKNOWN
    elif with_data:
        record["classification"] = SYMBOL_MISSING
    else:
        record["classification"] = MARKET_WIDE_UNVERIFIED
    return record
