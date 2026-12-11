"""Read-only inspection of user-supplied MT5 bar exports (EURUSD/GBPUSD/USDJPY x H1/H4/D1).

Nothing is converted, imported or written: the inspection produces a report only. The original
timestamps are kept exactly as exported; a UTC view is computed in memory **only** when the
timestamp semantics are established, and only to check alignment, gaps and coverage.

Timestamp safety (``docs/JOHANNA_EXNESS_HISTORICAL_DATA_GUIDE.md``):

- MT5 bar times are the trade server's **wall clock** (bar open), whatever the export format.
  They are never read as UTC by default, and no fixed offset is ever applied.
- The user must *declare* the server clock: an IANA zone plus a whole-hour shift (the
  ``ServerClock`` model of the live adapter, DST from the zone database). No declaration ->
  ``UNKNOWN``; conversion refused.
- A declaration is only **established** by evidence. H1 data are checked against the FX
  weekly close (Friday 17:00 New York, so the last H1 bar of a week opens at 16:00 New York)
  in every week, including the weeks where US and EU daylight saving disagree -- the weeks that
  expose a wrong DST rule. Any contradiction -> ``INCONSISTENT``; too little evidence ->
  ``UNKNOWN``.
- H4 and D1 bars cannot show the weekly close to the hour; they are ``UNKNOWN`` unless an
  established H1 report for the same declared server clock is supplied
  (``ESTABLISHED_VIA_H1``).
- Wall times that a DST zone repeats or skips cannot be converted; they are counted and make
  the status ``UNKNOWN``.

Supported formats: the MT5 terminal "Bars" export (``<DATE> <TIME> <OPEN> ...`` header, tab
or comma separated; D1 may omit ``<TIME>``), the same without a header (9 columns), and a
``time,open,high,low,close[,tick_volume,spread,real_volume]`` CSV as written from the
MetaTrader5 Python package (``time`` = epoch seconds **of server wall clock**, or a
``YYYY-MM-DD HH:MM[:SS]`` text of it).

Version 2 additions (EURUSDc H1 investigation, 2026-11-21):

- **Exact instrument identity.** ``symbol`` is the broker's exact symbol (e.g. ``EURUSDc``);
  it is reported unchanged next to its price family (``EURUSD``) and never mapped onto it.
  A file name naming another exact symbol is a problem.
- **Content anomalies** (H1/H4; never repaired or removed): rows isolated from both neighbours
  by more than one step are classified as a daily-granularity section, an embedded daily
  aggregate (an isolated 00:00 row whose open/high/low equal the aggregate of the same date's
  later rows), a weekend isolated row, or an isolated row. Timestamp alignment alone cannot
  catch these. The first three are blocking when they fall in the protocol's development
  warm-up, development or out-of-sample windows.
- **Convention support**: ``CONFIRMED_BY_EVIDENCE``, ``PARTIALLY_SUPPORTED`` (contiguous spans
  pass the weekly-close rule) or ``UNRESOLVED``. Only an established status allows conversion.
- **Session boundaries**: runs of weeks whose opening or closing bar deviates from the FX
  week under the declared clock are reported (open-only, close-only, equal offset at both
  ends), so a session-hours change is not confused with a clock offset (and vice versa).

Version 3 (2026-11-21, c2 correction): year-end weeks are no longer skipped wholesale. Weeks
are grouped by the New York trading week (not split at holiday gaps) and every complete week
is classified from its actual boundary bars: ``on_time``, ``early``, ``late``, ``holiday``
(only for the specific closures 24/25/31 December and 1 January, with the observed evidence
recorded) or ``incomplete`` (a boundary that cannot be compared, e.g. a week ending before
Friday without a holiday, or an early Friday close whose preceding hours are not contiguous).
An early opening needs an observed bar, so missing data can never create one.
"""

from __future__ import annotations

import csv
import math
import re
from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from johanna.integrations.adapters.mt5 import MT5AdapterError, ServerClock
from johanna.research.replay.config import FROZEN_PROTOCOL
from johanna.research.replay.dataset import parse_utc

TOOL = "johanna.history_exports"
TOOL_VERSION = 3
STEPS = {"H1": 3600, "H4": 14400, "D1": 86400}
SYMBOLS = ("EURUSD", "GBPUSD", "USDJPY")  # price families
_SYMBOL = re.compile(r"(EURUSD|GBPUSD|USDJPY)([A-Za-z0-9._-]{0,12})")
BLOCKING_KINDS = ("daily_granularity_section", "embedded_daily_aggregate", "weekend_isolated_row")
SPAN_MIN_WEEKS = 26  # a partially supported span must hold at least half a year of weeks
WINDOW = 661  # required_candles(DEFAULT_DECISION_PARAMETERS); checked in the tests
NEW_YORK = ZoneInfo("America/New_York")
LONDON = ZoneInfo("Europe/London")
EPOCH = datetime(1970, 1, 1)
MAX_PROBLEMS = 50

ESTABLISHED = "ESTABLISHED"
ESTABLISHED_VIA_H1 = "ESTABLISHED_VIA_H1"
UNKNOWN = "UNKNOWN"
INCONSISTENT = "INCONSISTENT"

