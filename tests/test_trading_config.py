"""Trading configuration (UI/UX redesign): validation, versioned store, saved vs active,
London/New York sessions with UK/US daylight saving, and the consecutive-loss rule semantics.

Every expected session time is an independent fact (IANA, verified in the 1 Dec 2026 audit),
written out here rather than recomputed with the code under test.
"""

from __future__ import annotations

import copy
import json
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime
from io import BytesIO

import pytest

from johanna.backend.api import BackendAPI
from johanna.backend.application import JohannaApplication
from johanna.infrastructure.config import AppConfig, StorageConfig
from johanna.persistence import trading_config as tc
from johanna.risk.risk_engine import RiskPolicy

APPROVED = {  # the user's approved profile (UI/UX brief §6)
    "trading_profile": {
        "direction_timeframe": "H4",
        "setup_timeframe": "M15",
        "confirmation_timeframes": ["M5", "M1"],
    },
    "risk": {
        "risk_per_trade_pct": 1,
        "risk_capital_reference": "balance",
        "min_reward_risk": 2,
        "max_aggregate_open_risk_pct": 5,
        "max_open_positions": 5,
    },
    "consecutive_loss": {"enabled": True},
    "sessions": {"london": {"enabled": True}, "new_york": {"enabled": True}},
}


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


# ====================================================================== validation
def test_the_approved_profile_validates_and_optional_settings_stay_unconfigured() -> None:
    config = tc.validate(APPROVED)
    assert config["risk"]["risk_per_trade_pct"] == 1.0
    assert config["trading_profile"]["confirmation_timeframes"] == ["M5", "M1"]
    assert all(v is None for v in config["restrictions"].values())  # no invented defaults
    assert all(v is None for v in config["trade_management"].values())
    assert config["consecutive_loss"]["trading_day_timezone"] == "Africa/Johannesburg"


@pytest.mark.parametrize(
    ("change", "field"),
    [
        (lambda c: c.pop("risk"), "risk"),
        (lambda c: c["risk"].pop("max_open_positions"), "risk.max_open_positions"),
        (lambda c: c["risk"].update(risk_per_trade_pct=0), "risk.risk_per_trade_pct"),
        (lambda c: c["risk"].update(risk_per_trade_pct=6), "risk.risk_per_trade_pct"),
        (lambda c: c["risk"].update(risk_per_trade_pct=True), "risk.risk_per_trade_pct"),
        (lambda c: c["risk"].update(max_aggregate_open_risk_pct=0.5),
         "risk.max_aggregate_open_risk_pct"),
        (lambda c: c["risk"].update(risk_capital_reference="margin"),
         "risk.risk_capital_reference"),
        (lambda c: c["risk"].update(min_reward_risk=0.5), "risk.min_reward_risk"),
        (lambda c: c["trading_profile"].update(setup_timeframe="H4"),
         "trading_profile.setup_timeframe"),
        (lambda c: c["trading_profile"].update(confirmation_timeframes=["M15"]),
         "trading_profile.confirmation_timeframes"),
        (lambda c: c["trading_profile"].update(confirmation_timeframes=[]),
         "trading_profile.confirmation_timeframes"),
        (lambda c: c["sessions"]["london"].update(enabled="yes"), "sessions.london.enabled"),
        (lambda c: c["sessions"].update(tokyo={"enabled": True}), "sessions.tokyo"),
        (lambda c: c["consecutive_loss"].update(trading_day_timezone="Europe/London"),
         "consecutive_loss.trading_day_timezone"),
        (lambda c: c.update(restrictions={"max_spread_pips": -1}), "restrictions.max_spread_pips"),
        (lambda c: c.update(restrictions={"leverage": 30}), "restrictions.leverage"),
        (lambda c: c.update(execution={"enabled": True}), "execution"),
    ],
)  # fmt: skip
def test_invalid_or_missing_mandatory_settings_are_refused_whole(change, field) -> None:
    raw = copy.deepcopy(APPROVED)
    change(raw)
    with pytest.raises(tc.ConfigError) as exc:
        tc.validate(raw)
    assert field in {e["field"] for e in exc.value.errors}


