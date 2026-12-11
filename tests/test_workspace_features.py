"""Trader workspace features: Notebook, Sanctuary, Academy, News, Edge and evidence explanations.

Every feature is available to every signed-in account in every operating mode (MANUAL,
ASSISTED, AUTONOMOUS, emergency stop) -- the mode governs only the agent. Records are per user.
Fake application, temporary stores.
"""

from __future__ import annotations

import pytest
from workspace_fixtures import Env

from johanna.content import academy
from johanna.intelligence.edge import edge_report, session_of
from johanna.intelligence.explainer import classify, explain

FEATURE_GETS = (
    "/api/workspace/notebook",
    "/api/workspace/sanctuary",
    "/api/workspace/academy",
    "/api/workspace/news",
    "/api/workspace/edge",
    "/api/workspace/intelligence/briefing",
    "/api/workspace/control",
    "/api/workspace/account",
    "/api/workspace/ai/status",
    "/api/workspace/ai/conversations",
)


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


# ------------------------------------------------------------------ mode independence
@pytest.mark.parametrize("mode", ["MANUAL", "ASSISTED", "STOPPED"])
def test_every_feature_is_available_to_traders_in_every_mode(env, mode) -> None:
    admin, trader = env.client(), env.client(trader=True)
    if mode == "ASSISTED":
        assert admin.post("/api/workspace/control/mode", {"mode": "ASSISTED"})[0] == 200
    if mode == "STOPPED":
        assert trader.post("/api/workspace/control/emergency-stop", {"reason": "t"})[0] == 200
    for path in FEATURE_GETS:
        status, payload, _ = trader.get(path)
        assert status == 200, (mode, path, payload)
    status, _, _ = trader.post("/api/workspace/notebook", {"title": "idea", "kind": "NOTE"})
    assert status == 201
    status, _, _ = trader.post("/api/workspace/intelligence/ask", {"question": "what mode?"})
    assert status == 200


def test_features_available_in_autonomous_mode(env) -> None:
    env.setup_profile()
    env.clock.advance(seconds=5)
    env.workspace.control.run_readiness(env.admin_user)
    env.workspace.control.set_mode(env.admin_user, "AUTONOMOUS")
    trader = env.client(trader=True)
    for path in FEATURE_GETS:
        assert trader.get(path)[0] == 200, path


# ------------------------------------------------------------------ notebook
def test_notebook_plan_links_and_metrics(env) -> None:
    client = env.client()
    status, payload, _ = client.post(
        "/api/workspace/notebook",
        {
            "kind": "TRADE_PLAN",
            "title": "EURUSD pullback",
            "symbol": "EURUSDc",
            "timeframe": "M15",
            "direction": "BUY",
            "plan": {
                "entry": 1.1,
                "stop_loss": 1.095,
                "take_profit": 1.11,
                "risk_pct": 0.5,
                "condition": "M15 close above 1.1",
            },
            "links": {"opportunity_id": "opp-1"},
            "tags": ["Trend", "london"],
        },
    )
    assert status == 201
    note = payload["note"]
    assert note["metrics"] == {"valid": True, "reward_risk": 2.0}
    assert note["links"] == {"opportunity_id": "opp-1"} and note["tags"] == ["london", "trend"]
    status, payload, _ = client.post(
        f"/api/workspace/notebook/{note['id']}",
        {
            "expected_version": 1,
            "links": {"opportunity_id": "opp-1", "trade_id": "T1"},
            "status": "DONE",
        },
    )
    assert status == 200 and payload["note"]["links"]["trade_id"] == "T1"
    status, _, _ = client.post(
        f"/api/workspace/notebook/{note['id']}", {"expected_version": 1, "title": "stale"}
    )
    assert status == 409