_HEADER_NAMES = {
    "date": "date",
    "time": "time",
    "open": "open",
    "high": "high",
    "low": "low",
    "close": "close",
    "tickvol": "tick_volume",
    "tick_volume": "tick_volume",
    "vol": "real_volume",
    "volume": "real_volume",
    "real_volume": "real_volume",
    "spread": "spread",
}
_FILENAME = re.compile(r"^([A-Z]{6}[A-Za-z0-9.]*?)[_\- ]+(M\d+|H\d+|D1|W1|MN1)(?![A-Za-z0-9])")


def instrument_identity(symbol: str) -> dict[str, Any]:
    """The exact broker symbol and its price family; the symbol is never rewritten."""
    match = _SYMBOL.fullmatch(symbol or "")
    if not match:
        raise ValueError(
            f"symbol {symbol!r} must be an exact broker symbol of the {SYMBOLS} price families "
            "(e.g. EURUSDc)"
        )
    family, suffix = match.groups()
    return {
        "broker_symbol": symbol,
        "price_family": family,
        "suffix": suffix,
        "note": "the exact broker symbol is the identity; the price family only selects the "
        "price scale. Costs, contract specification and execution are not assumed equal "
        "across symbols of one family",
    }


def _split(line: str, delimiter: str) -> list[str]:
    return [part.strip() for part in next(csv.reader([line], delimiter=delimiter))]


def _delimiter(line: str) -> str:
    for candidate in ("\t", ";", ","):
        if candidate in line:
            return candidate
    return " "


