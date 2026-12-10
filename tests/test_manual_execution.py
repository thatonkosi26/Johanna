"""Manual order workflow and broker gateway (manual real-account trading, Milestones A and C,
2026-12-10).

Acceptance (plan §5 / brief §11), each demonstrated below with simulated brokers only:

- blocked orders cannot reach the broker; production wiring sends nothing at all;
- valid orders require an individual confirmation, bound to the user and the exact order;
- changed prices, account state or Risk Engine verdict invalidate a confirmation;
- duplicate submissions reach the broker once; concurrent ones too;
- ambiguous results are reconciled, never resent;
- broker-reported fills, partial fills, slippage, tickets and SL/TP are recorded truthfully;
- manual trading works with autonomy off and never needs it.

No MT5, no network: ``SimBroker`` is the simulated broker adapter (the real MT5 execution
adapter and its tests are held back pending the separate execution-path approval). The
"activated" gateways below are constructed by the tests only; production wiring is checked to
be unactivated.
"""

from __future__ import annotations

import sqlite3
import threading
from types import SimpleNamespace

import pytest
from test_risk_manual_order import DECIDED, STOP, TARGET, _fake, _risk
from workspace_fixtures import Env

from johanna.execution.broker_gateway import (
    BrokerGateway,
    BrokerOrder,
    ManualAuthorisation,
    PreflightResult,
    ReconcileResult,
    SendResult,
    issue_authorisation,
)
from johanna.execution.manual_orders import ManualOrderLedger
from johanna.risk.manual_order import MANUAL_ORDER_POLICY

BODY = {"symbol": "EURUSDc", "side": "buy", "volume": 0.5, "stop_loss": STOP, "take_profit": TARGET}
API = "/api/workspace/manual"


class SimBroker:
    """A simulated broker adapter: scripted answers, every call recorded."""

    def __init__(self, **answers) -> None:
        self.answers = {
            "preflight": PreflightResult(True, 0, "Done"),
            "send": SendResult(
                "filled", 10009, "Request executed", order=11, deal=22, position=33,
                price=1.23800, volume=0.5,
            ),
            "find": ReconcileResult("not_found"),
            "position": {"ticket": 33, "sl": STOP, "tp": TARGET},
            **answers,
        }  # fmt: skip
        self.calls: list[str] = []
        self.sent: list[BrokerOrder] = []
        self._lock = threading.Lock()

    def _answer(self, name, order=None):
        with self._lock:
            self.calls.append(name)
            if name == "send":
                self.sent.append(order)
        value = self.answers[name]
        if isinstance(value, BaseException):
            raise value
        return value(order) if callable(value) else value

    def preflight(self, order):
        return self._answer("preflight", order)

    def send(self, order):
        return self._answer("send", order)

    def find(self, order):
        return self._answer("find", order)

    def position(self, ticket):
        return self._answer("position")


def _env(
    tmp_path, *, policy=DECIDED, fake=None, broker=None, activated=True, connected=True,
    granted=True,
):  # fmt: skip
    env = Env(tmp_path)
    if granted:
        # TEST ONLY: an administrator grants manual execution to the trader once it exists.
        make_client = env.client

        def client(*args, **kwargs):
            made = make_client(*args, **kwargs)
            if env.trader_user is not None:
                env.auth.set_manual_execution(
                    env.admin_user, env.trader_user.id, True, "test grant"
                )
            return made

        env.client = client
    fake = fake if fake is not None else _fake()
    env.app.risk = _risk(fake, policy=policy)
    env.app.live_market = SimpleNamespace(
        status=lambda: {"state": "connected" if env.connected else "unavailable"}
    )
    env.connected = connected
    env.fake = fake
    if broker is not None:
        env.broker = broker
        env.workspace.manual.gateway = BrokerGateway(
            ledger=ManualOrderLedger(tmp_path / "ledger" / "manual.sqlite3"),
            adapter=broker,
            activated=activated,  # TEST ONLY: production is never activated (Milestone F)
            account_identity_confirmed=True,  # TEST ONLY (Milestone D)
        )
    return env


