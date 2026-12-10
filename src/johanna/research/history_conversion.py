"""Controlled conversion of one inspected MT5 H1 export into an immutable replay dataset.

The converter applies **only explicitly approved rules** and stops (``ConversionBlocked``) on
anything else. It never repairs, shifts, fills, interpolates or resamples:

1. The source bytes must have the approved SHA-256 and file name; the exact broker symbol
   (e.g. ``EURUSDc``) must match the file name exactly. The source is only read.
2. Rows are parsed with the inspector's parser; any parse defect, duplicate, reordering,
   invalid OHLC or misaligned row stops the conversion.
3. Isolated rows are classified with the inspector's classifier
   (``history_exports.classify_isolated_rows``). Two exclusion rules exist, each matched
   **exactly** against the approved evidence (every expected row detected, nothing else):

   - ``EXCLUDE_INITIAL_DAILY_GRANULARITY_BLOCK_V1``: the contiguous block of daily rows at the
     start of the file (a timeframe exclusion: they are not H1 data);
   - ``EXCLUDE_EMBEDDED_DAILY_AGGREGATE_V1``: isolated 00:00 rows whose open, high and low equal
     the aggregate of the same date's later rows (they duplicate those rows' prices and would
     add look-ahead). A row is never excluded for being a Sunday 00:00 row: it must be
     isolated, satisfy the aggregate test and be listed in the approved evidence.

   Any other isolated row (weekend or weekday) stops the conversion.
4. Wall times are converted with the declared ``ServerClock`` (IANA zone + whole-hour shift);
   for a GMT+0 server this is the identity, recorded as ``timestamps_unshifted``.
5. The output keeps the union of the protocol windows: the 660 *valid* H1 candles before the
   first development decision, development, the out-of-sample decisions, and exactly one
   boundary-marker candle after the out-of-sample end (the replay reads only its open time, to
   prove that the period end is covered). Every candle carries its roles.
6. Weekly session boundaries are classified under the declared clock from each week's actual
   boundary bars (``history_exports.weekly_boundaries``, inspector v3: no year-end blind
   spot). Deviating weeks must be exactly the approved, flagged weeks (and vice versa); they
   are kept unchanged and flagged. Genuine year-end closures (``holiday``) are recorded with
   their evidence and not flagged; any incomplete or other boundary stops the conversion.
   Unexplained gaps must be exactly the approved ones; they are recorded, never filled.
7. Costs stay unknown. Nothing here reads a clock, the network, MT5 or ``data/``.

The output (``write_output``) is a new versioned directory, created exclusively, with read-only
files: dataset JSON (the replay's ``{metadata, candles}`` format), exclusion manifest CSV,
quality JSON and a manifest of hashes. An existing directory is never overwritten.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import stat
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from johanna.integrations.adapters.mt5 import MT5AdapterError, ServerClock
from johanna.research.history_exports import (
    EPOCH,
    STEPS,
    WINDOW,
    _hint,
    _isolated,
    _misaligned,
    classify_gap,
    classify_isolated_rows,
    instrument_identity,
    parse_export,
    weekly_boundaries,
)
from johanna.research.replay.config import FROZEN_PROTOCOL, EvaluationProtocol
from johanna.research.replay.dataset import DatasetError, iso_utc, parse_utc, validate_candles
from johanna.research.replay.periods import plan_period

CONVERTER = "johanna.history_conversion"
CONVERTER_VERSION = 2  # 2: inspector v3 week classification (c2)
DATASET_FORMAT = "johanna.replay.dataset"
DATASET_FORMAT_VERSION = 1
RULE_DAILY = "EXCLUDE_INITIAL_DAILY_GRANULARITY_BLOCK_V1"
RULE_AGGREGATE = "EXCLUDE_EMBEDDED_DAILY_AGGREGATE_V1"
RULE_WINDOW = "SELECT_PROTOCOL_WINDOW_UNION_V1"
FLAG_OPEN_EARLY = "SESSION_OPEN_EARLY_FLAGGED"
FLAG_CLOSE_EARLY = "SESSION_CLOSE_EARLY_FLAGGED"
FLAG_AFTER_GAP = "AFTER_UNEXPLAINED_GAP"
NEW_YORK = ZoneInfo("America/New_York")
H1 = timedelta(hours=1)
SOURCE_SOURCES = (
    "history_conversion.py",
    "history_exports.py",
    "replay/dataset.py",
    "replay/periods.py",
    "adapters/mt5.py",
)


class ConversionBlocked(ValueError):
    """The conversion cannot proceed under the approved rules; ``problems`` says why."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = list(problems)
        super().__init__("conversion blocked: " + "; ".join(self.problems[:8]))


