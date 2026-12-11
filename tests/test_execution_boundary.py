"""Execution boundary (manual real-account trading, Milestone A, 2026-12-10; revised the same
day to hold the real MT5 submission adapter back pending the separate execution-path approval).

The original guarantee -- no broker order function anywhere in the source -- still holds
(``test_operating_modes``, ``test_risk_engine``). These checks add the boundary of the new
manual pathway:

1. no module calls, names or wraps the broker's order functions;
2. nothing in the application implements the broker side of the gateway contract (only test
   simulators do), and nothing imports a broker execution adapter;
3. only the broker gateway calls an adapter's ``preflight``/``send``, and only inside
   ``BrokerGateway._send``;
4. real-account submission is not activated and cannot be activated by assignment anywhere;
   every production ``BrokerGateway`` is constructed with no adapter, not activated and with
   an unconfirmed account identity, and the gateway has no method that changes those later;
5. the composed workspace wires none of them and creates no ledger file;
6. the existing agent/plan boundary is unchanged.
"""

from __future__ import annotations

import ast
from pathlib import Path

from workspace_fixtures import Env

import johanna
from johanna.domain.execution import DisabledExecutionService
from johanna.execution import broker_gateway
from johanna.execution.broker_gateway import MANUAL_SUBMISSION_ACTIVATED, BrokerGateway
from johanna.risk.autonomy import decide_execution

SRC = Path(johanna.__file__).resolve().parent
GATEWAY = "execution/broker_gateway.py"
ORDER_FUNCTIONS = ("order_send", "order_check")
NEVER = ("positions_close", "order_modify", "order_delete", "Close(", "order_calc_close")


def _sources():
    for path in sorted(SRC.rglob("*.py")):
        yield path.relative_to(SRC).as_posix(), path.read_text(encoding="utf-8")


def test_no_module_contains_a_broker_order_function() -> None:
    for name, text in _sources():
        for word in ORDER_FUNCTIONS + NEVER:
            assert word not in text, (word, name)


def test_nothing_in_the_application_implements_the_broker_adapter() -> None:
    """A class with both ``preflight`` and ``send`` methods would be a broker adapter. The only
    such definition allowed is the ``BrokerExecutionAdapter`` protocol itself."""
    implementers = []
    for name, text in _sources():
        for cls in (n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.ClassDef)):
            methods = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
            if {"preflight", "send"} <= methods:
                implementers.append((name, cls.name))
    assert implementers == [(GATEWAY, "BrokerExecutionAdapter")]


def test_no_module_imports_a_broker_execution_adapter() -> None:
    importers = []
    for name, text in _sources():
        for node in ast.walk(ast.parse(text)):
            module = None
            if isinstance(node, ast.ImportFrom):
                module = node.module or ""
            elif isinstance(node, ast.Import):
                module = " ".join(a.name for a in node.names)
            if module and "execution" in module and "adapter" in module:
                importers.append(name)
    assert importers == []
    assert not (SRC / "integrations" / "adapters" / "mt5_execution.py").exists()


def test_only_the_gateway_calls_adapter_send_or_preflight() -> None:
    offenders = []
    for name, text in _sources():
        for node in ast.walk(ast.parse(text)):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("send", "preflight")
                and isinstance(node.func.value, ast.Attribute)
                and node.func.value.attr == "adapter"
            ):
                offenders.append(name)
    assert offenders and set(offenders) == {GATEWAY}
    tree = ast.parse((SRC / GATEWAY).read_text(encoding="utf-8"))
    owners = set()
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
        for method in (n for n in cls.body if isinstance(n, ast.FunctionDef)):
            for node in ast.walk(method):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("send", "preflight")
                ):
                    owners.add((cls.name, method.name))
    assert owners == {("BrokerGateway", "_send")}


def test_only_the_gateway_changes_or_closes_positions() -> None:
    """2026-12-10: position management. Only ``_PositionActions._change`` (part of the broker
    gateway) calls an adapter's ``modify_protection``/``close_position``; nothing else in the
    application names a position-changing broker call."""
    owners = set()
    for name, text in _sources():
        for node in ast.walk(ast.parse(text)):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("modify_protection", "close_position")
            ):
                owners.add(name)
    assert owners == {GATEWAY}
    tree = ast.parse((SRC / GATEWAY).read_text(encoding="utf-8"))
    methods = set()
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
        for method in (n for n in cls.body if isinstance(n, ast.FunctionDef)):
            for node in ast.walk(method):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("modify_protection", "close_position")
                ):
                    methods.add((cls.name, method.name))
    assert methods == {("_PositionActions", "_change")}
    # every position change passes the same blockers (activation, identity, stop, connection)
    gateway_text = (SRC / GATEWAY).read_text(encoding="utf-8")
    change = gateway_text[gateway_text.index("def change_position") :]
    change = change[: change.index("def _change")]
    assert "self.blockers(" in change and "_action_ok(" in change


