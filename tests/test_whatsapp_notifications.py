"""WhatsApp notifications (2026-12-11, CallMeBot). Temporary files and a fake transport only:
nothing reaches the network, no MT5, no orders."""

from __future__ import annotations

import time
import urllib.parse
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from johanna.backend.trader_journal import TraderJournalService, TraderJournalStore
from johanna.backend.whatsapp_notifier import (
    WhatsAppNotifier,
    WhatsAppSettingsError,
    approved_trade_text,
)
from johanna.integrations.whatsapp import CallMeBotClient, normalise_phone

NOW = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)
OWNER = SimpleNamespace(id="u-owner", username="owner")
TRADER = SimpleNamespace(id="u-trader", username="trader")
PHONE, KEY = "+27821234567", "kq7Z31x"


class Transport:
    def __init__(self, status=200, body="Message queued"):
        self.urls: list[str] = []
        self.status, self.body = status, body

    def __call__(self, url: str):
        self.urls.append(url)
        return self.status, self.body

    def sent(self) -> list[dict[str, str]]:
        return [
            {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(u).query).items()}
            for u in self.urls
        ]


def _notifier(tmp_path, transport=None, alerts=None, **kw) -> WhatsAppNotifier:
    return WhatsAppNotifier(
        tmp_path / "whatsapp.sqlite3",
        client=CallMeBotClient(transport or Transport()),
        alerts=alerts,
        clock=lambda: NOW,
        spacing_seconds=0,
        **kw,
    )


def _wait(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


APPROVED = {
    "status": "APPROVED_FOR_MANUAL_REVIEW",
    "symbol": "EURUSD",
    "broker_symbol": "EURUSDc",
    "timeframe": "M15",
    "direction": "bullish",
    "strategy_authorisation": {"strategy_id": "trend_continuation"},
    "proposal": {
        "label": "Proposed trade parameters (not an order)",
        "entry_price": 1.0845,
        "entry_side": "ask",
        "stop_loss": 1.083,
        "take_profit": 1.0875,
        "valid_until_utc": "2026-12-11T09:15:00Z",
    },
    "sizing": {"volume": 0.05},
    "net_reward_risk": 2.1,
}


# ------------------------------------------------------------------ phone and client


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("+27 82 123 4567", "+27821234567"),
        ("0027821234567", "+27821234567"),
        ("+1 (415) 555-0100", "+14155550100"),
        ("0821234567", None),  # no country code
        ("+0821234567", None),
        ("+27", None),
        (None, None),
    ],
)
def test_phone_numbers_are_normalised_to_e164(raw, expected) -> None:
    assert normalise_phone(raw) == expected


def test_client_sends_one_https_get_with_encoded_text() -> None:
    transport = Transport()
    ok, code = CallMeBotClient(transport).send("+27 82 123 4567", KEY, "SL 1.08300 & TP")
    assert (ok, code) == (True, "sent")
    assert transport.urls[0].startswith("https://api.callmebot.com/whatsapp.php?")
    assert transport.sent()[0] == {"phone": PHONE, "apikey": KEY, "text": "SL 1.08300 & TP"}


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (200, "APIKey is invalid", "key_rejected"),
        (200, "You need to get the apikey ... phone not registered", "phone_not_registered"),
        (500, "", "http_500"),
    ],
)
def test_client_reports_failures_as_codes(status, body, code) -> None:
    assert CallMeBotClient(Transport(status, body)).send(PHONE, KEY, "x") == (False, code)


def test_client_never_raises_on_a_network_error() -> None:
    def broken(url):
        raise OSError("down")

    assert CallMeBotClient(broken).send(PHONE, KEY, "x") == (False, "network_error")


# ------------------------------------------------------------------ settings


def test_settings_are_per_user_and_never_return_the_key(tmp_path) -> None:
    n = _notifier(tmp_path)
    saved = n.save_settings(OWNER, {"phone": "+27 82 123 4567", "apikey": KEY,
                                    "price_alerts": True})  # fmt: skip
    assert saved["phone"] == PHONE and saved["has_key"] is True and saved["price_alerts"]
    assert KEY not in repr(saved)
    assert n.settings(TRADER)["phone"] is None  # another user sees nothing of the owner's
    # an empty key keeps the saved one
    again = n.save_settings(OWNER, {"phone": PHONE, "apikey": "", "price_alerts": False})
    assert again["has_key"] is True and again["price_alerts"] is False


@pytest.mark.parametrize(
    "body",
    [
        {"phone": "0821234567"},
        {"phone": PHONE, "apikey": "bad key!"},
        {"price_alerts": True},  # no phone or key yet
        {"phone": PHONE, "apikey": KEY, "approved_trades": "yes"},
    ],
)
def test_invalid_settings_are_refused(tmp_path, body) -> None:
    with pytest.raises(WhatsAppSettingsError):
        _notifier(tmp_path).save_settings(OWNER, body)


def test_settings_changes_are_audited_without_the_values(tmp_path) -> None:
    events = []
    n = _notifier(tmp_path, audit=lambda u, a, d: events.append((u.id, a, d)))
    n.save_settings(OWNER, {"phone": PHONE, "apikey": KEY, "approved_trades": True})
    assert events[0][1] == "WHATSAPP_SETTINGS_SAVED"
    assert PHONE not in repr(events) and KEY not in repr(events)


