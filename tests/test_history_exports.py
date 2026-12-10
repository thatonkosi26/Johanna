"""Read-only MT5 export inspection (synthetic exports in temporary files only).

Synthetic exports follow the real FX week (Sunday 17:00 to Friday 17:00 New York, closed on
25 December and 1 January) and are rendered on a chosen *server clock*: true UTC (as Exness
documents), "New York + 7" (the MetaQuotes-Demo clock behind the legacy collector bars) or
Athens time (EU daylight saving).
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from johanna.integrations.adapters.mt5 import ServerClock
from johanna.intelligence.analysis.features import DEFAULT_DECISION_PARAMETERS, required_candles
from johanna.research.history_exports import (
    ESTABLISHED,
    ESTABLISHED_VIA_H1,
    INCONSISTENT,
    UNKNOWN,
    WINDOW,
    inspect_export,
    parse_export,
)

ROOT = Path(__file__).resolve().parent.parent
NY = ZoneInfo("America/New_York")
EPOCH = datetime(1970, 1, 1)


def trading_opens(start: datetime, end: datetime, step: int) -> list[datetime]:
    """UTC bar opens of the FX week between ``start`` and ``end`` (H1: hourly, D1: UTC days)."""
    out, moment = [], start
    while moment < end:
        ny = moment.astimezone(NY)
        if step == 86400:
            open_day = moment.weekday() != 5 and (moment.month, moment.day) not in (
                (12, 25),
                (1, 1),
            )
        else:
            closed = (
                ny.weekday() == 5
                or (ny.weekday() == 4 and ny.hour >= 17)
                or (ny.weekday() == 6 and ny.hour < 17)
                or (ny.month, ny.day) in ((12, 25), (1, 1))
            )
            open_day = not closed
        if open_day:
            out.append(moment)
        moment += timedelta(seconds=step)
    return out


def render(opens, clock: ServerClock, fmt="mt5", bad=None) -> str:
    walls = [EPOCH + timedelta(seconds=clock.from_utc(t)) for t in opens]
    rows = []
    for i, wall in enumerate(walls):
        o = 1.1 + 0.0001 * (i % 50)
        h, low, c = o + 0.0008, o - 0.0007, o + 0.0002
        if fmt == "rates":
            rows.append(
                f"{int((wall - EPOCH).total_seconds())},{o:.5f},{h:.5f},{low:.5f},{c:.5f},100,12,0"
            )
        else:
            rows.append(
                f"{wall:%Y.%m.%d}\t{wall:%H:%M:%S}\t{o:.5f}\t{h:.5f}\t{low:.5f}\t"
                f"{c:.5f}\t100\t0\t12"
            )
    if bad:
        bad(rows)
    if fmt == "rates":
        return "time,open,high,low,close,tick_volume,spread,real_volume\n" + "\n".join(rows)
    if fmt == "headerless":
        return "\n".join(rows)
    head = "<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>"
    return head + "\n" + "\n".join(rows)


SPRING = (datetime(2024, 2, 1, tzinfo=UTC), datetime(2024, 5, 15, tzinfo=UTC))
H1_SPRING = trading_opens(*SPRING, 3600)
UTC_CLOCK = ServerClock()
NY7 = ServerClock("America/New_York", 7)
ATHENS = ServerClock("Europe/Athens")


def h1(text, **kw):
    return inspect_export(text, symbol="EURUSD", timeframe="H1", **kw)


def test_window_constant_matches_the_strategy() -> None:
    assert required_candles(DEFAULT_DECISION_PARAMETERS) == WINDOW == 661


def test_utc_server_declared_utc_is_established_with_evidence() -> None:
    report = h1(render(H1_SPRING, UTC_CLOCK), source_timezone="UTC")
    ts = report["timestamps"]
    assert ts["status"] == ESTABLISHED and ts["conversion_allowed"] is True
    assert ts["evidence"]["transition_weeks_checked"] >= 1 and ts["evidence"]["mismatch_count"] == 0
    assert report["candles"] == len(H1_SPRING) and report["chronological"] is True
    assert report["gaps"]["by_class"] == {"weekend": 15}  # 15 weekends, nothing else
    assert report["utc_view"]["replay_compatible"] is True
    # established, valid, but far from the protocol's 2016-2026 coverage
    assert report["verdict"] == "INSUFFICIENT_HISTORY"
    assert report["sufficiency"]["status"] == "INSUFFICIENT"


def test_new_york_plus_7_server_declared_utc_is_inconsistent() -> None:
    text = render(H1_SPRING, NY7)
    wrong = h1(text, source_timezone="UTC")
    assert wrong["timestamps"]["status"] == INCONSISTENT
    assert wrong["verdict"] == "TIMESTAMPS_INCONSISTENT" and "utc_view" not in wrong
    hours = {m["last_bar_new_york_hour"] for m in wrong["timestamps"]["evidence"]["mismatches"]}
    assert hours == {18, 19}  # server wall 23:00 read as UTC: 19:00 EDT / 18:00 EST
    right = h1(text, source_timezone="America/New_York", server_shift_hours=7)
    assert right["timestamps"]["status"] == ESTABLISHED
    assert right["utc_view"]["first_open_utc"] == H1_SPRING[0].isoformat().replace("+00:00", "Z")


def test_wrong_dst_rule_is_caught_in_transition_weeks() -> None:
    # Athens (EU DST) equals New York + 7 except while US and EU DST disagree
    report = h1(render(H1_SPRING, ATHENS), source_timezone="America/New_York", server_shift_hours=7)
    assert report["timestamps"]["status"] == INCONSISTENT
    mismatches = report["timestamps"]["evidence"]["mismatches"]
    assert mismatches and all(m["us_eu_dst_transition_week"] for m in mismatches)
    assert (
        h1(render(H1_SPRING, ATHENS), source_timezone="Europe/Athens")["timestamps"]["status"]
        == ESTABLISHED
    )


def test_undeclared_clock_is_unknown_and_originals_are_preserved() -> None:
    text = render(H1_SPRING, NY7)
    report = h1(text)
    ts = report["timestamps"]
    assert ts["status"] == UNKNOWN and ts["conversion_allowed"] is False
    assert ts["requires_user_confirmation"] is True and "never assumed" in ts["reasons"][0]
    assert report["verdict"] == "CONFIRMATION_REQUIRED" and "utc_view" not in report
    first_line = text.splitlines()[1].split("\t")
    assert report["first_original_time"] == f"{first_line[0]} {first_line[1]}"
    assert report["gaps"]["by_class"] is None  # weekend vs unexplained not decidable
    assert report["sufficiency"]["status"] == "NOT_ASSESSABLE"


def test_too_little_evidence_is_unknown() -> None:
    two_weeks = trading_opens(
        datetime(2024, 4, 1, tzinfo=UTC), datetime(2024, 4, 20, tzinfo=UTC), 3600
    )
    report = h1(render(two_weeks, UTC_CLOCK), source_timezone="UTC")
    assert report["timestamps"]["status"] == UNKNOWN
    assert "too little evidence" in report["timestamps"]["reasons"][0]


def test_ambiguous_wall_times_are_not_converted() -> None:
    # a server on New York wall time with bars in the repeated autumn hour
    opens = [datetime(2024, 11, 3, 5, tzinfo=UTC), datetime(2024, 11, 3, 6, tzinfo=UTC)]
    text = render(opens, ServerClock("America/New_York")).replace("02:00:00", "01:00:00")
    report = h1(text, source_timezone="America/New_York")
    assert report["timestamps"]["status"] == UNKNOWN


@pytest.mark.parametrize(
    ("mutate", "field"),
    [
        (lambda rows: rows.insert(5, rows[5]), "duplicate_timestamps"),
        (lambda rows: rows.__setitem__(slice(5, 7), [rows[6], rows[5]]), "out_of_order"),
        (lambda rows: rows.__setitem__(3, rows[3].replace("1.10", "0.90", 1)), "invalid_ohlc"),
        (
            lambda rows: rows.__setitem__(3, rows[3].replace(":00:00", ":30:00", 1)),
            "misaligned_on_source_clock",
        ),
        (
            lambda rows: rows.__setitem__(3, "2024.02.01\tnot-a-time\t1\t1\t1\t1\t1\t0\t1"),
            "problem_count",
        ),
    ],
)
def test_defects_are_rejected_never_repaired(mutate, field) -> None:
    report = h1(render(H1_SPRING, UTC_CLOCK, bad=mutate), source_timezone="UTC")
    assert report["verdict"] == "REJECTED" and report[field] >= 1
    assert report["timestamps"]["conversion_allowed"] is False


def test_rates_csv_epoch_is_server_wall_clock_not_utc() -> None:
    text = render(H1_SPRING, NY7, fmt="rates")
    assert parse_export(text)["format"] == "mt5_rates_csv"
    assert h1(text, source_timezone="UTC")["timestamps"]["status"] == INCONSISTENT
    good = h1(text, source_timezone="America/New_York", server_shift_hours=7)
    assert good["timestamps"]["status"] == ESTABLISHED


def test_headerless_export_and_filename_hint() -> None:
    text = render(H1_SPRING, UTC_CLOCK, fmt="headerless")
    assert parse_export(text)["format"] == "mt5_terminal_bars_headerless"
    name = "EURUSDm_H1_202402010000_202405150000.csv"
    ok = inspect_export(
        text, symbol="EURUSDm", timeframe="H1", source_timezone="UTC", filename=name
    )
    assert ok["filename_hint"] == {"symbol": "EURUSDm", "timeframe": "H1"} and not ok["problems"]
    # the exact symbol is the identity: an EURUSDm file is not an EURUSD file (version 2)
    mapped = h1(text, source_timezone="UTC", filename=name)
    assert mapped["verdict"] == "REJECTED" and "file name suggests EURUSDm" in mapped["problems"][0]
    bad = h1(text, source_timezone="UTC", filename="GBPUSD_H4.csv")
    assert bad["verdict"] == "REJECTED" and "file name suggests" in bad["problems"][0]


@pytest.fixture(scope="module")
def h1_report():
    return h1(render(H1_SPRING, UTC_CLOCK), source_timezone="UTC", server_label="Demo-Server")


def test_d1_needs_h1_evidence_and_full_coverage_is_ready(h1_report) -> None:
    opens = trading_opens(
        datetime(2016, 1, 1, tzinfo=UTC), datetime(2026, 11, 10, tzinfo=UTC), 86400
    )
    text = render(opens, UTC_CLOCK)
    alone = inspect_export(
        text, symbol="EURUSD", timeframe="D1", source_timezone="UTC", server_label="Demo-Server"
    )
    assert alone["timestamps"]["status"] == UNKNOWN and alone["verdict"] == "CONFIRMATION_REQUIRED"
    report = inspect_export(
        text,
        symbol="EURUSD",
        timeframe="D1",
        source_timezone="UTC",
        server_label="Demo-Server",
        h1_evidence=h1_report,
    )
    assert report["timestamps"]["status"] == ESTABLISHED_VIA_H1
    assert set(report["gaps"]["by_class"]) <= {"weekend", "year_end_holiday"}
    suff = report["sufficiency"]
    assert suff["status"] == "SUFFICIENT" and suff["warmup_candles_before_development"] >= 660
    assert suff["development"]["unexplained_gaps"] == 0
    assert report["verdict"] == "READY_FOR_CONVERSION"
    other = inspect_export(
        text,
        symbol="EURUSD",
        timeframe="D1",
        source_timezone="UTC",
        server_label="Other-Server",
        h1_evidence=h1_report,
    )
    assert other["timestamps"]["status"] == UNKNOWN  # evidence from another server


def test_new_york_close_d1_is_not_replay_compatible() -> None:
    ny7_h1 = h1(render(H1_SPRING, NY7), source_timezone="America/New_York", server_shift_hours=7)
    # A NY+7 server's day starts at 00:00 server time = 17:00 New York = 21:00/22:00 UTC.
    walls = [datetime(2024, 2, 5) + timedelta(days=k) for k in range(80)]
    walls = [w for w in walls if w.weekday() < 5]
    opens = [NY7.to_utc((w - EPOCH).total_seconds()) for w in walls]
    report = inspect_export(
        render(opens, NY7),
        symbol="EURUSD",
        timeframe="D1",
        source_timezone="America/New_York",
        server_shift_hours=7,
        h1_evidence=ny7_h1,
    )
    assert report["misaligned_on_source_clock"] == 0  # aligned on the server clock ...
    assert report["timestamps"]["status"] == ESTABLISHED_VIA_H1
    assert report["utc_view"]["replay_compatible"] is False  # ... but not on UTC days
    assert report["verdict"] == "REPLAY_INCOMPATIBLE"


def _script(*args):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "inspect_history_export.py"), *map(str, args)],
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_script_reads_only_and_writes_only_the_report(tmp_path) -> None:
    export = tmp_path / "EURUSD_H1_export.csv"
    export.write_bytes(render(H1_SPRING, UTC_CLOCK).encode("utf-16"))  # MT5 may write UTF-16
    before = hashlib.sha256(export.read_bytes()).hexdigest()
    out = tmp_path / "report.json"
    done = _script(
        "--file",
        export,
        "--symbol",
        "EURUSD",
        "--timeframe",
        "H1",
        "--source-timezone",
        "UTC",
        "--out",
        out,
    )
    assert done.returncode == 5, done.stderr  # established but insufficient history
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["file"]["sha256"] == "sha256:" + before
    assert hashlib.sha256(export.read_bytes()).hexdigest() == before  # export untouched
    assert sorted(p.name for p in tmp_path.iterdir()) == ["EURUSD_H1_export.csv", "report.json"]
    unknown = _script("--file", export, "--symbol", "EURUSD", "--timeframe", "H1")
    assert unknown.returncode == 3 and "CONFIRMATION_REQUIRED" in unknown.stderr


def test_script_refuses_the_protected_data_directory(tmp_path) -> None:
    refused = _script("--file", ROOT / "data" / "x.csv", "--symbol", "EURUSD", "--timeframe", "H1")
    assert refused.returncode == 2 and "refused" in refused.stderr
    export = tmp_path / "e.csv"
    export.write_text(render(H1_SPRING[:30], UTC_CLOCK), encoding="utf-8")
    into_data = _script(
        "--file",
        export,
        "--symbol",
        "EURUSD",
        "--timeframe",
        "H1",
        "--out",
        ROOT / "data" / "report.json",
    )
    assert into_data.returncode == 2
    same = _script("--file", export, "--symbol", "EURUSD", "--timeframe", "H1", "--out", export)
    assert same.returncode == 2 and "overwrite" in same.stderr