def _confirm(client, body=BODY):
    status, payload, _ = client.post(f"{API}/confirm", body)
    assert status == 200, payload
    return payload["confirmation"]


# ---------------------------------------------------------------- production wiring
def test_validate_never_contacts_a_broker_and_shows_why_nothing_can_be_sent(tmp_path) -> None:
    env = _env(tmp_path)
    client = env.client(trader=True)
    status, payload, _ = client.post(f"{API}/validate", BODY)
    assert status == 200
    assert payload["risk_status"] == "APPROVED_FOR_MANUAL_REVIEW"
    assert payload["eligible_for_confirmation"] is True
    assert payload["submission_available"] is False
    codes = {b["code"] for b in payload["submission_blockers"]}
    assert {"NOT_ACTIVATED", "NO_BROKER_CONNECTION", "ACCOUNT_IDENTITY_UNCONFIRMED"} <= codes
    assert payload["order_preview"]["volume"] == 0.5  # exactly what would be sent
    assert payload["order_preview"]["deviation_points"] == DECIDED.max_deviation_points
    assert not env.workspace.manual.gateway.ledger.path.exists()


def test_production_wiring_sends_nothing_even_for_a_confirmed_approved_order(tmp_path) -> None:
    env = _env(tmp_path)
    client = env.client(trader=True)
    confirmation = _confirm(client)
    status, outcome, _ = client.post(
        f"{API}/submit", {"token": confirmation["token"], "confirm": True}
    )
    assert status == 200
    assert outcome["outcome"] == "NOT_SENT" and outcome["sent_to_broker"] is False
    assert "NOT_ACTIVATED" in {b["code"] for b in outcome["blockers"]}
    gateway = env.workspace.manual.gateway
    assert gateway.broker_calls == [] and not gateway.ledger.path.exists()


def test_open_owner_decisions_block_validation_and_confirmation(tmp_path) -> None:
    env = _env(tmp_path, policy=MANUAL_ORDER_POLICY)
    client = env.client(trader=True)
    _, payload, _ = client.post(f"{API}/validate", BODY)
    assert payload["risk_status"] == "UNVERIFIED"
    messages = [b["message"] for b in payload["blocking"]]
    assert "Order blocked: a required owner decision is still open." in messages
    status, refused, _ = client.post(f"{API}/confirm", BODY)
    assert status == 409 and refused["error"] == "NOT_APPROVED"
    _, state, _ = client.get(f"{API}/status")
    assert state["open_owner_decisions"] == ["M-1", "M-2", "M-3", "M-5", "M-6"]
    assert state["autonomy_required"] is False and state["origin"] == "manual"


def test_routes_require_a_session_and_csrf(tmp_path) -> None:
    env = _env(tmp_path)
    anonymous = env.gate and __import__("auth_fixtures").Client(env.gate)
    assert anonymous.post(f"{API}/validate", BODY)[0] == 401
    client = env.client(trader=True)
    assert client.post(f"{API}/validate", BODY, csrf=False)[0] == 403


# ---------------------------------------------------------------- blocked orders
@pytest.mark.parametrize(
    "change, expected",
    [
        ({"stop_loss": 1.23900}, "Order blocked: the stop-loss is invalid for this instrument."),
        ({"volume": 50.0}, "Order blocked: your estimated risk exceeds the permitted limit."),
        ({"volume": 0.015}, "Order blocked: this volume is not permitted for the instrument."),
        (
            {"take_profit": 1.24000},
            "Order blocked: the potential reward is too small for the risk.",
        ),
        ({"take_profit": None}, "Order blocked: a take-profit is required."),
    ],
)
def test_blocked_orders_cannot_be_confirmed_or_reach_the_broker(tmp_path, change, expected):
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    client = env.client(trader=True)
    body = {**BODY, **change}
    _, payload, _ = client.post(f"{API}/validate", body)
    assert payload["eligible_for_confirmation"] is False
    assert expected in [b["message"] for b in payload["blocking"]]
    assert all(b["details"] for b in payload["blocking"])  # specific detail, never generic
    status, refused, _ = client.post(f"{API}/confirm", body)
    assert status == 409 and refused["error"] == "NOT_APPROVED"
    assert broker.calls == []


