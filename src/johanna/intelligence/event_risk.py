"""R-Phase 5: economic-calendar event risk for one opportunity cycle (pure).

An input to the single final-decision resolver (``final_decision``), never a decision owner of
its own. It can only restrict (WAIT); it never upgrades anything.

Provider vocabulary (evidence: the existing Forex Factory weekly JSON export through the existing
adapter and cache, live fetch 2026-12-04 19:40:54 UTC, 106 events): impact labels ``High``,
``Medium``, ``Low``; currency labels ``EUR USD GBP JPY AUD CAD NZD CHF CNY`` and ``ALL`` (the
provider's ``All``, normalised to upper case by the adapter; observed on OPEC meetings).

- **Impact (DD-19)**: exact, case-sensitive mapping ``High -> high`` (30 min before and after),
  ``Medium -> medium`` (15/15), ``Low -> low`` (no restriction). Anything else is ``unknown``
  and fails closed with the widest window.
- **Relevance (DD-24)**: an event applies when its currency is either leg of the pair. ``ALL``
  applies to every pair. A missing or unknown currency cannot be ruled out: inside a window with
  a high, medium or unknown impact it restricts (WAIT).
- **Windows (DD-18/20)**: an event restricts when ``[event - before, event + after]`` intersects
  ``[cycle instant, proposal valid_until]`` (inclusive).
- **Freshness (DD-21)**: the existing rule, ``0 <= now - retrieved_at <= 6 h``.
- **Coverage (DD-22)**: the export covers the Sunday-Saturday week in US Eastern time containing
  its retrieval instant; every event must lie inside it (else coverage is unknown), and the
  required interval ``[instant - 30 min, valid_until + 30 min]`` must lie inside it.

Missing, stale, malformed or incomplete calendar data is never "no events": it gives WAIT.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from johanna.intelligence.opportunities import pair_legs, parse_utc

EVENT_RISK_VERSION = 1
MAX_AGE = timedelta(hours=6)  # the existing CachedEconomicCalendar / CalendarService rule
IMPACT_MAP = {"High": "high", "Medium": "medium", "Low": "low"}  # exact provider labels
WINDOWS = {  # (before, after) per internal impact level (DD-18); low has no restriction
    "high": (timedelta(minutes=30), timedelta(minutes=30)),
    "medium": (timedelta(minutes=15), timedelta(minutes=15)),
    "unknown": (timedelta(minutes=30), timedelta(minutes=30)),  # fail closed: widest window
}
WIDEST = timedelta(minutes=30)
PROVIDER_CURRENCIES = frozenset({"EUR", "USD", "GBP", "JPY", "AUD", "CAD", "NZD", "CHF", "CNY"})
ALL_CURRENCIES_LABEL = "ALL"  # provider "All": applies to every pair (never ignored or mapped)
PROVIDER_WEEK_ZONE = ZoneInfo("America/New_York")
SOURCE_DESCRIPTION = (
    "Forex Factory weekly JSON export (https://nfs.faireconomy.media/ff_calendar_thisweek.json) "
    "through the existing ForexFactoryWeeklyJsonProvider, CachedEconomicCalendar (6 h maximum "
    "age, 6 h minimum fetch interval) and WeeklySnapshotCache"
)

# Restriction codes (all temporary: they give WAIT).
CALENDAR_UNAVAILABLE = "CALENDAR_UNAVAILABLE"
CALENDAR_STALE = "CALENDAR_STALE"
CALENDAR_MALFORMED = "CALENDAR_MALFORMED"
CALENDAR_COVERAGE_INCOMPLETE = "CALENDAR_COVERAGE_INCOMPLETE"
CALENDAR_EVENT_WINDOW = "CALENDAR_EVENT_WINDOW"
CALENDAR_UNCLASSIFIED_EVENT = "CALENDAR_UNCLASSIFIED_EVENT"


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z") if value else None


def map_impact(label: Any) -> str:
    """Exact provider label -> internal level; anything else is ``unknown`` (fail closed)."""
    return IMPACT_MAP.get(label, "unknown") if isinstance(label, str) else "unknown"


def provider_week(retrieved_at: datetime) -> tuple[datetime, datetime]:
    """The Sunday-Saturday US Eastern week containing ``retrieved_at``, as UTC instants."""
    local = retrieved_at.astimezone(PROVIDER_WEEK_ZONE)
    sunday = (local - timedelta(days=(local.weekday() + 1) % 7)).date()
    start = datetime(sunday.year, sunday.month, sunday.day, tzinfo=PROVIDER_WEEK_ZONE)
    nxt = sunday + timedelta(days=7)
    end = datetime(nxt.year, nxt.month, nxt.day, tzinfo=PROVIDER_WEEK_ZONE)
    return start.astimezone(UTC), end.astimezone(UTC)


def relevance(currency: Any, legs: tuple[str, str]) -> str:
    """``applies`` | ``not_applicable`` | ``unclassified`` for one event currency."""
    if currency == ALL_CURRENCIES_LABEL:
        return "applies"
    if not isinstance(currency, str) or currency not in PROVIDER_CURRENCIES:
        return "unclassified"
    return "applies" if currency in legs else "not_applicable"


def snapshot_view(snapshot: Any, source_error: str | None, now: datetime) -> dict[str, Any]:
    """Trust of the cached snapshot for this cycle: ``usable`` or one restriction code."""
    view: dict[str, Any] = {
        "source": SOURCE_DESCRIPTION,
        "status": "unusable",
        "code": None,
        "reason": None,
        "retrieved_at_utc": None,
        "age_seconds": None,
        "event_count": None,
        "coverage": None,
        "events": [],
    }
    if snapshot is None:
        view["code"] = CALENDAR_UNAVAILABLE
        view["reason"] = f"no calendar snapshot is available ({source_error or 'none cached'})"
        return view
    try:
        retrieved = snapshot.retrieved_at_utc
        events = list(snapshot.events)
        if retrieved.tzinfo is None or retrieved.utcoffset() is None:
            raise ValueError("naive retrieval time")
    except (AttributeError, TypeError, ValueError):
        view["code"], view["reason"] = CALENDAR_MALFORMED, "the calendar snapshot is malformed"
        return view
    age = now - retrieved
    view["retrieved_at_utc"] = _iso(retrieved)
    view["age_seconds"] = round(age.total_seconds(), 1)
    view["event_count"] = len(events)
    if not timedelta(0) <= age <= MAX_AGE:
        view["code"] = CALENDAR_STALE
        view["reason"] = (
            f"the calendar snapshot is stale (retrieved {view['retrieved_at_utc']}, maximum age "
            f"{int(MAX_AGE.total_seconds() // 3600)} h)"
        )
        return view
    start, end = provider_week(retrieved)
    rows = []
    outside = 0
    for e in events:
        when = getattr(e, "scheduled_at_utc", None)
        if when is not None and (
            not isinstance(when, datetime) or when.tzinfo is None or when.utcoffset() is None
        ):
            view["code"] = CALENDAR_MALFORMED
            view["reason"] = "a calendar event has a naive or unreadable time"
            return view
        if when is not None and not start <= when < end:
            outside += 1
        rows.append(
            {
                "event_name": getattr(e, "event_name", None),
                "currency": getattr(e, "currency", None),
                "impact_label": getattr(e, "impact", None),
                "impact": map_impact(getattr(e, "impact", None)),
                "scheduled_at_utc": _iso(when),
                "_when": when,
            }
        )
    view["coverage"] = {
        "start_utc": _iso(start),
        "end_utc": _iso(end),
        "rule": "provider week: Sunday-Saturday, US Eastern time, containing the retrieval time",
    }
    if outside:
        view["code"] = CALENDAR_COVERAGE_INCOMPLETE
        view["reason"] = (
            f"{outside} event(s) lie outside the expected provider week: coverage cannot be "
            "established"
        )
        return view
    view["status"], view["events"] = "usable", rows
    return view


def assess_opportunity(
    view: Mapping[str, Any], symbol: Any, instant: datetime, valid_until: datetime | None
) -> dict[str, Any]:
    """Calendar restrictions for one actionable opportunity (a list; empty means clear)."""
    restrictions: list[dict[str, Any]] = []
    out: dict[str, Any] = {
        "symbol": symbol,
        "interval": {"from_utc": _iso(instant), "to_utc": _iso(valid_until or instant)},
        "restrictions": restrictions,
        "considered_events": 0,
        "clear": False,
    }
    if view.get("status") != "usable":
        restrictions.append({"code": view.get("code"), "reason": view.get("reason")})
        return out
    legs = pair_legs(symbol)
    if legs is None:
        restrictions.append(
            {
                "code": CALENDAR_UNCLASSIFIED_EVENT,
                "reason": f"the currency legs of {symbol!r} cannot be established",
            }
        )
        return out
    end = valid_until or instant
    coverage = view.get("coverage") or {}
    c_start, c_end = parse_utc(coverage.get("start_utc")), parse_utc(coverage.get("end_utc"))
    if (
        c_start is None
        or c_end is None
        or not (c_start <= instant - WIDEST and end + WIDEST < c_end)
    ):
        restrictions.append(
            {
                "code": CALENDAR_COVERAGE_INCOMPLETE,
                "reason": "the required event window extends beyond the covered provider week "
                f"({coverage.get('start_utc')} to {coverage.get('end_utc')}): incomplete "
                "coverage is never read as no events",
            }
        )
        return out
    for e in view.get("events") or []:
        impact = e["impact"]
        if impact == "low":
            continue  # no low-impact restriction is defined (none is invented)
        rel = relevance(e["currency"], legs)
        if rel == "not_applicable":
            continue
        out["considered_events"] += 1
        before, after = WINDOWS[impact]
        when = e["_when"]
        label = f"{e['event_name']} ({e['currency']}, impact {e['impact_label']!r})"
        if when is None:
            restrictions.append(
                {
                    "code": CALENDAR_UNCLASSIFIED_EVENT,
                    "reason": f"{label} has no scheduled time and may fall inside the window",
                    "event": {k: v for k, v in e.items() if k != "_when"},
                }
            )
            continue
        if when - before <= end and when + after >= instant:
            code = (
                CALENDAR_EVENT_WINDOW
                if rel == "applies" and impact != "unknown"
                else CALENDAR_UNCLASSIFIED_EVENT
            )
            why = (
                f"{label} at {_iso(when)} is within its {int(before.total_seconds() // 60)}-minute "
                f"before / {int(after.total_seconds() // 60)}-minute after window"
            )
            if impact == "unknown":
                why += "; the impact label is not in the provider vocabulary (fail closed)"
            if rel == "unclassified":
                why += "; the event currency cannot be classified (fail closed)"
            restrictions.append(
                {
                    "code": code,
                    "reason": why,
                    "event": {k: v for k, v in e.items() if k != "_when"},
                }
            )
    out["clear"] = not restrictions
    return out


def assess_calendar(
    snapshot: Any,
    source_error: str | None,
    opportunities: Sequence[Mapping[str, Any]],
    *,
    instant: datetime,
    now: datetime,
) -> dict[str, Any]:
    """Calendar assessment of every actionable opportunity of a cycle."""
    view = snapshot_view(snapshot, source_error, now)
    per = {}
    for o in opportunities:
        if not o.get("actionable"):
            continue
        valid_until = parse_utc((o.get("re") or {}).get("valid_until_utc"))
        per[o["opportunity_id"]] = assess_opportunity(view, o.get("symbol"), instant, valid_until)
    public = {k: v for k, v in view.items() if k != "events"}
    public["relevant_events"] = [
        {k: v for k, v in e.items() if k != "_when"}
        for e in view.get("events") or []
        if e["impact"] != "low"
    ]
    return {
        "event_risk_version": EVENT_RISK_VERSION,
        "snapshot": public,
        "impact_map": dict(IMPACT_MAP),
        "windows_minutes": {
            k: [int(b.total_seconds() // 60), int(a.total_seconds() // 60)]
            for k, (b, a) in WINDOWS.items()
        },
        "opportunities": per,
    }
