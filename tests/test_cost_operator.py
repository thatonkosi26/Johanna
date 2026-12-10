"""M-7 operator tool (2026-12-10): record, inspect and approve cost evidence.

Real journal-backed registry and the real production gate; a fake account supplies the live
broker terms. Checks: owner only; recording is never approval; evidence class, source and date
travel with the record; approval needs the provenance acknowledged and the exact converted
value typed back; approvals expire after 30 days and renew by a new approval; nothing
unapproved reaches the gate; the catalogue never claims more than the evidence holds.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from test_journal_store import started

from johanna.backend.cost_operator import CATALOGUE, CostOperatorError, CostOperatorService
from johanna.persistence import journal_store as js
from johanna.risk.cost_evidence import broker_terms_fingerprint
from johanna.risk.cost_gate import ProductionCostGate
from johanna.risk.cost_policy import CostPolicyRegistry

SPECS = {
    "EURUSDc": {"digits": 5, "point": 0.00001, "currency_base": "EUR", "currency_profit": "USD"},
    "GBPUSDc": {"digits": 5, "point": 0.00001, "currency_base": "GBP", "currency_profit": "USD"},
    "USDJPYc": {"digits": 3, "point": 0.001, "currency_base": "USD", "currency_profit": "JPY"},
}
OWNER = SimpleNamespace(id="owner", role="ADMINISTRATOR", username="owner")
TRADER = SimpleNamespace(id="t", role="TRADER", username="trader")


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def _fields(symbol):
    s = SPECS[symbol]
    spec = {
        "contract_size": 1000,
        "digits": s["digits"],
        "point": s["point"],
        "tick_size": s["point"],
        "currency_base": s["currency_base"],
        "currency_profit": s["currency_profit"],
        "currency_margin": s["currency_base"],
        "execution_mode": "market",
    }
    return {k: {"value": v} for k, v in spec.items()}


class Account:
    def __init__(self, live=True) -> None:
        self.live = live

    def instruments(self):
        if not self.live:
            return {"status": "UNAVAILABLE", "instruments": []}
        return {
            "account_currency": {"value": "USC", "unit": {"kind": "cent"}},
            "instruments": [
                {"broker_symbol": s, "validation": "verified", "fields": _fields(s)} for s in SPECS
            ],
        }


@pytest.fixture
def env(tmp_path):
    clock = Clock()
    store = started(tmp_path, migrations=js.MIGRATIONS, clock=clock)
    registry = CostPolicyRegistry(store, clock=clock)
    audit: list[tuple[str, dict]] = []
    app = SimpleNamespace(cost_registry=registry, journal_store=store, account=Account())
    service = CostOperatorService(
        app, audit=lambda u, action, detail: audit.append((action, detail)), clock=clock
    )
    gate = ProductionCostGate(registry, ready=lambda: True)
    return SimpleNamespace(
        service=service, registry=registry, store=store, clock=clock, audit=audit, gate=gate,
        app=app,
    )  # fmt: skip


def template(topic):
    return dict(next(c for c in CATALOGUE if c["id"] == topic)["template"])


def _record(env, topic):
    out = env.service.record(OWNER, template(topic))
    return out["recorded"], next(
        r for r in env.service.view()["records"] if r["id"] == out["recorded"]
    )


def _approve(env, record, **change):
    body = {
        "decision": "APPROVED",
        "reason": "Reviewed the source and accepted it",
        "confirmed_value": record["confirm_value"],
        "acknowledge_provenance": True,
        **change,
    }
    return env.service.decide(OWNER, record["id"], body)


def _gate_kinds(env):
    terms, _ = env.gate.snapshot()
    return sorted(c.component for c in terms.components)


# ---------------------------------------------------------------- catalogue
def test_catalogue_states_real_status_and_never_claims_verification() -> None:
    by_id = {c["id"]: c for c in CATALOGUE}
    assert by_id["commission"]["class"] == "documented_claim"
    assert "not an official dated" in by_id["commission"]["status"]
    assert by_id["slippage"]["class"] == "assumption"
    assert "Provisional" in by_id["slippage"]["status"]
    assert "1.1 pips" in by_id["spread-owner"]["value"]
    assert "1.0 pip" in by_id["spread-session-1"]["value"]
    assert "2026-12-07 00:47" in by_id["spread-session-1"]["observed"]
    assert "21:58:56" in by_id["spread-snapshot"]["observed"]
    # only commission and slippage are recordable; spread and swap are live-only
    assert {c["id"] for c in CATALOGUE if "template" in c} == {"commission", "slippage"}
    assert all(c["class"] != "broker_document" for c in CATALOGUE)


# ---------------------------------------------------------------- permissions and recording
def test_traders_can_neither_record_nor_decide(env) -> None:
    with pytest.raises(CostOperatorError) as caught:
        env.service.record(TRADER, template("slippage"))
    assert caught.value.status == 403
    rid, _ = _record(env, "slippage")
    with pytest.raises(CostOperatorError) as caught:
        env.service.decide(TRADER, rid, {"decision": "APPROVED", "reason": "x" * 12})
    assert caught.value.status == 403


def test_recording_is_never_approval_and_keeps_class_source_and_date(env) -> None:
    rid, item = _record(env, "slippage")
    assert item["effective_state"] == "RECORDED" and item["recorded_status"] == "PROVISIONAL"
    assert item["evidence_class"] == "assumption"
    assert item["record"]["evidence_date"].startswith("2026-12-07")
    assert item["record"]["source_reference"].startswith("docs/CLAUDE_HANDOVER_2026-12-07")
    assert item["confirm_value"] == "15 points/side"
    assert item["missing_broker_terms"] == []  # live terms attached per instrument
    assert _gate_kinds(env) == []  # nothing reaches the Risk Engine
    assert env.audit[-1][0] == "COST_EVIDENCE_RECORDED"


def test_spread_swap_and_unknown_classes_are_refused(env) -> None:
    for kind in ("spread", "swap"):
        with pytest.raises(CostOperatorError, match="read live from MT5"):
            env.service.record(OWNER, {**template("slippage"), "kind": kind})
    with pytest.raises(CostOperatorError, match="evidence_class"):
        env.service.record(OWNER, {**template("slippage"), "evidence_class": "verified"})
    future = (env.clock.now + timedelta(days=1)).date().isoformat()
    with pytest.raises(CostOperatorError, match="future"):
        env.service.record(OWNER, {**template("slippage"), "evidence_date": future})


# ---------------------------------------------------------------- approval
def test_approval_needs_provenance_reason_and_the_exact_value(env) -> None:
    rid, item = _record(env, "commission")
    with pytest.raises(CostOperatorError, match="reviewed the evidence"):
        _approve(env, item, acknowledge_provenance=False)
    with pytest.raises(CostOperatorError, match="10 characters"):
        _approve(env, item, reason="ok")
    with pytest.raises(CostOperatorError, match="typed back"):
        _approve(env, item, confirmed_value="0")
    assert _gate_kinds(env) == []
    _approve(env, item)
    assert _gate_kinds(env) == ["commission"]
    view = next(r for r in env.service.view()["records"] if r["id"] == rid)
    assert view["effective_state"] == "APPROVED"
    assert view["expires_utc"].startswith("2027-01-09")
    # every request is audited before it can take effect (the refused "typed back" attempt too),
    # then the outcome; refused requests never become registry decisions
    assert [a for a, _ in env.audit] == [
        "COST_EVIDENCE_RECORD_REQUESTED",
        "COST_EVIDENCE_RECORDED",
        "COST_EVIDENCE_DECISION_REQUESTED",
        "COST_EVIDENCE_DECISION_REQUESTED",
        "COST_EVIDENCE_DECISION",
    ]


def test_approvals_expire_after_30_days_and_renew_with_a_new_approval(env) -> None:
    rid, item = _record(env, "slippage")
    _approve(env, item)
    env.clock.now += timedelta(days=31)
    view = next(r for r in env.service.view()["records"] if r["id"] == rid)
    assert view["effective_state"] == "EXPIRED"
    assert _gate_kinds(env) == []  # an expired approval supplies nothing (never zero)
    _approve(env, view, reason="Renewed after reviewing again")
    assert (
        next(r for r in env.service.view()["records"] if r["id"] == rid)["effective_state"]
        == "APPROVED"
    )
    assert _gate_kinds(env) == ["slippage"]


def test_rejected_or_invalidated_records_never_reach_the_gate(env) -> None:
    rid, item = _record(env, "slippage")
    _approve(env, item)
    env.service.decide(OWNER, rid, {"decision": "INVALIDATED", "reason": "No longer applies"})
    assert _gate_kinds(env) == []
    rid2, item2 = _record(env, "commission")
    env.service.decide(OWNER, rid2, {"decision": "REJECTED", "reason": "Not official enough"})
    with pytest.raises(CostOperatorError):
        _approve(env, next(r for r in env.service.view()["records"] if r["id"] == rid2))
    assert _gate_kinds(env) == []


def test_without_live_broker_terms_a_record_cannot_be_approved(env) -> None:
    env.app.account.live = False
    rid, item = _record(env, "slippage")
    assert item["missing_broker_terms"] == ["EURUSDc", "GBPUSDc", "USDJPYc"]
    with pytest.raises(CostOperatorError, match="broker-terms fingerprint"):
        _approve(env, item)
    assert _gate_kinds(env) == []


def test_an_unavailable_registry_refuses_writes_and_reports_itself(env) -> None:
    env.app.journal_store = SimpleNamespace(ready=False)
    assert env.service.view()["registry_status"] == "unavailable"
    with pytest.raises(CostOperatorError) as caught:
        env.service.record(OWNER, template("slippage"))
    assert caught.value.status == 503


def test_fingerprints_are_the_engines_own() -> None:
    fields = {k: v["value"] for k, v in _fields("EURUSDc").items()}
    assert broker_terms_fingerprint("EURUSDc", "USC", "cent", fields).startswith("sha256:")


def test_nothing_is_recorded_or_approved_when_the_audit_cannot_be_written(env) -> None:
    # 2026-12-10 review: the audit is written before the registry, so a failing audit trail
    # leaves no record and no approval behind (an approval is never in force unaudited).
    rid, item = _record(env, "slippage")
    healthy = env.service._audit

    def broken(user, action, detail):
        raise RuntimeError("audit store unavailable")

    env.service._audit = broken
    before = len(env.service.view()["records"])
    with pytest.raises(CostOperatorError, match="audit trail") as refused:
        env.service.record(OWNER, template("commission"))
    assert refused.value.status == 503
    assert len(env.service.view()["records"]) == before
    with pytest.raises(CostOperatorError, match="audit trail"):
        _approve(env, item)
    assert _gate_kinds(env) == []
    view = next(r for r in env.service.view()["records"] if r["id"] == rid)
    assert view["effective_state"] == "RECORDED"
    env.service._audit = healthy
    _approve(env, item)
    assert _gate_kinds(env) == ["slippage"]
