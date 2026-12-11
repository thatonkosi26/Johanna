"""History-export inspector, version 2: exact symbol identity, mixed-timeframe and isolated-row
detection, partial timestamp support and session-boundary runs.

All exports are synthetic (built in memory or in temporary files). They reproduce, on known
clocks, the patterns found in a real EURUSDc H1 export on 2026-11-21: daily rows inside an H1
file, Sunday 00:00 rows that aggregate the Sunday session, one-ended session-boundary changes
and a span on a different clock. No production data is used.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from test_history_exports import H1_SPRING, UTC_CLOCK, render, trading_opens

from johanna.integrations.adapters.mt5 import ServerClock
from johanna.research.history_exports import (
    ESTABLISHED,
    INCONSISTENT,
    UNKNOWN,
    inspect_export,
    instrument_identity,
)

ROOT = Path(__file__).resolve().parent.parent
HEAD = "<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>"


def line(wall: datetime, o: float = 1.1, h: float = 1.102, low: float = 1.098, c: float = 1.101):
    return f"{wall:%Y.%m.%d}\t{wall:%H:%M:%S}\t{o:.5f}\t{h:.5f}\t{low:.5f}\t{c:.5f}\t1\t0\t0"


def body(text: str) -> list[str]:
    return text.splitlines()[1:]


def inspect(lines: list[str], symbol: str = "EURUSDc", **kw):
    return inspect_export(HEAD + "\n" + "\n".join(lines), symbol=symbol, timeframe="H1", **kw)


def with_sunday_aggregates(lines: list[str]) -> list[str]:
    """Insert, before each Sunday session, a 00:00 row aggregating that session (the pattern
    seen in the real export: open/high/low equal to the Sunday bars, stamped 21 h earlier)."""
    out, k = [], 0
    while k < len(lines):
        fields = lines[k].split("\t")
        wall = datetime.strptime(f"{fields[0]} {fields[1]}", "%Y.%m.%d %H:%M:%S")
        if wall.weekday() == 6 and wall.hour > 0:
            day = []
            while k < len(lines) and lines[k].startswith(fields[0]):
                day.append([float(x) for x in lines[k].split("\t")[2:6]])
                k += 1
            agg = (day[0][0], max(d[1] for d in day), min(d[2] for d in day), day[-1][3])
            out.append(line(wall.replace(hour=0), *agg))
            out.extend(lines[k - len(day) : k])
            continue
        out.append(lines[k])
        k += 1
    return out


# ---------------------------------------------------------------- instrument identity


def test_exact_broker_symbol_is_preserved_and_never_mapped() -> None:
    text = render(H1_SPRING, UTC_CLOCK)
    name = "EURUSDc_H1_202402010000_202405150000.csv"
    report = inspect_export(text, symbol="EURUSDc", timeframe="H1", filename=name)
    assert report["declared"]["symbol"] == "EURUSDc"
    assert report["instrument"]["broker_symbol"] == "EURUSDc"
    assert report["instrument"]["price_family"] == "EURUSD"
    assert report["instrument"]["suffix"] == "c"
    assert "not assumed equal" in report["instrument"]["note"]
    assert report["filename_hint"] == {"symbol": "EURUSDc", "timeframe": "H1"}
    assert not report["problems"]
    # declaring the price family for an EURUSDc file is a mismatch, not a silent mapping
    mapped = inspect_export(text, symbol="EURUSD", timeframe="H1", filename=name)
    assert mapped["verdict"] == "REJECTED"
    assert "file name suggests EURUSDc H1, declared EURUSD H1" in mapped["problems"]
    assert json.loads(json.dumps(report))["declared"]["symbol"] == "EURUSDc"


@pytest.mark.parametrize("symbol", ["eurusdc", "XAUUSDc", "EURUSD c", "", "EURUSDc/../x"])
def test_unsupported_or_altered_symbols_are_refused(symbol) -> None:
    with pytest.raises(ValueError):
        instrument_identity(symbol)


# ---------------------------------------------------------------- mixed timeframe


def test_daily_rows_inside_an_h1_file_are_detected_although_aligned() -> None:
    days = [datetime(2024, 1, 2) + timedelta(days=d) for d in range(25)]
    daily = [line(d) for d in days if d.weekday() < 5]
    report = inspect(daily + body(render(H1_SPRING, UTC_CLOCK)), source_timezone="UTC")
    assert report["misaligned_on_source_clock"] == 0  # 00:00 is a valid H1 open: not enough
    content = report["content_anomalies"]
    assert content["rows_by_kind"] == {"daily_granularity_section": len(daily)}
    (section,) = content["items"]
    assert section["first"] == "2024.01.02 00:00:00" and section["rows"] == len(daily)
    assert section["windows"] == ["out_of_sample"]
    assert report["verdict"] == "REJECTED"
    assert any("blocking content anomalies" in r for r in report["verdict_reasons"])
    assert report["candles"] == len(daily) + len(H1_SPRING)  # nothing removed


def test_a_daily_section_outside_the_protocol_windows_is_reported_not_blocking() -> None:
    days = [datetime(2016, 1, 4) + timedelta(days=d) for d in range(30)]
    daily = [line(d) for d in days if d.weekday() < 5]
    opens = trading_opens(datetime(2018, 9, 3, tzinfo=UTC), datetime(2019, 2, 1, tzinfo=UTC), 3600)
    report = inspect(daily + body(render(opens, UTC_CLOCK)), source_timezone="UTC")
    content = report["content_anomalies"]
    assert content["rows_by_kind"]["daily_granularity_section"] == len(daily)
    assert content["items"][0]["windows"] == ["outside_protocol_windows"]
    assert content["blocking_in_protocol_windows"] == 0
    assert report["verdict"] != "REJECTED"


# ---------------------------------------------------------------- isolated Sunday rows


def test_sunday_session_aggregates_are_detected_and_block_without_a_clock() -> None:
    lines = with_sunday_aggregates(body(render(H1_SPRING, UTC_CLOCK)))
    report = inspect(lines)  # no clock declared: content anomalies still decide the verdict
    content = report["content_anomalies"]
    sundays = sum(1 for x in lines if x.endswith("\t1\t0\t0"))
    assert sundays >= 14
    assert content["rows_by_kind"] == {"embedded_daily_aggregate": sundays}
    assert content["blocking_items_by_window"] == {"out_of_sample": sundays}
    assert report["timestamps"]["status"] == UNKNOWN
    assert report["verdict"] == "REJECTED"
    assert report["candles"] == len(lines)  # reported, never removed


def test_isolated_rows_do_not_count_as_the_weekly_opening_bar() -> None:
    lines = with_sunday_aggregates(body(render(H1_SPRING, UTC_CLOCK)))
    report = inspect(lines, source_timezone="UTC")
    ts = report["timestamps"]
    assert ts["status"] == ESTABLISHED  # the clock evidence is still assessable ...
    assert ts["evidence"]["session_boundary_runs"] == []  # ... and the opening is Sunday 22:00
    assert report["verdict"] == "REJECTED"  # but the file is not replay-eligible


def test_weekend_isolated_row_that_is_not_an_aggregate() -> None:
    lines = body(render(H1_SPRING, UTC_CLOCK))
    index = next(i for i, x in enumerate(lines) if x.startswith("2024.03.10"))
    lines.insert(index, line(datetime(2024, 3, 9, 12), 1.5, 1.6, 1.4, 1.55))  # a Saturday
    content = inspect(lines, source_timezone="UTC")["content_anomalies"]
    assert content["rows_by_kind"] == {"weekend_isolated_row": 1}


# ---------------------------------------------------------------- timestamp support


def test_partially_supported_clock_reports_spans_and_still_refuses_conversion() -> None:
    early = trading_opens(datetime(2022, 1, 3, tzinfo=UTC), datetime(2022, 5, 28, tzinfo=UTC), 3600)
    late = trading_opens(datetime(2022, 6, 5, tzinfo=UTC), datetime(2023, 6, 30, tzinfo=UTC), 3600)
    shifted = ServerClock("UTC", 1)  # one hour ahead of UTC in the early span
    lines = body(render(early, shifted)) + body(render(late, UTC_CLOCK))
    report = inspect(lines, source_timezone="UTC")
    ts = report["timestamps"]
    assert ts["status"] == INCONSISTENT and ts["conversion_allowed"] is False
    support = ts["convention_support"]
    assert support["level"] == "PARTIALLY_SUPPORTED"
    (span,) = support["spans"]
    assert span["first_friday"] >= "2022-06-10" and span["weeks"] >= 26
    runs = ts["evidence"]["session_boundary_runs"]
    assert runs[0]["kind"] == "equal_offset_both_ends"  # a clock offset moves both ends
    assert runs[0]["open_offset_hours"] == runs[0]["close_offset_hours"] == 1
    assert report["verdict"] == "TIMESTAMPS_INCONSISTENT"


def test_convention_support_levels() -> None:
    confirmed = inspect(body(render(H1_SPRING, UTC_CLOCK)), source_timezone="UTC")
    assert confirmed["timestamps"]["convention_support"]["level"] == "CONFIRMED_BY_EVIDENCE"
    undeclared = inspect(body(render(H1_SPRING, UTC_CLOCK)))
    assert undeclared["timestamps"]["convention_support"]["level"] == "UNRESOLVED"
    ny7 = ServerClock("America/New_York", 7)
    wrong = inspect(body(render(H1_SPRING, ny7)), source_timezone="UTC")
    assert wrong["timestamps"]["convention_support"]["level"] == "UNRESOLVED"


def test_one_ended_session_changes_are_not_reported_as_clock_offsets() -> None:
    opens = trading_opens(datetime(2023, 11, 6, tzinfo=UTC), datetime(2024, 3, 1, tzinfo=UTC), 3600)
    extra = [  # December: the week opens at Sunday 21:00 UTC (16:00 New York), one hour early
        datetime(2023, 12, d, 21, tzinfo=UTC) for d in (3, 10, 17)
    ]  # (the week of Friday 22 December is classified too: inspector v3 has no year-end skip)
    dropped = {  # January: the Friday 21:00 UTC bar (16:00 New York) is absent
        datetime(2024, 1, d, 21, tzinfo=UTC) for d in (12, 19, 26)
    }
    opens = sorted([t for t in opens if t not in dropped] + extra)
    report = inspect(body(render(opens, UTC_CLOCK)), source_timezone="UTC")
    runs = report["timestamps"]["evidence"]["session_boundary_runs"]
    kinds = {(r["kind"], r["open_offset_hours"], r["close_offset_hours"], r["weeks"]) for r in runs}
    assert kinds == {("open_only", -1, 0, 3), ("close_only", 0, -1, 3)}  # New Year week: no run
    assert report["timestamps"]["status"] == INCONSISTENT  # the close rule stays strict


# ---------------------------------------------------------------- script


def test_script_keeps_the_exact_symbol(tmp_path) -> None:
    export = tmp_path / "EURUSDc_H1_export.csv"
    export.write_text(render(H1_SPRING, UTC_CLOCK), encoding="utf-8")
    out = tmp_path / "r.json"
    done = subprocess.run(
        [
            sys.executable,
            "-W",
            "error::SyntaxWarning",
            str(ROOT / "scripts" / "inspect_history_export.py"),
            "--file",
            str(export),
            "--symbol",
            "EURUSDc",
            "--timeframe",
            "H1",
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 3, done.stderr  # clock undeclared: confirmation required
    assert "SyntaxWarning" not in done.stderr
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["declared"]["symbol"] == report["instrument"]["broker_symbol"] == "EURUSDc"
    assert report["tool_version"] == 3
