"""Trader journal, performance, plans, AI coach and personal tools (EdgeFlo gaps 3-7,
2026-12-10), through the real workspace API with an injected simulated MT5 history.

- Trades come only from the imported broker history; annotations and screenshots are the
  trader's own (other traders cannot see them); images must really be PNG/JPEG.
- Performance: profit factor is gross profit / gross loss and "not defined" without a loss;
  percent needs a verified balance; R uses only trades with a recorded risk amount.
- The AI coach uses the assistant capability when enabled, labels its output, never sees
  account identifiers, and falls back to a labelled rule-based summary.
- Price alerts trigger only from a real quote; with no quote they stay active.
"""

from __future__ import annotations

import base64
import json
import re
from datetime import timedelta

import pytest
from test_guardrails import IDENTITY, Live, trade
from workspace_fixtures import T0, Env

from johanna.backend.trader_journal import summarise

API = "/api/workspace"
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64).decode()


def _env(tmp_path, nets=(25.0, -10.0, 40.0)):
    env = Env(tmp_path)
    deals = []
    for i, net in enumerate(nets):
        closed = T0 - timedelta(hours=len(nets) - i)
        deals += trade(500 + i, closed - timedelta(minutes=20), closed, net, start=10 * i + 1)
    env.workspace.broker_history.live_market = Live(deals, identity=IDENTITY)
    return env


def _import(client):
    status, payload, _ = client.post(f"{API}/journal/import", {"days": 30})
    assert status == 200, payload
    return payload


def test_import_then_trades_show_broker_results_only(tmp_path) -> None:
    env = _env(tmp_path)
    trader = env.client(trader=True)
    assert trader.get(f"{API}/journal/trades")[1]["trades"] == []  # nothing until imported
    result = _import(trader)
    assert result["import"]["added"] == 3
    trades = trader.get(f"{API}/journal/trades")[1]["trades"]
    assert sorted(t["net"] for t in trades) == [-10.0, 25.0, 40.0]
    assert all(t["trade_ref"].startswith("b:pos-") and t["source"].startswith("MT5")
               for t in trades)  # fmt: skip

    # No broker ticket or position id (500-502) appears as any value. Compared by value, not by
    # substring: a trade_ref is a random-keyed hash whose hex digits can contain "500".
    def leaves(value):
        if isinstance(value, dict):
            for v in value.values():
                yield from leaves(v)
        elif isinstance(value, list):
            for v in value:
                yield from leaves(v)
        else:
            yield value

    assert not {500, 501, 502, "500", "501", "502"} & set(leaves(trades))
    assert all(re.fullmatch(r"b:pos-[0-9a-f]{20}", t["trade_ref"]) for t in trades)


def test_import_without_a_connection_is_a_clear_error(tmp_path) -> None:
    env = Env(tmp_path)
    status, payload, _ = env.client(trader=True).post(f"{API}/journal/import", {"days": 30})
    assert status == 409 and payload["error"] == "no_broker_connection"


def test_annotations_are_validated_and_private_to_the_trader(tmp_path) -> None:
    env = _env(tmp_path)
    trader = env.client(trader=True)
    _import(trader)
    ref = trader.get(f"{API}/journal/trades")[1]["trades"][0]["trade_ref"]
    status, payload, _ = trader.post(
        f"{API}/journal/trades/{ref}",
        {"emotions": ["calm", "focused"], "mistakes": ["early_exit"], "note": "took profit",
         "followed_plan": True, "risk_amount": 20.0, "rating": 4},
    )  # fmt: skip
    assert status == 200 and payload["trade"]["emotions"] == ["calm", "focused"]
    for bad in ({"emotions": ["euphoric"]}, {"rating": 9}, {"risk_amount": -1},
                {"plan_id": "f" * 32}, {"unknown": 1}):  # fmt: skip
        assert trader.post(f"{API}/journal/trades/{ref}", bad)[0] == 400, bad
    admin = env.client()
    other = next(t for t in admin.get(f"{API}/journal/trades")[1]["trades"]
                 if t["trade_ref"] == ref)  # fmt: skip
    assert other["emotions"] == [] and other["note"] == ""