# ====================================================================== versioned store
def test_saves_are_versioned_persistent_and_append_only(tmp_path) -> None:
    path = tmp_path / "trading_config.sqlite3"
    store = tc.TradingConfigStore(path, clock=lambda: utc(2026, 12, 2, 9))
    assert store.latest() is None and not path.exists()  # nothing is created by a read
    first = store.save(APPROVED, None)
    assert (first["version"], first["saved_at_utc"]) == (1, "2026-12-02T09:00:00Z")
    changed = copy.deepcopy(APPROVED)
    changed["sessions"]["new_york"]["enabled"] = False
    store.save(changed, 1)
    reloaded = tc.TradingConfigStore(path).latest()  # a new instance reads the file
    assert reloaded["version"] == 2
    assert reloaded["config"]["sessions"]["new_york"]["enabled"] is False
    with pytest.raises(tc.VersionConflict):
        store.save(APPROVED, 1)  # a stale editor cannot overwrite version 2
    with sqlite3.connect(path) as conn, pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE config_version SET config_json='{}' WHERE version=1")
    with sqlite3.connect(path) as conn, pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM config_version")


def test_an_invalid_save_writes_nothing(tmp_path) -> None:
    store = tc.TradingConfigStore(tmp_path / "c.sqlite3")
    store.save(APPROVED, None)
    bad = copy.deepcopy(APPROVED)
    bad["risk"]["risk_per_trade_pct"] = 50
    with pytest.raises(tc.ConfigError):
        store.save(bad, 1)
    assert store.latest()["version"] == 1


# ====================================================================== saved vs active
def test_saved_risk_preferences_replace_the_built_in_policy() -> None:
    # Owner decision 2026-12-10 (full override): the saved risk values are applied.
    fields = tc.field_status(tc.validate(APPROVED))
    assert fields["risk.risk_per_trade_pct"]["status"] == "enforced"
    assert fields["risk.risk_per_trade_pct"]["saved"] == 1.0
    assert fields["risk.risk_per_trade_pct"]["active"] == 1.0
    assert "built-in 0.5" in fields["risk.risk_per_trade_pct"]["reason"]
    assert fields["risk.risk_capital_reference"]["status"] == "enforced"
    assert fields["risk.risk_capital_reference"]["active"] == "balance"
    assert fields["risk.min_reward_risk"]["status"] == "enforced"
    assert fields["risk.max_aggregate_open_risk_pct"]["status"] == "awaiting_approval"
    assert (
        "2% daily risk limit is a different rule"
        in (fields["risk.max_aggregate_open_risk_pct"]["reason"])
    )
    # max open positions: the saved 5 replaces the built-in 4
    assert fields["risk.max_open_positions"]["status"] == "enforced"
    assert fields["risk.max_open_positions"]["active"] == 5
    # the daily risk limit was not saved: the built-in 2% applies and is shown as such
    assert fields["risk.daily_risk_limit_pct"]["status"] == "unconfigured"
    assert fields["risk.daily_risk_limit_pct"]["active"] == 2.0
    assert fields["trading_profile.direction_timeframe"]["status"] == "saved_not_active"  # H4
    # M15 is analysed since 2026-12-03: the saved setup preference is recorded, not applied
    assert fields["trading_profile.setup_timeframe"]["status"] == "saved_not_active"  # M15
    assert fields["trading_profile.setup_timeframe"]["active"] == "M15"
    assert fields["trading_profile.confirmation_timeframes"]["status"] == "unsupported"
    # 2026-12-10 owner decision: consecutive-loss protection is enforced by the guardrails over
    # broker-verified outcomes (previously "awaiting approval": no outcome source existed)
    assert fields["consecutive_loss.enabled"]["status"] == "enforced"
    assert "broker-verified" in fields["consecutive_loss.enabled"]["reason"]
    off = tc.field_status(
        tc.validate({**APPROVED, "consecutive_loss": {**APPROVED["consecutive_loss"],
                                                      "enabled": False}})
    )  # fmt: skip
    assert off["consecutive_loss.enabled"]["status"] == "saved_not_active"
    assert fields["restrictions.max_spread_pips"]["status"] == "unconfigured"
    # the built-in policy object itself is unchanged; the override is a separate policy
    assert RiskPolicy().max_risk_per_trade == 0.005 and RiskPolicy().max_daily_risk == 0.02
    policy = tc.effective_policy(tc.validate(APPROVED))
    assert policy.max_risk_per_trade == 0.01 and policy.risk_capital == "balance"
    assert policy.max_open_positions == 5 and policy.max_daily_risk == 0.02