def test_notebook_rejects_inconsistent_plans_and_bad_input(env) -> None:
    client = env.client()
    bad_plan = {
        "kind": "TRADE_PLAN",
        "title": "x",
        "symbol": "EURUSDc",
        "direction": "BUY",
        "plan": {"entry": 1.1, "stop_loss": 1.12, "take_profit": 1.13},
    }
    assert client.post("/api/workspace/notebook", bad_plan)[0] == 400
    assert client.post("/api/workspace/notebook", {"kind": "OTHER", "title": "x"})[0] == 400
    assert client.post("/api/workspace/notebook", {"title": ""})[0] == 400
    assert client.post("/api/workspace/notebook", {"title": "x", "links": {"evil": "1"}})[0] == 400
    assert client.get("/api/workspace/notebook")[1]["notes"] == []


def test_notes_are_private_to_their_owner(env) -> None:
    admin, trader = env.client(), env.client(trader=True)
    note = admin.post("/api/workspace/notebook", {"title": "admin only"})[1]["note"]
    assert trader.get("/api/workspace/notebook")[1]["notes"] == []
    assert trader.post(f"/api/workspace/notebook/{note['id']}/delete", {})[0] == 404
    assert admin.post(f"/api/workspace/notebook/{note['id']}/delete", {})[0] == 200


# ------------------------------------------------------------------ sanctuary
def test_sanctuary_routine_check_in_and_streak(env) -> None:
    client = env.client()
    view = client.get("/api/workspace/sanctuary")[1]
    ids = [item["id"] for item in view["routine"]]
    full = dict.fromkeys(ids, True)
    yesterday = env.clock.now.date().toordinal() - 1
    from datetime import date

    client.post(
        "/api/workspace/sanctuary/check-in",
        {"day": date.fromordinal(yesterday).isoformat(), "checklist": full, "mood": 4},
    )
    view = client.post(
        "/api/workspace/sanctuary/check-in",
        {"checklist": full, "mood": 5, "reflection": "followed plan"},
    )[1]
    assert view["stats"]["streak_days"] == 2 and view["stats"]["average_mood_30d"] == 4.5
    assert view["today"]["reflection"] == "followed plan"
    assert client.post("/api/workspace/sanctuary/check-in", {"checklist": {"nope": True}})[0] == 400
    assert client.post("/api/workspace/sanctuary/check-in", {"mood": 9})[0] == 400
    assert client.post("/api/workspace/sanctuary/check-in", {"day": "2030-01-01"})[0] == 400
    view = client.post(
        "/api/workspace/sanctuary/routine",
        {"items": [{"label": "Sleep 7h"}, {"label": "Check news"}]},
    )[1]
    assert [i["label"] for i in view["routine"]] == ["Sleep 7h", "Check news"]


# ------------------------------------------------------------------ academy
def test_academy_is_a_structured_course_with_server_graded_quizzes(env) -> None:
    client = env.client(trader=True)
    catalogue = client.get("/api/workspace/academy")[1]
    assert len(catalogue["modules"]) >= 5 and catalogue["progress"]["completed"] == 0
    assert catalogue["modules"][0]["unlocked"] and not catalogue["modules"][1]["unlocked"]
    first = catalogue["next_lesson"]
    lesson = client.get(f"/api/workspace/academy/lessons/{first}")[1]
    assert lesson["sections"] and lesson["quiz"]
    assert all("answer" not in q for q in lesson["quiz"])  # answers never sent before grading
    locked = catalogue["modules"][1]["lessons"][0]["id"]
    assert (
        client.post(f"/api/workspace/academy/lessons/{locked}/attempt", {"answers": [0]})[0] == 409
    )
    _, item = academy.lesson(first)
    wrong = [(q.answer + 1) % len(q.choices) for q in item.quiz]
    result = client.post(f"/api/workspace/academy/lessons/{first}/attempt", {"answers": wrong})[1]
    assert not result["passed"] and result["score"] == 0
    right = [q.answer for q in item.quiz]
    result = client.post(f"/api/workspace/academy/lessons/{first}/attempt", {"answers": right})[1]
    assert result["passed"] and result["catalogue"]["progress"]["completed"] == 1
    assert (
        client.post(
            f"/api/workspace/academy/lessons/{first}/attempt", {"answers": [99] * len(right)}
        )[0]
        == 400
    )