def test_journal_writes_are_audited_without_copying_the_note(tmp_path) -> None:
    # 2026-12-10: every annotation save and screenshot change is in the append-only security
    # audit (trade, changed fields, time); the note text and image data never are.
    env = _env(tmp_path)
    trader = env.client(trader=True)
    _import(trader)
    ref = trader.get(f"{API}/journal/trades")[1]["trades"][0]["trade_ref"]
    assert (
        trader.post(f"{API}/journal/trades/{ref}", {"note": "secret thought", "rating": 3})[0]
        == 200
    )
    assert trader.post(f"{API}/journal/trades/{ref}", {"rating": 4})[0] == 200
    shot = trader.post(
        f"{API}/journal/trades/{ref}/screenshots", {"data": "data:image/png;base64," + PNG}
    )
    sid = shot[1]["screenshot"]["id"]
    assert trader.post(f"{API}/journal/screenshots/{sid}/delete", {})[0] == 200
    records = env.auth.store.audit_records(limit=50)
    saved = [r for r in records if r["action"] == "JOURNAL_ANNOTATION_SAVED"]
    assert len(saved) == 2
    actions = {r["action"] for r in records}
    assert {"JOURNAL_SCREENSHOT_ADDED", "JOURNAL_SCREENSHOT_DELETED"} <= actions
    dump = json.dumps(records)
    assert "secret thought" not in dump and PNG[:40] not in dump
    assert ref in dump and '"rating"' in dump


def test_screenshots_accept_only_real_png_or_jpeg_within_limits(tmp_path) -> None:
    env = _env(tmp_path)
    trader = env.client(trader=True)
    _import(trader)
    ref = trader.get(f"{API}/journal/trades")[1]["trades"][0]["trade_ref"]
    url = f"{API}/journal/trades/{ref}/screenshots"
    status, payload, _ = trader.post(url, {"data": "data:image/png;base64," + PNG})
    assert status == 201 and payload["screenshot"]["mime"] == "image/png"
    fake = base64.b64encode(b"<svg onload=alert(1)>").decode()
    assert trader.post(url, {"data": fake})[0] == 400
    assert trader.post(url, {"data": "!!!not base64"})[0] == 400
    shots = trader.get(url)[1]["screenshots"]
    assert len(shots) == 1 and shots[0]["data_url"].startswith("data:image/png;base64,")
    admin = env.client()
    assert admin.get(url)[1]["screenshots"] == []  # private
    sid = shots[0]["id"]
    assert admin.post(f"{API}/journal/screenshots/{sid}/delete", {})[0] == 404
    assert trader.post(f"{API}/journal/screenshots/{sid}/delete", {})[0] == 200


def test_profit_factor_percent_and_r_are_honest() -> None:
    trades = [
        {"net": 30.0, "closed_at": "1", "risk_amount": 10.0},
        {"net": -10.0, "closed_at": "2", "risk_amount": 10.0},
        {"net": 20.0, "closed_at": "3"},
    ]
    stats = summarise(trades, start_balance=1000.0)
    assert stats["profit_factor"] == 5.0 and stats["win_rate"] == 66.7
    assert stats["percent"] == 4.0
    assert stats["r"] == {"total": 2.0, "average": 1.0, "trades_with_risk": 2,
                          "trades_without_risk": 1}  # fmt: skip
    no_loss = summarise([{"net": 5.0, "closed_at": "1"}])
    assert no_loss["profit_factor"] is None and "no losing trade" in no_loss["profit_factor_note"]
    assert summarise([], start_balance=None)["percent"] is None