def test_with_nothing_saved_everything_is_unconfigured_and_the_policy_is_shown() -> None:
    fields = tc.field_status(None)
    assert fields["risk.risk_per_trade_pct"]["status"] == "unconfigured"
    assert fields["risk.risk_per_trade_pct"]["active"] == 0.5
    assert tc.active_policy()["analysis_timeframes"] == ["M15", "H1", "H4", "D1"]


# ====================================================================== sessions and DST
# local date -> (London open-close UTC, New York open-close UTC); verified from IANA data
REFERENCES = {
    (2026, 1, 14): ("08:00", "17:00", "13:00", "22:00"),  # both standard
    (2026, 3, 9): ("08:00", "17:00", "12:00", "21:00"),  # Mon after the US change (8 Mar)
    (2026, 3, 11): ("08:00", "17:00", "12:00", "21:00"),  # offsets differ
    (2026, 3, 27): ("08:00", "17:00", "12:00", "21:00"),  # last Friday before the UK change
    (2026, 3, 30): ("07:00", "16:00", "12:00", "21:00"),  # Mon after the UK change (29 Mar)
    (2026, 4, 15): ("07:00", "16:00", "12:00", "21:00"),  # both summer
    (2026, 10, 23): ("07:00", "16:00", "12:00", "21:00"),  # last Friday of UK summer time
    (2026, 10, 26): ("08:00", "17:00", "12:00", "21:00"),  # Mon after the UK change (25 Oct)
    (2026, 10, 28): ("08:00", "17:00", "12:00", "21:00"),  # offsets differ
    (2026, 10, 30): ("08:00", "17:00", "12:00", "21:00"),  # last Friday of US summer time
    (2026, 11, 2): ("08:00", "17:00", "13:00", "22:00"),  # Mon after the US change (1 Nov)
    (2026, 12, 2): ("08:00", "17:00", "13:00", "22:00"),  # both standard
}
SAST = {"08:00": "10:00", "17:00": "19:00", "07:00": "09:00", "16:00": "18:00",
        "12:00": "14:00", "21:00": "23:00", "13:00": "15:00", "22:00": "00:00"}  # fmt: skip


def _occurrence(occurrences, session, day):
    return next(o for o in occurrences if o["session"] == session and o["local_date"] == day)


@pytest.mark.parametrize("ymd", sorted(REFERENCES))
def test_session_times_follow_uk_and_us_daylight_saving(ymd) -> None:
    day = datetime(*ymd).date().isoformat()
    occurrences = tc.session_occurrences(utc(*ymd, 0), days=2)
    lo, lc, no, nc = REFERENCES[ymd]
    london, ny = _occurrence(occurrences, "london", day), _occurrence(occurrences, "new_york", day)
    assert (london["open_utc"], london["close_utc"]) == (f"{day}T{lo}:00Z", f"{day}T{lc}:00Z")
    assert (ny["open_utc"], ny["close_utc"]) == (f"{day}T{no}:00Z", f"{day}T{nc}:00Z")
    assert (london["local_open"], london["local_close"]) == ("08:00", "17:00")
    assert (ny["local_open"], ny["local_close"]) == ("08:00", "17:00")
    sast = datetime.fromisoformat(ny["close_utc"].replace("Z", "+00:00")).astimezone(tc.SAST)
    assert sast.strftime("%H:%M") == SAST[nc]  # SAST is always UTC+2


def test_weekends_have_no_session_and_the_next_opening_is_monday() -> None:
    saturday = utc(2026, 12, 5, 12)
    state = tc.session_state(saturday, tc.session_occurrences(saturday))
    for key in ("london", "new_york"):
        assert state["sessions"][key]["status"] == "closed"
        assert state["sessions"][key]["next"]["local_date"] == "2026-12-07"
    occurrences = tc.session_occurrences(saturday)
    assert not [o for o in occurrences if o["local_date"] in ("2026-12-05", "2026-12-06")]


