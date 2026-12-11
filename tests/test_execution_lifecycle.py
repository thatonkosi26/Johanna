"""Order lifecycle, position actions, reconciliation and recovery (Risk Engine programme,
2026-12-10). Simulated brokers only; every "activated" gateway here is built by the test.

- Status model: each ledger state maps to one lifecycle status; invalid transitions refuse.
- Unresolved broker outcomes block every new submission (true exposure unknown).
- Position actions (tighten protection, full close) are ledgered first, never resent, and
  confirmed only from the broker's position afterwards.
- Reconciliation: a vanished position needs reconciliation unless the broker confirms the close;
  an uncertain order is resolved only with fresh broker evidence, by the owner.
- Execution quality is recorded with each fill; production wiring can do none of this.
"""

from __future__ import annotations

import json
import sqlite3

import pytest
from test_manual_execution import ORDER, SimBroker, _auth, _gateway, _submit
from workspace_fixtures import Env

from johanna.execution.broker_gateway import (
    PositionRequest,
    SendResult,
    issue_position_authorisation,
)
from johanna.execution.lifecycle import (
    LEDGER_STATUS,
    LEDGER_TRANSITIONS,
    STATUSES,
    describe,
    risk_status,
)
from johanna.execution.manual_orders import LedgerError, ManualOrderLedger


class PositionBroker(SimBroker):
    """SimBroker with position management, a position list and closed-position history."""

    def __init__(self, **answers) -> None:
        super().__init__(**answers)
        self.answers.setdefault("modify_protection", SendResult("done", 10009, "Done"))
        self.answers.setdefault("close_position", SendResult("filled", 10009, "Done"))
        self.answers.setdefault("open_tickets", [33])
        self.answers.setdefault("closed", None)
        self.changes: list[tuple] = []

    def modify_protection(self, ticket, stop_loss, take_profit):
        self.changes.append(("modify", ticket, stop_loss, take_profit))
        return self._answer("modify_protection")

    def close_position(self, ticket, volume, deviation_points):
        self.changes.append(("close", ticket, volume, deviation_points))
        return self._answer("close_position")

    def open_tickets(self):
        return self._answer("open_tickets")

    def closed(self, ticket):
        return self._answer("closed")


def change(gateway, action="modify", rid="act0000000000000001", **kwargs):
    request = PositionRequest(
        request_id=rid, action=action, position_ticket=33, broker_symbol="EURUSDc",
        side="buy", volume=0.5, stop_loss=kwargs.get("sl", 1.23500),
        take_profit=kwargs.get("tp", 1.24600), deviation_points=10,
    )  # fmt: skip
    auth = issue_position_authorisation(user_id="u1", request=request, permission_grant_seq=1)
    return gateway.change_position(auth, emergency_stop=False, connection_ok=True)


# ====================================================================== status model
def test_every_ledger_state_has_one_status_and_a_meaning() -> None:
    assert set(LEDGER_STATUS) == set(LEDGER_TRANSITIONS)
    for state, status in LEDGER_STATUS.items():
        assert status in STATUSES, state
    names = {d["status"] for d in describe()}
    assert {
        "REJECTED", "BLOCKED", "REQUIRES_REVIEW", "APPROVED_FOR_MANUAL_REVIEW",
        "APPROVED_FOR_CONFIRMATION", "SUBMISSION_PENDING", "SUBMITTED", "PARTIALLY_FILLED",
        "FILLED", "REJECTED_BY_BROKER", "UNCERTAIN", "RECONCILIATION_REQUIRED", "CLOSED",
    } <= names  # fmt: skip
    assert "does not mean it can be submitted" in STATUSES["APPROVED_FOR_MANUAL_REVIEW"]


def test_risk_verdicts_map_without_changing_their_meaning() -> None:
    assert risk_status({"status": "APPROVED_FOR_MANUAL_REVIEW"}) == "APPROVED_FOR_MANUAL_REVIEW"
    assert risk_status({"status": "UNVERIFIED"}) == "BLOCKED"
    assert risk_status(None) == "BLOCKED"
    only_volume = {
        "status": "REJECTED",
        "unverified": [],
        "rejection_reasons": [{"area": "manual", "id": "permitted_volume"}],
    }
    assert risk_status(only_volume) == "REQUIRES_REVIEW"  # fmt: skip
    other = {**only_volume, "rejection_reasons": [{"area": "costs", "id": "net"}]}
    assert risk_status(other) == "REJECTED"