@dataclass(frozen=True)
class ApprovedRules:
    """The approved conversion decisions for one export (from a rules file)."""

    broker_symbol: str
    timeframe: str
    server_label: str
    source_file_name: str
    source_sha256: str  # hex, without prefix
    daily_block: Mapping[str, Any]  # first_line, last_line, rows, first_time, last_time
    aggregate_rows: tuple[tuple[int | None, str], ...]  # (line or None, original time)
    open_early_weeks: tuple[str, ...]  # Friday ISO dates (approved, flagged, kept)
    close_early_weeks: tuple[str, ...]
    unexplained_gaps: tuple[tuple[str, str], ...]  # (previous, next) original times
    source_timezone: str = "UTC"
    server_shift_hours: int = 0
    timestamp_basis: str = ""
    approvals: tuple[str, ...] = ()
    protocol: EvaluationProtocol = field(default=FROZEN_PROTOCOL)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> ApprovedRules:
        """Strict reading of a rules file (the protocol is always the frozen protocol)."""
        allowed = {f for f in cls.__dataclass_fields__ if f != "protocol"} | {"rules_format"}
        unknown = set(data) - allowed
        if unknown:
            raise ValueError(f"unknown rules keys {sorted(unknown)}")
        if data.get("rules_format") != "johanna.history_conversion.rules/1":
            raise ValueError("rules_format must be 'johanna.history_conversion.rules/1'")
        return cls(
            broker_symbol=data["broker_symbol"],
            timeframe=data["timeframe"],
            server_label=data["server_label"],
            source_file_name=data["source_file_name"],
            source_sha256=data["source_sha256"],
            daily_block=dict(data["daily_block"]),
            aggregate_rows=tuple((r[0], r[1]) for r in data["aggregate_rows"]),
            open_early_weeks=tuple(data["open_early_weeks"]),
            close_early_weeks=tuple(data["close_early_weeks"]),
            unexplained_gaps=tuple((g[0], g[1]) for g in data["unexplained_gaps"]),
            source_timezone=data.get("source_timezone", "UTC"),
            server_shift_hours=data.get("server_shift_hours", 0),
            timestamp_basis=data.get("timestamp_basis", ""),
            approvals=tuple(data.get("approvals", ())),
        )


@dataclass(frozen=True)
class ConversionResult:
    dataset: bytes
    exclusions_csv: bytes
    quality: bytes
    manifest: dict[str, Any]
    summary: dict[str, Any]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(value: Any) -> bytes:
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