def test_the_permitted_maximum_is_shown_and_must_itself_be_confirmed(tmp_path) -> None:
    env = _env(tmp_path, broker=SimBroker())
    client = env.client(trader=True)
    _, payload, _ = client.post(f"{API}/validate", {**BODY, "volume": 50.0})
    permitted = payload["risk"]["sizing"]["manual_volume"]["permitted_maximum"]
    assert payload["risk"]["sizing"]["volume"] is None
    confirmation = _confirm(client, {**BODY, "volume": permitted})
    assert confirmation["order"]["volume"] == permitted


# ---------------------------------------------------------------- confirmation binding
def test_a_confirmed_order_is_sent_once_and_recorded_as_the_broker_reports(tmp_path) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    client = env.client(trader=True)
    confirmation = _confirm(client)
    assert broker.calls == []  # confirming sends nothing
    status, outcome, _ = client.post(
        f"{API}/submit", {"token": confirmation["token"], "confirm": True}
    )
    assert status == 200, outcome
    assert outcome["outcome"] == "FILLED" and outcome["sent_to_broker"] is True
    assert broker.calls == ["preflight", "send", "position"]
    sent = broker.sent[0]
    assert (sent.side, sent.volume, sent.stop_loss, sent.take_profit) == ("buy", 0.5, STOP, TARGET)
    assert sent.expected_price == 1.23798 and sent.request_id == confirmation["request_id"]
    order = outcome["order"]
    assert order["state"] == "FILLED" and order["fill_price"] == 1.238
    assert order["slippage_points"] == 2.0  # 1.23800 vs the validated ask 1.23798 (adverse)
    assert order["position_ticket"] == 33
    assert outcome["protection"]["status"] == "verified"
    _, status_view, _ = client.get(f"{API}/orders/{confirmation['request_id']}")
    assert [e["state"] for e in status_view["events"]] == ["PENDING", "SENT", "FILLED"]


def test_order_visibility_owner_and_administrator_only(tmp_path) -> None:
    """Final verification (2026-12-10): a trader reads only their own orders; an administrator
    reads every order (status and list) for oversight and reconciliation; nobody sees the
    internal user id or the confirmation fingerprint."""
    from auth_fixtures import TRADER_PASSWORD, Client

    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    owner = env.client(trader=True)
    confirmation = _confirm(owner)
    assert owner.post(f"{API}/submit", {"token": confirmation["token"], "confirm": True})[0] == 200
    path = f"{API}/orders/{confirmation['request_id']}"

    _, temporary = env.auth.create_user(
        env.admin_user, username="second.trader", display_name="Second", role="TRADER"
    )
    other = Client(env.gate)
    other.login("second.trader", temporary)
    other.post("/api/me/password", {"current_password": temporary, "new_password": TRADER_PASSWORD})
    other.login("second.trader", TRADER_PASSWORD)
    status, refused, _ = other.get(path)
    assert status == 404 and refused["error"] == "NOT_FOUND"  # existence is not revealed
    _, listed, _ = other.get(f"{API}/orders")
    assert listed["orders"] == []

    admin = env.client()
    status, seen, _ = admin.get(path)
    assert status == 200 and seen["order"]["request_id"] == confirmation["request_id"]
    assert "user_id" not in seen["order"] and "fingerprint" not in seen["order"]
    _, everyone, _ = admin.get(f"{API}/orders")
    assert [o["request_id"] for o in everyone["orders"]] == [confirmation["request_id"]]
    assert all("user_id" not in o and "fingerprint" not in o for o in everyone["orders"])