def test_test_message_goes_to_the_saved_number(tmp_path) -> None:
    transport = Transport()
    n = _notifier(tmp_path, transport)
    n.save_settings(OWNER, {"phone": PHONE, "apikey": KEY})
    assert n.send_test(OWNER) == {"sent": True, "result": "sent"}
    assert transport.sent()[0]["phone"] == PHONE


# ------------------------------------------------------------------ approved trades


def test_approved_trade_message_carries_stop_target_and_lot_size() -> None:
    text = approved_trade_text(APPROVED)
    assert "APPROVED FOR MANUAL REVIEW (not an order" in text
    assert "EURUSDc BUY" in text and "Stop loss: 1.08300" in text
    assert "Take profit: 1.08750" in text and "Lot size: 0.05" in text


def test_an_approval_is_sent_once_to_each_subscriber(tmp_path) -> None:
    transport = Transport()
    n = _notifier(tmp_path, transport)
    n.save_settings(OWNER, {"phone": PHONE, "apikey": KEY, "approved_trades": True})
    n.save_settings(TRADER, {"phone": "+27831112222", "apikey": "999999"})  # not subscribed
    n.risk_result(APPROVED)
    n.risk_result(dict(APPROVED))  # the same candle assessed again: no second message
    assert _wait(lambda: len(transport.urls) == 1)
    time.sleep(0.2)
    assert len(transport.urls) == 1 and transport.sent()[0]["phone"] == PHONE
    assert "Lot size: 0.05" in transport.sent()[0]["text"]


@pytest.mark.parametrize(
    "result",
    [
        {**APPROVED, "status": "REJECTED"},
        {**APPROVED, "status": "UNVERIFIED"},
        {**APPROVED, "sizing": {"volume": None}},  # no actionable volume
        {**APPROVED, "proposal": {**APPROVED["proposal"], "label": "Your order as validated"}},
    ],
)
def test_only_sized_strategy_approvals_are_sent(tmp_path, result) -> None:
    transport = Transport()
    n = _notifier(tmp_path, transport)
    n.save_settings(OWNER, {"phone": PHONE, "apikey": KEY, "approved_trades": True})
    n.risk_result(result)
    time.sleep(0.2)
    assert transport.urls == []


# ------------------------------------------------------------------ price alerts


class Live:
    def __init__(self, mid):
        self.mid = mid

    def quotes(self, symbols):
        return {"quotes": [{"symbol": s, "bid": self.mid, "ask": self.mid} for s in symbols]}


def _journal(tmp_path, mid):
    app = SimpleNamespace(live_market=Live(mid))
    return TraderJournalService(
        TraderJournalStore(tmp_path / "trader_journal.sqlite3"),
        history=None,
        notes=None,
        application=app,
        clock=lambda: NOW,
    )


def test_a_triggered_alert_is_sent_once_to_its_owner(tmp_path) -> None:
    journal = _journal(tmp_path, 1.20)
    transport = Transport()
    n = _notifier(tmp_path, transport)
    journal.on_alert_triggered = n.price_alerts_triggered
    n.save_settings(OWNER, {"phone": PHONE, "apikey": KEY, "price_alerts": True})
    journal.add_alert(OWNER, {"symbol": "EURUSD", "condition": "above", "price": 1.10})
    assert _wait(lambda: len(transport.urls) == 1)
    journal.alerts(OWNER)  # read again: already triggered, nothing new
    assert journal.check_all_alerts() == []
    time.sleep(0.2)
    assert len(transport.urls) == 1
    assert "EURUSD is at or above 1.10000" in transport.sent()[0]["text"]


def test_background_check_runs_only_while_someone_subscribes(tmp_path) -> None:
    calls = []
    n = _notifier(tmp_path, alerts=lambda: calls.append(1) or [], check_seconds=0.05)
    time.sleep(0.2)
    assert calls == []  # nobody subscribed: no price reads at all
    n.save_settings(OWNER, {"phone": PHONE, "apikey": KEY, "price_alerts": True})
    assert _wait(lambda: len(calls) >= 2)
    n.save_settings(OWNER, {"price_alerts": False})
    time.sleep(0.2)
    settled = len(calls)
    time.sleep(0.3)
    assert len(calls) == settled  # stopped once nobody wants WhatsApp alerts
    n.stop()


def test_background_check_triggers_and_sends(tmp_path) -> None:
    journal = _journal(tmp_path, 1.00)
    transport = Transport()
    n = _notifier(tmp_path, transport, alerts=journal.check_all_alerts, check_seconds=0.05)
    journal.on_alert_triggered = n.price_alerts_triggered
    journal.add_alert(TRADER, {"symbol": "GBPUSD", "condition": "above", "price": 1.10})
    n.save_settings(TRADER, {"phone": PHONE, "apikey": KEY, "price_alerts": True})
    journal.application.live_market.mid = 1.20  # the price moves while no page is open
    assert _wait(lambda: len(transport.urls) == 1)
    assert "GBPUSD" in transport.sent()[0]["text"]
    n.stop()
