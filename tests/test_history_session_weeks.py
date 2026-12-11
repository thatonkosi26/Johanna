"""Inspector v3 weekly session classification (c2 correction, 2026-11-21).

Regression for the year-end blind spot found by the independent boundary audit: the v2
inspector skipped every week whose Friday fell on 20 December - 3 January, and split weeks at
holiday gaps, so six weeks with the same session-boundary deviation as the flagged EURUSDc
weeks went unflagged. All series are synthetic (``trading_opens``: the FX week on a UTC clock,
25 December and 1 January closed); real-export patterns are reproduced on known dates.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from test_history_conversion import build
from test_history_exports import trading_opens

from johanna.research.history_conversion import ConversionBlocked, convert
from johanna.research.history_exports import _weekly_evidence, weekly_boundaries

H = timedelta(hours=1)


def series(start: date, end: date, *, add=(), drop=()) -> list[datetime]:
    opens = trading_opens(
        datetime(start.year, start.month, start.day, tzinfo=UTC),
        datetime(end.year, end.month, end.day, tzinfo=UTC),
        3600,
    )
    return sorted((set(opens) | set(add)) - set(drop))


def by_friday(times: list[datetime]) -> dict[str, dict]:
    return {w["friday"].isoformat(): w for w in weekly_boundaries(times)}


def sundays(first: date, last: date) -> list[date]:
    out, d = [], first
    while d <= last:
        out.append(d)
        d += timedelta(days=7)
    return out


# ---------------------------------------------------------------- the six audit weeks

# December 2018 (US standard time): every Sunday opens at 21:00 UTC = 16:00 New York.
EARLY_OPEN_SUNDAYS = sundays(date(2018, 11, 18), date(2019, 3, 3))
SIX_OPEN = ("2018-12-21", "2018-12-28", "2019-01-04")
# November 2019 - February 2020: the Friday 21:00 UTC bar (16:00 New York) is absent.
EARLY_CLOSE_FRIDAYS = [d + timedelta(days=5) for d in sundays(date(2019, 11, 3), date(2020, 2, 9))]
SIX_CLOSE = ("2019-12-20", "2019-12-27", "2020-01-03")


@pytest.fixture(scope="module")
def open_early_weeks():
    add = [datetime(d.year, d.month, d.day, 21, tzinfo=UTC) for d in EARLY_OPEN_SUNDAYS]
    return by_friday(series(date(2018, 11, 5), date(2019, 3, 23), add=add))


@pytest.fixture(scope="module")
def close_early_weeks():
    drop = [datetime(d.year, d.month, d.day, 21, tzinfo=UTC) for d in EARLY_CLOSE_FRIDAYS]
    return by_friday(series(date(2019, 10, 21), date(2020, 2, 29), drop=drop))


@pytest.mark.parametrize("friday", SIX_OPEN)
def test_december_2018_early_open_weeks_are_classified(open_early_weeks, friday) -> None:
    week = open_early_weeks[friday]
    assert (week["open_status"], week["observed_open_offset"]) == ("early", -1)
    assert (week["close_status"], week["close_offset"]) == ("on_time", 0)


def test_the_early_open_run_is_contiguous_through_year_end(open_early_weeks) -> None:
    early = sorted(f for f, w in open_early_weeks.items() if w["open_status"] == "early")
    expected = sorted((d + timedelta(days=5)).isoformat() for d in EARLY_OPEN_SUNDAYS)
    assert early == expected and len(early) == 16  # 13 previously flagged + the 3 above


@pytest.mark.parametrize("friday", SIX_CLOSE)
def test_december_2019_early_close_weeks_are_classified(close_early_weeks, friday) -> None:
    week = close_early_weeks[friday]
    assert (week["close_status"], week["observed_close_offset"]) == ("early", -1)
    assert (week["open_status"], week["open_offset"]) == ("on_time", 0)


def test_the_early_close_run_is_contiguous_through_year_end(close_early_weeks) -> None:
    early = sorted(f for f, w in close_early_weeks.items() if w["close_status"] == "early")
    assert early == sorted(d.isoformat() for d in EARLY_CLOSE_FRIDAYS) and len(early) == 15


def test_year_end_weeks_are_no_longer_skipped() -> None:
    weeks = by_friday(series(date(2019, 12, 2), date(2020, 1, 20)))
    for friday in ("2019-12-20", "2019-12-27", "2020-01-03"):
        assert weeks[friday]["open_status"] == weeks[friday]["close_status"] == "on_time"
    assert _weekly_evidence(series(date(2019, 12, 2), date(2020, 1, 20)))["mismatch_count"] == 0


# ---------------------------------------------------------------- genuine year-end closures


def test_2021_christmas_and_new_year_early_closes_are_holidays_not_anomalies() -> None:
    drop = [datetime(2021, 12, d, h, tzinfo=UTC) for d in (24, 31) for h in (20, 21)]
    times = series(date(2021, 12, 6), date(2022, 1, 15), drop=drop)
    weeks = by_friday(times)
    for friday in ("2021-12-24", "2021-12-31"):
        week = weeks[friday]
        assert week["close_status"] == "holiday" and week["observed_close_offset"] == -2
        assert week["close_offset"] == 0  # neutral for runs and conversion
        assert "early close" in week["holiday_evidence"][0]
    evidence = _weekly_evidence(times)
    assert evidence["mismatch_count"] == 0  # a recorded holiday is not a clock contradiction
    assert evidence["session_boundary_runs"] == []


def test_friday_christmas_and_new_year_closures_are_holidays() -> None:
    weeks = by_friday(series(date(2020, 12, 7), date(2021, 1, 16)))  # 25 Dec / 1 Jan: Fridays
    for friday in ("2020-12-25", "2021-01-01"):
        assert weeks[friday]["close_status"] == "holiday"
        assert weeks[friday]["observed_close_offset"] is None
        assert "closed" in weeks[friday]["holiday_evidence"][0]


def test_monday_christmas_reopening_is_a_holiday_open() -> None:
    # the real 2023 pattern: no Sunday session, reopening Monday 25 December 22:00 UTC
    closed = {datetime(2023, 12, 24, 22, tzinfo=UTC) + k * H for k in range(24)}
    weeks = by_friday(series(date(2023, 12, 4), date(2024, 1, 13), drop=closed))
    week = weeks["2023-12-29"]
    assert week["open_status"] == "holiday" and week["open_offset"] == 0
    assert "reopened" in week["holiday_evidence"][0]


def test_a_non_holiday_early_close_in_late_december_is_not_excused() -> None:
    weeks = by_friday(
        series(date(2019, 12, 2), date(2020, 1, 13), drop=[datetime(2019, 12, 20, 21, tzinfo=UTC)])
    )
    assert weeks["2019-12-20"]["close_status"] == "early"  # 20 December is no holiday


# ---------------------------------------------------------------- missing observations


def test_a_week_ending_before_friday_without_a_holiday_is_incomplete() -> None:
    friday = [datetime(2019, 6, 14, 0, tzinfo=UTC) + k * H for k in range(24)]
    weeks = by_friday(series(date(2019, 5, 27), date(2019, 6, 29), drop=friday))
    week = weeks["2019-06-14"]
    assert week["close_status"] == "incomplete" and week["close_offset"] is None
    runs = _weekly_evidence(series(date(2019, 5, 27), date(2019, 6, 29), drop=friday))
    assert runs["session_boundary_runs"][0]["kind"] == "incomplete_observation"


def test_missing_bars_before_the_last_friday_bar_are_incomplete_not_early() -> None:
    drop = [datetime(2019, 6, 14, h, tzinfo=UTC) for h in (12, 20)]  # gap + missing last bar
    weeks = by_friday(series(date(2019, 5, 27), date(2019, 6, 29), drop=drop))
    assert weeks["2019-06-14"]["close_status"] == "incomplete"


def test_a_missing_opening_bar_is_never_an_early_open() -> None:
    late = by_friday(
        series(date(2019, 5, 27), date(2019, 6, 29), drop=[datetime(2019, 6, 9, 21, tzinfo=UTC)])
    )
    assert late["2019-06-14"]["open_status"] == "late"  # contiguous afterwards: late, not early
    gappy = [datetime(2019, 6, 9, 21, tzinfo=UTC), datetime(2019, 6, 10, 2, tzinfo=UTC)]
    incomplete = by_friday(series(date(2019, 5, 27), date(2019, 6, 29), drop=gappy))
    assert incomplete["2019-06-14"]["open_status"] == "incomplete"


# ---------------------------------------------------------------- US DST and standard time


def test_early_boundaries_in_us_daylight_saving_time() -> None:
    # July: the FX week opens Sunday 21:00 UTC and its last bar opens Friday 20:00 UTC
    add = [datetime(2019, 7, 14, 20, tzinfo=UTC)]
    drop = [datetime(2019, 7, 26, 20, tzinfo=UTC)]
    weeks = by_friday(series(date(2019, 7, 1), date(2019, 8, 10), add=add, drop=drop))
    assert weeks["2019-07-19"]["regime"] == "us_dst"
    assert (weeks["2019-07-19"]["open_status"], weeks["2019-07-19"]["open_offset"]) == ("early", -1)
    assert (weeks["2019-07-26"]["close_status"], weeks["2019-07-26"]["close_offset"]) == (
        "early",
        -1,
    )
    assert weeks["2019-08-02"]["open_status"] == weeks["2019-08-02"]["close_status"] == "on_time"


def test_early_boundaries_in_us_standard_time(open_early_weeks, close_early_weeks) -> None:
    assert open_early_weeks["2018-12-21"]["regime"] == "us_standard"
    assert close_early_weeks["2019-12-20"]["regime"] == "us_standard"


def test_the_inspection_report_lists_the_complete_classification() -> None:
    drop = [datetime(2021, 12, 24, h, tzinfo=UTC) for h in (20, 21)]
    evidence = _weekly_evidence(series(date(2021, 12, 6), date(2022, 1, 15), drop=drop))
    listed = {w["friday"]: w for w in evidence["non_standard_weeks"]}
    assert listed["2021-12-24"]["close_status"] == "holiday"
    assert listed["2021-12-24"]["holiday_evidence"]
    assert sum(evidence["week_status_counts"].values()) == evidence["weeks_classified"]


# ---------------------------------------------------------------- converter: fail closed


def test_converter_refuses_an_incomplete_week_inside_the_dataset_range() -> None:
    # week ending Friday 2024-03-15 (US DST: last bar 20:00 UTC): last bar missing and a hole
    # before it -> incomplete, which no approval can turn into a flagged early close
    hole = (datetime(2024, 3, 15, 12, tzinfo=UTC),)
    raw, rules = build(
        close_early=(datetime(2024, 3, 8, 21, tzinfo=UTC), datetime(2024, 3, 15, 20, tzinfo=UTC)),
        missing=(datetime(2024, 4, 10, 10, tzinfo=UTC), *hole),
    )
    with pytest.raises(ConversionBlocked, match="close incomplete"):
        convert(
            raw,
            file_name=rules.source_file_name,
            source_mtime_utc="2026-11-20T22:40:17Z",
            rules=rules,
            code_fingerprint="sha256:" + "0" * 64,
            rules_sha256="0" * 64,
        )