def test_a_confirmation_cannot_be_used_twice(tmp_path) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    client = env.client(trader=True)
    token = _confirm(client)["token"]
    assert client.post(f"{API}/submit", {"token": token, "confirm": True})[0] == 200
    status, again, _ = client.post(f"{API}/submit", {"token": token, "confirm": True})
    assert status == 409 and again["error"] == "CONFIRMATION_UNKNOWN"
    assert broker.calls.count("send") == 1


def test_explicit_confirmation_is_required_and_parameters_cannot_be_overridden(tmp_path):
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    client = env.client(trader=True)
    token = _confirm(client)["token"]
    assert client.post(f"{API}/submit", {"token": token})[0] == 400
    assert client.post(f"{API}/submit", {"token": token, "confirm": "yes"})[0] == 400
    status, _, _ = client.post(f"{API}/submit", {"token": token, "confirm": True, "volume": 5})
    assert status == 400
    assert broker.calls == []


# R-8 (2026-12-10): a confirmation is bound to the order's identity (account, symbol, exact
# order, verdict, sized volume, rule versions). Prices move between confirmation and submission,
# so the entry may differ by at most the owner's accepted deviation (M-3, DECIDED: 10 points);
# the order is re-validated on the fresh prices and sent at the fresh price.
def test_a_price_move_within_the_accepted_deviation_is_sent_at_the_fresh_price(tmp_path) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    client = env.client(trader=True)
    token = _confirm(client)["token"]
    env.fake.symbols["EURUSDc"].update(bid=1.23791, ask=1.23799)  # one point
    status, outcome, _ = client.post(f"{API}/submit", {"token": token, "confirm": True})
    assert status == 200 and outcome["outcome"] == "FILLED", outcome
    assert broker.calls.count("send") == 1
    assert broker.sent[0].expected_price == 1.23799  # the fresh, re-validated price


def test_a_price_move_beyond_the_accepted_deviation_invalidates(tmp_path) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    client = env.client(trader=True)
    confirmation = _confirm(client)
    token, entry = confirmation["token"], confirmation["order"]["expected_price"]
    moved = round(entry + 0.00011, 5)  # 11 points: one more than M-3 allows
    env.fake.symbols["EURUSDc"].update(bid=round(moved - 0.00008, 5), ask=moved)
    status, refused, _ = client.post(f"{API}/submit", {"token": token, "confirm": True})
    assert status == 409 and refused["error"] == "CONFIRMATION_INVALIDATED"
    assert "accepted deviation" in refused["message"]
    assert refused["detail"]["risk"]["proposal"]["entry_price"] == moved  # the new order
    assert broker.calls == []


def test_without_a_decided_deviation_any_price_move_invalidates() -> None:
    """M-3 undecided: the full fingerprint must match (fail closed). Unreachable through the
    service today (the Risk Engine does not approve with M-3 open) but kept as a guarantee."""
    from test_risk_manual_order import manual

    from johanna.execution.manual_orders import ConfirmationBook, ConfirmationError

    book = ConfirmationBook()
    result = manual()
    issued = book.issue(user_id="u", symbol="EURUSDc", result=result, ttl_seconds=15)
    moved = {**result, "proposal": {**result["proposal"], "current_ask": 9.9}}
    with pytest.raises(ConfirmationError) as caught:
        book.consume(issued["token"], user_id="u", symbol="EURUSDc", fresh_result=moved)
    assert caught.value.code == "CONFIRMATION_INVALIDATED"


# R-8 verification (2026-12-10, final verification): the identity and tolerance rules checked
# directly on the confirmation book, so each refusal is attributed to the rule it tests.
def _book_and_result():
    from test_risk_manual_order import manual

    from johanna.execution.manual_orders import ConfirmationBook
    from johanna.risk.risk_engine import APPROVED

    result = manual()
    assert result["status"] == APPROVED, (result["rejection_reasons"], result["unverified"])
    book = ConfirmationBook()
    return book, result, book.issue(user_id="u", symbol="EURUSDc", result=result, ttl_seconds=15)


