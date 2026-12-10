"""R-Phase 5: economic-calendar event risk (pure; synthetic test events).

Criteria: R5-D3 (event windows per instrument, high impact gives WAIT, documented source) and
R5-D4 (missing data fails closed, vetoes carry reasons). Provider vocabulary evidence: the cached
weekly export of 2026-12-04 (High/Medium/Low; EUR USD GBP JPY AUD CAD NZD CHF CNY and ALL).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from r45_fixtures import event, snapshot

from johanna.intelligence.event_risk import (
    ALL_CURRENCIES_LABEL,
    CALENDAR_COVERAGE_INCOMPLETE,
    CALENDAR_EVENT_WINDOW,
    CALENDAR_MALFORMED,
    CALENDAR_STALE,
    CALENDAR_UNAVAILABLE,
    CALENDAR_UNCLASSIFIED_EVENT,
    IMPACT_MAP,
    PROVIDER_CURRENCIES,
    SOURCE_DESCRIPTION,
    WINDOWS,
    assess_calendar,
    assess_opportunity,
    map_impact,
    provider_week,
    relevance,
    snapshot_view,
)

# Wednesday 2026-11-18 12:00:30 UTC; the RE proposal is valid to the next M15 close.
INSTANT = datetime(2026, 11, 18, 12, 0, 30, tzinfo=UTC)
VALID = datetime(2026, 11, 18, 12, 15, tzinfo=UTC)
RETRIEVED = INSTANT - timedelta(hours=1)


def _assess(events, *, symbol="EURUSD", retrieved=RETRIEVED, now=INSTANT):
    view = snapshot_view(snapshot(events, retrieved=retrieved), None, now)
    return assess_opportunity(view, symbol, INSTANT, VALID)


def _codes(result):
    return [r["code"] for r in result["restrictions"]]


# ---------------------------------------------------------------- vocabulary
def test_the_impact_mapping_is_exact_and_case_sensitive() -> None:
    assert IMPACT_MAP == {"High": "high", "Medium": "medium", "Low": "low"}
    for label in ("high", "HIGH", "Holiday", "Non-Economic", "", None, 3):
        assert map_impact(label) == "unknown"


def test_windows_are_thirty_and_fifteen_minutes_unknown_widest() -> None:
    assert WINDOWS["high"] == (timedelta(minutes=30),) * 2
    assert WINDOWS["medium"] == (timedelta(minutes=15),) * 2
    assert WINDOWS["unknown"] == WINDOWS["high"]
    assert "low" not in WINDOWS


def test_relevance_uses_both_legs_and_all() -> None:  # R5-D3-AC1
    legs = ("EUR", "USD")
    assert relevance("EUR", legs) == relevance("USD", legs) == "applies"
    assert relevance("JPY", legs) == "not_applicable"
    assert relevance(ALL_CURRENCIES_LABEL, legs) == "applies"
    for unknown in ("XAU", "", None, "eur"):
        assert relevance(unknown, legs) == "unclassified"
    assert {"EUR", "USD", "GBP", "JPY", "AUD", "CAD", "NZD", "CHF", "CNY"} == PROVIDER_CURRENCIES


def test_the_source_is_documented() -> None:  # R5-D3-AC3
    assert "Forex Factory" in SOURCE_DESCRIPTION and "6 h" in SOURCE_DESCRIPTION


# ---------------------------------------------------------------- windows
@pytest.mark.parametrize(
    ("impact", "offset_min", "restricted"),
    [
        ("High", 44, True),  # 12:44: window opens 12:14 <= valid 12:15
        ("High", 45, True),  # 12:45: window opens 12:15 == valid (inclusive)
        ("High", 46, False),  # 12:46: window opens 12:16 > valid
        ("High", -29, True),  # 11:31: window closes 12:01 >= instant 12:00:30
        ("High", -30, False),  # 11:30: closes 12:00:00 < instant
        ("Medium", 30, True),  # 12:30: opens 12:15 == valid
        ("Medium", 31, False),
        ("Medium", -14, True),
        ("Medium", -15, False),  # closes 12:00:00 < instant
        ("Low", 0, False),  # no low-impact restriction is defined
    ],
)
def test_window_boundaries(impact, offset_min, restricted) -> None:  # R5-D3-AC1/AC2
    when = INSTANT.replace(second=0) + timedelta(minutes=offset_min)
    result = _assess([event("CPI", "USD", impact, when)])
    assert (CALENDAR_EVENT_WINDOW in _codes(result)) is restricted
    assert result["clear"] is (not restricted)
    if restricted:
        assert "CPI (USD, impact" in result["restrictions"][0]["reason"]  # R5-D4-AC2


def test_an_event_for_another_currency_does_not_restrict() -> None:
    result = _assess([event("BoJ", "JPY", "High", INSTANT)])
    assert result["clear"] and result["considered_events"] == 0
    assert not _assess([event("BoJ", "JPY", "High", INSTANT)], symbol="USDJPY")["clear"]


def test_all_currencies_events_apply_to_every_pair() -> None:
    for symbol in ("EURUSD", "GBPUSD", "USDJPY"):
        result = _assess([event("OPEC Meetings", "ALL", "High", INSTANT)], symbol=symbol)
        assert _codes(result) == [CALENDAR_EVENT_WINDOW]


def test_unknown_impact_fails_closed_with_the_widest_window() -> None:
    result = _assess([event("Holiday", "EUR", "Holiday", INSTANT + timedelta(minutes=40))])
    assert _codes(result) == [CALENDAR_UNCLASSIFIED_EVENT]
    assert "not in the provider vocabulary" in result["restrictions"][0]["reason"]


def test_unknown_currency_fails_closed() -> None:
    result = _assess([event("Gold fix", "XAU", "High", INSTANT)])
    assert _codes(result) == [CALENDAR_UNCLASSIFIED_EVENT]
    assert "cannot be classified" in result["restrictions"][0]["reason"]


def test_an_event_without_a_time_fails_closed() -> None:
    result = _assess([event("Speech", "EUR", "High", None)])
    assert _codes(result) == [CALENDAR_UNCLASSIFIED_EVENT]


def test_no_relevant_events_is_clear() -> None:  # data present: "no events" is a real answer
    result = _assess([event("Retail", "AUD", "High", INSTANT)])
    assert result["clear"] is True and result["restrictions"] == []


def test_an_empty_valid_snapshot_is_clear() -> None:
    assert _assess([])["clear"] is True


# ---------------------------------------------------------------- R5-D4: missing data fails closed
def test_a_missing_snapshot_is_never_no_events() -> None:  # R5-D4-AC1
    view = snapshot_view(None, "provider unreachable", INSTANT)
    result = assess_opportunity(view, "EURUSD", INSTANT, VALID)
    assert _codes(result) == [CALENDAR_UNAVAILABLE] and result["clear"] is False
    assert "provider unreachable" in result["restrictions"][0]["reason"]


@pytest.mark.parametrize("age_hours", [6.01, 30, -0.1])
def test_a_stale_or_future_snapshot_fails_closed(age_hours) -> None:
    result = _assess([], retrieved=INSTANT - timedelta(hours=age_hours))
    assert _codes(result) == [CALENDAR_STALE]


def test_six_hours_exactly_is_still_fresh() -> None:
    assert _assess([], retrieved=INSTANT - timedelta(hours=6))["clear"] is True


def test_a_naive_retrieval_time_is_malformed() -> None:
    snap = snapshot([], retrieved=RETRIEVED)
    object.__setattr__(snap, "retrieved_at_utc", RETRIEVED.replace(tzinfo=None))
    assert snapshot_view(snap, None, INSTANT)["code"] == CALENDAR_MALFORMED


def test_a_naive_event_time_is_malformed() -> None:
    view = snapshot_view(snapshot([event("CPI", "USD", "High", INSTANT.replace(tzinfo=None))],
                                  retrieved=RETRIEVED), None, INSTANT)  # fmt: skip
    assert view["code"] == CALENDAR_MALFORMED


def test_an_unreadable_snapshot_is_malformed() -> None:
    assert snapshot_view(object(), None, INSTANT)["code"] == CALENDAR_MALFORMED


def test_events_outside_the_provider_week_mean_unknown_coverage() -> None:
    far = INSTANT + timedelta(days=9)
    result = _assess([event("CPI", "USD", "Low", far)])
    assert _codes(result) == [CALENDAR_COVERAGE_INCOMPLETE]


def test_a_window_reaching_past_the_provider_week_is_incomplete() -> None:
    start, end = provider_week(RETRIEVED)
    instant = end - timedelta(minutes=20)
    view = snapshot_view(snapshot([], retrieved=RETRIEVED), None, RETRIEVED + timedelta(hours=1))
    result = assess_opportunity(view, "EURUSD", instant, instant + timedelta(minutes=5))
    assert _codes(result) == [CALENDAR_COVERAGE_INCOMPLETE]


def test_the_provider_week_is_sunday_to_saturday_us_eastern() -> None:
    start, end = provider_week(RETRIEVED)
    assert start == datetime(2026, 11, 15, 5, tzinfo=UTC)  # Sunday 00:00 EST
    assert end == datetime(2026, 11, 22, 5, tzinfo=UTC)
    summer_start, _ = provider_week(datetime(2026, 7, 1, 12, tzinfo=UTC))
    assert summer_start == datetime(2026, 6, 28, 4, tzinfo=UTC)  # EDT


def test_an_unclassifiable_symbol_fails_closed() -> None:
    assert _codes(_assess([], symbol="XAUUSD")) == [CALENDAR_UNCLASSIFIED_EVENT]


# ---------------------------------------------------------------- cycle-level assessment
def test_only_actionable_opportunities_are_assessed_and_low_events_hidden() -> None:
    snap = snapshot([event("CPI", "USD", "High", INSTANT), event("PMI", "EUR", "Low", INSTANT)],
                    retrieved=RETRIEVED)  # fmt: skip
    opps = [
        {"opportunity_id": "a", "actionable": True, "symbol": "EURUSD",
         "re": {"valid_until_utc": "2026-11-18T12:15:00Z"}},
        {"opportunity_id": "r", "actionable": False, "symbol": "EURUSD", "re": None},
    ]  # fmt: skip
    out = assess_calendar(snap, None, opps, instant=INSTANT, now=INSTANT)
    assert set(out["opportunities"]) == {"a"}
    assert [e["event_name"] for e in out["snapshot"]["relevant_events"]] == ["CPI"]
    assert out["windows_minutes"] == {"high": [30, 30], "medium": [15, 15], "unknown": [30, 30]}
    assert "_when" not in str(out)