def test_performance_and_calendar_endpoints(tmp_path) -> None:
    env = _env(tmp_path)
    trader = env.client(trader=True)
    _import(trader)
    status, perf, _ = trader.get(f"{API}/journal/performance?period=30d")
    assert status == 200 and perf["stats"]["trades"] == 3 and perf["stats"]["net"] == 55.0
    assert perf["stats"]["profit_factor"] == 6.5
    assert perf["start_balance"] == 100000.0 - 55.0
    assert trader.get(f"{API}/journal/performance?period=year")[0] == 400
    status, cal, _ = trader.get(f"{API}/journal/calendar?month=2026-12")
    assert status == 200 and cal["month_summary"]["trades"] == 3 and cal["days"]
    assert trader.get(f"{API}/journal/calendar?month=12-2026")[0] == 400


def test_plan_stats_compliance_and_a_single_active_plan(tmp_path) -> None:
    env = _env(tmp_path)
    trader = env.client(trader=True)
    _import(trader)
    status, created, _ = trader.post(
        f"{API}/notebook", {"kind": "TRADE_PLAN", "title": "London breakout", "symbol": "EURUSD"}
    )
    plan_id = created["note"]["id"]  # fmt: skip
    trades = trader.get(f"{API}/journal/trades")[1]["trades"]
    for t, followed in zip(trades[:2], (True, False), strict=True):
        trader.post(f"{API}/journal/trades/{t['trade_ref']}",
                    {"plan_id": plan_id, "followed_plan": followed})  # fmt: skip
    plans = trader.get(f"{API}/journal/plans")[1]
    plan = plans["plans"][0]
    assert plan["stats"]["trades"] == 2 and plan["compliance"] == 50.0
    assert (
        trader.post(f"{API}/journal/active-plan", {"plan_id": plan_id})[1]["plan"]["id"] == plan_id
    )
    assert trader.get(f"{API}/journal/plans")[1]["active_plan_id"] == plan_id
    note = trader.post(f"{API}/notebook", {"kind": "NOTE", "title": "x"})[1]["note"]
    assert trader.post(f"{API}/journal/active-plan", {"plan_id": note["id"]})[0] == 400
    assert trader.post(f"{API}/journal/active-plan", {"plan_id": None})[1]["plan"] is None


def test_the_coach_falls_back_to_a_labelled_summary_when_ai_is_off(tmp_path) -> None:
    env = _env(tmp_path)
    trader = env.client(trader=True)
    _import(trader)
    status, review, _ = trader.post(f"{API}/journal/weekly-review", {})
    assert status == 200 and review["ai_generated"] is False
    assert review["label"] == "Rule-based summary" and review["content"]["summary"]
    ref = trader.get(f"{API}/journal/trades")[1]["trades"][0]["trade_ref"]
    status, reflection, _ = trader.post(f"{API}/journal/trades/{ref}/reflect", {})
    assert status == 200 and len(reflection["content"]["questions"]) >= 3
    history = trader.get(f"{API}/journal/coach")[1]["entries"]
    assert {e["kind"] for e in history} == {"weekly_review", "reflection"}


def test_the_coach_uses_the_assistant_and_never_sends_identifiers(tmp_path, monkeypatch) -> None:
    env = _env(tmp_path)
    trader = env.client(trader=True)
    _import(trader)
    sent = {}

    class Result:
        text = json.dumps(
            {
                "summary": "Steady week.",
                "strengths": ["patience"],
                "improvements": ["exits"],
                "questions": ["Why exit early?"],
            }
        )

    usage = env.workspace.journal.usage
    monkeypatch.setattr(usage, "capability_state", lambda cap: {"state": "ENABLED"})
    monkeypatch.setattr(usage, "call", lambda cap, **kw: sent.update(cap=cap, **kw) or Result())
    status, review, _ = trader.post(f"{API}/journal/weekly-review", {})
    assert status == 200 and review["ai_generated"] is True
    assert review["label"].startswith("AI-generated") and "not trading advice" in review["label"]
    assert sent["cap"] == "assistant" and "trade signals" in sent["system"]
    assert "Exness" not in sent["user"] and "pos-" not in sent["user"]