def _moved(result, points):
    proposal = result["proposal"]
    entry = round(proposal["entry_price"] + points * proposal["point"], 5)
    return {**result, "proposal": {**proposal, "entry_price": entry}}


@pytest.mark.parametrize(("points", "accepted"), [(10, True), (-10, True), (11, False)])
def test_the_price_deviation_is_bounded_by_the_policy(points, accepted) -> None:
    from johanna.execution.manual_orders import ConfirmationError

    book, result, issued = _book_and_result()
    fresh = _moved(result, points)
    consume = lambda: book.consume(  # noqa: E731
        issued["token"],
        user_id="u",
        symbol="EURUSDc",
        fresh_result=fresh,
        price_tolerance_points=10,
    )
    if accepted:
        assert consume().used is True
    else:
        with pytest.raises(ConfirmationError, match="accepted deviation"):
            consume()


@pytest.mark.parametrize(
    "change",
    [
        lambda r: {**r, "sizing": {**r["sizing"], "volume": r["sizing"]["volume"] + 0.01}},
        lambda r: {**r, "versions": {**(r.get("versions") or {}), "risk_policy": "changed"}},
        lambda r: {**r, "direction": "SELL" if r.get("direction") == "BUY" else "BUY"},
    ],
    ids=["sized_volume", "risk_rule_versions", "direction"],
)
def test_identity_changes_invalidate_even_within_the_price_tolerance(change) -> None:
    from johanna.execution.manual_orders import ConfirmationError

    book, result, issued = _book_and_result()
    with pytest.raises(ConfirmationError, match="sized volume or the risk rules changed"):
        book.consume(
            issued["token"],
            user_id="u",
            symbol="EURUSDc",
            fresh_result=change(result),
            price_tolerance_points=10,
        )


def test_an_invalidated_confirmation_cannot_be_reused() -> None:
    from johanna.execution.manual_orders import ConfirmationError

    book, result, issued = _book_and_result()
    with pytest.raises(ConfirmationError) as first:
        book.consume(
            issued["token"],
            user_id="u",
            symbol="EURUSDc",
            fresh_result=_moved(result, 11),
            price_tolerance_points=10,
        )
    assert first.value.code == "CONFIRMATION_INVALIDATED"
    # the same token, now with an acceptable price: it was spent by the refusal
    with pytest.raises(ConfirmationError) as again:
        book.consume(
            issued["token"],
            user_id="u",
            symbol="EURUSDc",
            fresh_result=result,
            price_tolerance_points=10,
        )
    assert again.value.code == "CONFIRMATION_UNKNOWN"
    assert book.peek(issued["token"], user_id="u") is None


def test_an_expired_confirmation_cannot_be_reused(tmp_path) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    client = env.client(trader=True)
    token = _confirm(client)["token"]
    env.clock.advance(seconds=DECIDED.confirmation_ttl_seconds + 1)
    assert client.post(f"{API}/submit", {"token": token, "confirm": True})[0] == 409
    status, again, _ = client.post(f"{API}/submit", {"token": token, "confirm": True})
    assert status == 409 and again["error"] == "CONFIRMATION_UNKNOWN"
    assert broker.calls == []


def test_an_account_change_invalidates_the_confirmation(tmp_path) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    client = env.client(trader=True)
    token = _confirm(client)["token"]
    env.fake.server = "Exness-MT5Real7"  # a different account than the one confirmed
    status, refused, _ = client.post(f"{API}/submit", {"token": token, "confirm": True})
    assert status == 409 and refused["error"] == "CONFIRMATION_INVALIDATED"
    assert broker.calls == []


def test_an_equity_drift_alone_does_not_void_a_still_approved_order(tmp_path) -> None:
    """Floating results move equity continuously; the fresh Risk Engine check on the new
    equity decides, not an exact match."""
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    client = env.client(trader=True)
    token = _confirm(client)["token"]
    env.fake.account.update(profit=-10.0, equity=99990.0, margin_free=99990.0)
    status, outcome, _ = client.post(f"{API}/submit", {"token": token, "confirm": True})
    assert status == 200 and outcome["outcome"] == "FILLED", outcome
    assert broker.calls.count("send") == 1


