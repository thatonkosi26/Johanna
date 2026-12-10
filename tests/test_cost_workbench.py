"""DQ-A (approved 2026-12-08, option (a)): the cost-evidence operator workbench.

Temporary journals only. These tests cover the service, the temporary-store boundary, the
append-only persistence and audit chain, authorisation, validation, conflict, expiry,
fingerprint and synthetic handling, the HTTP API, and production isolation: a workbench
approval never reaches the production journal, registry, cost gate or a risk proposal.

Synthetic evidence values only (labelled); no MT5, no network, no production journal.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from test_journal_store import Acl

from johanna.backend.api import BackendAPI
from johanna.backend.application import JohannaApplication
from johanna.infrastructure.config import AppConfig, StorageConfig
from johanna.persistence.journal_store import MIGRATIONS, JournalStore
from johanna.persistence.replay_registry import inside_protected_data as replay_guard
from johanna.risk import cost_workbench as cw
from johanna.risk.cost_workbench import (
    PRODUCTION_WRITES_ENABLED,
    TOKEN_HEADER,
    BoundaryViolation,
    CostEvidenceWorkbench,
    WorkbenchError,
    assert_temporary,
)

FP_EUR = "sha256:" + "a" * 64
FP_GBP = "sha256:" + "b" * 64
FP_OTHER = "sha256:" + "c" * 64
EVIDENCE_AT = "2026-12-01T09:00:00Z"
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self, at: datetime = NOW) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at


def _factory(clock):
    """Temporary journals with the test suite's no-op ACL (the default ACL is exercised by
    the API tests through the application)."""
    return lambda directory: JournalStore(
        directory, clock=clock, migrations=MIGRATIONS, acl=Acl(), acl_check=Acl()
    )


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def wb(tmp_path, clock):
    bench = CostEvidenceWorkbench(
        protected_dirs=(tmp_path / "production-data",),
        clock=clock,
        store_factory=_factory(clock),
    )
    yield bench
    bench.shutdown()


@pytest.fixture
def session(wb):
    created = wb.create_session()
    return created["session_id"], created["token"]


def commission(**change) -> dict:
    body = {
        "component": "commission",
        "value": 0.035,
        "currency": "USD",
        "unit": "amount_per_lot",
        "basis": "per_side",
        "instruments": ["EURUSDc"],
        "source_reference": "workbench test document ref 1",
        "source_description": "commission per lot per side as stated",
        "evidence_date": EVIDENCE_AT,
        "effective_utc": EVIDENCE_AT,
        "lot_units": 1000,
        "broker_terms": {"EURUSDc": FP_EUR},
    }
    body.update(change)
    return {k: v for k, v in body.items() if v is not DROP}


def slippage(**change) -> dict:
    body = {
        "component": "slippage",
        "value": 1.5,
        "currency": None,
        "unit": "pips",
        "basis": "per_side",
        "instruments": ["EURUSDc"],
        "source_reference": "provisional research assumption ref",
        "source_description": "1.5 pips adverse per execution (provisional assumption)",
        "evidence_date": EVIDENCE_AT,
        "effective_utc": EVIDENCE_AT,
        "broker_terms": {"EURUSDc": FP_EUR},
    }
    body.update(change)
    return {k: v for k, v in body.items() if v is not DROP}


DROP = object()
TERMS = {"terms": {"EURUSDc": {"fingerprint": FP_EUR, "contract_size": 1000, "digits": 5}}}


def _record(wb, session, body=None, terms=TERMS) -> str:
    sid, token = session
    if terms is not None:
        wb.set_reference_terms(sid, token, terms)
    return wb.record_evidence(sid, token, body or commission())["record_id"]


def _item(wb, sid, record_id) -> dict:
    return next(r for r in wb.review(sid)["records"] if r["id"] == record_id)


def _approve(wb, session, record_id, value=None, reason="checked the source") -> dict:
    sid, token = session
    value = value if value is not None else _item(wb, sid, record_id)["confirmation"]
    return wb.decide(
        sid, token, record_id, {"decision": "APPROVED", "reason": reason, "confirmed_value": value}
    )


# ====================================================================== boundary
def test_production_writes_are_disabled_by_a_constant() -> None:
    assert PRODUCTION_WRITES_ENABLED is False
    bench = CostEvidenceWorkbench()
    assert bench.production_writes_enabled is False
    assert bench.status()["production_writes"] == "disabled"
    assert bench.status()["mode"] == "temporary_only"
    # no setting, argument or method can enable production writes
    assert not any(
        "production" in name and "enable" in name
        for name in vars(cw)
        if callable(getattr(cw, name))
    )


def test_session_stores_live_in_a_fresh_workbench_root_under_the_temp_directory(
    wb, session
) -> None:
    sid, _ = session
    store_dir = wb._session(sid).directory
    temp = Path(tempfile.gettempdir()).resolve()
    assert temp in store_dir.resolve().parents
    assert store_dir.parent.name.startswith(cw.TEMP_PREFIX)
    assert (store_dir / "trading_journal.sqlite3").exists() or any(store_dir.iterdir())


def test_the_root_is_created_lazily(tmp_path) -> None:
    bench = CostEvidenceWorkbench()
    assert bench._root is None  # nothing is created at backend start
    bench.status()
    assert bench._root is None


@pytest.mark.parametrize(
    "where",
    ["outside_temp", "protected_data", "production_dir", "contains_production", "root_itself"],
)
def test_assert_temporary_refuses_every_location_outside_the_boundary(tmp_path, where) -> None:
    root = Path(tempfile.mkdtemp(prefix=cw.TEMP_PREFIX))
    try:
        session = root / "session-x"
        protected: list[Path] = []
        if where == "outside_temp":
            root2 = cw.PROJECT / "src" / f"{cw.TEMP_PREFIX}x"
            with pytest.raises(BoundaryViolation) as exc:
                assert_temporary(root2 / "s", root2, protected)
            assert exc.value.code == "outside_temporary_directory"
            return
        if where == "protected_data":
            with pytest.raises(BoundaryViolation):
                assert_temporary(cw.PROJECT / "data" / "s", root, protected)
            assert cw.inside_protected_data(cw.PROJECT / "DATA" / "x")
            return
        if where == "production_dir":
            protected = [session]
        if where == "contains_production":
            protected = [session / "inner" / "journal"]
        if where == "root_itself":
            with pytest.raises(BoundaryViolation) as exc:
                assert_temporary(root, root, protected)
            assert exc.value.code == "outside_workbench_root"
            return
        with pytest.raises(BoundaryViolation) as exc:
            assert_temporary(session, root, protected)
        assert exc.value.code == "production_location"
    finally:
        root.rmdir()


def test_a_root_without_the_workbench_prefix_is_refused(tmp_path) -> None:
    with pytest.raises(BoundaryViolation) as exc:
        assert_temporary(tmp_path / "s", tmp_path, [])
    assert exc.value.code == "not_a_workbench_root"


@pytest.mark.parametrize(
    "path",
    ["data", "data/x/y", "DATA/journal", "src/data", "datax", "../data", "data/../src"],
)
def test_the_local_data_guard_agrees_with_the_replay_registry_guard(path) -> None:
    target = cw.PROJECT / path
    assert cw.inside_protected_data(target) == replay_guard(target)


def test_a_session_whose_directory_moved_into_production_is_refused_before_writing(
    tmp_path, clock
) -> None:
    production = tmp_path / "production-data"
    bench = CostEvidenceWorkbench(
        protected_dirs=(production,), clock=clock, store_factory=_factory(clock)
    )
    try:
        created = bench.create_session()
        sid, token = created["session_id"], created["token"]
        bench._session(sid).directory = production / "journal"  # simulated tampering
        with pytest.raises(BoundaryViolation):
            bench.record_evidence(sid, token, commission())
        assert not production.exists()
    finally:
        bench.shutdown()


def test_a_store_factory_cannot_redirect_a_session_to_another_location(tmp_path, clock) -> None:
    elsewhere = tmp_path / "elsewhere"
    bench = CostEvidenceWorkbench(
        clock=clock,
        store_factory=lambda d: JournalStore(elsewhere, acl=Acl(), acl_check=Acl()),
    )
    try:
        with pytest.raises(BoundaryViolation) as exc:
            bench.create_session()
        assert exc.value.code == "store_location"
        assert not elsewhere.exists()
    finally:
        bench.shutdown()


def test_shutdown_stops_stores_and_removes_only_the_workbench_root(wb, session) -> None:
    root = wb._root
    assert root is not None and root.exists()
    wb.shutdown()
    assert not root.exists()
    assert wb.status()["sessions"] == []


def test_the_session_limit_is_enforced(wb) -> None:
    for _ in range(cw.MAX_SESSIONS):
        wb.create_session()
    with pytest.raises(WorkbenchError) as exc:
        wb.create_session()
    assert (exc.value.code, exc.value.status) == ("too_many_sessions", 409)


# ====================================================================== authorisation
@pytest.mark.parametrize(
    ("token", "code", "status"),
    [(None, "token_required", 401), ("", "token_required", 401), ("x" * 43, "token_invalid", 403)],
)
def test_every_write_needs_the_session_token(wb, session, token, code, status) -> None:
    sid, real = session
    record_id = _record(wb, session)
    writes = [
        lambda: wb.set_reference_terms(sid, token, TERMS),
        lambda: wb.record_evidence(sid, token, commission(value=0.04)),
        lambda: wb.record_holding(sid, token, holding()),
        lambda: wb.decide(sid, token, record_id, {"decision": "REJECTED", "reason": "no"}),
    ]
    for write in writes:
        with pytest.raises(WorkbenchError) as exc:
            write()
        assert (exc.value.code, exc.value.status) == (code, status)
    assert _item(wb, sid, record_id)["decisions"] == []


def test_a_token_is_bound_to_its_own_session(wb) -> None:
    a, b = wb.create_session(), wb.create_session()
    with pytest.raises(WorkbenchError) as exc:
        wb.record_evidence(a["session_id"], b["token"], commission())
    assert exc.value.code == "token_invalid"


def test_only_a_hash_of_the_token_is_kept(wb, session) -> None:
    sid, token = session
    kept = wb._session(sid)
    assert token not in repr(vars(kept)) and kept.token_hash != token
    assert "token" not in json.dumps(wb.status()) or token not in json.dumps(wb.status())
    assert token not in json.dumps(wb.review(sid), default=str)


@pytest.mark.parametrize("session_id", ["", "../../etc", "ABCDEF0123456789", "0" * 15, "0" * 16])
def test_unknown_or_malformed_sessions_are_not_found(wb, session_id) -> None:
    with pytest.raises(WorkbenchError) as exc:
        wb.review(session_id)
    assert (exc.value.code, exc.value.status) == ("unknown_session", 404)


# ====================================================================== recording
def test_evidence_is_recorded_provisional_never_approved(wb, session) -> None:
    sid, _ = session
    record_id = _record(wb, session)
    item = _item(wb, sid, record_id)
    assert item["recorded_status"] == "PROVISIONAL"
    assert item["effective_state"] == "RECORDED"
    assert item["actor"] == "user"
    assert item["record"]["account_type"] == "exness_standard_cent"
    assert {
        "code": "NOT_APPROVED",
        "reason": "recorded evidence is not used until the operator approves it",
    } in item["exclusions"]
    assert all(not a["usable"] for a in item["assessments"])
    assert wb.review(sid)["gate_simulation"]["status"] == "no_approved_terms"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"status": "VERIFIED"}, "status_not_accepted"),
        ({"status": "PROVISIONAL"}, "status_not_accepted"),
        ({"account_type": "exness_standard"}, "account_type_refused"),
        ({"approved_at_utc": "2026-12-02T00:00:00Z"}, "unknown_field"),
        ({"component": "spread"}, "invalid_evidence"),
        ({"component": "swap"}, "invalid_evidence"),
        ({"value": -1}, "invalid_evidence"),
        ({"value": float("nan")}, "invalid_field"),
        ({"value": True}, "invalid_field"),
        ({"value": "0.035"}, "invalid_field"),
        ({"currency": "EUR"}, "invalid_evidence"),
        ({"currency": None}, "invalid_evidence"),
        ({"unit": "points"}, "invalid_evidence"),
        ({"basis": "per_lot"}, "invalid_evidence"),
        ({"instruments": ["XAUUSDc"]}, "invalid_evidence"),
        ({"instruments": []}, "invalid_evidence"),
        ({"instruments": "EURUSDc"}, "invalid_field"),
        ({"instruments": ["EURUSDc", "EURUSDc"]}, "invalid_evidence"),
        ({"source_reference": " "}, "invalid_field"),
        ({"source_description": DROP}, "invalid_field"),
        ({"evidence_date": "2026-12-01"}, "invalid_field"),
        ({"evidence_date": "2026-12-01T00:00:00"}, "invalid_field"),
        ({"evidence_date": "yesterday"}, "invalid_field"),
        ({"evidence_date": "2026-12-09T00:00:00Z"}, "invalid_evidence"),
        ({"effective_utc": DROP}, "invalid_field"),
        ({"lot_units": DROP}, "invalid_evidence"),
        ({"lot_units": 0}, "invalid_evidence"),
        ({"broker_terms": {"EURUSDc": "not-a-fingerprint"}}, "invalid_evidence"),
        ({"broker_terms": {"GBPUSDc": FP_GBP}}, "invalid_evidence"),
        ({"broker_terms": ["x"]}, "invalid_field"),
        ({"supersedes": "not-an-id"}, "invalid_field"),
    ],
)
def test_invalid_evidence_is_refused_with_a_reason_and_nothing_is_written(
    wb, session, change, code
) -> None:
    sid, token = session
    with pytest.raises(WorkbenchError) as exc:
        wb.record_evidence(sid, token, commission(**change))
    assert exc.value.code == code and exc.value.message
    assert wb.review(sid)["records"] == []


def test_slippage_with_a_currency_or_lot_units_is_refused(wb, session) -> None:
    sid, token = session
    for change in ({"currency": "USC"}, {"lot_units": 1000}):
        with pytest.raises(WorkbenchError):
            wb.record_evidence(sid, token, slippage(**change))


def test_identical_evidence_is_recorded_once(wb, session) -> None:
    sid, token = session
    first = wb.record_evidence(sid, token, commission())
    again = wb.record_evidence(sid, token, commission())
    assert again == {"record_id": first["record_id"], "duplicate": True}
    assert first["duplicate"] is False
    assert len(wb.review(sid)["records"]) == 1


def holding(**change) -> dict:
    body = {
        "timeframe": "H1",
        "max_hours": 24,
        "rationale": "provisional holding bound for swap estimation (synthetic test)",
        "policy_version": "workbench-test-1",
        "effective_utc": EVIDENCE_AT,
    }
    body.update(change)
    return {k: v for k, v in body.items() if v is not DROP}


def test_holding_periods_are_recorded_proposed_and_m15_is_refused(wb, session) -> None:
    sid, token = session
    record_id = wb.record_holding(sid, token, holding())["record_id"]
    item = _item(wb, sid, record_id)
    assert item["recorded_status"] == "PROPOSED" and item["kind"] == "holding"
    assert item["confirmation"] == "24 hours"
    with pytest.raises(WorkbenchError) as exc:
        wb.record_holding(sid, token, holding(timeframe="M15"))
    assert exc.value.code == "invalid_holding" and "M15" in exc.value.message
    for change in ({"max_hours": 0}, {"status": "APPROVED"}, {"rationale": ""}):
        with pytest.raises(WorkbenchError):
            wb.record_holding(sid, token, holding(**change))


@pytest.mark.parametrize(
    "terms",
    [
        {},
        {"terms": {}},
        {"terms": {"XAUUSDc": {"fingerprint": FP_EUR, "contract_size": 1, "digits": 2}}},
        {"terms": {"EURUSDc": {"fingerprint": "sha256:xyz", "contract_size": 1000, "digits": 5}}},
        {"terms": {"EURUSDc": {"fingerprint": FP_EUR, "contract_size": 0, "digits": 5}}},
        {"terms": {"EURUSDc": {"fingerprint": FP_EUR, "contract_size": 1000, "digits": "5"}}},
        {"terms": {"EURUSDc": {"fingerprint": FP_EUR, "contract_size": 1000, "digits": 5, "x": 1}}},
        {"terms": TERMS["terms"], "other": 1},
    ],
)
def test_invalid_reference_terms_are_refused(wb, session, terms) -> None:
    sid, token = session
    with pytest.raises(WorkbenchError):
        wb.set_reference_terms(sid, token, terms)
    assert wb.review(sid)["reference_terms"] == {}


# ====================================================================== decisions
def test_approval_needs_the_exact_converted_value_typed_back(wb, session) -> None:
    sid, token = session
    record_id = _record(wb, session)
    item = _item(wb, sid, record_id)
    # 0.035 USD per side per 1,000-unit lot -> 3.5 USC per side -> 7 USC round trip
    assert item["confirmation"] == "7 USC/lot RT per 1000 units"
    assert item["conversion"]["steps"][1:] == [
        "x 100 USC per USD = 3.5 USC per lot",
        "x 2 sides = 7 USC per lot round trip",
    ]
    for wrong in ("0.035", "0.07 USD/lot RT per 1000 units", "3.5 USC/lot RT per 1000 units", "7"):
        with pytest.raises(WorkbenchError) as exc:
            _approve(wb, session, record_id, value=wrong)
        assert exc.value.code == "decision_refused"
    assert _item(wb, sid, record_id)["decisions"] == []
    _approve(wb, session, record_id)
    item = _item(wb, sid, record_id)
    assert item["effective_state"] == "APPROVED"
    assert item["decisions"][0]["actor"] == "user"
    assert item["decisions"][0]["confirmed_value"] == "7 USC/lot RT per 1000 units"
    assert item["expires_utc"] == "2027-01-07T12:00:00Z"
    assert item["exclusions"] == []
    assert item["assessments"] == [
        {"instrument": "EURUSDc", "status": "VERIFIED", "usable": True, "reason": None}
    ]
    gate = wb.review(sid)["gate_simulation"]
    assert gate["applies_to_production"] is False
    assert gate["status"] == "configured" and len(gate["components"]) == 1


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({"decision": "INVALIDATED", "reason": "x"}, "invalid_decision"),
        ({"decision": "approved", "reason": "x", "confirmed_value": "7"}, "invalid_decision"),
        ({"decision": "APPROVED", "confirmed_value": "x"}, "invalid_field"),
        ({"decision": "APPROVED", "reason": "  ", "confirmed_value": "x"}, "invalid_field"),
        ({"decision": "APPROVED", "reason": "x"}, "invalid_field"),
        ({"decision": "REJECTED", "reason": "x", "confirmed_value": "7"}, "invalid_field"),
        ({"decision": "REJECTED", "reason": "x", "actor": "johanna"}, "unknown_field"),
    ],
)
def test_malformed_decisions_are_refused(wb, session, payload, code) -> None:
    sid, token = session
    record_id = _record(wb, session)
    with pytest.raises(WorkbenchError) as exc:
        wb.decide(sid, token, record_id, payload)
    assert exc.value.code == code


def test_a_rejection_is_terminal_and_explained(wb, session) -> None:
    sid, token = session
    record_id = _record(wb, session)
    wb.decide(sid, token, record_id, {"decision": "REJECTED", "reason": "source not Standard Cent"})
    item = _item(wb, sid, record_id)
    assert item["effective_state"] == "REJECTED"
    assert {"code": "REJECTED", "reason": "the operator rejected this record"} in item["exclusions"]
    for payload in (
        {"decision": "REJECTED", "reason": "again"},
        {"decision": "APPROVED", "reason": "x", "confirmed_value": item["confirmation"]},
    ):
        with pytest.raises(WorkbenchError) as exc:
            wb.decide(sid, token, record_id, payload)
        assert (exc.value.code, exc.value.status) == ("record_closed", 409)


def test_an_unknown_record_is_not_found(wb, session) -> None:
    sid, token = session
    with pytest.raises(WorkbenchError) as exc:
        wb.decide(sid, token, "0" * 26, {"decision": "REJECTED", "reason": "x"})
    assert (exc.value.code, exc.value.status) == ("unknown_record", 404)


def test_approval_needs_a_fingerprint_for_every_covered_instrument(wb, session) -> None:
    sid, token = session
    record_id = _record(wb, session, commission(broker_terms=None))
    item = _item(wb, sid, record_id)
    assert any(e["code"] == "BROKER_TERMS_MISSING" for e in item["exclusions"])
    with pytest.raises(WorkbenchError) as exc:
        _approve(wb, session, record_id)
    # refused by the workbench's terms check (review WB-1) before the registry's own check
    assert exc.value.code == "terms_mismatch" and "fingerprint" in exc.value.message
    assert _item(wb, sid, record_id)["effective_state"] == "RECORDED"


def test_a_fingerprint_mismatch_refuses_approval_and_is_reported_per_instrument(
    wb, session
) -> None:
    sid, token = session
    matching = {
        "terms": {
            "EURUSDc": {"fingerprint": FP_EUR, "contract_size": 1000, "digits": 5},
            "GBPUSDc": {"fingerprint": FP_GBP, "contract_size": 1000, "digits": 5},
        }
    }
    changed = {"terms": {"EURUSDc": {"fingerprint": FP_OTHER, "contract_size": 1000, "digits": 5}}}
    body = commission(
        instruments=["EURUSDc", "GBPUSDc"], broker_terms={"EURUSDc": FP_EUR, "GBPUSDc": FP_GBP}
    )
    record_id = _record(wb, session, body, terms=matching)
    wb.set_reference_terms(sid, token, changed)
    item = _item(wb, sid, record_id)
    assert {"BROKER_TERMS_CHANGED", "NOT_APPROVED"} <= {e["code"] for e in item["exclusions"]}
    # review WB-1: approval with mismatched terms is refused (fail closed)
    with pytest.raises(WorkbenchError) as exc:
        _approve(wb, session, record_id, value=item["confirmation"])
    assert exc.value.code == "terms_mismatch" and "EURUSDc" in exc.value.message
    assert _item(wb, sid, record_id)["effective_state"] == "RECORDED"
    # approved while the terms matched; the broker's terms then change
    wb.set_reference_terms(sid, token, matching)
    _approve(wb, session, record_id)
    wb.set_reference_terms(sid, token, changed)
    review = wb.review(sid)
    item = next(r for r in review["records"] if r["id"] == record_id)
    by_symbol = {a["instrument"]: a for a in item["assessments"]}
    assert by_symbol["EURUSDc"]["status"] == "BROKER_TERMS_CHANGED"
    assert by_symbol["EURUSDc"]["usable"] is False
    assert by_symbol["GBPUSDc"]["status"] == "VERIFIED"
    assert item["instrument_terms"]["EURUSDc"] == "CHANGED"  # registry spelling
    # the approved record is no longer shown as clean: exclusion and a gate-simulation warning
    assert any(e["code"] == "BROKER_TERMS_CHANGED" for e in item["exclusions"])
    warnings = review["gate_simulation"]["reference_terms_warnings"]
    assert [(w["record_id"], w["code"]) for w in warnings] == [(record_id, "BROKER_TERMS_CHANGED")]


def test_unknown_terms_lot_size_mismatch_and_future_effect_are_all_reported(wb, session) -> None:
    sid, token = session
    later = (NOW + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    record_id = _record(wb, session, commission(effective_utc=later), terms=None)
    item = _item(wb, sid, record_id)
    codes = {e["code"] for e in item["exclusions"]}
    assert {"BROKER_TERMS_UNKNOWN", "NOT_YET_EFFECTIVE", "NOT_APPROVED"} <= codes
    with pytest.raises(WorkbenchError) as exc:
        _approve(wb, session, record_id, value="7 USC/lot RT per 1000 units")
    assert exc.value.code == "terms_mismatch" and "no reference terms" in exc.value.message
    # a contract size that differs from the evidence's lot size: refused, and reported
    big = {"terms": {"EURUSDc": {"fingerprint": FP_EUR, "contract_size": 100000, "digits": 5}}}
    wb.set_reference_terms(sid, token, big)
    item = _item(wb, sid, record_id)
    assert item["assessments"][0]["status"] == "PROVISIONAL"  # not approved: never usable
    # every problem is listed, not only the first assessment status (review WB-1)
    assert {"LOT_SIZE_MISMATCH", "NOT_YET_EFFECTIVE"} <= {e["code"] for e in item["exclusions"]}
    with pytest.raises(WorkbenchError) as exc:
        _approve(wb, session, record_id, value="7 USC/lot RT per 1000 units")
    assert exc.value.code == "terms_mismatch" and "lot size" in exc.value.message
    # matching terms: a future effective date alone does not refuse approval; it stays excluded
    wb.set_reference_terms(sid, token, TERMS)
    _approve(wb, session, record_id)
    item = _item(wb, sid, record_id)
    assert item["effective_state"] == "APPROVED"
    assert [e["code"] for e in item["exclusions"]] == ["NOT_YET_EFFECTIVE"]
    assert item["assessments"][0]["status"] == "NOT_YET_EFFECTIVE"


def test_a_closed_session_frees_its_slot_and_its_directory(wb, session) -> None:
    sid, token = session
    directory = wb._sessions[sid].directory
    assert directory.exists()
    with pytest.raises(WorkbenchError) as exc:
        wb.close_session(sid, "wrong", {})
    assert exc.value.code == "token_invalid"
    with pytest.raises(WorkbenchError) as exc:
        wb.close_session(sid, token, {"force": True})
    assert exc.value.code == "unknown_field"
    assert wb.close_session(sid, token, {}) == {
        "session_id": sid,
        "closed": True,
        "directory_removed": True,
    }
    assert not directory.exists() and sid not in wb._sessions
    with pytest.raises(WorkbenchError) as exc:
        wb.record_evidence(sid, token, commission())
    assert exc.value.code == "unknown_session"
    # review WB-2: closing frees slots, so reloads never exhaust the session limit
    for _ in range(cw.MAX_SESSIONS * 2):
        created = wb.create_session()
        wb.close_session(created["session_id"], created["token"], {})
    assert wb.status()["sessions"] == []


def test_records_per_session_are_capped(wb, session, monkeypatch) -> None:
    sid, token = session
    monkeypatch.setattr(cw, "MAX_RECORDS_PER_SESSION", 2)
    wb.record_evidence(sid, token, commission(value=0.01))
    wb.record_evidence(sid, token, commission(value=0.02))
    with pytest.raises(WorkbenchError) as exc:
        wb.record_evidence(sid, token, commission(value=0.03))
    assert exc.value.code == "too_many_records" and exc.value.status == 409


def test_an_approval_expires_after_thirty_days(wb, session, clock) -> None:
    sid, _ = session
    record_id = _record(wb, session)
    _approve(wb, session, record_id)
    clock.at = NOW + timedelta(days=30, seconds=1)
    item = _item(wb, sid, record_id)
    assert item["effective_state"] == "EXPIRED"
    assert any(e["code"] == "EXPIRED" for e in item["exclusions"])
    assert item["assessments"][0]["status"] == "EXPIRED"
    assert wb.review(sid)["gate_simulation"]["status"] == "no_approved_terms"


def test_not_yet_effective_evidence_is_not_usable(wb, session, clock) -> None:
    sid, _ = session
    record_id = _record(wb, session, commission(effective_utc="2026-12-20T00:00:00Z"))
    _approve(wb, session, record_id)
    assert _item(wb, sid, record_id)["assessments"][0]["status"] == "NOT_YET_EFFECTIVE"


def test_conflicting_approvals_exclude_both_records(wb, session) -> None:
    sid, _ = session
    first = _record(wb, session)
    second = _record(wb, session, commission(value=0.04, source_reference="second doc"))
    _approve(wb, session, first)
    _approve(wb, session, second)
    gate = wb.review(sid)["gate_simulation"]
    assert gate["status"] == "no_approved_terms" and gate["components"] == []
    assert [e["code"] for e in gate["excluded"]] == ["CONFLICTING_APPROVALS"] * 2


def test_a_superseding_record_retires_the_old_one(wb, session) -> None:
    sid, token = session
    old = _record(wb, session)
    new = wb.record_evidence(sid, token, commission(value=0.04, supersedes=old))["record_id"]
    assert _item(wb, sid, old)["effective_state"] == "SUPERSEDED"
    with pytest.raises(WorkbenchError) as exc:
        _approve(wb, session, old)
    assert exc.value.code == "record_superseded"
    _approve(wb, session, new)
    assert _item(wb, sid, new)["effective_state"] == "APPROVED"
    with pytest.raises(WorkbenchError):  # a record supersedes only one of its own kind
        wb.record_holding(sid, token, holding(supersedes=new))


def test_synthetic_evidence_is_excluded_from_the_gate(wb, session) -> None:
    sid, _ = session
    record_id = _record(wb, session, commission(source_reference="synthetic fixture value"))
    _approve(wb, session, record_id)
    item = _item(wb, sid, record_id)
    assert item["evidence_class"] == "synthetic"
    assert any(e["code"] == "SYNTHETIC_EVIDENCE" for e in item["exclusions"])
    gate = wb.review(sid)["gate_simulation"]
    assert gate["components"] == [] and gate["excluded"][0]["code"] == "SYNTHETIC_EVIDENCE"


def test_pips_need_known_three_or_five_digit_quotes_for_every_instrument(wb, session) -> None:
    sid, token = session
    both = {"EURUSDc": FP_EUR, "USDJPYc": FP_GBP}
    body = slippage(instruments=["EURUSDc", "USDJPYc"], broker_terms=both)
    # no reference terms: the precision is unknown, so nothing converts and approval fails closed
    record_id = _record(wb, session, body, terms=None)
    item = _item(wb, sid, record_id)
    assert item["confirmation"] is None and item["conversion"] is None
    assert any(e["code"] == "UNCONVERTIBLE" for e in item["exclusions"])
    with pytest.raises(WorkbenchError) as exc:
        _approve(wb, session, record_id, value="15 points/side")
    assert exc.value.code == "unconvertible"  # never the registry's 5-digit default
    # one of two instruments known: still unconvertible
    wb.set_reference_terms(sid, token, TERMS)
    assert _item(wb, sid, record_id)["confirmation"] is None
    # an unsupported precision: unconvertible
    odd = {"terms": {"USDJPYc": {"fingerprint": FP_GBP, "contract_size": 1000, "digits": 2}}}
    wb.set_reference_terms(sid, token, odd)
    assert _item(wb, sid, record_id)["confirmation"] is None
    # 5- and 3-digit quotes both convert at 10 points per pip: one shared converted value
    jpy = {"terms": {"USDJPYc": {"fingerprint": FP_GBP, "contract_size": 1000, "digits": 3}}}
    wb.set_reference_terms(sid, token, jpy)
    item = _item(wb, sid, record_id)
    assert item["confirmation"] == "15 points/side"
    _approve(wb, session, record_id)
    statuses = {a["instrument"]: a["status"] for a in _item(wb, sid, record_id)["assessments"]}
    assert statuses == {"EURUSDc": "VERIFIED", "USDJPYc": "VERIFIED"}


def test_points_slippage_needs_no_quote_precision(wb, session) -> None:
    sid, _ = session
    record_id = _record(wb, session, slippage(value=15, unit="points"), terms=None)
    assert _item(wb, sid, record_id)["confirmation"] == "15 points/side"


# ====================================================================== persistence and audit
def test_records_and_decisions_are_append_only_in_the_database(wb, session) -> None:
    sid, _ = session
    record_id = _record(wb, session)
    _approve(wb, session, record_id)
    db = wb._session(sid).directory / "trading_journal.sqlite3"
    conn = sqlite3.connect(db)
    try:
        for statement in (
            "UPDATE cost_policy_record SET value = 0",
            "DELETE FROM cost_policy_record",
            "UPDATE cost_policy_decision SET decision = 'REJECTED'",
            "DELETE FROM cost_policy_decision",
            "UPDATE audit_log SET actor = 'x'",
            "DELETE FROM audit_log",
        ):
            with pytest.raises(sqlite3.DatabaseError):
                conn.execute(statement)
    finally:
        conn.close()
    assert _item(wb, sid, record_id)["effective_state"] == "APPROVED"


def test_every_write_is_in_the_verified_audit_chain(wb, session) -> None:
    sid, token = session
    record_id = _record(wb, session)
    wb.record_holding(sid, token, holding())
    _approve(wb, session, record_id)
    audit = wb.review(sid)["audit"]
    assert [e["action"] for e in audit["entries"]] == [
        "cost_policy.recorded",
        "cost_policy.recorded",
        "cost_policy.approved",
    ]
    assert {e["actor"] for e in audit["entries"]} == {"user"}
    assert audit["chain"]["valid"] is True


def test_a_tampered_audit_row_is_detected(wb, session) -> None:
    sid, _ = session
    _record(wb, session)
    db = wb._session(sid).directory / "trading_journal.sqlite3"
    conn = sqlite3.connect(db)
    try:
        conn.execute("DROP TRIGGER audit_no_update")
        conn.execute("UPDATE audit_log SET actor = 'forged' WHERE action = 'cost_policy.recorded'")
        conn.commit()
    finally:
        conn.close()
    assert wb.review(sid)["audit"]["chain"]["valid"] is False


def test_the_temporary_journal_uses_the_production_schema_without_v7(wb, session) -> None:
    sid, _ = session
    store = wb._session(sid).store
    assert store.latest_version == MIGRATIONS[-1][0] == 6


# ====================================================================== production isolation
def _app(tmp_path):
    config = replace(AppConfig.load(environ={}), storage=StorageConfig(tmp_path / "prod"))
    return JohannaApplication(config)


def test_a_workbench_approval_never_reaches_production(tmp_path) -> None:
    app = _app(tmp_path)
    app.journal_store.start()
    try:
        before_terms, before_view = app.cost_gate.snapshot()
        before_history = app.cost_registry.history()
        bench = app.cost_workbench
        created = bench.create_session()
        sid, token = created["session_id"], created["token"]
        bench.set_reference_terms(sid, token, TERMS)
        record_id = bench.record_evidence(sid, token, commission())["record_id"]
        item = next(r for r in bench.review(sid)["records"] if r["id"] == record_id)
        bench.decide(
            sid,
            token,
            record_id,
            {"decision": "APPROVED", "reason": "test", "confirmed_value": item["confirmation"]},
        )
        assert bench.review(sid)["gate_simulation"]["status"] == "configured"
        after_terms, after_view = app.cost_gate.snapshot()
        assert after_terms == before_terms and not after_terms.configured
        assert after_view == before_view
        assert app.cost_registry.history() == before_history
        assert app.risk.cost_snapshot()[0] == before_terms
        # the workbench never holds a production object
        session_store = bench._session(sid).store
        assert session_store is not app.journal_store
        assert Path(session_store.data_dir).resolve() != Path(app.journal_store.data_dir).resolve()
        prod = Path(app.journal_store.data_dir).resolve()
        assert prod not in Path(session_store.data_dir).resolve().parents
    finally:
        app.cost_workbench.shutdown()
        app.journal_store.stop()


def test_the_application_protects_its_data_directory(tmp_path) -> None:
    app = _app(tmp_path)
    try:
        assert app.cost_workbench._protected == (Path(app.config.storage.data_dir),)
    finally:
        app.cost_workbench.shutdown()


def test_the_workbench_module_imports_no_research_or_replay_package() -> None:
    import ast  # noqa: PLC0415

    tree = ast.parse(Path(cw.__file__).read_text(encoding="utf-8"))
    modules = {
        node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module
    } | {a.name for node in ast.walk(tree) if isinstance(node, ast.Import) for a in node.names}
    assert not any(m.startswith(("johanna.risk.costs", "johanna.research.replay")) for m in modules)
    assert not any(
        m.startswith(
            ("johanna.integrations.live_market", "johanna.integrations.adapters", "MetaTrader5")
        )
        for m in modules
    )


# ====================================================================== HTTP API
def _call(api, path, method="GET", body=None, token=None, content_type="application/json"):
    raw = b"" if body is None else json.dumps(body).encode()
    environ = {
        "PATH_INFO": path,
        "REQUEST_METHOD": method,
        "QUERY_STRING": "",
        "CONTENT_TYPE": content_type,
        "CONTENT_LENGTH": str(len(raw)),
        "wsgi.input": BytesIO(raw),
    }
    if token is not None:
        environ["HTTP_X_JOHANNA_WORKBENCH_TOKEN"] = token
    response: dict = {}
    text = b"".join(
        api(environ, lambda status, headers: response.update(status=status, headers=dict(headers)))
    ).decode()
    return response["status"], json.loads(text), response["headers"]


@pytest.fixture
def api(tmp_path):
    app = _app(tmp_path)
    yield BackendAPI(app)
    app.cost_workbench.shutdown()


def test_api_full_workflow(api) -> None:
    status, body, headers = _call(api, "/api/costs/workbench")
    assert status == "200 OK" and body["production_writes"] == "disabled"
    assert headers["Cache-Control"] == "no-store" and body["token_header"] == TOKEN_HEADER
    status, created, _ = _call(api, "/api/costs/workbench", "POST", {"mode": "temporary"})
    assert status == "201 Created"
    sid, token = created["session_id"], created["token"]
    base = f"/api/costs/workbench/{sid}"
    status, _, _ = _call(api, f"{base}/reference-terms", "POST", TERMS, token)
    assert status == "200 OK"
    status, recorded, _ = _call(api, f"{base}/evidence", "POST", commission(), token)
    assert status == "201 Created" and recorded["duplicate"] is False
    record_id = recorded["record_id"]
    status, review, _ = _call(api, base)
    assert status == "200 OK" and review["records"][0]["effective_state"] == "RECORDED"
    decision = f"{base}/records/{record_id}/decision"
    status, refused, _ = _call(
        api,
        decision,
        "POST",
        {"decision": "APPROVED", "reason": "x", "confirmed_value": "7"},
        token,
    )
    # the 422 phrase differs between Python versions ("Entity" / "Content")
    assert status.startswith("422 ") and refused["error"] == "decision_refused"
    confirmation = review["records"][0]["confirmation"]
    status, decided, _ = _call(
        api,
        decision,
        "POST",
        {"decision": "APPROVED", "reason": "x", "confirmed_value": confirmation},
        token,
    )
    assert status == "201 Created" and decided["decision"] == "APPROVED"
    status, holding_out, _ = _call(api, f"{base}/holding", "POST", holding(), token)
    assert status == "201 Created"
    _, review, _ = _call(api, base)
    assert review["records"][0]["effective_state"] == "APPROVED"
    assert review["audit"]["chain"]["valid"] is True
    assert token not in json.dumps(review)


@pytest.mark.parametrize(
    ("path", "method", "body", "token", "content_type", "status", "error"),
    [
        (
            "/api/costs/workbench",
            "POST",
            {},
            None,
            "application/json",
            "400 Bad Request",
            "temporary_mode_required",
        ),
        (
            "/api/costs/workbench",
            "POST",
            {"mode": "production"},
            None,
            "application/json",
            "400 Bad Request",
            "temporary_mode_required",
        ),
        (
            "/api/costs/workbench",
            "POST",
            {"mode": "temporary"},
            None,
            "text/plain",
            "415 Unsupported Media Type",
            "unsupported_media_type",
        ),
        (
            "/api/costs/workbench",
            "DELETE",
            None,
            None,
            "application/json",
            "405 Method Not Allowed",
            "method_not_allowed",
        ),
        (
            "/api/costs/workbench/0123456789abcdef",
            "POST",
            {},
            None,
            "application/json",
            "405 Method Not Allowed",
            "method_not_allowed",
        ),
        (
            "/api/costs/workbench/0123456789abcdef",
            "GET",
            None,
            None,
            "application/json",
            "404 Not Found",
            "unknown_session",
        ),
        (
            "/api/costs/workbench/xyz",
            "GET",
            None,
            None,
            "application/json",
            "404 Not Found",
            "not_found",
        ),
        (
            "/api/costs/workbench/0123456789abcdef/evidence",
            "GET",
            None,
            None,
            "application/json",
            "405 Method Not Allowed",
            "method_not_allowed",
        ),
        (
            "/api/costs/workbench/0123456789abcdef/delete",
            "POST",
            {},
            None,
            "application/json",
            "404 Not Found",
            "not_found",
        ),
    ],
)
def test_api_refusals(api, path, method, body, token, content_type, status, error) -> None:
    got_status, got, _ = _call(api, path, method, body, token, content_type)
    assert (got_status, got["error"]) == (status, error)


def test_api_writes_need_the_token_and_json(api) -> None:
    _, created, _ = _call(api, "/api/costs/workbench", "POST", {"mode": "temporary"})
    base = f"/api/costs/workbench/{created['session_id']}"
    status, body, _ = _call(api, f"{base}/evidence", "POST", commission())
    assert (status, body["error"]) == ("401 Unauthorized", "token_required")
    status, body, _ = _call(api, f"{base}/evidence", "POST", commission(), "wrong")
    assert (status, body["error"]) == ("403 Forbidden", "token_invalid")
    status, body, _ = _call(
        api, f"{base}/evidence", "POST", commission(), created["token"], "text/plain"
    )
    assert (status, body["error"]) == ("415 Unsupported Media Type", "unsupported_media_type")
    _, review, _ = _call(api, base)
    assert review["records"] == []


def test_api_refuses_cross_origin_and_foreign_hosts(api) -> None:
    raw = json.dumps({"mode": "temporary"}).encode()
    for extra in (
        {"HTTP_ORIGIN": "http://evil.example", "HTTP_HOST": "127.0.0.1:8765"},
        {"HTTP_HOST": "evil.example"},
    ):
        environ = {
            "PATH_INFO": "/api/costs/workbench",
            "REQUEST_METHOD": "POST",
            "CONTENT_TYPE": "application/json",
            "CONTENT_LENGTH": str(len(raw)),
            "wsgi.input": BytesIO(raw),
            **extra,
        }
        response: dict = {}
        b"".join(api(environ, lambda status, headers: response.update(status=status)))
        assert response["status"] == "421 Misdirected Request"
    assert api.application.cost_workbench.status()["sessions"] == []


def test_api_duplicates_return_200_and_close_ends_the_session(api) -> None:
    _, created, _ = _call(api, "/api/costs/workbench", "POST", {"mode": "temporary"})
    sid, token = created["session_id"], created["token"]
    base = f"/api/costs/workbench/{sid}"
    status, first, _ = _call(api, f"{base}/evidence", "POST", commission(), token)
    assert status == "201 Created" and first["duplicate"] is False
    status, again, _ = _call(api, f"{base}/evidence", "POST", commission(), token)
    # review WB-7: an identical record creates nothing
    assert status == "200 OK" and again == {"record_id": first["record_id"], "duplicate": True}
    status, body, _ = _call(api, f"{base}/close", "POST", {}, None)
    assert status.startswith("401") and body["error"] == "token_required"
    status, body, _ = _call(api, f"{base}/close", "GET")
    assert status.startswith("405")
    status, body, _ = _call(api, f"{base}/close", "POST", {}, token)
    assert status == "200 OK" and body == {
        "session_id": sid,
        "closed": True,
        "directory_removed": True,
    }
    status, body, _ = _call(api, base)
    assert status.startswith("404") and body["error"] == "unknown_session"


def test_review_after_close_is_unknown_and_review_holds_the_session_lock(wb, session) -> None:
    """Final review WB-1: review runs under the session lock, so it never races a close."""
    sid, token = session
    lock = wb._sessions[sid].lock
    assert lock.acquire(timeout=1)
    try:
        import threading  # noqa: PLC0415

        done = threading.Event()
        threading.Thread(target=lambda: (wb.review(sid), done.set()), daemon=True).start()
        assert not done.wait(0.3)  # blocked while the lock is held
    finally:
        lock.release()
    assert done.wait(5)
    wb.close_session(sid, token, {})
    with pytest.raises(WorkbenchError) as exc:
        wb.review(sid)
    assert exc.value.code == "unknown_session"


def test_decisions_per_record_are_capped(wb, session, monkeypatch) -> None:
    sid, _ = session
    monkeypatch.setattr(cw, "MAX_DECISIONS_PER_RECORD", 2)
    record_id = _record(wb, session)
    _approve(wb, session, record_id)
    _approve(wb, session, record_id)  # a renewal
    with pytest.raises(WorkbenchError) as exc:
        _approve(wb, session, record_id)
    assert exc.value.code == "too_many_decisions" and exc.value.status == 409