def test_submission_is_not_activated_and_cannot_be_assigned() -> None:
    assert MANUAL_SUBMISSION_ACTIVATED is False
    assert BrokerGateway.__init__.__defaults__ is None  # keyword-only
    defaults = BrokerGateway.__init__.__kwdefaults__
    assert defaults["activated"] is False and defaults["adapter"] is None
    assert defaults["account_identity_confirmed"] is False
    for name, text in _sources():
        for node in ast.walk(ast.parse(text)):
            targets = []
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, ast.AnnAssign | ast.AugAssign):
                targets = [node.target]
            for target in targets:
                label = target.id if isinstance(target, ast.Name) else getattr(target, "attr", "")
                if label == "MANUAL_SUBMISSION_ACTIVATED":
                    assert name == GATEWAY, f"MANUAL_SUBMISSION_ACTIVATED assigned in {name}"
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "setattr":
                literal = [a for a in node.args if isinstance(a, ast.Constant)]
                assert all(a.value != "MANUAL_SUBMISSION_ACTIVATED" for a in literal), name


def test_every_production_gateway_is_built_unarmed() -> None:
    constructions = []
    for name, text in _sources():
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "BrokerGateway":
                kwargs = {k.arg: k.value for k in node.keywords}
                constructions.append(name)
                assert not node.args and None not in kwargs, name  # keyword-only, no **splat
                adapter = kwargs.get("adapter")
                assert adapter is None or (
                    isinstance(adapter, ast.Constant) and adapter.value is None
                ), name
                activated = kwargs.get("activated")
                assert (
                    activated is None
                    or getattr(activated, "id", None) == ("MANUAL_SUBMISSION_ACTIVATED")
                    or (isinstance(activated, ast.Constant) and activated.value is False)
                ), name
                identity = kwargs.get("account_identity_confirmed")
                assert identity is None or (
                    isinstance(identity, ast.Constant) and identity.value is False
                ), name
    assert constructions == ["backend/workspace_api.py"]


def test_the_gateway_cannot_be_armed_after_construction() -> None:
    tree = ast.parse((SRC / GATEWAY).read_text(encoding="utf-8"))
    gateway = next(
        n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "BrokerGateway"
    )
    armed = {"adapter", "activated", "account_identity_confirmed"}
    for method in (n for n in gateway.body if isinstance(n, ast.FunctionDef)):
        assert not method.decorator_list or method.name != "__init__"
        for node in ast.walk(method):
            targets = (
                node.targets
                if isinstance(node, ast.Assign)
                else ([node.target] if isinstance(node, ast.AnnAssign | ast.AugAssign) else [])
            )
            for target in targets:
                if isinstance(target, ast.Attribute) and target.attr in armed:
                    assert method.name == "__init__", (method.name, target.attr)
    # Nothing outside the gateway assigns those attributes on any object.
    for name, text in _sources():
        if name == GATEWAY:
            continue
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Attribute) and target.attr in (
                        "activated",
                        "account_identity_confirmed",
                    ):
                        raise AssertionError((name, target.attr))


def test_composed_workspace_wires_no_adapter_and_no_activation(tmp_path) -> None:
    env = Env(tmp_path)
    gateway = env.workspace.manual.gateway
    assert isinstance(gateway, BrokerGateway)
    assert gateway.adapter is None
    assert gateway.activated is False
    assert gateway.account_identity_confirmed is False
    assert gateway.ledger.opened is False and not gateway.ledger.path.exists()
    blockers = {b["code"] for b in gateway.blockers(emergency_stop=False, connection_ok=True)}
    assert {"NOT_ACTIVATED", "NO_BROKER_CONNECTION", "ACCOUNT_IDENTITY_UNCONFIRMED"} <= blockers


def test_agent_and_plan_boundary_still_refuses_everything() -> None:
    service = DisabledExecutionService()
    assert service.refuses_all_orders is True and service.status()["enabled"] is False
    assert decide_execution().permitted is False
    assert broker_gateway.ManualAuthorisation.__dataclass_fields__["origin"].default == "manual"