def test_a_lost_approval_invalidates_the_confirmation(tmp_path) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    client = env.client(trader=True)
    token = _confirm(client)["token"]
    env.fake.tick_age_seconds = 60  # stale quote: the Risk Engine no longer approves
    status, refused, _ = client.post(f"{API}/submit", {"token": token, "confirm": True})
    assert status == 409 and refused["error"] == "CONFIRMATION_INVALIDATED"
    assert broker.calls == []


def test_an_expired_confirmation_is_refused(tmp_path) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    client = env.client(trader=True)
    token = _confirm(client)["token"]
    env.clock.advance(seconds=DECIDED.confirmation_ttl_seconds + 1)
    status, refused, _ = client.post(f"{API}/submit", {"token": token, "confirm": True})
    assert status == 409 and refused["error"] in ("CONFIRMATION_EXPIRED", "CONFIRMATION_UNKNOWN")
    assert broker.calls == []


def test_another_users_confirmation_is_refused(tmp_path) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    admin = env.client()
    # Both accounts hold the permission: the refusal comes from the confirmation binding alone.
    env.auth.set_manual_execution(env.admin_user, env.admin_user.id, True, "test grant")
    token = _confirm(admin)["token"]
    trader = env.client(trader=True)
    status, refused, _ = trader.post(f"{API}/submit", {"token": token, "confirm": True})
    assert status == 409 and refused["error"] == "CONFIRMATION_UNKNOWN"
    assert broker.calls == []


def test_emergency_stop_and_lost_connection_block_before_anything_is_written(tmp_path) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    client = env.client(trader=True)
    token = _confirm(client)["token"]
    with env.workspace.store.transaction() as conn:
        conn.execute("UPDATE control_state SET emergency_stop = 1")
    _, outcome, _ = client.post(f"{API}/submit", {"token": token, "confirm": True})
    assert outcome["outcome"] == "NOT_SENT"
    assert "EMERGENCY_STOP" in {b["code"] for b in outcome["blockers"]}
    with env.workspace.store.transaction() as conn:
        conn.execute("UPDATE control_state SET emergency_stop = 0")
    env.connected = False
    token = _confirm(client)["token"]
    _, outcome, _ = client.post(f"{API}/submit", {"token": token, "confirm": True})
    assert "CONNECTION_UNAVAILABLE" in {b["code"] for b in outcome["blockers"]}
    assert broker.calls == []
    assert not env.workspace.manual.gateway.ledger.path.exists()


def test_manual_trading_works_with_autonomy_off(tmp_path) -> None:
    broker = SimBroker()
    env = _env(tmp_path, broker=broker)
    env.app.preferences.update(operating_mode="manual", autonomous_execution_enabled=False)
    client = env.client(trader=True)
    token = _confirm(client)["token"]
    _, outcome, _ = client.post(f"{API}/submit", {"token": token, "confirm": True})
    assert outcome["outcome"] == "FILLED"
    assert env.app.preferences["autonomous_execution_enabled"] is False  # untouched


# ---------------------------------------------------------------- gateway: idempotency, uncertainty
ORDER = BrokerOrder(
    request_id="a" * 32,
    broker_symbol="EURUSDc",
    side="buy",
    volume=0.5,
    stop_loss=STOP,
    take_profit=TARGET,
    expected_price=1.23798,
    deviation_points=10,
    point=0.00001,
)


def _gateway(tmp_path, broker):
    return BrokerGateway(
        ledger=ManualOrderLedger(tmp_path / "g.sqlite3"),
        adapter=broker,
        activated=True,  # TEST ONLY
        account_identity_confirmed=True,  # TEST ONLY
    )


def _auth(order=ORDER):
    return issue_authorisation(
        user_id="u1",
        order=order,
        fingerprint="sha256:x",
        risk_status="APPROVED_FOR_MANUAL_REVIEW",
        permission_grant_seq=1,
    )