def test_price_alerts_trigger_only_from_a_real_quote(tmp_path) -> None:
    env = Env(tmp_path)
    trader = env.client(trader=True)
    status, payload, _ = trader.post(f"{API}/alerts", {"symbol": "EURUSD", "condition": "above",
                                                       "price": 1.1})  # fmt: skip
    assert status == 201 and payload["alerts"][0]["status"] == "active"
    assert payload["quotes_checked"] == []  # no live market: stays active
    env.app.live_market = type("L", (), {"quotes": lambda self, s: {"quotes": [
        {"symbol": "EURUSD", "bid": 1.10010, "ask": 1.10020}]}})()  # fmt: skip
    payload = trader.get(f"{API}/alerts")[1]
    assert payload["alerts"][0]["status"] == "triggered" and payload["triggered_now"]
    for bad in ({"symbol": "BTCUSD", "condition": "above", "price": 1},
                {"symbol": "EURUSD", "condition": "near", "price": 1},
                {"symbol": "EURUSD", "condition": "below", "price": -1}):  # fmt: skip
        assert trader.post(f"{API}/alerts", bad)[0] == 400


def test_notebook_templates_pins_and_search(tmp_path) -> None:
    env = Env(tmp_path)
    trader = env.client(trader=True)
    templates = trader.get(f"{API}/notebook/templates")[1]["templates"]
    assert {t["id"] for t in templates} >= {"pre-market", "trade-plan", "post-trade"}
    a = trader.post(f"{API}/notebook", {"kind": "NOTE", "title": "Gold notes",
                                        "body": "liquidity sweep"})[1]["note"]  # fmt: skip
    b = trader.post(f"{API}/notebook", {"kind": "NOTE", "title": "Other"})[1]["note"]
    assert trader.post(f"{API}/notebook/{b['id']}/pin", {})[1]["pins"] == [b["id"]]
    found = trader.get(f"{API}/notebook/search?q=sweep")[1]["notes"]
    assert [n["id"] for n in found] == [a["id"]]
    ordered = trader.get(f"{API}/notebook/search")[1]["notes"]
    assert ordered[0]["id"] == b["id"] and ordered[0]["pinned"] is True
    assert env.client().post(f"{API}/notebook/{a['id']}/pin", {})[0] == 404  # not theirs


def test_sanctuary_focus_sessions(tmp_path) -> None:
    env = Env(tmp_path)
    trader = env.client(trader=True)
    status, payload, _ = trader.post(f"{API}/sanctuary/sessions", {"kind": "focus", "minutes": 25})
    assert status == 201
    sid = payload["session"]["id"]
    env.clock.advance(minutes=10)
    done = trader.post(f"{API}/sanctuary/sessions/{sid}/complete", {"note": "calm"})[1]
    assert done["sessions"][0]["completed_seconds"] == 600 and done["minutes_last_7_days"] == 10
    assert trader.post(f"{API}/sanctuary/sessions/{sid}/complete", {})[0] == 409
    assert trader.post(f"{API}/sanctuary/sessions", {"kind": "nap", "minutes": 5})[0] == 400


@pytest.mark.parametrize("path", ["/journal/trades", "/journal/performance", "/alerts",
                                  "/risk/overview", "/guardrails/today"])  # fmt: skip
def test_routes_require_a_session(tmp_path, path) -> None:
    from workspace_fixtures import Client

    env = Env(tmp_path)
    assert Client(env.gate).get(f"{API}{path}")[0] == 401


def test_results_separate_manual_and_automated_trades_honestly(tmp_path) -> None:
    env = _env(tmp_path)
    trader = env.client(trader=True)
    _import(trader)
    perf = trader.get(f"{API}/journal/performance?period=30d")[1]
    origin = perf["by_origin"]
    assert origin["manual"]["trades"] == perf["stats"]["trades"] == 3
    assert origin["automated"]["trades"] == 0 and origin["automated"]["available"] is False
    assert "never placed a trade by itself" in origin["automated"]["note"]