def test_every_quiz_answer_index_is_valid() -> None:
    for module in academy.MODULES:
        for lesson in module.lessons:
            assert lesson.quiz and lesson.sections and lesson.key_points
            for question in lesson.quiz:
                assert 0 <= question.answer < len(question.choices)


# ------------------------------------------------------------------ news
def test_news_shows_relevant_events_and_event_risk(env) -> None:
    env.setup_profile()
    news = env.client().get("/api/workspace/news")[1]
    assert news["currencies"] == ["EUR", "GBP", "USD"]
    assert [e["event_name"] for e in news["upcoming"]] == ["US CPI"]
    assert news["upcoming"][0]["affects"] == ["EURUSDc", "GBPUSDc"]
    assert news["event_risk"]["level"] == "ELEVATED"
    assert news["headlines"]["status"] == "UNAVAILABLE"  # never invented


def test_stale_calendar_means_unknown_event_risk(env) -> None:
    env.app.calendar.freshness = "stale"
    news = env.client().get("/api/workspace/news")[1]
    assert news["event_risk"]["level"] == "UNKNOWN"


def test_news_reports_how_the_calendar_is_kept_up_to_date(env) -> None:
    calendar = env.client().get("/api/workspace/news")[1]["calendar"]
    for key in ("refresh_state", "last_attempt_utc", "refresh_failed", "max_age_hours"):
        assert key in calendar


def test_only_an_administrator_restarts_calendar_refresh_and_it_is_audited(env) -> None:
    trader = env.client(trader=True)
    assert trader.post("/api/workspace/news/calendar/refresh", {})[0] == 403
    assert getattr(env.app.calendar, "retries", 0) == 0
    status, payload, _ = env.client().post("/api/workspace/news/calendar/refresh", {})
    assert status == 200 and payload["result"] == "running"
    assert env.app.calendar.retries == 1
    actions = [r["action"] for r in env.auth.store.audit_records(limit=20)]
    assert "CALENDAR_REFRESH_REQUESTED" in actions


# ------------------------------------------------------------------ edge
def _trade(i, net, direction="BUY", hour=8, strategy="trend", currency="USC"):
    entry, stop = 1.1, 1.095 if direction == "BUY" else 1.105
    exit_ = entry + (0.01 if net > 0 else -0.005) * (1 if direction == "BUY" else -1)
    return {
        "id": f"T{i}",
        "status": "CLOSED",
        "direction": direction,
        "canonical_symbol": "EURUSD",
        "strategy_tag": strategy,
        "first_entry_utc": f"2026-12-0{1 + i % 5}T{hour:02d}:00:00+00:00",
        "protection": {"initial_stop_loss": stop},
        "accounting": {
            "net_realised": net,
            "currency": currency,
            "average_entry_price": entry,
            "exits": [{"exit_price": exit_, "volume": 0.1}],
        },
    }


def test_edge_report_groups_results_in_r_and_flags_small_samples() -> None:
    trades = [_trade(i, 200 if i % 2 else -100) for i in range(12)]
    trades.append({"id": "open", "status": "OPEN"})
    report = edge_report(trades)
    overall = report["overall"]
    assert overall["trades"] == 12 and overall["win_rate"] == 0.5
    assert overall["average_r"] == pytest.approx(0.5)  # (+2R and -1R) / 2
    assert not overall["insufficient"] and report["open_or_partial"] == 1
    assert report["breakdowns"]["session"]["London"]["trades"] == 12
    assert session_of(__import__("datetime").datetime(2026, 1, 1, 13)) == "London/New York overlap"