def _decode(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")


def _number(value: float | None) -> int | float | None:
    if value is None:
        return None
    return int(value) if float(value).is_integer() else value


def code_fingerprint(package: Path | None = None) -> str:
    """SHA-256 over the converter's sources (line endings normalised)."""
    package = package or Path(__file__).resolve().parent
    lines = []
    for relative in SOURCE_SOURCES:
        content = (package / relative).read_bytes().replace(b"\r\n", b"\n")
        lines.append(f"{relative}\0{_sha(content)}")
    return "sha256:" + _sha("\n".join(lines).encode())


def _roles(close: datetime, index: int, marks: Mapping[str, Any]) -> list[str]:
    roles = []
    for seg in ("development", "out_of_sample"):
        m = marks[seg]
        if m["warmup_from"] <= index < m["first_decision"]:
            roles.append(f"{seg}:warmup")
        elif m["start"] <= close < m["end"]:
            roles.append(f"{seg}:decision")
        elif close == m["end"]:
            roles.append(f"{seg}:readable_end")
    if index == marks["boundary_marker"]:
        roles.append("out_of_sample:boundary_marker_time_only")
    return roles


def convert(
    raw: bytes,
    *,
    file_name: str,
    source_mtime_utc: str,
    rules: ApprovedRules,
    code_fingerprint: str,
    rules_sha256: str,
) -> ConversionResult:
    """Convert under ``rules``; raise ``ConversionBlocked`` on any deviation. Pure."""
    problems: list[str] = []
    source_sha = _sha(raw)
    if source_sha != rules.source_sha256:
        raise ConversionBlocked([f"source SHA-256 {source_sha} differs from the approved one"])
    if file_name != rules.source_file_name:
        raise ConversionBlocked([f"file name {file_name!r} differs from the approved one"])
    if rules.timeframe != "H1":
        raise ConversionBlocked(["only H1 conversions are approved"])
    try:
        instrument = instrument_identity(rules.broker_symbol)
    except ValueError as exc:
        raise ConversionBlocked([str(exc)]) from None
    hint = _hint(file_name)
    if hint != {"symbol": rules.broker_symbol, "timeframe": rules.timeframe}:
        raise ConversionBlocked(
            [f"file name identity {hint} does not exactly match {rules.broker_symbol} H1"]
        )
    step = STEPS["H1"]
    parsed = parse_export(_decode(raw))
    rows = parsed["rows"]
    walls = [r["wall"] for r in rows]
    problems += parsed["problems"]
    if len(set(walls)) != len(walls):
        problems.append("duplicate timestamps")
    if any(b <= a for a, b in zip(walls, walls[1:], strict=False)):
        problems.append("timestamps not strictly increasing")
    for r in rows:
        if min(r["o"], r["h"], r["l"], r["c"]) <= 0 or not (
            r["l"] <= min(r["o"], r["c"]) and r["h"] >= max(r["o"], r["c"])
        ):
            problems.append(f"line {r['line']}: invalid OHLC")
        if _misaligned(r["wall"], step):
            problems.append(f"line {r['line']}: misaligned")
    if problems:
        raise ConversionBlocked(problems)

    # ---- exclusions: detected by the inspector's classifier, matched exactly to approval
    kinds = classify_isolated_rows(rows, step)
    daily = sorted(i for i, k in kinds.items() if k == "daily_granularity_section")
    aggregates = sorted(i for i, k in kinds.items() if k == "embedded_daily_aggregate")
    others = sorted(
        i
        for i, k in kinds.items()
        if k not in ("daily_granularity_section", "embedded_daily_aggregate")
    )
    for i in others:
        problems.append(
            f"unexpected {kinds[i]} at line {rows[i]['line']} ({rows[i]['original_time']}); "
            "no approved rule covers it"
        )
    block = rules.daily_block
    if daily != list(range(len(daily))):
        problems.append("the daily-granularity rows are not one block at the start of the file")
    if daily:
        found = {
            "first_line": rows[daily[0]]["line"],
            "last_line": rows[daily[-1]]["line"],
            "rows": len(daily),
            "first_time": rows[daily[0]]["original_time"],
            "last_time": rows[daily[-1]]["original_time"],
        }
    else:
        found = {"rows": 0}
    if found != dict(block):
        problems.append(f"daily block {found} differs from the approved evidence {dict(block)}")
    expected = {t: line for line, t in rules.aggregate_rows}
    detected = {rows[i]["original_time"]: rows[i]["line"] for i in aggregates}
    for t in sorted(set(detected) - set(expected)):
        problems.append(f"aggregate row {t} (line {detected[t]}) is not in the approved evidence")
    for t in sorted(set(expected) - set(detected)):
        problems.append(f"approved aggregate row {t} was not detected")
    for t in sorted(set(expected) & set(detected)):
        if expected[t] is not None and expected[t] != detected[t]:
            problems.append(f"aggregate row {t}: line {detected[t]} != approved {expected[t]}")
    if len(expected) != len(rules.aggregate_rows):
        problems.append("the approved aggregate evidence lists a timestamp twice")
    if problems:
        raise ConversionBlocked(problems)

    excluded = set(daily) | set(aggregates)
    keep = [i for i in range(len(rows)) if i not in excluded]
    if _isolated([walls[i] for i in keep], step):
        raise ConversionBlocked(["isolated rows remain after the approved exclusions"])
    clock = ServerClock(rules.source_timezone, rules.server_shift_hours)
    utc: list[datetime] = []
    for i in keep:
        try:
            utc.append(clock.to_utc((walls[i] - EPOCH).total_seconds()))
        except MT5AdapterError:
            raise ConversionBlocked(
                [f"line {rows[i]['line']}: wall time not convertible"]
            ) from None
    unshifted = all(u.replace(tzinfo=None) == walls[i] for u, i in zip(utc, keep, strict=True))

    # ---- protocol windows (count only validated candles)
    p = rules.protocol
    dev_start, dev_end = (parse_utc(x) for x in p.development)
    oos_start, oos_end = (parse_utc(x) for x in p.out_of_sample)
    closes = [u + H1 for u in utc]
    first_dev = next((k for k, c in enumerate(closes) if c >= dev_start), None)
    first_oos = next((k for k, c in enumerate(closes) if c >= oos_start), None)
    beyond = next((k for k, c in enumerate(closes) if c > oos_end), None)
    if first_dev is None or first_oos is None or closes[first_dev] >= dev_end:
        raise ConversionBlocked(["the data do not contain decisions in both protocol periods"])
    lo = first_dev - (WINDOW - 1)
    if lo < 0:
        raise ConversionBlocked([f"only {first_dev} valid candles before development; 660 needed"])
    if beyond is None:
        raise ConversionBlocked(["no candle beyond the out-of-sample end: coverage unprovable"])
    sel = list(range(lo, beyond + 1))
    marks = {
        "development": {
            "warmup_from": 0,
            "first_decision": first_dev - lo,
            "start": dev_start,
            "end": dev_end,
        },
        "out_of_sample": {
            "warmup_from": first_oos - lo - (WINDOW - 1),
            "first_decision": first_oos - lo,
            "start": oos_start,
            "end": oos_end,
        },
        "boundary_marker": beyond - lo,
    }

    # ---- weekly session boundaries under the declared clock (all retained-source candles)
    weeks = weekly_boundaries(utc)
    overlapping = [w for w in weeks if w["last_index"] >= lo and w["first_index"] <= beyond]
    observed: dict[str, str] = {}
    holiday_weeks = []
    neutral = ("on_time", "holiday")
    for w in overlapping:
        o, c = w["open_status"], w["close_status"]
        if o in neutral and c in neutral:
            if "holiday" in (o, c):
                holiday_weeks.append(w)
            continue
        if o == "early" and w["open_offset"] == -1 and c in neutral:
            kind = "open_early"
        elif c == "early" and w["close_offset"] == -1 and o in neutral:
            kind = "close_early"
        else:
            kind = (
                f"other (open {o} {w['observed_open_offset']}, "
                f"close {c} {w['observed_close_offset']})"
            )
        observed[w["friday"].isoformat()] = kind
    approved = {d: "open_early" for d in rules.open_early_weeks} | {
        d: "close_early" for d in rules.close_early_weeks
    }
    in_range = {w["friday"].isoformat() for w in overlapping}
    for d, kind in sorted(observed.items()):
        if approved.get(d) != kind:
            problems.append(f"week ending {d}: unapproved session deviation ({kind})")
    for d, kind in sorted(approved.items()):
        if d in in_range and observed.get(d) != kind:
            problems.append(f"approved {kind} week ending {d} was not observed")
    if problems:
        raise ConversionBlocked(problems)

    # ---- gaps inside the retained candles
    gaps = []
    for a, b in zip(sel, sel[1:], strict=False):
        if utc[b] - utc[a] > H1:
            gaps.append((a, b, classify_gap(utc[a] + H1, utc[b], step)))
    unexplained = [(a, b) for a, b, cls in gaps if cls == "unexplained"]
    found_gaps = [
        (rows[keep[a]]["original_time"], rows[keep[b]]["original_time"]) for a, b in unexplained
    ]
    if sorted(found_gaps) != sorted(rules.unexplained_gaps):
        raise ConversionBlocked(
            [
                f"unexplained gaps {found_gaps} differ from the approved "
                f"{list(rules.unexplained_gaps)}"
            ]
        )

    # ---- candles with roles and flags
    flags: dict[int, list[str]] = {}
    week_records = []
    for w in overlapping:
        d = w["friday"].isoformat()
        if d not in observed:
            continue
        flag = FLAG_OPEN_EARLY if observed[d] == "open_early" else FLAG_CLOSE_EARLY
        for k in range(max(w["first_index"], lo), min(w["last_index"], beyond) + 1):
            flags.setdefault(k, []).append(flag)
        week_records.append((w, d, observed[d]))
    for _, b in unexplained:
        flags.setdefault(b, []).append(FLAG_AFTER_GAP)
    candles = []
    for k in sel:
        r = rows[keep[k]]
        candles.append(
            {
                "t": iso_utc(utc[k]),
                "o": r["o"],
                "h": r["h"],
                "l": r["l"],
                "c": r["c"],
                "v": _number(r["tick_volume"]),
                "spread_points": _number(r["spread"]),
                "real_volume": _number(r["real_volume"]),
                "source_line": r["line"],
                "source_time": r["original_time"],
                "roles": _roles(closes[k], k - lo, marks),
                "quality_flags": sorted(flags.get(k, [])),
            }
        )
    try:
        validation = validate_candles(candles, "H1")
    except DatasetError as exc:
        raise ConversionBlocked(exc.problems) from None

    # ---- replay period plans on the output (the functions the replay itself uses)
    dev_plan = plan_period(candles, "H1", p.development[0], p.development[1], WINDOW)
    oos_plan = plan_period(candles, "H1", p.out_of_sample[0], p.out_of_sample[1], WINDOW)
    checks = {
        "development_reads_from_first_candle": dev_plan.lo == 0,
        "development_first_decision_after_660": dev_plan.first_decision == WINDOW - 1,
        "development_reaches_end": dev_plan.reaches_period_end is True,
        "out_of_sample_first_decision_after_660": oos_plan.first_decision is not None
        and oos_plan.first_decision - oos_plan.lo == WINDOW - 1,
        "out_of_sample_reaches_end": oos_plan.reaches_period_end is True,
        "out_of_sample_boundary_marker_is_last": oos_plan.hi == len(candles) - 2
        and oos_plan.input_extends_beyond_end,
        "only_the_marker_closes_after_the_end": sum(
            1 for c in candles if parse_utc(c["t"]) + H1 > oos_end
        )
        == 1,
    }
    if not all(checks.values()):
        raise ConversionBlocked([f"period check failed: {k}" for k, v in checks.items() if not v])

    # ---- exclusion manifest (CSV)
    def session_evidence(i: int) -> dict[str, Any]:
        same = [rows[x] for x in range(i + 1, len(rows)) if walls[x].date() == walls[i].date()]
        close_diff = round((rows[i]["c"] - same[-1]["c"]) * 10**5)
        return {
            "evidence_session_rows": len(same),
            "evidence_session_first": same[0]["original_time"],
            "evidence_session_last": same[-1]["original_time"],
            "evidence_open_high_low_equal_session": True,
            "evidence_close_equals_session_close": rows[i]["c"] == same[-1]["c"],
            "evidence_close_minus_session_close_points": close_diff,
        }

    fields = [
        "rule_id",
        "rule_version",
        "reason",
        "source_line",
        "source_time",
        "weekday",
        "open",
        "high",
        "low",
        "close",
        "tick_volume",
        "real_volume",
        "spread",
        "evidence_session_rows",
        "evidence_session_first",
        "evidence_session_last",
        "evidence_open_high_low_equal_session",
        "evidence_close_equals_session_close",
        "evidence_close_minus_session_close_points",
    ]
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for i in sorted(excluded, key=lambda x: rows[x]["line"]):
        r = rows[i]
        is_daily = i in daily
        record = {
            "rule_id": RULE_DAILY if is_daily else RULE_AGGREGATE,
            "rule_version": 1,
            "reason": "daily-granularity row inside an H1 export (not H1 data)"
            if is_daily
            else "embedded daily aggregate: duplicates the same date's later H1 bars "
            "(open/high/low equal) and would add look-ahead",
            "source_line": r["line"],
            "source_time": r["original_time"],
            "weekday": r["wall"].strftime("%a"),
            "open": repr(r["o"]),
            "high": repr(r["h"]),
            "low": repr(r["l"]),
            "close": repr(r["c"]),
            "tick_volume": _number(r["tick_volume"]),
            "real_volume": _number(r["real_volume"]),
            "spread": _number(r["spread"]),
        }
        if not is_daily:
            record.update(session_evidence(i))
        writer.writerow(record)
    exclusions_csv = out.getvalue().encode("utf-8")

    # ---- quality metadata
    def describe_week(w: Mapping[str, Any], d: str, kind: str) -> dict[str, Any]:
        friday = w["friday"]
        sunday = friday - timedelta(days=5)
        exp_open = datetime(sunday.year, sunday.month, sunday.day, 17, tzinfo=NEW_YORK)
        exp_last = datetime(friday.year, friday.month, friday.day, 16, tzinfo=NEW_YORK)
        opening, last = rows[keep[w["opening_index"]]], rows[keep[w["last_index"]]]
        segments = sorted(
            {
                role
                for k in range(max(w["first_index"], lo), min(w["last_index"], beyond) + 1)
                for role in _roles(closes[k], k - lo, marks)
            }
        )
        base = {
            "week_ending_friday": d,
            "observed_opening_bar_t": iso_utc(utc[w["opening_index"]]),
            "observed_opening_bar_source_time": opening["original_time"],
            "observed_last_bar_t": iso_utc(utc[w["last_index"]]),
            "observed_last_bar_source_time": last["original_time"],
            "expected_gmt0_opening_bar_t": iso_utc(exp_open),
            "expected_gmt0_last_bar_t": iso_utc(exp_last),
            "open_offset_hours": w["open_offset"],
            "close_offset_hours": w["close_offset"],
            "open_status": w["open_status"],
            "close_status": w["close_status"],
            "opening_bar_in_dataset": w["opening_index"] >= lo,
            "roles_of_week_candles_in_dataset": segments,
            "verified": False,
            "changed": "nothing (no shift, no fill, no removal)",
        }
        if kind == "open_early":
            return {
                **base,
                "flag": FLAG_OPEN_EARLY,
                "classification": "SESSION_OPENS_ONE_HOUR_EARLY",
                "confidence": "moderate-high",
                "explanation": "the week opens at 16:00 New York, one hour before the FX "
                "open, while the closing bar matches GMT+0; a clock offset would move both "
                "ends, so this is not treated as a clock offset. Not proven: the cause is "
                "not verified (broker session hours suspected)",
            }
        return {
            **base,
            "flag": FLAG_CLOSE_EARLY,
            "classification": "SESSION_CLOSES_ONE_HOUR_EARLY",
            "confidence": "moderate",
            "explanation": "the Friday 16:00 New York bar is absent while the opening matches "
            "GMT+0. The cause is ambiguous between shorter trading hours and missing "
            "historical candles; it is not resolved and the candles are not filled",
        }

    gap_records = []
    for a, b in unexplained:
        roles = sorted(
            set(_roles(closes[a], a - lo, marks)) | set(_roles(closes[b], b - lo, marks))
        )
        gap_records.append(
            {
                "previous_t": iso_utc(utc[a]),
                "previous_source_time": rows[keep[a]]["original_time"],
                "next_t": iso_utc(utc[b]),
                "next_source_time": rows[keep[b]]["original_time"],
                "missing_h1_candles": int((utc[b] - utc[a]) / H1) - 1,
                "classification": "unexplained (not a weekend or holiday; no evidence of cause)",
                "roles": roles,
                "affects_warmup_sufficiency": False,
                "affects_warmup_note": "warm-ups are counted in valid candles; a gap only "
                "lengthens the span they cover",
                "in_a_warmup": any(r.endswith(":warmup") for r in roles),
                "affects_chronology": False,
                "filled": False,
                "next_candle_flag": FLAG_AFTER_GAP,
            }
        )
    gap_classes = dict(sorted(Counter(cls for _, _, cls in gaps).items()))
    holiday_records = [
        {
            "week_ending_friday": w["friday"].isoformat(),
            "open_status": w["open_status"],
            "close_status": w["close_status"],
            "observed_opening_bar_t": iso_utc(utc[w["opening_index"]]),
            "observed_last_bar_t": iso_utc(utc[w["last_index"]]),
            "observed_open_offset_hours": w["observed_open_offset"],
            "observed_close_offset_hours": w["observed_close_offset"],
            "evidence": w["holiday_evidence"],
            "classification": "genuine year-end closure (25 Dec / 1 Jan closed, 24 / 31 Dec "
            "early close): recorded, not flagged",
        }
        for w in holiday_weeks
    ]
    week_classes = Counter(
        f"open {w['open_status']} / close {w['close_status']}" for w in overlapping
    )
    oos_weeks = [w for w in overlapping if closes[w["last_index"]] > oos_start]
    quality = {
        "format": "johanna.history_conversion.quality/2",
        "session_boundary_anomalies": [describe_week(w, d, k) for w, d, k in week_records],
        "year_end_holiday_weeks": holiday_records,
        "week_classification_in_dataset_range": dict(sorted(week_classes.items())),
        "approved_weeks_outside_dataset": sorted(set(approved) - in_range),
        "unexplained_gaps": gap_records,
        "gap_classes_in_dataset": gap_classes,
        "timestamp_verification": {
            "weekly_rule": "last H1 bar of each week opens Friday 16:00 New York; first bar "
            "Sunday 17:00 New York (GMT+0 clock, US DST from the IANA database); weeks grouped "
            "by New York trading week and classified from their actual boundary bars "
            "(inspector v3; year-end weeks are classified, not skipped)",
            "weeks_overlapping_dataset_checked": len(overlapping),
            "weeks_deviating_all_approved_and_flagged": len(observed),
            "out_of_sample_weeks_checked": len(oos_weeks),
            "out_of_sample_weeks_deviating": sum(
                1 for w in oos_weeks if w["friday"].isoformat() in observed
            ),
        },
    }
    quality_bytes = _canonical(quality)

    # ---- dataset metadata
    roles_count = Counter(role for c in candles for role in c["roles"])
    flags_count = Counter(f for c in candles for f in c["quality_flags"])
    excluded_counts = {RULE_DAILY: len(daily), RULE_AGGREGATE: len(aggregates)}
    before = keep[:lo]
    after = keep[beyond + 1 :]

    def span(idx: list[int]) -> dict[str, Any]:
        if not idx:
            return {"rows": 0}
        return {
            "rows": len(idx),
            "first_line": rows[idx[0]]["line"],
            "last_line": rows[idx[-1]]["line"],
            "first_time": rows[idx[0]]["original_time"],
            "last_time": rows[idx[-1]]["original_time"],
        }

    reconciliation = {
        "source_rows": len(rows),
        RULE_DAILY: len(daily),
        RULE_AGGREGATE: len(aggregates),
        f"{RULE_WINDOW}:before_development_warmup": len(before),
        f"{RULE_WINDOW}:after_boundary_marker": len(after),
        "dataset_candles": len(candles),
    }
    reconciliation["balanced"] = len(daily) + len(aggregates) + len(before) + len(after) + len(
        candles
    ) == len(rows)
    if not reconciliation["balanced"]:
        raise ConversionBlocked(["row reconciliation does not balance"])

    def segment(seg: str, plan) -> dict[str, Any]:
        m = marks[seg]
        warm = range(m["warmup_from"], m["first_decision"])
        decisions = [k for k, c in enumerate(candles) if f"{seg}:decision" in c["roles"]]
        return {
            "start_utc": getattr(p, seg)[0],
            "end_utc": getattr(p, seg)[1],
            "warmup_candles": len(warm),
            "warmup_first_t": candles[warm[0]]["t"],
            "warmup_last_t": candles[warm[-1]]["t"],
            "first_decision_t": candles[m["first_decision"]]["t"],
            "last_decision_t": candles[decisions[-1]]["t"],
            "decision_candles": len(decisions),
            "last_readable_t": candles[plan.hi]["t"],
            "reaches_period_end": plan.reaches_period_end,
            "warmup_excluded_from_statistics": True,
        }

    metadata = {
        "format": DATASET_FORMAT,
        "format_version": DATASET_FORMAT_VERSION,
        "converter": {
            "name": CONVERTER,
            "version": CONVERTER_VERSION,
            "code_fingerprint": code_fingerprint,
        },
        "instrument": {**instrument, "timeframe": "H1"},
        "provenance": {
            "source": "Exness MT5 terminal export (user-supplied)",
            "server": rules.server_label,
            "broker_symbol": rules.broker_symbol,
            "source_file_name": file_name,
            "source_file_sha256": "sha256:" + source_sha,
            "source_file_bytes": len(raw),
            "source_file_mtime_utc": source_mtime_utc,
            "rules_file_sha256": "sha256:" + rules_sha256,
            "approvals": list(rules.approvals),
        },
        "timestamps": {
            "convention_status": "established",
            "convention_scope": "the declared server clock (GMT+0, no DST, no offset) for the "
            "candles in this dataset; it does not claim that every session is verified",
            "original_convention": "MT5 trade-server wall clock, bar open (kept as source_time)",
            "source_timezone": rules.source_timezone,
            "server_shift_hours": rules.server_shift_hours,
            "conversion_method": "ServerClock.to_utc (IANA zone database); no fixed offset",
            "timestamps_unshifted": unshifted,
            "basis": rules.timestamp_basis,
            "confidence_by_segment": {
                "out_of_sample": "high: every checked week passes the weekly-close rule",
                "development": "moderate-high: flagged session-boundary weeks remain unverified "
                "(see quality.session_boundary_anomalies)",
            },
            "fully_verified": False,
        },
        "protocol": p.describe(),
        "segments": {
            "development": segment("development", dev_plan),
            "out_of_sample": segment("out_of_sample", oos_plan),
            "boundary_marker": {
                "t": candles[-1]["t"],
                "role": "only its open time is read by the replay (proves the period end is "
                "covered); never a decision, warm-up or trade-management candle",
            },
        },
        "selection": {
            "rule": RULE_WINDOW,
            "description": "keep the 660 valid H1 candles before the first development decision "
            "through the first candle beyond the out-of-sample end",
            "not_selected_before": span(before),
            "not_selected_after": span(after),
        },
        "exclusions": {
            "rules": {
                RULE_DAILY: "the initial contiguous block of daily-granularity rows",
                RULE_AGGREGATE: "isolated 00:00 rows whose open/high/low equal the aggregate of "
                "the same date's later rows, each listed in the approved evidence",
            },
            "counts": excluded_counts,
            "manifest_sha256": "sha256:" + _sha(exclusions_csv),
        },
        "reconciliation": reconciliation,
        "counts": {
            "candles": len(candles),
            "by_role": dict(sorted(roles_count.items())),
            "by_quality_flag": dict(sorted(flags_count.items())),
        },
        "quality": {
            "sha256": "sha256:" + _sha(quality_bytes),
            "session_boundary_weeks": {
                FLAG_OPEN_EARLY: sum(1 for _, _, k in week_records if k == "open_early"),
                FLAG_CLOSE_EARLY: sum(1 for _, _, k in week_records if k == "close_early"),
            },
            "year_end_holiday_weeks_recorded_not_flagged": len(holiday_records),
            "unexplained_gaps": gap_records,
        },
        "costs": {
            "status": "unknown",
            "complete": False,
            "note": "no transaction-cost data; unknown is never treated as zero, and no EURUSD "
            "(or other symbol) assumption is transferred",
        },
        "labels": ["cost_incomplete_gross_only", "qualified_session_boundary_weeks_flagged"],
        "candle_fields": {
            "t": "bar open, UTC",
            "o/h/l/c": "bid prices as exported",
            "v": "tick volume",
            "spread_points": "exported spread (not cost evidence)",
            "real_volume": "exported real volume",
            "source_line": "line in the source file",
            "source_time": "original timestamp text",
            "roles": "segment roles",
            "quality_flags": "quality flags (see quality metadata)",
        },
        "validation": {
            "replay_validate_candles": {
                k: validation[k] for k in ("count", "first_t", "last_t", "fingerprint")
            },
            "period_checks": checks,
        },
    }
    dataset = _canonical({"metadata": metadata, "candles": candles})
    dataset_sha = _sha(dataset)
    manifest = {
        "format": "johanna.history_conversion.manifest/1",
        "dataset_sha256": "sha256:" + dataset_sha,
        "candle_fingerprint": validation["fingerprint"],
        "source_file_sha256": "sha256:" + source_sha,
        "rules_file_sha256": "sha256:" + rules_sha256,
        "exclusions_csv_sha256": "sha256:" + _sha(exclusions_csv),
        "quality_sha256": "sha256:" + _sha(quality_bytes),
        "converter": metadata["converter"],
        "broker_symbol": rules.broker_symbol,
        "reconciliation": reconciliation,
        "counts": metadata["counts"],
    }
    summary = {
        "dataset_sha256": manifest["dataset_sha256"],
        "candles": len(candles),
        "excluded": excluded_counts,
        "reconciliation": reconciliation,
        "segments": metadata["segments"],
        "flags": dict(flags_count),
        "unexplained_gaps": gap_records,
    }
    return ConversionResult(dataset, exclusions_csv, quality_bytes, manifest, summary)


def output_dir_name(result: ConversionResult, broker_symbol: str) -> str:
    digest = result.manifest["dataset_sha256"].split(":")[1][:12]
    return f"{broker_symbol}_H1_baseline_v1_c{CONVERTER_VERSION}_{digest}"


FILES = {
    "dataset": "{s}_H1_baseline_v1.dataset.json",
    "exclusions": "{s}_H1_exclusions.csv",
    "quality": "{s}_H1_quality.json",
    "manifest": "{s}_H1_manifest.json",
}


def write_output(root: Path, result: ConversionResult, broker_symbol: str) -> Path:
    """Create the versioned output directory exclusively; files are written once and made
    read-only. Refuses the project's ``data/`` directory and any existing directory."""
    from johanna.persistence.replay_registry import inside_protected_data

    if inside_protected_data(root):
        raise ConversionBlocked([f"refused: {root} is inside the protected data directory"])
    root.mkdir(parents=True, exist_ok=True)
    target = root / output_dir_name(result, broker_symbol)
    try:
        target.mkdir()
    except FileExistsError:
        raise ConversionBlocked(
            [f"{target} already exists; datasets are never overwritten"]
        ) from None
    names = {k: v.format(s=broker_symbol) for k, v in FILES.items()}
    manifest = {**result.manifest, "files": names, "output_directory": target.name}
    payloads = {
        "dataset": result.dataset,
        "exclusions": result.exclusions_csv,
        "quality": result.quality,
        "manifest": json.dumps(manifest, indent=2, sort_keys=True).encode() + b"\n",
    }
    for key, data in payloads.items():
        path = target / names[key]
        with path.open("xb") as stream:
            stream.write(data)
        os.chmod(path, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
    return target


def verify_output(
    target: Path,
    raw: bytes,
    *,
    file_name: str,
    source_mtime_utc: str,
    rules: ApprovedRules,
    code_fingerprint: str,
    rules_sha256: str,
) -> dict[str, Any]:
    """Independent re-check of a written dataset: hashes, reproducibility, replay loading and
    validation, period plans, exclusion manifest, roles and flags. Returns a report."""
    from johanna.persistence.replay_registry import load_dataset

    s = rules.broker_symbol
    names = {k: v.format(s=s) for k, v in FILES.items()}
    manifest = json.loads((target / names["manifest"]).read_text(encoding="utf-8"))
    checks: dict[str, bool] = {}
    data = {k: (target / names[k]).read_bytes() for k in ("dataset", "exclusions", "quality")}
    checks["dataset_sha256_matches_manifest"] = (
        "sha256:" + _sha(data["dataset"]) == manifest["dataset_sha256"]
    )
    checks["exclusions_sha256_matches_manifest"] = (
        "sha256:" + _sha(data["exclusions"]) == manifest["exclusions_csv_sha256"]
    )
    checks["quality_sha256_matches_manifest"] = (
        "sha256:" + _sha(data["quality"]) == manifest["quality_sha256"]
    )
    again = convert(
        raw,
        file_name=file_name,
        source_mtime_utc=source_mtime_utc,
        rules=rules,
        code_fingerprint=code_fingerprint,
        rules_sha256=rules_sha256,
    )
    checks["reconversion_byte_identical"] = (
        again.dataset == data["dataset"]
        and again.exclusions_csv == data["exclusions"]
        and again.quality == data["quality"]
    )
    candles, metadata = load_dataset(target / names["dataset"])
    validate_candles(candles, "H1")
    checks["replay_validator_accepts"] = True
    rows = list(csv.DictReader(io.StringIO(data["exclusions"].decode("utf-8"))))
    by_rule = Counter(r["rule_id"] for r in rows)
    checks["manifest_rows_daily_match"] = by_rule[RULE_DAILY] == rules.daily_block["rows"]
    checks["manifest_rows_aggregate_match"] = by_rule[RULE_AGGREGATE] == len(rules.aggregate_rows)
    checks["manifest_has_no_other_rule"] = set(by_rule) <= {RULE_DAILY, RULE_AGGREGATE}
    excluded_lines = {int(r["source_line"]) for r in rows}
    kept_lines = [c["source_line"] for c in candles]
    checks["no_excluded_row_in_dataset"] = not excluded_lines & set(kept_lines)
    checks["source_lines_increasing"] = all(b > a for a, b in zip(kept_lines, kept_lines[1:]))
    checks["timestamps_equal_source_times"] = (
        all(
            c["t"]
            == datetime.strptime(c["source_time"], "%Y.%m.%d %H:%M:%S")
            .replace(tzinfo=UTC)
            .isoformat()
            .replace("+00:00", "Z")
            for c in candles
        )
        if rules.source_timezone == "UTC" and rules.server_shift_hours == 0
        else True
    )
    checks["exact_symbol"] = (
        metadata["instrument"]["broker_symbol"] == s
        and metadata["provenance"]["broker_symbol"] == s
    )
    checks["costs_unknown"] = (
        metadata["costs"]["status"] == "unknown" and not metadata["costs"]["complete"]
    )
    rec = metadata["reconciliation"]
    checks["reconciliation_balanced"] = rec["balanced"] is True
    p = rules.protocol
    for seg in ("development", "out_of_sample"):
        plan = plan_period(candles, "H1", *getattr(p, seg), WINDOW)
        warm = [k for k, c in enumerate(candles) if f"{seg}:warmup" in c["roles"]]
        checks[f"{seg}_warmup_is_660_candles_before_first_decision"] = len(
            warm
        ) == WINDOW - 1 and warm == list(range(plan.lo, plan.first_decision))
        checks[f"{seg}_no_decision_role_outside_period"] = all(
            getattr(p, seg)[0] <= iso_utc(parse_utc(c["t"]) + H1) < getattr(p, seg)[1]
            for c in candles
            if f"{seg}:decision" in c["roles"]
        )
        checks[f"{seg}_reaches_end"] = plan.reaches_period_end is True
    checks["periods_match_frozen_protocol"] = (
        (
            tuple(metadata["protocol"]["development"]) == FROZEN_PROTOCOL.development
            and tuple(metadata["protocol"]["out_of_sample"]) == FROZEN_PROTOCOL.out_of_sample
        )
        if p == FROZEN_PROTOCOL
        else True
    )
    return {"checks": checks, "passed": all(checks.values()), "manifest": manifest}


def rules_to_json(rules: ApprovedRules) -> dict[str, Any]:
    out = asdict(rules)
    out.pop("protocol")
    return {"rules_format": "johanna.history_conversion.rules/1", **out}