@pytest.mark.parametrize(
    ("now", "london", "new_york", "overlap_active"),
    [
        (utc(2026, 12, 2, 7), "upcoming", "upcoming", False),
        (utc(2026, 12, 2, 10), "active", "upcoming", False),
        (utc(2026, 12, 2, 14), "active", "active", True),
        (utc(2026, 12, 2, 20), "closed", "active", False),
        (utc(2026, 12, 2, 23), "closed", "closed", False),
    ],
)
def test_session_states_and_overlap(now, london, new_york, overlap_active) -> None:
    state = tc.session_state(now, tc.session_occurrences(now))
    assert state["sessions"]["london"]["status"] == london
    assert state["sessions"]["new_york"]["status"] == new_york
    assert state["overlap"]["active"] is overlap_active


def test_overlap_is_four_hours_normally_and_five_when_offsets_differ() -> None:
    winter = tc.session_state(utc(2026, 12, 2, 6), tc.session_occurrences(utc(2026, 12, 2, 6)))
    assert (winter["overlap"]["start_utc"], winter["overlap"]["end_utc"]) == (
        "2026-12-02T13:00:00Z",
        "2026-12-02T17:00:00Z",
    )
    assert winter["overlap"]["minutes"] == 240
    march = tc.session_state(utc(2026, 3, 11, 6), tc.session_occurrences(utc(2026, 3, 11, 6)))
    assert march["overlap"]["minutes"] == 300
    assert march["overlap"]["start_utc"] == "2026-03-11T12:00:00Z"


def test_configured_broker_holidays_have_no_session_and_others_are_not_assumed() -> None:
    occurrences = tc.session_occurrences(utc(2026, 12, 24, 12))
    christmas = [o for o in occurrences if o["local_date"] == "2026-12-25"]
    assert christmas and all(o["broker_holiday"] for o in christmas)
    state = tc.session_state(utc(2026, 12, 25, 10), tc.session_occurrences(utc(2026, 12, 25, 10)))
    assert state["sessions"]["london"]["status"] == "closed"
    assert state["sessions"]["london"]["next"]["local_date"] == "2026-12-28"
    good_friday = tc.session_occurrences(utc(2026, 4, 3, 6))  # not in the calendar
    assert not any(o["broker_holiday"] for o in good_friday if o["local_date"] == "2026-04-03")
    assert (
        "only 25 December and 1 January"
        in tc.sessions_payload(utc(2026, 4, 3), None)["holiday_note"]
    )


def test_session_enablement_is_independent_and_never_a_permission() -> None:
    config = copy.deepcopy(APPROVED)
    config["sessions"]["new_york"]["enabled"] = False
    payload = tc.sessions_payload(utc(2026, 12, 2, 14), tc.validate(config))
    assert payload["enabled"] == {"london": True, "new_york": False}
    assert "never activate trading" in payload["permission_note"]


# ====================================================================== consecutive losses
def outcome(pnl, closed, verified=True, completed=True):
    return {"net_realised_pnl": pnl, "closed_at": closed, "verified": verified,
            "completed": completed}  # fmt: skip


def test_two_losses_allow_one_more_trade_and_a_win_resets() -> None:
    now = utc(2026, 12, 2, 12)
    two = [outcome(-1, utc(2026, 12, 2, 9)), outcome(-2, utc(2026, 12, 2, 10))]
    state = tc.consecutive_loss_state(two, now)
    assert (state["consecutive_losses"], state["third_trade_allowance_available"]) == (2, True)
    assert state["new_entries_blocked"] is False
    won = tc.consecutive_loss_state([*two, outcome(5, utc(2026, 12, 2, 11))], now)
    assert (won["consecutive_losses"], won["new_entries_blocked"]) == (0, False)


def test_a_third_loss_blocks_until_midnight_sast_then_resets() -> None:
    three = [outcome(-1, utc(2026, 12, 2, 9)), outcome(-1, utc(2026, 12, 2, 10)),
             outcome(-1, utc(2026, 12, 2, 15))]  # 17:00 SAST  # fmt: skip
    during = tc.consecutive_loss_state(three, utc(2026, 12, 2, 21, 59))
    assert during["new_entries_blocked"] is True
    assert during["blocked_until_utc"] == "2026-12-02T22:00:00Z"  # 00:00 SAST on 3 Dec
    after = tc.consecutive_loss_state(three, utc(2026, 12, 2, 22, 0))
    assert (after["new_entries_blocked"], after["consecutive_losses"]) == (False, 0)