def _wall_mt5(date_text: str, time_text: str | None) -> datetime:
    text = f"{date_text} {time_text or '00:00:00'}"
    for fmt in ("%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    raise ValueError(f"unrecognised MT5 date/time {text!r}")


def _wall_rates(text: str) -> datetime:
    if re.fullmatch(r"\d{9,11}", text):
        return EPOCH + timedelta(seconds=int(text))  # server wall clock as epoch, NOT UTC
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    raise ValueError(f"unrecognised time {text!r}")


def _number(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def parse_export(text: str) -> dict[str, Any]:
    """Parse an export without repairing anything; every unreadable row is a problem."""
    lines = [(n, raw.strip()) for n, raw in enumerate(text.splitlines(), 1) if raw.strip()]
    result: dict[str, Any] = {"format": None, "delimiter": None, "columns": [], "rows": []}
    problems: list[str] = []
    if not lines:
        return {**result, "problems": ["the file is empty"]}
    delimiter = _delimiter(lines[0][1])
    first = _split(lines[0][1], delimiter)
    lowered = [token.strip("<> ").lower().replace(" ", "_") for token in first]
    if any(token.startswith("<") and token.endswith(">") for token in first):
        fmt, data = "mt5_terminal_bars", lines[1:]
        index = {_HEADER_NAMES[k]: i for i, k in enumerate(lowered) if k in _HEADER_NAMES}
        need = {"date", "open", "high", "low", "close"}
    elif lowered and lowered[0] == "time" and {"open", "high", "low", "close"} <= set(lowered):
        fmt, data = "mt5_rates_csv", lines[1:]
        index = {_HEADER_NAMES[k]: i for i, k in enumerate(lowered) if k in _HEADER_NAMES}
        need = {"time", "open", "high", "low", "close"}
    elif len(first) == 9:
        fmt, data = "mt5_terminal_bars_headerless", lines
        names = ("date", "time", "open", "high", "low", "close", "tick_volume", "real_volume")
        index = {name: i for i, name in enumerate(names)} | {"spread": 8}
        need = set()
    else:
        return {**result, "problems": ["unrecognised format (see the guide's supported formats)"]}
    result.update(format=fmt, delimiter=delimiter, columns=first if data is not lines else [])
    if not need <= index.keys():
        return {
            **result,
            "problems": [f"header lacks required columns {sorted(need - index.keys())}"],
        }
    width = len(first)
    for number, line in data:
        fields = _split(line, delimiter)
        if len(fields) != width:
            problems.append(f"line {number}: {len(fields)} fields, expected {width}")
            continue
        try:
            if fmt == "mt5_rates_csv":
                original = fields[index["time"]]
                wall = _wall_rates(original)
            else:
                time_text = fields[index["time"]] if "time" in index else None
                original = (
                    f"{fields[index['date']]} {time_text}" if time_text else fields[index["date"]]
                )
                wall = _wall_mt5(fields[index["date"]], time_text)
        except ValueError as exc:
            problems.append(f"line {number}: {exc}")
            continue
        prices = [_number(fields[index[k]]) for k in ("open", "high", "low", "close")]
        if None in prices:
            problems.append(f"line {number}: non-numeric or non-finite price")
            continue
        spread = _number(fields[index["spread"]]) if "spread" in index else None
        tick_volume = _number(fields[index["tick_volume"]]) if "tick_volume" in index else None
        real_volume = _number(fields[index["real_volume"]]) if "real_volume" in index else None
        result["rows"].append(
            {
                "line": number,
                "original_time": original,
                "wall": wall,
                "o": prices[0],
                "h": prices[1],
                "l": prices[2],
                "c": prices[3],
                "spread": spread,
                "tick_volume": tick_volume,
                "real_volume": real_volume,
            }
        )
    result["problems"] = problems
    result["has_time_column"] = "time" in index
    result["has_spread_column"] = "spread" in index
    return result


def _misaligned(wall: datetime, step: int) -> bool:
    """Bar open not on a timeframe boundary of the *source* (server) clock."""
    if wall.minute or wall.second or wall.microsecond:
        return True
    if step == 14400:
        return wall.hour % 4 != 0
    if step == 86400:
        return wall.hour != 0
    return False


def _hint(filename: str | None) -> dict[str, Any]:
    match = _FILENAME.match(filename or "")
    return {"symbol": match.group(1), "timeframe": match.group(2)} if match else {}


def _isolated(walls: list[datetime], step: int) -> list[int]:
    """Rows more than one step away from both neighbours (file ends count as far)."""
    s = timedelta(seconds=step)
    n = len(walls)
    return [
        i
        for i in range(n)
        if (i == 0 or walls[i] - walls[i - 1] > s) and (i == n - 1 or walls[i + 1] - walls[i] > s)
    ]


def _protocol_window(walls: list[datetime], step: int) -> dict[str, Any] | None:
    """Row ranges the protocol could read, on the source clock with a one-day margin
    (the clock may be unknown): development warm-up, development and out-of-sample."""
    margin = timedelta(days=1)
    delta = timedelta(seconds=step)
    dev_start, dev_end = (parse_utc(x).replace(tzinfo=None) for x in FROZEN_PROTOCOL.development)
    oos_end = parse_utc(FROZEN_PROTOCOL.out_of_sample[1]).replace(tzinfo=None)
    first_dev = next((i for i, w in enumerate(walls) if w + delta >= dev_start - margin), None)
    if first_dev is None:
        return None
    return {
        "warmup_from": max(0, first_dev - (WINDOW - 1)),
        "first_development": first_dev,
        "out_of_sample_from_wall": dev_end - margin,
        "last": max((i for i, w in enumerate(walls) if w <= oos_end + margin), default=-1),
    }


def classify_isolated_rows(rows: list[Mapping[str, Any]], step: int) -> dict[int, str]:
    """Kind of every row isolated from both neighbours (H1/H4), by row index.

    Kinds: ``daily_granularity_section`` (>= 3 consecutive isolated 00:00 rows at least one
    day apart), ``embedded_daily_aggregate`` (an isolated 00:00 row whose open, high and low
    equal the aggregate of the same date's later rows), ``weekend_isolated_row`` and
    ``isolated_row``. Rows that are not isolated are never classified. Nothing is removed."""
    if step >= 86400:
        return {}
    walls = [r["wall"] for r in rows]
    isolated = _isolated(walls, step)
    daily: set[int] = set()
    run: list[int] = []
    for i in [*isolated, None]:
        extends = (
            i is not None
            and walls[i].hour == walls[i].minute == 0
            and run
            and run[-1] == i - 1
            and walls[i] - walls[run[-1]] >= timedelta(days=1)
        )
        if extends:
            run.append(i)
            continue
        if len(run) >= 3:
            daily.update(run)
        run = [i] if i is not None and walls[i].hour == walls[i].minute == 0 else []
    kinds: dict[int, str] = {}
    for i in isolated:
        if i in daily:
            kinds[i] = "daily_granularity_section"
            continue
        same_day = []
        for x in range(i + 1, len(rows)):
            if walls[x].date() != walls[i].date():
                break
            same_day.append(rows[x])
        row = rows[i]
        if (
            walls[i].hour == walls[i].minute == 0
            and same_day
            and row["o"] == same_day[0]["o"]
            and row["h"] == max(r["h"] for r in same_day)
            and row["l"] == min(r["l"] for r in same_day)
        ):
            kinds[i] = "embedded_daily_aggregate"
        elif walls[i].weekday() >= 5:
            kinds[i] = "weekend_isolated_row"
        else:
            kinds[i] = "isolated_row"
    return kinds


def _content_anomalies(rows: list[Mapping[str, Any]], step: int) -> dict[str, Any]:
    """Classify rows isolated from both neighbours (H1/H4 only); nothing is removed."""
    if step >= 86400:
        return {"applies": False, "blocking_in_protocol_windows": 0, "items": []}
    walls = [r["wall"] for r in rows]
    isolated = _isolated(walls, step)
    iso = set(isolated)
    kinds = classify_isolated_rows(rows, step)
    daily = {i for i, kind in kinds.items() if kind == "daily_granularity_section"}
    window = _protocol_window(walls, step)

    def where(i: int) -> str:
        if window is None or not window["warmup_from"] <= i <= window["last"]:
            return "outside_protocol_windows"
        if i < window["first_development"]:
            return "development_warmup"
        return "out_of_sample" if walls[i] >= window["out_of_sample_from_wall"] else "development"

    items: list[dict[str, Any]] = []
    k = 0
    ordered = sorted(iso)
    while k < len(ordered):
        i = ordered[k]
        if i in daily:
            j = k
            while j + 1 < len(ordered):
                following = ordered[j + 1]
                if following != ordered[j] + 1 or following not in daily:
                    break
                j += 1
            last = ordered[j]
            places = sorted({where(x) for x in ordered[k : j + 1]})
            items.append(
                {
                    "kind": "daily_granularity_section",
                    "first": rows[i]["original_time"],
                    "last": rows[last]["original_time"],
                    "rows": j - k + 1,
                    "first_line": rows[i]["line"],
                    "last_line": rows[last]["line"],
                    "windows": places,
                }
            )
            k = j + 1
            continue
        row = rows[i]
        kind = kinds[i]
        items.append(
            {
                "kind": kind,
                "first": row["original_time"],
                "last": row["original_time"],
                "rows": 1,
                "first_line": row["line"],
                "last_line": row["line"],
                "windows": [where(i)],
            }
        )
        k += 1
    rows_by_kind: Counter = Counter()
    blocking_by_window: Counter = Counter()
    for item in items:
        rows_by_kind[item["kind"]] += item["rows"]
        if item["kind"] in BLOCKING_KINDS:
            for place in item["windows"]:
                if place != "outside_protocol_windows":
                    blocking_by_window[place] += 1
    return {
        "applies": True,
        "rule": "a row more than one step from both neighbours is classified, never removed; "
        f"{', '.join(BLOCKING_KINDS)} block replay eligibility inside protocol windows",
        "isolated_rows": len(isolated),
        "rows_by_kind": dict(sorted(rows_by_kind.items())),
        "blocking_items_by_window": dict(sorted(blocking_by_window.items())),
        "blocking_in_protocol_windows": sum(blocking_by_window.values()),
        "protocol_window_rows": None
        if window is None
        else {
            "development_warmup_first": rows[window["warmup_from"]]["original_time"],
            "development_first": rows[window["first_development"]]["original_time"],
            "note": "source clock, one-day margin; the rows a strict replay could read",
        },
        "item_count": len(items),
        "items": items[:MAX_PROBLEMS],
    }


def _utc(wall: datetime, clock: ServerClock) -> datetime | None:
    try:
        return clock.to_utc((wall - EPOCH).total_seconds())
    except MT5AdapterError:
        return None  # repeated or skipped wall time in a DST zone


def weekly_boundaries(
    utc_times: list[datetime], skip: frozenset[int] = frozenset()
) -> list[dict[str, Any]]:
    """Every complete trading week (H1), classified from its actual boundary bars.

    Each week: its Friday (calendar date of the New York trading week), US DST regime,
    opening/last/first bar indices, ``open_status`` / ``close_status`` (``on_time``,
    ``early``, ``late``, ``holiday``, ``incomplete``), the observed offsets in hours from the
    FX week (open Sunday 17:00 New York, last bar Friday 16:00 New York) and ``open_offset`` /
    ``close_offset`` for comparison (0 for a holiday boundary, None for an incomplete one).
    Weeks cut by the series ends are not classified; rows in ``skip`` (isolated rows) never
    belong to a week."""
    return _weekly_evidence(utc_times, skip)["_checked_weeks"]


# Year-end closures that explain a boundary (the observed bars are still recorded as evidence).
HOLIDAY_CLOSED_DAYS = {(12, 25), (1, 1)}  # no session: a Friday close or Sunday open moves
HOLIDAY_EARLY_CLOSE_DAYS = {(12, 24), (12, 31)}  # a Friday session that may close early
CONTIGUOUS_HOURS = 12  # an early close or late open needs this many contiguous hourly bars


def _trading_week(moment: datetime) -> tuple[int, int]:
    """New York trading week key: Sunday 12:00 New York starts a new week (so an opening bar a
    few hours early stays in its week, and holiday gaps never split a week)."""
    iso = (moment.astimezone(NEW_YORK).replace(tzinfo=None) + timedelta(hours=12)).isocalendar()
    return iso[0], iso[1]


def _contiguous(times: list[datetime], hours: int) -> bool:
    return len(times) > hours and all(
        b - a == timedelta(hours=1) for a, b in zip(times, times[1:], strict=False)
    )


def _classify_week(utc_times: list[datetime], week: list[int]) -> dict[str, Any]:
    first, last = utc_times[week[0]], utc_times[week[-1]]
    year, number = _trading_week(first)
    friday = datetime.fromisocalendar(year, number, 5).date()
    sunday = friday - timedelta(days=5)
    expected_open = datetime(sunday.year, sunday.month, sunday.day, 17, tzinfo=NEW_YORK)
    ny_first, ny_last = first.astimezone(NEW_YORK), last.astimezone(NEW_YORK)
    reasons: list[str] = []

    # ---- opening boundary
    observed_open: int | None = None
    if ny_first.date() == sunday:
        observed_open = int((first - expected_open) / timedelta(hours=1))
        if observed_open == 0:
            open_status = "on_time"
        elif observed_open < 0:
            open_status = "early"  # an observed bar before the FX open: never missing data
        else:
            after = [utc_times[i] for i in week[: CONTIGUOUS_HOURS + 1]]
            open_status = "late" if _contiguous(after, CONTIGUOUS_HOURS) else "incomplete"
    else:
        days = [sunday + timedelta(days=k) for k in range((ny_first.date() - sunday).days + 1)]
        if ny_first.date() > sunday and any((d.month, d.day) in HOLIDAY_CLOSED_DAYS for d in days):
            open_status = "holiday"
            reasons.append(f"reopened {ny_first:%Y-%m-%d %H:%M} New York after a closure day")
        else:
            open_status = "incomplete"
    # ---- closing boundary
    observed_close: int | None = None
    if ny_last.date() == friday:
        observed_close = ny_last.hour - 16
        if observed_close == 0:
            close_status = "on_time"
        elif observed_close > 0:
            close_status = "late"
        elif (friday.month, friday.day) in HOLIDAY_EARLY_CLOSE_DAYS:
            close_status = "holiday"
            reasons.append(f"early close on {friday:%d %b} (last bar {ny_last:%H:%M} New York)")
        else:
            before = [utc_times[i] for i in week[-(CONTIGUOUS_HOURS + 1) :]]
            close_status = "early" if _contiguous(before, CONTIGUOUS_HOURS) else "incomplete"
    elif (friday.month, friday.day) in HOLIDAY_CLOSED_DAYS and ny_last.date() == (
        friday - timedelta(days=1)
    ):
        close_status = "holiday"
        reasons.append(f"Friday {friday:%d %b} closed (last bar {ny_last:%a %H:%M} New York)")
    else:
        close_status = "incomplete"
    noon = datetime(friday.year, friday.month, friday.day, 12, tzinfo=UTC)
    comparable = {"on_time", "early", "late"}
    return {
        "friday": friday,
        "regime": "us_dst" if noon.astimezone(NEW_YORK).dst() else "us_standard",
        "transition": bool(noon.astimezone(NEW_YORK).dst()) != bool(noon.astimezone(LONDON).dst()),
        "open_status": open_status,
        "close_status": close_status,
        "observed_open_offset": observed_open,
        "observed_close_offset": observed_close,
        "open_offset": observed_open
        if open_status in comparable
        else (0 if open_status == "holiday" else None),
        "close_offset": observed_close
        if close_status in comparable
        else (0 if close_status == "holiday" else None),
        "holiday_evidence": reasons,
        "opening_index": week[0],
        "last_index": week[-1],
        "first_index": week[0],
        "_last_new_york": ny_last,
    }


def _weekly_evidence(utc_times: list[datetime], skip: frozenset[int] = frozenset()) -> dict:
    """Friday-close anchor and opening bar of every complete trading week (H1), classified
    from the actual boundary bars (rows in ``skip`` -- isolated rows -- belong to no week)."""
    grouped: dict[tuple[int, int], list[int]] = {}
    for i, current in enumerate(utc_times):
        if i not in skip:
            grouped.setdefault(_trading_week(current), []).append(i)
    complete = [grouped[k] for k in sorted(grouped)][1:-1]  # ends may be cut by the export
    checked, mismatches, transition_checked = 0, [], 0
    by_regime: dict[str, Counter] = {"us_dst": Counter(), "us_standard": Counter()}
    checked_weeks: list[dict[str, Any]] = []
    for week in complete:
        info = _classify_week(utc_times, week)
        last = info.pop("_last_new_york")
        checked_weeks.append(info)
        if info["observed_close_offset"] is None or info["close_status"] == "holiday":
            continue  # no Friday close to compare, or a recorded holiday early close
        checked += 1
        transition_checked += info["transition"]
        by_regime[info["regime"]][last.hour] += 1
        if last.hour != 16:
            mismatches.append(
                {
                    "friday": info["friday"].isoformat(),
                    "last_bar_new_york_hour": last.hour,
                    "us_eu_dst_transition_week": info["transition"],
                    "close_status": info["close_status"],
                }
            )
    statuses = Counter((w["open_status"], w["close_status"]) for w in checked_weeks)
    return {
        "_checked_weeks": checked_weeks,
        "anchor": "last H1 bar of each complete week opens Friday 16:00 New York (17:00 close)",
        "weeks_classified": len(checked_weeks),
        "weeks_checked": checked,
        "transition_weeks_checked": transition_checked,
        "last_bar_new_york_hour_by_us_regime": {k: dict(v) for k, v in by_regime.items()},
        "mismatches": mismatches[:20],
        "mismatch_count": len(mismatches),
        "week_status_counts": {
            f"open {a} / close {b}": n for (a, b), n in sorted(statuses.items())
        },
        "non_standard_weeks": [
            {
                "friday": w["friday"].isoformat(),
                "open_status": w["open_status"],
                "close_status": w["close_status"],
                "observed_open_offset_hours": w["observed_open_offset"],
                "observed_close_offset_hours": w["observed_close_offset"],
                "holiday_evidence": w["holiday_evidence"],
            }
            for w in checked_weeks
            if (w["open_status"], w["close_status"]) != ("on_time", "on_time")
        ],
        "supported_spans": _supported_spans(checked_weeks),
        "session_boundary_runs": _session_runs(checked_weeks),
    }


def _supported_spans(weeks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Contiguous checked weeks passing the weekly-close rule, long enough to be evidence
    (>= SPAN_MIN_WEEKS, >= 4 weeks per US DST regime, >= 1 US/EU transition week)."""
    spans, current = [], []
    for week in [*weeks, None]:
        if week is not None and week["close_offset"] == 0:
            current.append(week)
            continue
        regimes = Counter(w["regime"] for w in current)
        if (
            len(current) >= SPAN_MIN_WEEKS
            and min(regimes.get("us_dst", 0), regimes.get("us_standard", 0)) >= 4
            and any(w["transition"] for w in current)
        ):
            spans.append(
                {
                    "first_friday": current[0]["friday"].isoformat(),
                    "last_friday": current[-1]["friday"].isoformat(),
                    "weeks": len(current),
                }
            )
        current = []
    return spans


def _session_runs(weeks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Runs of consecutive checked weeks with the same non-zero (open, close) offsets."""
    runs: list[dict[str, Any]] = []
    for week in weeks:
        key = (week["open_offset"], week["close_offset"])
        if runs and runs[-1]["_key"] == key:
            runs[-1]["last_friday"] = week["friday"].isoformat()
            runs[-1]["weeks"] += 1
            continue
        runs.append(
            {
                "_key": key,
                "first_friday": week["friday"].isoformat(),
                "last_friday": week["friday"].isoformat(),
                "weeks": 1,
            }
        )
    out = []
    for run in runs:
        open_offset, close_offset = run.pop("_key")
        if open_offset == 0 and close_offset == 0:
            continue
        if open_offset is None or close_offset is None:
            kind = "incomplete_observation"  # a boundary that cannot be compared
        elif open_offset == 0:
            kind = "close_only"
        elif close_offset == 0:
            kind = "open_only"
        elif open_offset == close_offset:
            kind = "equal_offset_both_ends"
        else:
            kind = "different_offsets"
        out.append(
            {
                **run,
                "open_offset_hours": open_offset,
                "close_offset_hours": close_offset,
                "kind": kind,
            }
        )
    return out


def _convention_support(timestamps: Mapping[str, Any]) -> dict[str, Any]:
    status = timestamps.get("status")
    if status in (ESTABLISHED, ESTABLISHED_VIA_H1):
        return {"level": "CONFIRMED_BY_EVIDENCE", "spans": []}
    spans = (timestamps.get("evidence") or {}).get("supported_spans") or []
    if status == INCONSISTENT and spans:
        return {
            "level": "PARTIALLY_SUPPORTED",
            "spans": spans,
            "note": "the declared clock passes the weekly-close rule only inside these spans; "
            "conversion stays refused for the file (no partial conversion is made here)",
        }
    return {"level": "UNRESOLVED", "spans": spans}


def _gap_class(prev_close: datetime, next_open: datetime, step: int) -> str:
    slack = timedelta(seconds=step)
    ny_prev = prev_close.astimezone(NEW_YORK)
    back = (ny_prev.weekday() - 4) % 7
    friday = (ny_prev - timedelta(days=back)).date()
    week_close = datetime(friday.year, friday.month, friday.day, 17, tzinfo=NEW_YORK)
    week_open = week_close + timedelta(days=2)
    if prev_close >= week_close - slack and next_open <= week_open + slack and back <= 2:
        return "weekend"
    ny_next = next_open.astimezone(NEW_YORK)
    year_end = {(12, 24), (12, 25), (12, 26), (12, 31), (1, 1), (1, 2)}
    days = {(d.month, d.day) for d in (ny_prev, ny_next)}
    if days & year_end and next_open - prev_close <= timedelta(days=4):
        return "year_end_holiday"
    return "unexplained"


def _timestamp_status(
    timeframe: str,
    clock: ServerClock | None,
    utc_times: list[datetime | None],
    h1_evidence: Mapping[str, Any] | None,
    server_label: str | None,
    skip: frozenset[int] = frozenset(),
) -> dict[str, Any]:
    base = {
        "original_convention": "MT5 trade-server wall clock, bar open time (kept unchanged)",
        "source_timezone": clock.zone if clock else None,
        "server_shift_hours": clock.shift_hours if clock else None,
        "conversion_method": (
            f"wall time - {clock.shift_hours} h, localised in {clock.zone} with the IANA "
            "database (DST included), then UTC; no fixed offset"
            if clock
            else None
        ),
    }
    if clock is None:
        return {
            **base,
            "status": UNKNOWN,
            "reasons": ["no server clock declared: timestamps are never assumed to be UTC"],
        }
    unconvertible = sum(1 for t in utc_times if t is None)
    if unconvertible:
        return {
            **base,
            "status": UNKNOWN,
            "unconvertible_wall_times": unconvertible,
            "reasons": ["some wall times are repeated or skipped by the declared zone's DST"],
        }
    times = [t for t in utc_times if t is not None]
    if timeframe == "H1":
        evidence = _weekly_evidence(times, skip)
        evidence.pop("_checked_weeks")  # internal (indices, dates); not part of the report
        regimes = evidence["last_bar_new_york_hour_by_us_regime"]
        if evidence["mismatch_count"]:
            return {
                **base,
                "status": INCONSISTENT,
                "evidence": evidence,
                "reasons": ["the declared clock contradicts the weekly close in some weeks"],
            }
        enough = all(sum(regimes[k].values()) >= 4 for k in regimes)
        if not enough or evidence["transition_weeks_checked"] < 1:
            return {
                **base,
                "status": UNKNOWN,
                "evidence": evidence,
                "reasons": [
                    "too little evidence: need >= 4 checked weeks in both US DST regimes and "
                    ">= 1 US/EU DST transition week"
                ],
            }
        return {**base, "status": ESTABLISHED, "evidence": evidence, "reasons": []}
    evidence_ok = (
        isinstance(h1_evidence, Mapping)
        and h1_evidence.get("tool") == TOOL
        and (h1_evidence.get("declared") or {}).get("timeframe") == "H1"
        and (h1_evidence.get("timestamps") or {}).get("status") == ESTABLISHED
        and (h1_evidence.get("timestamps") or {}).get("source_timezone") == clock.zone
        and (h1_evidence.get("timestamps") or {}).get("server_shift_hours") == clock.shift_hours
        and (h1_evidence.get("declared") or {}).get("server_label") == server_label
        and h1_evidence.get("verdict") not in ("REJECTED", None)
    )
    if not evidence_ok:
        return {
            **base,
            "status": UNKNOWN,
            "reasons": [
                f"{timeframe} bars cannot show the weekly close to the hour: supply the "
                "established H1 inspection report of the same server and declared clock"
            ],
        }
    return {**base, "status": ESTABLISHED_VIA_H1, "reasons": []}


def _sufficiency(utc_times: list[datetime], step: int, gaps: list[dict]) -> dict[str, Any]:
    delta = timedelta(seconds=step)
    closes = [t + delta for t in utc_times]
    dev_start, dev_end = (parse_utc(x) for x in FROZEN_PROTOCOL.development)
    oos_start, oos_end = (parse_utc(x) for x in FROZEN_PROTOCOL.out_of_sample)
    warmup = sum(1 for c in closes if c < dev_start)
    first_dev = next((c for c in closes if c >= dev_start), None)
    reasons = []
    if warmup < WINDOW - 1:
        reasons.append(
            f"only {warmup} candles before {FROZEN_PROTOCOL.development[0]} "
            f"(warm-up needs {WINDOW - 1})"
        )
    if first_dev is None or first_dev - dev_start > timedelta(days=4):
        reasons.append("the development period is not covered from its start")
    if not closes or closes[-1] <= oos_end:
        reasons.append(
            f"the data do not extend beyond {FROZEN_PROTOCOL.out_of_sample[1]} "
            "(export through a later date so the end is provably covered)"
        )

    def period(a: datetime, b: datetime) -> dict[str, Any]:
        inside = [g for g in gaps if g["class"] == "unexplained" and a <= g["prev_close"] < b]
        return {
            "candles": sum(1 for c in closes if a <= c <= b),
            "unexplained_gaps": len(inside),
            "unexplained_missing_steps": sum(g["missing_steps"] for g in inside),
        }

    return {
        "status": "SUFFICIENT" if not reasons else "INSUFFICIENT",
        "reasons": reasons,
        "warmup_candles_before_development": warmup,
        "development": period(dev_start, dev_end),
        "out_of_sample": period(oos_start, oos_end),
        "note": "the >5% unexplained-gap flag is computed from replay decisions (R1 caused by "
        "gaps), not from this file alone",
    }


def inspect_export(
    text: str,
    *,
    symbol: str,
    timeframe: str,
    source_timezone: str | None = None,
    server_shift_hours: int = 0,
    server_label: str | None = None,
    filename: str | None = None,
    file_sha256: str | None = None,
    h1_evidence: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Inspect one export; return a JSON-safe report (nothing is converted or written).

    ``symbol`` is the broker's exact symbol (e.g. ``EURUSDc``); it is kept unchanged."""
    if timeframe not in STEPS:
        raise ValueError(f"timeframe must be one of {tuple(STEPS)}")
    instrument = instrument_identity(symbol)
    step = STEPS[timeframe]
    parsed = parse_export(text)
    rows = parsed["rows"]
    problems = list(parsed["problems"])
    hint = _hint(filename)
    if hint and (hint["symbol"], hint["timeframe"]) != (symbol, timeframe):
        problems.append(
            f"file name suggests {hint['symbol']} {hint['timeframe']}, "
            f"declared {symbol} {timeframe}"
        )
    if (
        timeframe != "D1"
        and parsed["format"] == "mt5_terminal_bars"
        and not parsed.get("has_time_column")
    ):
        problems.append(f"{timeframe} export without a <TIME> column")
    walls = [r["wall"] for r in rows]
    duplicates = sum(c - 1 for c in Counter(walls).values() if c > 1)
    out_of_order = sum(1 for a, b in zip(walls, walls[1:], strict=False) if b < a)
    invalid_ohlc = sum(
        1
        for r in rows
        if min(r["o"], r["h"], r["l"], r["c"]) <= 0
        or not (r["l"] <= min(r["o"], r["c"]) and r["h"] >= max(r["o"], r["c"]))
    )
    misaligned = sum(1 for w in walls if _misaligned(w, step))
    try:
        clock = ServerClock(source_timezone, server_shift_hours) if source_timezone else None
    except (ValueError, KeyError) as exc:
        clock = None
        problems.append(f"invalid server clock declaration: {exc}")
    defects = bool(problems or duplicates or out_of_order or invalid_ohlc or misaligned)
    content = (
        _content_anomalies(rows, step)
        if not defects and rows
        else {"applies": False, "blocking_in_protocol_windows": 0, "items": []}
    )
    skip = frozenset(_isolated(walls, step)) if content["applies"] else frozenset()
    utc_times = [_utc(w, clock) for w in walls] if clock and not defects else []
    timestamps = _timestamp_status(timeframe, clock, utc_times, h1_evidence, server_label, skip)
    if defects and clock:
        timestamps = {
            **timestamps,
            "status": UNKNOWN,
            "reasons": ["not assessed: the data have defects (see problems)"],
        }
    allowed = timestamps["status"] in (ESTABLISHED, ESTABLISHED_VIA_H1)
    timestamps["conversion_allowed"] = allowed
    timestamps["requires_user_confirmation"] = not allowed
    timestamps["convention_support"] = _convention_support(timestamps)
    report: dict[str, Any] = {
        "tool": TOOL,
        "tool_version": TOOL_VERSION,
        "file": {
            "name": filename,
            "sha256": file_sha256,
            "format": parsed["format"],
            "delimiter": {"\t": "tab", ",": "comma", ";": "semicolon", " ": "space"}.get(
                parsed["delimiter"]
            ),
            "columns": parsed["columns"],
        },
        "declared": {
            "symbol": symbol,
            "timeframe": timeframe,
            "source_timezone": source_timezone,
            "server_shift_hours": server_shift_hours,
            "server_label": server_label,
        },
        "instrument": instrument,
        "filename_hint": hint or None,
        "candles": len(rows),
        "problems": problems[:MAX_PROBLEMS],
        "problem_count": len(problems),
        "first_original_time": rows[0]["original_time"] if rows else None,
        "last_original_time": rows[-1]["original_time"] if rows else None,
        "chronological": out_of_order == 0 and duplicates == 0,
        "duplicate_timestamps": duplicates,
        "out_of_order": out_of_order,
        "invalid_ohlc": invalid_ohlc,
        "misaligned_on_source_clock": misaligned,
        "price_basis": {
            "basis": "bid (the MT5 convention for Forex bar charts)",
            "verifiable_from_file": False,
            "spread_column": parsed.get("has_spread_column", False),
            "note": "confirm the chart price basis in the terminal (Symbol properties); an "
            "ask- or last-based export would need a separate decision",
        },
        "timestamps": timestamps,
        "content_anomalies": content,
    }
    gaps: list[dict[str, Any]] = []
    if allowed:
        delta = timedelta(seconds=step)
        times = utc_times
        for a, b in zip(times, times[1:], strict=False):
            if b - a > delta:
                gaps.append(
                    {
                        "prev_close": a + delta,
                        "next_open": b,
                        "missing_steps": int((b - a) / delta) - 1,
                        "class": _gap_class(a + delta, b, step),
                    }
                )
        aligned_utc = sum(1 for t in times if t.timestamp() % step == 0)
        report["utc_view"] = {
            "first_open_utc": times[0].isoformat().replace("+00:00", "Z"),
            "last_open_utc": times[-1].isoformat().replace("+00:00", "Z"),
            "misaligned_utc": len(times) - aligned_utc,
            "replay_compatible": aligned_utc == len(times),
            "reason": None
            if aligned_utc == len(times)
            else f"{timeframe} bars do not start on UTC {timeframe} boundaries (the replay "
            "contract needs UTC-aligned bars; e.g. a New-York-close D1 day starts at 21:00/22:00 "
            "UTC)",
        }
        report["gaps"] = {
            "count": len(gaps),
            "by_class": dict(sorted(Counter(g["class"] for g in gaps).items())),
            "unexplained_first": [
                {
                    "after_close_utc": g["prev_close"].isoformat().replace("+00:00", "Z"),
                    "next_open_utc": g["next_open"].isoformat().replace("+00:00", "Z"),
                    "missing_steps": g["missing_steps"],
                }
                for g in gaps
                if g["class"] == "unexplained"
            ][:20],
        }
        report["sufficiency"] = _sufficiency(times, step, gaps)
    else:
        report["gaps"] = {
            "count": sum(
                1 for a, b in zip(walls, walls[1:], strict=False) if b - a > timedelta(seconds=step)
            ),
            "by_class": None,
            "note": "unclassified: weekend and holiday gaps can only be told apart once the "
            "timestamps are established",
        }
        report["sufficiency"] = {
            "status": "NOT_ASSESSABLE",
            "reasons": ["timestamps not established"],
        }
    report["verdict"] = _verdict(report, defects, allowed)
    blocking = content.get("blocking_items_by_window") or {}
    report["verdict_reasons"] = [
        *(["data defects (see problems and the defect counts)"] if defects else []),
        *([f"blocking content anomalies inside protocol windows: {blocking}"] if blocking else []),
        *timestamps.get("reasons", []),
        *(report.get("sufficiency") or {}).get("reasons", []),
    ]
    return report


def _verdict(report: Mapping[str, Any], defects: bool, allowed: bool) -> str:
    if defects or not report["candles"]:
        return "REJECTED"
    if report["content_anomalies"]["blocking_in_protocol_windows"]:
        return "REJECTED"  # mixed-timeframe or off-session rows where a replay would read
    if report["timestamps"]["status"] == INCONSISTENT:
        return "TIMESTAMPS_INCONSISTENT"
    if not allowed:
        return "CONFIRMATION_REQUIRED"
    if not report["utc_view"]["replay_compatible"]:
        return "REPLAY_INCOMPATIBLE"
    if report["sufficiency"]["status"] != "SUFFICIENT":
        return "INSUFFICIENT_HISTORY"
    return "READY_FOR_CONVERSION"


EXIT_CODES = {
    "READY_FOR_CONVERSION": 0,
    "CONFIRMATION_REQUIRED": 3,
    "REJECTED": 4,
    "TIMESTAMPS_INCONSISTENT": 4,
    "REPLAY_INCOMPATIBLE": 4,
    "INSUFFICIENT_HISTORY": 5,
}


classify_gap = _gap_class  # public name for the converter (weekend / year-end / unexplained)