def test_edge_never_sums_money_across_currencies() -> None:
    report = edge_report([_trade(1, 100, currency="USC"), _trade(2, 50, currency="ZAR")])
    assert report["overall"]["money"] is None
    assert report["overall"]["currencies"] == ["USC", "ZAR"]
    assert report["overall"]["insufficient"]


# ------------------------------------------------------------------ explanations
def test_explanations_use_only_recorded_evidence(env) -> None:
    env.setup_profile()
    env.workspace.control.scan(env.admin_user)
    answer = env.client().post(
        "/api/workspace/intelligence/ask", {"question": "Why is there no trade?"}
    )[1]
    assert answer["topic"] == "decision" and "REVIEW_MANUAL" in answer["summary"]
    assert "No language model" in answer["method"]
    assert classify("what is my account currency") == "account"
    unknown = explain("tell me a joke", {}, now=env.clock.now)
    assert unknown["topic"] is None and unknown["suggestions"]


def test_trader_explanations_exclude_administrator_cost_data(env) -> None:
    trader = env.client(trader=True)
    answer = trader.post("/api/workspace/intelligence/ask", {"topic": "risk"})[1]
    assert any("available to administrators" in p["text"] for p in answer["points"])
    admin_answer = env.client().post("/api/workspace/intelligence/ask", {"topic": "risk"})[1]
    assert any("configured" in p["text"] for p in admin_answer["points"])


# ------------------------------------------------------------------ owner setup gate
def test_setup_status_is_administrator_only_and_reports_m1_to_m7(env) -> None:
    assert env.client(trader=True).get("/api/workspace/setup/status")[0] == 403
    status, payload, _ = env.client().get("/api/workspace/setup/status")
    assert status == 200
    assert payload["missing"] == ["M-1", "M-2", "M-3", "M-5", "M-6", "M-7a", "M-7b"]
    assert payload["blocking"] is True and payload["setup_page"] == "owner-decisions"


def test_suggested_setup_is_administrator_only_audited_and_fills_the_policy(env) -> None:
    assert env.client(trader=True).post("/api/workspace/setup/suggested", {})[0] == 403
    status, payload, _ = env.client().post("/api/workspace/setup/suggested", {})
    assert status == 200
    assert not {"M-1", "M-2", "M-3", "M-5"} & set(payload["open_decisions"])
    assert "M-6" in payload["open_decisions"]  # the account is confirmed only on request
    actions = [r["action"] for r in env.auth.store.audit_records(limit=20)]
    assert "RISK_POLICY_SAVE_REQUESTED" in actions and "RISK_POLICY_SAVED" in actions


# ------------------------------------------------------------------ WhatsApp (2026-12-11)
def test_whatsapp_settings_are_each_users_own_and_validated(env) -> None:
    admin, trader = env.client(), env.client(trader=True)
    status, saved, _ = trader.post(
        "/api/workspace/me/whatsapp", {"phone": "+27 82 123 4567", "apikey": "kq7Z31x"}
    )
    assert status == 200 and saved["phone"] == "+27821234567" and saved["has_key"] is True
    assert "kq7Z31x" not in repr(saved)
    # the administrator sees only their own (empty) record
    status, other, _ = admin.get("/api/workspace/me/whatsapp")
    assert status == 200 and other["phone"] is None and other["has_key"] is False
    status, err, _ = trader.post("/api/workspace/me/whatsapp", {"phone": "0821234567"})
    assert status == 400 and "country code" in err["message"]
    status, err, _ = admin.post("/api/workspace/me/whatsapp", {"approved_trades": True})
    assert status == 400  # cannot switch on without a phone and key


def test_whatsapp_routes_need_a_signed_in_user(env) -> None:
    from workspace_fixtures import Client  # noqa: PLC0415

    anonymous = Client(env.gate)  # never signed in
    assert anonymous.get("/api/workspace/me/whatsapp")[0] == 401
    assert anonymous.post("/api/workspace/me/whatsapp", {"phone": "+27821234567"})[0] in (401, 403)