def test_invalid_ledger_transitions_are_refused(tmp_path) -> None:
    ledger = ManualOrderLedger(tmp_path / "l.sqlite3")
    ledger.begin(
        request_id="r" * 20,
        user_id="u",
        broker_symbol="EURUSDc",
        order={"side": "buy", "volume": 0.1, "stop_loss": 1.0},
        fingerprint="f",
    )
    with pytest.raises(LedgerError):
        ledger.transition("r" * 20, "FILLED")  # PENDING -> FILLED skips SENT  # fmt: skip
    ledger.transition("r" * 20, "SENT")
    ledger.transition("r" * 20, "REJECTED_BY_BROKER")
    with pytest.raises(LedgerError):
        ledger.transition("r" * 20, "SENT")  # terminal


def test_ledger_reads_during_writes_never_misuse_the_shared_connection(tmp_path) -> None:
    """The ledger shares one sqlite connection between threads. Reads hold the ledger lock like
    writes do; unserialised reads during a write raised sqlite3.InterfaceError, which made the
    gateway's unresolved-order check fail closed (NOT_SENT) for a merely concurrent duplicate
    (found 2026-12-10). A read never raises and never sees a half-written record."""
    import threading

    ledger = ManualOrderLedger(tmp_path / "c.sqlite3")
    errors: list[str] = []
    done = threading.Event()

    def write() -> None:
        try:
            for i in range(150):
                rid = f"req{i:017d}"
                ledger.begin(
                    request_id=rid,
                    user_id="u",
                    broker_symbol="EURUSDc",
                    order={"side": "buy", "volume": 0.1, "stop_loss": 1.0},
                    fingerprint="f",
                )
                ledger.transition(rid, "SENT")
                ledger.transition(rid, "REJECTED_BY_BROKER")
        except Exception as exc:  # noqa: BLE001 - collected and asserted below
            errors.append(f"write: {type(exc).__name__}: {exc}")
        finally:
            done.set()

    def read() -> None:
        while not done.is_set():
            try:
                for row in ledger.unresolved():
                    assert row["request_id"].startswith("req")
                ledger.recent(limit=5)
                ledger.unresolved_actions()
            except Exception as exc:  # noqa: BLE001 - collected and asserted below
                errors.append(f"read: {type(exc).__name__}: {exc}")
                return

    threads = [threading.Thread(target=write)] + [threading.Thread(target=read) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert ledger.unresolved() == [] and len(ledger.recent(limit=500)) == 150


# ====================================================================== unresolved blocks
def test_an_uncertain_order_blocks_every_new_submission(tmp_path) -> None:
    broker = PositionBroker(send=TimeoutError("no answer"))
    gateway = _gateway(tmp_path, broker)
    assert _submit(gateway)["outcome"] == "UNCERTAIN"
    from dataclasses import replace

    second = _auth(replace(ORDER, request_id="b" * 32))
    out = gateway.submit(second, emergency_stop=False, connection_ok=True)
    assert out["outcome"] == "NOT_SENT"
    assert "UNRESOLVED_ORDERS" in {b["code"] for b in out["blockers"]}
    assert broker.calls.count("send") == 1


# ====================================================================== execution quality
def test_fill_records_slippage_deviation_and_filled_share(tmp_path) -> None:
    broker = PositionBroker(
        send=SendResult(
            "filled", 10009, "Done", order=11, deal=22, position=33, price=1.23820, volume=0.5
        )
    )
    out = _submit(_gateway(tmp_path, broker))  # fmt: skip
    quality = out["execution_quality"]
    expected = round((1.23820 - ORDER.expected_price) / ORDER.point, 1)
    assert expected > ORDER.deviation_points
    assert quality["slippage_points"] == expected and quality["within_deviation"] is False
    assert quality["filled_share"] == 1.0
    assert any("beyond the accepted" in r for r in out["reasons"])
    detail = json.loads(_gateway(tmp_path, broker).ledger.get(ORDER.request_id)["detail"])
    assert detail["execution_quality"]["slippage_points"] == expected


# ====================================================================== position actions
def test_a_modification_is_done_only_when_the_broker_shows_the_new_levels(tmp_path) -> None:
    broker = PositionBroker(position={"ticket": 33, "sl": 1.23500, "tp": 1.24600})
    gateway = _gateway(tmp_path, broker)
    out = change(gateway)
    assert out["outcome"] == "DONE" and broker.changes[0][0] == "modify"
    stale = PositionBroker(position={"ticket": 33, "sl": 1.23432, "tp": 1.24600})
    out = change(_gateway(tmp_path / "b", stale))
    assert out["outcome"] == "RECONCILIATION_REQUIRED"


def test_a_position_action_is_never_resent(tmp_path) -> None:
    broker = PositionBroker(modify_protection=TimeoutError(), position=None)
    gateway = _gateway(tmp_path, broker)
    first = change(gateway)
    assert first["outcome"] in ("UNCERTAIN", "RECONCILIATION_REQUIRED")
    again = change(gateway)  # the same request: blocked (unresolved) and never sent again
    assert again["outcome"] == "NOT_SENT"
    assert "UNRESOLVED_ORDERS" in {b["code"] for b in again["blockers"]}
    assert [c[0] for c in broker.changes] == ["modify"]


def test_a_close_is_confirmed_only_when_the_position_is_gone(tmp_path) -> None:
    broker = PositionBroker()
    gateway = _gateway(tmp_path, broker)
    assert _submit(gateway)["outcome"] == "FILLED"
    broker.answers["position"] = None  # the broker no longer shows it
    out = change(gateway, action="close", rid="close00000000000001")
    assert out["outcome"] == "DONE"
    assert gateway.ledger.get(ORDER.request_id)["state"] == "CLOSED"
    still = PositionBroker(position={"ticket": 33, "volume": 0.5, "sl": 1.2, "tp": 1.3})
    out = change(_gateway(tmp_path / "c", still), action="close", rid="close00000000000002")
    assert out["outcome"] == "RECONCILIATION_REQUIRED"


def test_a_broker_refusal_is_recorded_and_not_retried(tmp_path) -> None:
    broker = PositionBroker(modify_protection=SendResult("rejected", 10016, "Invalid stops"))
    out = change(_gateway(tmp_path, broker))
    assert out["outcome"] == "REJECTED_BY_BROKER" and len(broker.changes) == 1


def test_a_forged_position_authorisation_is_refused(tmp_path) -> None:
    from johanna.execution.broker_gateway import PositionAuthorisation

    broker = PositionBroker()
    gateway = _gateway(tmp_path, broker)
    request = PositionRequest(request_id="f" * 20, action="close", position_ticket=33,
                              broker_symbol="EURUSDc", side="buy", volume=0.5)  # fmt: skip
    forged = PositionAuthorisation(user_id="u1", request=request, permission_grant_seq=1)
    assert gateway.change_position(forged, emergency_stop=False,
                                   connection_ok=True)["outcome"] == "NOT_SENT"  # fmt: skip
    no_grant = issue_position_authorisation(user_id="u", request=request,
                                            permission_grant_seq=None)  # fmt: skip
    assert gateway.change_position(no_grant, emergency_stop=False,
                                   connection_ok=True)["outcome"] == "NOT_SENT"  # fmt: skip
    assert broker.changes == [] and not gateway.ledger.opened


# ====================================================================== reconciliation
def test_a_vanished_position_requires_reconciliation_unless_the_close_is_confirmed(tmp_path):
    broker = PositionBroker()
    gateway = _gateway(tmp_path, broker)
    assert _submit(gateway)["outcome"] == "FILLED"
    broker.answers["open_tickets"] = []
    result = gateway.reconcile_positions()
    assert result["changes"] == [{"request_id": ORDER.request_id,
                                  "state": "RECONCILIATION_REQUIRED"}]  # fmt: skip
    assert gateway.unresolved_count() == 1  # blocks new submissions
    broker.answers["closed"] = {"reason": "stop-loss", "price": 1.23432}
    result = gateway.reconcile_positions()
    assert result["changes"][0]["state"] == "CLOSED"
    assert gateway.unresolved_count() == 0


def test_an_unreadable_position_list_changes_nothing(tmp_path) -> None:
    broker = PositionBroker(open_tickets=RuntimeError("disconnected"))
    gateway = _gateway(tmp_path, broker)
    _submit(gateway)
    assert gateway.reconcile_positions()["status"] == "unavailable"
    assert gateway.ledger.get(ORDER.request_id)["state"] == "FILLED"


def test_an_uncertain_order_is_resolved_only_with_fresh_broker_evidence(tmp_path) -> None:
    broker = PositionBroker(send=TimeoutError(), find=RuntimeError("down"))
    gateway = _gateway(tmp_path, broker)
    assert _submit(gateway)["outcome"] == "UNCERTAIN"
    rid = ORDER.request_id
    refused = gateway.resolve_not_executed(rid, actor="owner", reason="checked MT5 history")
    assert refused["outcome"] == "REFUSED"  # the broker could not be asked
    from johanna.execution.broker_gateway import ReconcileResult

    broker.answers["find"] = ReconcileResult("filled", position=33, price=1.238, volume=0.5)
    assert (
        gateway.resolve_not_executed(rid, actor="owner", reason="checked MT5 history")["outcome"]
        == "REFUSED"
    )  # it executed: reconcile instead
    broker.answers["find"] = ReconcileResult("not_found")
    assert gateway.resolve_not_executed(rid, actor="owner", reason="short")["outcome"] == "REFUSED"
    done = gateway.resolve_not_executed(rid, actor="owner", reason="checked MT5 history")
    assert done["outcome"] == "NOT_EXECUTED"
    assert "not_found" in gateway.ledger.events(rid)[-1]["detail"]


def test_restart_recovery_reconciles_and_never_resends(tmp_path) -> None:
    broker = PositionBroker(send=TimeoutError())
    gateway = _gateway(tmp_path, broker)
    _submit(gateway)
    gateway.ledger.close()
    from johanna.execution.broker_gateway import ReconcileResult

    broker.answers["find"] = ReconcileResult("filled", position=33, price=1.238, volume=0.5)
    restarted = _gateway(tmp_path, broker)
    outcomes = restarted.resume()
    assert [o["outcome"] for o in outcomes] == ["FILLED"]
    assert broker.calls.count("send") == 1


def test_position_action_ledger_is_append_only(tmp_path) -> None:
    gateway = _gateway(tmp_path, PositionBroker(position={"ticket": 33, "sl": 1.235,
                                                          "tp": 1.246}))  # fmt: skip
    change(gateway)
    with sqlite3.connect(gateway.ledger.path) as conn, pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE position_action_events SET state = 'X'")
    with sqlite3.connect(gateway.ledger.path) as conn, pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM position_actions")


# ====================================================================== service and API
def test_production_wiring_can_change_no_position(tmp_path) -> None:
    env = Env(tmp_path)
    admin = env.client()
    env.auth.set_manual_execution(env.admin_user, env.admin_user.id, True, "test grant")
    status, payload, _ = admin.post(
        "/api/workspace/manual/positions/validate",
        {"ref": "pos-x", "action": "close", "volume": 0.1},
    )
    assert status in (404, 409)  # no position source / not found  # fmt: skip
    status, payload, _ = admin.get("/api/workspace/manual/orders")
    assert status == 200 and payload["orders"] == [] and payload["unresolved"] == 0
    status, payload, _ = admin.post("/api/workspace/manual/reconcile", {})
    assert status == 200 and payload["positions"]["status"] == "unavailable"
    assert not env.workspace.manual.gateway.ledger.opened


def test_reconcile_and_resolve_are_owner_only(tmp_path) -> None:
    env = Env(tmp_path)
    trader = env.client(trader=True)
    assert trader.post("/api/workspace/manual/reconcile", {})[0] == 403
    assert trader.post(f"/api/workspace/manual/orders/{'a' * 32}/resolve",
                       {"reason": "checked"})[0] == 403  # fmt: skip