def test_break_even_unverified_and_incomplete_outcomes_never_count() -> None:
    now = utc(2026, 12, 2, 12)
    outcomes = [
        outcome(-1, utc(2026, 12, 2, 8)),
        outcome(0, utc(2026, 12, 2, 9)),  # break-even: not a loss, not a win
        outcome(-1, utc(2026, 12, 2, 10), verified=False),
        outcome(-1, utc(2026, 12, 2, 11), completed=False),
    ]
    assert tc.consecutive_loss_state(outcomes, now)["consecutive_losses"] == 1


def test_the_next_reset_is_midnight_sast_regardless_of_the_machine_timezone() -> None:
    assert tc.next_trading_day_reset(utc(2026, 12, 2, 21, 59)) == utc(2026, 12, 2, 22)
    assert tc.next_trading_day_reset(utc(2026, 12, 2, 22)) == utc(2026, 12, 3, 22)
    assert tc.next_trading_day_reset(utc(2026, 7, 1, 10)) == utc(2026, 7, 1, 22)  # no DST


def test_the_rule_is_enforced_from_broker_verified_outcomes_only() -> None:
    # 2026-12-10: the guardrails enforce it over MT5 history; the configuration payload never
    # computes a count itself (manual records are never an outcome source)
    payload = tc.consecutive_loss_payload(tc.validate(APPROVED), utc(2026, 12, 2, 12))
    assert payload["enforcement"] == "enforced_by_guardrails"
    assert payload["outcomes_verified"] is True and payload["consecutive_losses"] is None
    assert "MT5" in payload["outcome_source"] and "never read as no losses" in payload["reason"]
    assert payload["live_state"] == "/api/workspace/guardrails/today"
    assert payload["next_reset_utc"] == "2026-12-02T22:00:00Z"
    off = tc.consecutive_loss_payload(
        tc.validate({**APPROVED, "consecutive_loss": {**APPROVED["consecutive_loss"],
                                                      "enabled": False}}),
        utc(2026, 12, 2, 12),
    )  # fmt: skip
    assert off["enforcement"] == "off"


# ====================================================================== API
def _api(tmp_path):
    config = replace(AppConfig.load(environ={}), storage=StorageConfig(tmp_path))
    app = JohannaApplication(config)
    return app, BackendAPI(app)


def _call(api, path, method="GET", body=None, content_type="application/json"):
    raw = json.dumps(body).encode() if body is not None else b""
    response: dict = {}
    environ = {"PATH_INFO": path, "REQUEST_METHOD": method, "QUERY_STRING": "",
               "wsgi.input": BytesIO(raw), "CONTENT_LENGTH": str(len(raw)),
               "CONTENT_TYPE": content_type}  # fmt: skip
    text = b"".join(api(environ, lambda s, h: response.update(status=s))).decode()
    return response["status"], json.loads(text)


def test_api_reads_saves_and_refuses_invalid_or_stale_configuration(tmp_path) -> None:
    app, api = _api(tmp_path)
    status, body = _call(api, "/api/configuration")
    assert status == "200 OK" and body["saved"] is None
    assert body["validation"]["state"] == "unsaved"
    assert body["active"]["risk_per_trade_pct"] == 0.5
    status, body = _call(api, "/api/configuration", "POST",
                         {"expected_version": None, "config": APPROVED})  # fmt: skip
    assert status == "200 OK" and body["saved"]["version"] == 1
    assert body["fields"]["risk.risk_per_trade_pct"]["status"] == "enforced"
    assert body["active"]["risk_per_trade_pct"] == 1.0  # the saved value now applies
    assert body["built_in"]["risk_per_trade_pct"] == 0.5
    assert {o["setting"] for o in body["overrides"]} >= {"max_risk_per_trade", "risk_capital"}
    bad = copy.deepcopy(APPROVED)
    bad["risk"].pop("risk_per_trade_pct")
    status, body = _call(api, "/api/configuration", "POST", {"expected_version": 1, "config": bad})
    assert status == "400 Bad Request" and body["error"] == "invalid_configuration"
    status, body = _call(api, "/api/configuration", "POST",
                         {"expected_version": None, "config": APPROVED})  # fmt: skip
    assert status == "409 Conflict" and body["current_version"] == 1
    status, _ = _call(api, "/api/configuration", "POST", {"config": APPROVED}, "text/plain")
    assert status == "415 Unsupported Media Type"
    # saving risk preferences never enables execution or autonomy
    assert app.status()["autonomous_execution_active"] is False
    assert app.preferences["operating_mode"] == "manual"