def _submit(gateway, auth=None):
    return gateway.submit(auth or _auth(), emergency_stop=False, connection_ok=True)


def test_a_duplicate_request_never_reaches_the_broker_again(tmp_path) -> None:
    broker = SimBroker()
    gateway = _gateway(tmp_path, broker)
    assert _submit(gateway)["outcome"] == "FILLED"
    again = _submit(gateway)
    assert again["outcome"] == "DUPLICATE" and again["sent_to_broker"] is False
    assert broker.calls.count("send") == 1


def test_concurrent_submissions_of_one_request_send_once(tmp_path) -> None:
    broker = SimBroker()
    gateway = _gateway(tmp_path, broker)
    outcomes = []
    threads = [
        threading.Thread(target=lambda: outcomes.append(_submit(gateway)["outcome"]))
        for _ in range(8)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(outcomes) == ["DUPLICATE"] * 7 + ["FILLED"]
    assert broker.calls.count("send") == 1


def test_simultaneous_requests_while_an_order_is_uncertain(tmp_path) -> None:
    """Self-exclusion under concurrency (final verification, 2026-12-10): with one order's
    outcome unknown, simultaneous repeats of THAT request are answered DUPLICATE (its own record
    never blocks it, and it is never resent), while every simultaneous NEW request is blocked by
    the unresolved order before the ledger. The shared ledger connection stays consistent."""
    from dataclasses import replace

    broker = SimBroker(send=TimeoutError("no answer"))
    gateway = _gateway(tmp_path, broker)
    assert _submit(gateway)["outcome"] == "UNCERTAIN"
    others = [_auth(replace(ORDER, request_id=c * 32)) for c in "bcd"]
    jobs = [("own", None)] * 4 + [("new", a) for a in others for _ in range(2)]
    results: list[tuple[str, dict]] = []
    lock = threading.Lock()
    start = threading.Barrier(len(jobs))

    def run(kind, auth):
        start.wait()
        out = _submit(gateway, auth)
        with lock:
            results.append((kind, out))

    threads = [threading.Thread(target=run, args=job) for job in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    own = [o["outcome"] for k, o in results if k == "own"]
    new = [o for k, o in results if k == "new"]
    assert own == ["DUPLICATE"] * 4
    assert [o["outcome"] for o in new] == ["NOT_SENT"] * 6
    assert all(any(b["code"] == "UNRESOLVED_ORDERS" for b in o["blockers"]) for o in new)
    assert broker.calls.count("send") == 1  # only the first, uncertain attempt
    assert gateway.unresolved_count() == 1
    assert all(gateway.ledger.get(c * 32) is None for c in "bcd")  # nothing written


def test_a_timeout_is_reconciled_and_never_resent(tmp_path) -> None:
    broker = SimBroker(send=TimeoutError("no answer"))
    gateway = _gateway(tmp_path, broker)
    first = _submit(gateway)
    assert first["outcome"] == "UNCERTAIN" and first["sent_to_broker"] == "unknown"
    assert broker.calls == ["preflight", "send", "find"]
    assert "will not be sent again" in first["reasons"][0]
    # later the broker shows the deal: reconciliation records it; still exactly one send
    broker.answers["find"] = ReconcileResult(
        "filled", order=11, deal=22, position=33, price=1.23801, volume=0.5
    )
    second = gateway.reconcile(ORDER)
    assert second["outcome"] == "FILLED" and second["order"]["fill_price"] == 1.23801
    assert broker.calls.count("send") == 1
    assert _submit(gateway)["outcome"] == "DUPLICATE"


@pytest.mark.parametrize(
    "answer",
    [SendResult("unknown", 10012, "Request timeout"), SendResult("unknown", None, "nothing")],
)
def test_an_unrecognised_answer_is_reconciled(tmp_path, answer) -> None:
    broker = SimBroker(
        send=answer,
        find=ReconcileResult("filled", order=1, deal=2, position=3, price=1.23798, volume=0.5),
    )
    outcome = _submit(_gateway(tmp_path, broker))
    assert outcome["outcome"] == "FILLED" and broker.calls.count("send") == 1


def test_a_broker_rejection_is_recorded_and_not_retried(tmp_path) -> None:
    broker = SimBroker(send=SendResult("rejected", 10019, "No money"))
    outcome = _submit(_gateway(tmp_path, broker))
    assert outcome["outcome"] == "REJECTED_BY_BROKER" and "No money" in outcome["reasons"][0]
    assert broker.calls == ["preflight", "send"]


@pytest.mark.parametrize(
    "answer", [PreflightResult(False, 10019, "No money"), ConnectionError("down")]
)
def test_a_failed_preflight_sends_nothing(tmp_path, answer) -> None:
    broker = SimBroker(preflight=answer)
    outcome = _submit(_gateway(tmp_path, broker))
    assert outcome["outcome"] == "NOT_SENT" and broker.calls == ["preflight"]


def test_a_partial_fill_is_recorded_as_partial(tmp_path) -> None:
    broker = SimBroker(
        send=SendResult("partial", 10010, "partial", order=1, deal=2, position=3,
                        price=1.23798, volume=0.2)
    )  # fmt: skip
    outcome = _submit(_gateway(tmp_path, broker))
    assert outcome["outcome"] == "PARTIALLY_FILLED"
    assert outcome["order"]["filled_volume"] == 0.2


@pytest.mark.parametrize(
    "position", [{"ticket": 33, "sl": 0.0, "tp": TARGET}, None, ValueError("read failed")]
)
def test_missing_stop_loss_protection_is_flagged_not_hidden(tmp_path, position) -> None:
    broker = SimBroker(position=position)
    outcome = _submit(_gateway(tmp_path, broker))
    assert outcome["outcome"] == "FILLED"
    assert outcome["protection"]["status"] != "verified"
    assert any(r.startswith("ALERT:") for r in outcome["reasons"])


def test_a_restart_resolves_interrupted_orders_without_resending(tmp_path) -> None:
    ledger = ManualOrderLedger(tmp_path / "r.sqlite3")
    for rid, state in (("p" * 32, None), ("s" * 32, "SENT")):
        ledger.begin(
            request_id=rid,
            user_id="u1",
            broker_symbol="EURUSDc",
            order={"side": "buy", "volume": 0.5, "stop_loss": STOP, "take_profit": TARGET},
            fingerprint="sha256:x",
        )
        if state:
            ledger.transition(rid, state)
    broker = SimBroker()
    gateway = BrokerGateway(
        ledger=ledger, adapter=broker, activated=True, account_identity_confirmed=True
    )
    gateway.resume()
    assert ledger.get("p" * 32)["state"] == "NOT_SENT"
    assert ledger.get("s" * 32)["state"] == "UNCERTAIN"
    assert "send" not in broker.calls and broker.calls == ["find"]


def test_a_forged_authorisation_is_refused_before_the_ledger(tmp_path) -> None:
    broker = SimBroker()
    gateway = _gateway(tmp_path, broker)
    forged = ManualAuthorisation(
        user_id="u1", order=ORDER, fingerprint="x", risk_status="APPROVED_FOR_MANUAL_REVIEW"
    )
    assert _submit(gateway, forged)["outcome"] == "NOT_SENT"
    unapproved = issue_authorisation(
        user_id="u1",
        order=ORDER,
        fingerprint="x",
        risk_status="UNVERIFIED",
        permission_grant_seq=1,
    )
    assert _submit(gateway, unapproved)["outcome"] == "NOT_SENT"
    assert broker.calls == [] and not gateway.ledger.opened


def test_the_ledger_is_append_only(tmp_path) -> None:
    gateway = _gateway(tmp_path, SimBroker())
    _submit(gateway)
    conn = sqlite3.connect(gateway.ledger.path)
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM manual_orders")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE manual_order_events SET state = 'X'")
    conn.close()
